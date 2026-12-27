"""ComfyUI media adapters and cancellable Tela worker orchestration."""

import base64
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from io import BytesIO
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

import numpy as np
from PIL import Image
import torch

from comfy import model_management, system_memory, utils
import folder_paths

from . import checkpoint as headers, video_io
from .runtime import WORKER, doctor
from .sampling import FPS, frame_length, reference_megapixels, step_location


LOGGER = logging.getLogger(__name__)


def cuda_device():
    device = model_management.get_torch_device()
    if getattr(device, "type", None) != "cuda" or not torch.cuda.is_available() or torch.version.hip:
        raise RuntimeError("Tela needs ComfyUI on an NVIDIA CUDA device.")
    return device.index if device.index is not None else torch.cuda.current_device()


def cuda_total_mib():
    return torch.cuda.get_device_properties(cuda_device()).total_memory // 1048576


def model_path(category, name):
    if name not in folder_paths.get_filename_list(category) or not name.lower().endswith(".safetensors"):
        raise ValueError(f"Select a safetensors file from ComfyUI's {category} directory.")
    return Path(folder_paths.get_full_path_or_raise(category, name)).absolute()


def _models_subdir(*parts):
    models_dir = getattr(folder_paths, "models_dir", None)
    if not models_dir:
        return None
    directory = Path(models_dir).joinpath(*parts)
    return directory if directory.is_dir() else None


def _scan_safetensors(sources):
    choices, seen = [], set()
    for source in sources:
        if isinstance(source, str):
            try:
                names = folder_paths.get_filename_list(source)
            except KeyError:
                names = ()
            for name in names:
                if name.lower().endswith(".safetensors") and name not in seen:
                    choices.append(name)
                    seen.add(name)
        else:
            directory = _models_subdir(*source)
            if directory:
                for path in sorted(directory.rglob("*.safetensors")):
                    if path.is_file():
                        rel = path.relative_to(directory).as_posix()
                        if rel not in seen:
                            choices.append(rel)
                            seen.add(rel)
    return choices


def _resolve_safetensors(name, sources, label):
    if not isinstance(name, str) or not name.lower().endswith(".safetensors"):
        raise ValueError(label)
    for source in sources:
        if isinstance(source, str):
            try:
                names = folder_paths.get_filename_list(source)
            except KeyError:
                names = ()
            if name in names:
                return Path(folder_paths.get_full_path_or_raise(source, name)).absolute()
        else:
            directory = _models_subdir(*source)
            if directory:
                candidate = (directory / name).resolve()
                if candidate.is_file() and candidate.is_relative_to(directory.resolve()):
                    return candidate
    raise ValueError(label)


_PLATO_KEY_SOURCES = ("plato_keys", ("plato_keys",), "text_encoders")
_DIAL_SOURCES = ("dials", ("dials",), ("loras", "dials"))
_CONTROLNET_SOURCES = ("model_patches", ("model_patches",), "controlnet", ("controlnet",))


def plato_key_choices():
    return _scan_safetensors(_PLATO_KEY_SOURCES)


def plato_key_path(name):
    return _resolve_safetensors(
        name, _PLATO_KEY_SOURCES,
        "Select a Plato Key .safetensors file from ComfyUI's plato_keys or text_encoders directory.",
    )


def dial_choices():
    return _scan_safetensors(_DIAL_SOURCES)


def dial_path(name):
    return _resolve_safetensors(
        name, _DIAL_SOURCES,
        "Select a Dial .safetensors file from ComfyUI's models/dials or models/loras/dials directory.",
    )


def relay_choices(vae=False):
    return _scan_safetensors(("vae",) if vae else ("upscale_models", "diffusion_models"))


def relay_path(name, scale, *, vae=False):
    sources = ("vae",) if vae else ("upscale_models", "diffusion_models")
    if name == "auto":
        prefix = f"relayvsr_flash_vae_{scale}_" if vae else f"relayvsr_{scale}_lightx2v_"
        formats = ("fp32", "bf16", "fp16") if vae else ("int8_convrot", "bf16", "fp16")
        choices = relay_choices(vae)
        name = next((item for fmt in formats for item in choices
                     if Path(item).name.lower() == f"{prefix}{fmt}.safetensors"), None)
    path = _resolve_safetensors(name, sources,
                                f"Select a RelayVSR {scale} {'Flash VAE' if vae else 'model'} in {' or '.join(sources)}.")
    factor = re.search(r"(?:^|[_-])(x[24])(?=[_.-]|$)", path.name.lower())
    if factor and factor[1] != scale:
        raise ValueError(f"{path.name} does not match RelayVSR {scale}.")
    if ":" in str(path)[len(path.drive):]:
        raise ValueError("Tela model paths cannot contain a colon outside the drive prefix.")
    return path


def dub_source(video, directory):
    """Resolve a ComfyUI VIDEO to a local file suitable for Tela --dub and lossless remux."""
    from comfy_api.latest import InputImpl
    if guide_file(video):
        start, duration = video.get_active_trim_window()
        crop = getattr(video, "get_active_crop_rect", lambda: None)()
        if not start and not duration and not crop:
            path = Path(video.get_stream_source()).resolve()
        else:
            path = directory / "dub-source.mp4"
            video.save_to(str(path))
            video = InputImpl.VideoFromFile(str(path))
    else:
        path = directory / "dub-source.mp4"
        video.save_to(str(path))
        video = InputImpl.VideoFromFile(str(path))
    width, height = video.get_dimensions()
    frames, fps = video.get_frame_count(), Fraction(video.get_frame_rate())
    if min(width, height, frames, fps) <= 0 or not path.is_file():
        raise ValueError("Video Dub requires a video with valid dimensions, frame count, and frame rate.")
    frames_24 = round(frames * FPS / fps)
    if frames_24 < 5:
        raise ValueError("Video Dub requires at least 5 frames at 24 fps.")
    video_codec = ""
    try:
        import av
        with av.open(str(path)) as container:
            if container.streams.video:
                video_codec = (container.streams.video[0].codec_context.name or "").lower()
    except Exception:
        video_codec = ""
    container_ext = ".mp4" if not video_codec or video_codec in ("h264", "hevc", "av1", "mpeg4", "vp9") else ".mkv"
    return {"video": str(path), "width": width, "height": height, "frames": frames,
            "frames_24": frames_24, "fps": str(fps), "duration_ms": float(frames / fps) * 1000.0,
            "container": container_ext}


def dub_audio_refs(directory, audios, frames):
    return [_save_audio(directory, f"audio-{i}", audio, frames) for i, audio in enumerate(audios)]


def dub_output(directory, source_video, result, target):
    from comfy_api.latest import InputImpl
    interrupt = model_management.throw_exception_if_processing_interrupted
    audio_path = directory / "audio.npy"
    if not audio_path.is_file():
        raise RuntimeError("Tela Video Dub did not produce an audio track.")
    samples = np.load(audio_path, allow_pickle=False)
    rate = int(result["audio_rate"])
    video_io.remux_dub(source_video, samples, rate, target, interrupt)
    waveform = torch.from_numpy(samples).transpose(0, 1).unsqueeze(0).contiguous()
    return InputImpl.VideoFromFile(str(target)), {"waveform": waveform, "sample_rate": rate}


def write_wav(path, audio):
    """Write a ComfyUI AUDIO tuple (waveform, sample_rate) to a 32-bit float WAV file via FFmpeg."""
    wave, rate = audio
    pcm = wave[0].detach().to(device="cpu", dtype=torch.float32).transpose(0, 1).contiguous().numpy()
    channels = pcm.shape[1]
    cmd = [
        video_io.media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
        "-f", "f32le", "-ar", str(int(rate)), "-ac", str(int(channels)), "-i", "pipe:0",
        "-c:a", "pcm_f32le", str(path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, creationflags=creationflags)
    try:
        _, stderr_bytes = proc.communicate(np.asarray(pcm, dtype="<f4").tobytes())
        stderr = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed while writing audio track: {stderr or 'unknown error'}")
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise
    return path


def relay_source(source, directory):
    if torch.is_tensor(source):
        image = keyframe(source, "RelayVSR (use VIDEO for a sequence)")
        path = directory / "image.npy"
        np.save(path, _rgb(image).numpy()[None], allow_pickle=False)
        return dict(image=str(path), frames=1, fps="0", width=image.shape[1], height=image.shape[0])

    from comfy_api.latest import InputImpl
    if guide_file(source):
        path = Path(source.get_stream_source()).resolve()
    else:
        # Stage component-backed videos once. File-backed inputs stay on their original clock.
        path = directory / "source.mp4"
        source.save_to(str(path))
        source = InputImpl.VideoFromFile(str(path))
    width, height = source.get_dimensions()
    frames, fps = source.get_frame_count(), Fraction(source.get_frame_rate())
    if min(width, height, frames, fps) <= 0 or not path.is_file():
        raise ValueError("RelayVSR requires a local video with valid dimensions, frame count and frame rate.")
    import av
    with av.open(str(path)) as container:
        audio_codec = container.streams.audio[0].codec_context.name if container.streams.audio else None
    start, duration = source.get_active_trim_window()
    trim = (start, float(frames / fps)) if start or duration else None
    crop = getattr(source, "get_active_crop_rect", lambda: None)()
    return dict(video=str(path), frames=frames, fps=str(fps), width=width, height=height,
                audio_codec=audio_codec, trim=trim, crop=crop)


def relay_output(directory, job):
    if not job.get("video"):
        return None, torch.from_numpy(np.load(directory / "image-output.npy", allow_pickle=False)).float().div_(255)
    from comfy_api.latest import InputImpl
    from . import checkpoint as headers, video_io
    interrupt = model_management.throw_exception_if_processing_interrupted
    clip = directory / "clip.mp4"
    dimensions = (job["width"] * job["scale"], job["height"] * job["scale"])
    video_io.verify(clip, job["frames"], interrupt, fps=Fraction(job["fps"]), dimensions=dimensions)
    interrupt()
    target = directory.with_suffix(".mp4")
    clip.replace(target)
    return InputImpl.VideoFromFile(str(target)), None


def controlnet_choices():
    return _scan_safetensors(_CONTROLNET_SOURCES)


def controlnet_path(name):
    return _resolve_safetensors(
        name, _CONTROLNET_SOURCES,
        "Select a ControlNet .safetensors file from ComfyUI's model_patches or controlnet directory.",
    )


def h3_geometry(latent):
    data = latent.get("samples")
    if getattr(data, "is_nested", False):
        streams = data.unbind()
        if len(streams) != 2 or torch.count_nonzero(streams[1]).item():
            raise ValueError("Connect an empty MiniMax H3 audio-video latent.")
        data = streams[0]
    if not torch.is_tensor(data) or data.ndim != 5 or data.shape[:2] != (1, 24):
        raise ValueError("Connect a single empty MiniMax H3 latent.")
    _, _, time_units, height, width = data.shape
    if time_units < 2 or (time_units - 2) % 5 or torch.count_nonzero(data).item():
        raise ValueError("Connect Empty MiniMax H3 AV Latent. This input defines the clip geometry.")
    return width * 16, height * 16, frame_length(time_units)


def image_batch(value):
    if not torch.is_tensor(value) or value.ndim != 4 or value.shape[-1] not in (3, 4) or min(value.shape) <= 0:
        raise ValueError("Expected a nonempty ComfyUI RGB IMAGE batch.")
    return value


def keyframe(value, label):
    if value is None:
        return None
    batch = image_batch(value)
    if batch.shape[0] != 1:
        raise ValueError(f"{label} requires exactly one image.")
    return batch[0]


def audio_tensor(value):
    wave = value.get("waveform")
    rate = value.get("sample_rate")
    if (not torch.is_tensor(wave) or wave.ndim != 3 or wave.shape[0] != 1 or wave.shape[1] not in (1, 2)
            or wave.shape[-1] == 0 or not isinstance(rate, int) or rate < 1):
        raise ValueError("Expected one nonempty mono or stereo ComfyUI AUDIO clip.")
    return wave, rate


def unpack_video(video):
    if torch.is_tensor(video):
        images, rate, audio = video, Fraction(FPS), None
    else:
        components = video.get_components()
        images, rate, audio = components.images, Fraction(components.frame_rate), components.audio
    return images, rate, audio


def video_components(components, output_frames, sound):
    images, rate, _ = components
    images = image_batch(images)
    if rate <= 0:
        raise ValueError("Reference video frame rate must be positive.")
    count = min(output_frames, round(images.shape[0] * FPS / rate))
    if count < 5:
        raise ValueError("Reference videos need at least 5 frames at 24 fps.")
    indices = None if rate == FPS else [
        min(images.shape[0] - 1, round(i * rate / FPS)) for i in range(count)
    ]
    return images[:count] if indices is None else images, count, indices, sound


class FileGuide:
    """Read a file-backed Comfy video in short intervals, retaining crop and trim."""
    def __init__(self, video):
        self.video = video
        width, height = video.get_dimensions()
        self.shape = (round(video.get_duration() * FPS), height, width, 3)

    def batch(self, start, end):
        clip = self.video.as_trimmed(start / FPS, (end - start) / FPS, strict_duration=False)
        images, rate, _ = unpack_video(clip)
        images = image_batch(images)
        indices = [min(len(images) - 1, round(i * rate / FPS)) for i in range(end - start)]
        return images[indices]


def guide_file(video):
    from comfy_api.latest import InputImpl
    return isinstance(video, InputImpl.VideoFromFile) and isinstance(video.get_stream_source(), str)


def guide_sound(video, file_output):
    if not file_output or not guide_file(video):
        components = unpack_video(video)
        return components, components[2]
    # The standard Video.get_components() also expands the entire RGB track.
    import av
    from comfy_extras.nodes_audio import load
    path = video.get_stream_source()
    with av.open(path) as container:
        if not container.streams.audio:
            return None, None
    wave, rate = load(path)
    start, duration = video.get_active_trim_window()
    wave = wave[:, round(start * rate):round((start + duration) * rate) if duration else None]
    return None, {"waveform": wave.unsqueeze(0), "sample_rate": rate}


def prepare_guide(video, components, frames, sound, file_output):
    if file_output and components is None and guide_file(video):
        guide = FileGuide(video)
        count = min(frames, guide.shape[0])
        if count < 5:
            raise ValueError("Reference videos need at least 5 frames at 24 fps.")
        return guide, count, range(count), sound
    return video_components(components if components is not None else unpack_video(video), frames, sound)


def slice_audio(sound, start, length, *, pad=False):
    wave, rate = sound
    first, end = round(start * rate / FPS), round((start + length) * rate / FPS)
    sliced = wave[..., first:end]
    if pad and sliced.shape[-1] < end - first:
        sliced = torch.nn.functional.pad(sliced, (0, end - first - sliced.shape[-1]))
    return sliced, rate


def group_inputs(media, group, total):
    length = group.plan.input_frames
    guides = []
    for (images, count, indices, sound), scope in media.guides:
        # Full-length global guides follow the output clock. Short and scoped
        # references keep their own local timeline.
        start = group.start if count >= total and scope is None else 0
        size = min(count - start, length)
        if isinstance(images, FileGuide):
            indices = range(start, start + size)
        elif indices is None:
            images = images[start:start + size]
        else:
            indices = indices[start:start + size]
        if sound is not None and start:
            sound = slice_audio(sound, start, size, pad=True)
        guides.append(((images, size, indices, sound), scope))
    sounds = media.audios
    if media.audio_mode.startswith("forced"):
        sounds = [slice_audio(track, group.start, length, pad=True) for track in sounds]
    return guides, sounds


def media_digest(*values):
    """Include conditioning data in the resume key without copying a video at once."""
    digest = hashlib.sha256()

    def feed(value):
        if torch.is_tensor(value):
            feed((tuple(value.shape), str(value.dtype)))
            for batch in value.detach().split(8):
                model_management.throw_exception_if_processing_interrupted()
                data = batch.cpu().contiguous().view(torch.uint8).numpy()
                digest.update(memoryview(data).cast("B"))
        elif isinstance(value, FileGuide):
            source = Path(value.video.get_stream_source())
            stat = source.stat()
            feed((str(source), stat.st_size, stat.st_mtime_ns, value.video.get_active_trim_window(),
                  value.video.get_active_crop_rect() if hasattr(value.video, "get_active_crop_rect") else None))
        elif isinstance(value, (list, tuple)):
            digest.update(b"[")
            for item in value:
                feed(item)
            digest.update(b"]")
        else:
            digest.update(repr(value).encode("utf-8") + b"\0")

    feed(values)
    return digest.hexdigest()


def _rgb(image):
    return image[..., :3].detach().to(device="cpu", dtype=torch.float32).clamp(0, 1).mul_(255).round_().byte()


def _save_audio(directory, key, audio, frames):
    wave, rate = audio
    count = min(wave.shape[-1], max(1, round(frames * rate / FPS)))
    path = directory / f"{key}.npy"
    pcm = wave[0, :, :count].detach().to(device="cpu", dtype=torch.float32).transpose(0, 1).contiguous()
    np.save(path, pcm.numpy(), allow_pickle=False)
    return {"file": str(path), "rate": rate}


def write_control_media(directory, control_media, frames):
    images, rate, _ = unpack_video(control_media)
    images = image_batch(images)
    if rate <= 0:
        raise ValueError("Control video frame rate must be positive.")
    if images.shape[0] == 1:
        path = directory / "control.png"
        Image.fromarray(_rgb(images[0]).numpy()).save(path)
        return path
    count = max(1, min(frames, round(images.shape[0] * FPS / rate)))
    if count == 1:
        path = directory / "control.png"
        Image.fromarray(_rgb(images[0]).numpy()).save(path)
        return path
    indices = None if rate == FPS else [
        min(images.shape[0] - 1, round(i * rate / FPS)) for i in range(count)
    ]
    height, width = int(images.shape[1]), int(images.shape[2])
    path = directory / "control.mkv"
    cmd = [
        video_io.media_tool("ffmpeg"), "-y", "-v", "error", "-nostdin",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS),
        "-i", "-", "-c:v", "png", str(path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, creationflags=creationflags)
    except OSError as error:
        raise RuntimeError(f"ControlNet video encoding requires ffmpeg on ComfyUI's PATH: {error}") from error
    try:
        for start in range(0, count, 8):
            model_management.throw_exception_if_processing_interrupted()
            end = min(count, start + 8)
            source = images[start:end] if indices is None else images[indices[start:end]]
            proc.stdin.write(_rgb(source).numpy().tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace").strip()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed while encoding ControlNet media: {stderr or 'unknown error'}")
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise
    return path


def write_media(directory, frames, mode, pictures, videos, audios, first, last,
                ref_image_size="auto", target_megapixels=0.5, *, frame_pins=None, native_hybrid=False):
    refs, guides = [], []
    options, pins = [], []
    frame_pins = frame_pins or {}
    for index, (photo, label, scope) in enumerate(pictures):
        path = directory / f"image-{index}.npy"
        rgb = _rgb(photo).numpy()
        np.save(path, rgb, allow_pickle=False)
        megapixels = reference_megapixels(ref_image_size, *rgb.shape[:2], target_megapixels)
        refs.append({"file": str(path), "window_mask": 0 if scope is None else 1 << scope,
                     "megapixels": megapixels})
        pins.append(str(frame_pins.get((scope, label), "none")))
    for name, image, pin in (("first-frame", first, 0), ("last-frame", last, frames - 1)):
        if image is None:
            continue
        rgb = _rgb(image).numpy()
        if mode == "Hybrid" and not native_hybrid:
            path = directory / f"{name}.npy"
            np.save(path, rgb, allow_pickle=False)
            refs.append({"file": str(path), "window_mask": 0, "megapixels": 0.0})
            pins.append(str(pin))
        else:
            path = directory / f"{name}.png"
            Image.fromarray(rgb).save(path)
            options.append(f"{name}={path}")
    if any(pin != "none" for pin in pins):
        options.append("pins=" + ",".join(pins))
    for i, ((images, count, indices, sound), scope) in enumerate(videos):
        path = directory / f"video-{i}.npy"
        mapped = np.lib.format.open_memmap(path, mode="w+", dtype=np.uint8, shape=(count, *images.shape[1:3], 3))
        for start in range(0, count, 8):
            model_management.throw_exception_if_processing_interrupted()
            end = min(count, start + 8)
            if isinstance(images, FileGuide):
                source = images.batch(indices[start], indices[end - 1] + 1)
            else:
                source = images[start:end] if indices is None else images[indices[start:end]]
            mapped[start:end] = _rgb(source).numpy()
        del mapped
        guides.append({"file": str(path), "audio": _save_audio(directory, f"video-audio-{i}", sound, frames) if sound else None,
                       "window_mask": 0 if scope is None else 1 << scope})
    audio_refs = [_save_audio(directory, f"audio-{i}", audio, frames) for i, audio in enumerate(audios)]
    return refs, guides, audio_refs, options


_TAEH3_SOURCES = ("vae_approx", "vae")
_TAEH3_INT8 = "taeh3_decoder_int8.safetensors"


def taeh3_choices():
    return [name for name in _scan_safetensors(_TAEH3_SOURCES) if "taeh3" in Path(name).name.lower()]


def taeh3_path(name):
    choices = taeh3_choices()
    if name == "auto":
        name = next((item for wanted in (_TAEH3_INT8, "taeh3.safetensors", "taeh3_decoder.safetensors")
                     for item in choices if Path(item).name.lower() == wanted), None)
    elif name not in choices:
        raise ValueError("The selected TAEH3 decoder is unavailable. Select a local TAEH3 safetensors file or auto.")
    return _resolve_safetensors(name, _TAEH3_SOURCES,
                                f"Native TAEH3 needs {_TAEH3_INT8} in models/vae_approx or a selected TAEH3 model.")


class PreviewEncoder:
    max_snapshot_bytes = 4 * 1024 * 1024

    def __init__(self, max_resolution=1024, jpeg_quality=80):
        self.max_resolution = max(128, min(2048, int(max_resolution)))
        self.jpeg_quality = max(30, min(100, int(jpeg_quality)))

    def encode(self, rgb):
        frames = []
        size = 0
        for frame in rgb:
            image = Image.fromarray(frame)
            image.thumbnail((self.max_resolution, self.max_resolution), Image.Resampling.LANCZOS)
            with BytesIO() as stream:
                image.save(stream, format="JPEG", quality=self.jpeg_quality)
                encoded = "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
            if size + len(encoded) > self.max_snapshot_bytes:
                break
            frames.append(encoded)
            size += len(encoded)
        if not frames:
            raise ValueError("Preview exceeds the size limit. Lower Max Resolution or JPEG Quality.")
        return {"frames": frames, "decoder": "taeh3"}


def _stop(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            if process.poll() is None:
                process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def _tail(path, limit=24000):
    with path.open("rb") as log:
        log.seek(max(0, path.stat().st_size - limit))
        return log.read().decode("utf-8", errors="replace")


def _engine_warnings(path):
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            if "with no LoRA can produce under-denoised video and quiet audio" in line:
                match = re.search(r"\brunning \d+ steps on .+", line)
                if match:
                    yield "low_step_no_lora", match.group().strip()
            elif "unmatched/incompatible tensor(s)" in line and "adapter(s); skipped " in line:
                yield "lora_skipped", line.strip()
            elif "liteca_disable" in line:
                match = re.search(r"\bliteca_disable=([^\s,]+)", line)
                reason = match.group(1) if match else line.strip()
                yield "liteca_disabled", f"LiteCa Step Cache was bypassed by Tela ({reason})."


def _preview_vram_warning(log_path, diagnostic=None):
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    for line in text.splitlines():
        match = re.search(r"disabling TAE preview for this render:\s*(.+)", line, re.I)
        if match:
            reason = match.group(1).strip()
            if re.search(r"vram|budget|memory|oom|alloc|headroom", reason, re.I):
                return (
                    f"Live preview disabled: insufficient VRAM headroom for TAEH3 ({reason}). "
                    "Raise VRAM Budget or lower resolution/preview frames (rendering continues normally)."
                )
            return f"Live preview disabled by Tela: {reason}."
    if diagnostic and diagnostic.get("denoised") and not diagnostic.get("decoded_w"):
        return (
            "Live preview skipped: insufficient VRAM headroom for TAEH3 under the current VRAM budget "
            "(rendering continues normally). Raise VRAM Budget or lower resolution."
        )
    return None


def _events(stream):
    while True:
        pos = stream.tell()
        line = stream.readline()
        if not line.endswith("\n"):
            stream.seek(pos)
            return
        yield json.loads(line)


class WorkerMemoryError(RuntimeError):
    def __init__(self, kind, detail):
        self.kind = kind
        super().__init__(f"Tela worker exhausted {kind}: {detail}")


def memory_failure(log):
    # Match native format_oom and Python allocation errors only. A bare
    # std::bad_alloc may be a heap invariant failure, not host exhaustion.
    if re.search(r"no space left|disk full|ffmpeg|broken pipe", log, re.I):
        return None
    if re.search(r"GPU \d+(?: \([^\n]+\))? out of memory|CUDA (?:error: )?out of memory|CUDA_ERROR_OUT_OF_MEMORY", log, re.I):
        return "VRAM"
    if re.search(r"(?:^|\n)(?:[\w.]*MemoryError|OSError: \[Errno 12\] Cannot allocate memory)(?::|$)", log, re.M):
        return "RAM"
    return None


def run_group(workdir, engine, settings, plan, report, *, retry, reserve, **preview):
    try:
        return run_worker(workdir, engine, settings, plan, report, **preview)
    except WorkerMemoryError as exc:
        if not retry:
            raise
        kind = exc.kind
        model_management.throw_exception_if_processing_interrupted()
        model_management.soft_empty_cache()
        resources = doctor(engine, settings["device"])
        vram = min(plan.vram_cap_mib, resources["vram_mib"] - reserve[0])
        free = min(resources["ram_mib"], system_memory.virtual_memory_available() // 1048576)
        ram = min(plan.host_cap_mib, free - reserve[1])
        if vram < plan.gpu_mib or ram < plan.ram_mib:
            raise
        # Preserve all generation settings. Only reduce residency headroom,
        # and never loosen the user's cap or opt into a new RAM override.
        options = []
        for opt in settings["options"]:
            if opt.startswith("vram-budget="):
                value = min(int(opt.split("=")[1][:-2]), vram)
                if kind == "VRAM":
                    value = max(plan.gpu_mib, value - 512)
                opt = f"vram-budget={value}mb"
            elif opt.startswith("preview="):
                opt = "preview=off"
            elif opt.startswith("ram-budget="):
                value = min(int(opt.split("=")[1][:-2]), ram)
                if kind == "RAM":
                    value = max(plan.ram_mib, value - 1024)
                opt = f"ram-budget={value}mb"
            options.append(opt)
        if options == settings["options"] and not settings["preview_frames"]:
            raise
    report({"phase": "warning", "message": f"{kind} allocation failed. Retrying this group once without live previews."})
    if settings.get("preview_frames"):
        report({"phase": "preview_warning", "message": f"Live preview disabled after {kind} OOM retry (rendering continues normally)."})
    # The first process has exited. Keep its input files but isolate event
    # streams, timing logs and any partially written outputs.
    fresh = workdir / "retry"
    fresh.mkdir()
    result = run_worker(fresh, engine, dict(settings, options=options, preview_frames=0), plan, report, **preview)
    for name in ("clip.mp4", "audio.npy", "anchor.png", "overlap.npy", "extend.mkv", "extend.safetensors", "latent.safetensors"):
        target = workdir / name
        if (fresh / name).exists():
            (fresh / name).replace(target)
        else:
            target.unlink(missing_ok=True)
    return dict(result, retried=kind)


def _encode_preview_file(previewer, path):
    try:
        samples = np.load(path, allow_pickle=False)
        return previewer.encode(samples)
    finally:
        path.unlink(missing_ok=True)


def run_worker(directory, runtime, job, plan, report, preview_max_resolution=1024, preview_jpeg_quality=80):
    if plan is not None:
        plan.check_decode_ram(system_memory.virtual_memory_available() // 1048576, "before worker")
    config = directory / "job.json"
    config.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    log_path = directory / "tela.log"
    event_path = directory / "events.ndjson"
    event_path.touch()
    preview_pool = None
    if job["preview_frames"]:
        previewer = PreviewEncoder(preview_max_resolution, preview_jpeg_quality)
        preview_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tela-preview")
    preview_future = None
    preview_meta = None
    pending_preview = None
    preview_enabled = preview_pool is not None
    preview_warning_sent = None
    seen_warnings = set()

    def report_warnings():
        if job.get("relayvsr"):
            return
        for code, message in _engine_warnings(log_path):
            if (code == "low_step_no_lora" and job.get("dub")) or message in seen_warnings:
                continue
            seen_warnings.add(message)
            report({"phase": "warning", "message": message, "code": code})

    done = None
    # Device-wide free memory includes the native worker, unlike PyTorch's
    # allocator counters. Poll sparingly and never fail a render on telemetry.
    next_probe = 0
    started = time.monotonic()
    startup_ms = None
    free_min = {}
    stage_free = {}
    stage = "load"
    checked_sample = checked_step = False
    bar = utils.ProgressBar(1)
    try:
        process_settings = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        with log_path.open("wb") as native_log, event_path.open(encoding="utf-8") as events:
            process = subprocess.Popen(
                [sys.executable, "-u", str(WORKER), str(config)], cwd=runtime.root, env=runtime.env(),
                stdout=native_log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, **process_settings,
            )
            try:
                while True:
                    model_management.throw_exception_if_processing_interrupted()
                    exited = process.poll() is not None
                    if not exited and "device" in job and time.monotonic() >= next_probe:
                        try:
                            ram = system_memory.virtual_memory_available() // 1048576
                            vram = torch.cuda.mem_get_info(job["device"])[0] // 1048576
                            free_min = {"ram": min(ram, free_min.get("ram", ram)),
                                        "vram": min(vram, free_min.get("vram", vram))}
                            sample = stage_free.setdefault(stage, {})
                            sample["ram"] = min(ram, sample.get("ram", ram))
                            sample["vram"] = min(vram, sample.get("vram", vram))
                            next_probe = time.monotonic() + 0.5
                        except (OSError, RuntimeError, ValueError):
                            next_probe = float("inf")
                            LOGGER.debug("Tela free-memory probe unavailable", exc_info=True)
                    if preview_future and preview_future.done():
                        try:
                            report({"phase": "preview", **preview_meta, **preview_future.result()})
                        except Exception as error:
                            report({"phase": "preview_error", "message": str(error)})
                            preview_enabled = False
                            if pending_preview is not None:
                                pending_preview[1].unlink(missing_ok=True)
                            pending_preview = None
                            (directory / "preview.disabled").touch()
                        preview_future = None
                    for event in _events(events):
                        phase = event["phase"]
                        # Native model residency is unknown at planning time. Recheck
                        # at sampling start and once lazy loading has run. Never
                        # interrupt a completed render or later windows for this.
                        if plan is not None and not exited and not checked_step:
                            if phase == "sample" and not checked_sample:
                                checked_sample = True
                                plan.check_decode_ram(system_memory.virtual_memory_available() // 1048576, "sampling start")
                            elif phase == "step" and event["total"] > 1:
                                checked_step = True
                                plan.check_decode_ram(system_memory.virtual_memory_available() // 1048576, "first step")
                        if phase in ("encode", "sample", "decode", "output", "calibrate"):
                            stage = phase
                        if startup_ms is None:
                            startup_ms = round((time.monotonic() - started) * 1000)
                        captured = False
                        if phase == "step":
                            if plan is not None:
                                event.update(step_location(event["index"], event["total"], plan,
                                                           sampler=job.get("sampler", "euler")))
                            else:
                                event.update({"step": event["index"] + 1, "steps": event["total"]})
                            bar.update_absolute(event["index"] + 1, event["total"])
                            captured = event.pop("preview", False)
                        elif phase == "upscale":
                            bar.update_absolute(event["completed"], event["total"])
                        elif phase == "sample":
                            report_warnings()
                            if plan is not None:
                                _verify_windows(log_path, plan)
                            bar.update_absolute(0, max(1, event["total"]))
                        elif phase == "done":
                            done = event
                            continue
                        elif phase in ("preview_diagnostic", "preview_error"):
                            LOGGER.warning("Tela preview issue: %s", event.get("message", ""))
                            try:
                                for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
                                    low = line.lower()
                                    if "preview" in low or "taeh3" in low:
                                        LOGGER.warning("Tela engine log: %s", line.strip())
                            except OSError:
                                pass
                            if phase == "preview_diagnostic":
                                warn_msg = _preview_vram_warning(log_path, event)
                                if warn_msg and warn_msg != preview_warning_sent:
                                    preview_warning_sent = warn_msg
                                    report({"phase": "preview_warning", "message": warn_msg})
                                continue
                            if (preview_warning_sent
                                    and event.get("message", "").startswith("Tela returned no native TAEH3 frames")):
                                continue
                        report(event)
                        if phase == "step" and not captured and preview_enabled and preview_warning_sent is None:
                            warn_msg = _preview_vram_warning(log_path)
                            if warn_msg:
                                preview_warning_sent = warn_msg
                                report({"phase": "preview_warning", "message": warn_msg})
                        if captured:
                            preview_file = directory / f"preview-{event['completed']}.npy"
                            if not preview_enabled:
                                preview_file.unlink(missing_ok=True)
                                continue
                            if pending_preview is not None:
                                pending_preview[1].unlink(missing_ok=True)
                            meta = {key: event[key] for key in
                                    ("step", "steps", "completed", "window", "windows", "joint") if key in event}
                            pending_preview = (meta, preview_file)
                    if pending_preview and preview_enabled and preview_future is None:
                        preview_meta, pending_file = pending_preview
                        pending_preview = None
                        preview_future = preview_pool.submit(_encode_preview_file, previewer, pending_file)
                    if exited and (preview_future is None and pending_preview is None or process.returncode):
                        break
                    time.sleep(0.075)
            finally:
                _stop(process)
        if process.returncode or done is None:
            detail = _tail(log_path)
            LOGGER.error("Tela worker failed:\n%s", detail)
            last = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "")
            reason = memory_failure(detail)
            if reason:
                raise WorkerMemoryError(reason, last)
            raise RuntimeError(f"Tela worker exited with code {process.returncode}: {last or 'No result was returned.'}")
        report_warnings()  # Also handle buffered logs and workers without a sample event.
        if not job.get("relayvsr") and not job.get("dub") and plan is not None:
            _verify_windows(log_path, plan, require_report=len(plan.windows) > 1)
    finally:
        if pending_preview is not None:
            pending_preview[1].unlink(missing_ok=True)
            pending_preview = None
        if preview_pool:
            preview_pool.shutdown(wait=False, cancel_futures=True)
    if not done["timings_match"]:
        report({"phase": "warning", "message": "Tela's live step events differ from its final timing report."})
    done["min_free_mib"] = free_min
    done["stage_free_mib"] = stage_free
    done["startup_ms"] = startup_ms
    done["worker_ms"] = round((time.monotonic() - started) * 1000)
    return done


def _verify_windows(log_path, plan, *, require_report=False):
    with log_path.open("rb") as log:
        for line in log:
            if b"context_window " not in line or b" windows=" not in line:
                continue
            match = re.search(rb"\bW=(\d+) \((\d+)f\) S=(\d+) O=(\d+) windows=(\d+)", line)
            if match:
                _, frame_count, stride, _, count = map(int, match.groups())
                expected_stride = (plan.windows[1][0] - plan.windows[0][0]) // 17 * 5 if count > 2 and len(plan.windows) > 1 else None
                if frame_count != plan.window_frames or count != len(plan.windows) or (expected_stride is not None and stride != expected_stride):
                    raise RuntimeError("Tela returned a window layout that differs from the locked preflight. Check the engine build.")
                return
    if require_report:
        raise RuntimeError("Tela did not report the planned multi-window layout.")


def _try_unlink(path):
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def outputs(directory, result, frames, fixed_audio, *, audio_mode="generate"):
    latent_path = directory / "latent.npy"
    latent = {"samples": torch.from_numpy(np.load(latent_path, allow_pickle=False)).unsqueeze(0)}
    _try_unlink(latent_path)
    frames_path = directory / "frames.npy"
    src = np.load(frames_path, mmap_mode="r", allow_pickle=False)
    pictures = torch.empty(src.shape, dtype=torch.float32)
    for start in range(0, src.shape[0], 16):
        end = min(src.shape[0], start + 16)
        pictures[start:end].copy_(torch.from_numpy(np.array(src[start:end], copy=True))).div_(255.0)
    if getattr(src, "_mmap", None) is not None:
        src._mmap.close()
    del src
    _try_unlink(frames_path)
    audio_path = directory / "audio.npy"
    if fixed_audio:
        waveform, rate = fixed_audio
        samples = round(frames * rate / FPS)
        waveform = waveform[..., :samples].detach().to(device="cpu", dtype=torch.float32)
        waveform = torch.nn.functional.pad(waveform, (0, max(0, samples - waveform.shape[-1])))
    elif audio_mode == "none":
        _try_unlink(audio_path)
        return latent, None, pictures
    elif audio_path.exists():
        audio_arr = np.load(audio_path, allow_pickle=False)
        waveform = torch.from_numpy(audio_arr).transpose(0, 1).unsqueeze(0).contiguous()
        del audio_arr
        _try_unlink(audio_path)
        rate = result["audio_rate"]
    else:
        rate = result["audio_rate"]
        waveform = torch.zeros(1, 2, round(frames * rate / FPS), dtype=torch.float32)
    return latent, {"waveform": waveform, "sample_rate": rate}, pictures


VAE_DECODE_PRECISIONS = ("auto", "int8", "int8:bf16", "int4", "fp16")
VIDEO_CODECS = ("auto", "libx264", "h264_nvenc")
VIDEO_PIX_FMTS = ("yuv420p", "yuv444p")


def _resolve_vae_decode_precision(video_vae, vae_precision):
    """Resolve effective --quant vae-video-dec precision, auto-matching FP16 vs INT8 Video VAE checkpoints."""
    detected = headers.probe_video_vae_precision(video_vae)
    if vae_precision == "auto":
        if detected is not None:
            return detected
        low = Path(video_vae).name.lower()
        if any(tag in low for tag in ("fp16", "bf16", "fp32")):
            return "fp16"
        return None
    if detected == "fp16" and vae_precision != "fp16":
        raise ValueError(
            f"Video VAE '{Path(video_vae).name}' is a floating-point checkpoint and requires "
            f"Video VAE Precision = auto or fp16 (got {vae_precision!r})."
        )
    if detected == "int8" and vae_precision == "fp16":
        raise ValueError(
            f"Video VAE '{Path(video_vae).name}' is a quantized INT8 checkpoint and cannot run with "
            f"Video VAE Precision = fp16 (use auto, int8, int8:bf16, or int4)."
        )
    return vae_precision


def _cli_decode_env(runtime):
    env = dict(runtime.env())
    for tool, var in (("ffmpeg", "TELA_FFMPEG"), ("ffprobe", "TELA_FFPROBE")):
        if not env.get(var):
            try:
                env[var] = video_io.media_tool(tool)
            except RuntimeError:
                pass
    return env


def run_cli_decode(directory, runtime, latent_specs, output_mp4, *, device, video_vae, audio_vae=None,
                   vae_precision="auto", video_codec="auto", crf=16, pix_fmt="yuv420p", video_preset="",
                   vram_cap_mib=0, ram_cap_mib=0, report=None):
    """Stream-decode one or more H3 .safetensors latents via official `tela decode` CLI."""
    executable = getattr(runtime, "executable", None)
    if executable is None or not Path(executable).is_file():
        raise RuntimeError("Tela CLI executable was not found. Update or reinstall Tela 0.6.1+ in Tela Engine Manager.")
    if vae_precision not in VAE_DECODE_PRECISIONS:
        raise ValueError(f"Invalid Video VAE decode precision: {vae_precision!r}")
    if video_codec not in VIDEO_CODECS:
        raise ValueError(f"Invalid video codec: {video_codec!r}")
    if pix_fmt not in VIDEO_PIX_FMTS:
        raise ValueError(f"Invalid pixel format: {pix_fmt!r}")
    if not 0 <= int(crf) <= 51:
        raise ValueError(f"CRF must be in [0, 51], got {crf!r}")
    if not latent_specs:
        raise ValueError("No latent inputs supplied to Tela CLI decode.")
    if headers.is_video_vae_file(video_vae) is False:
        raise ValueError(
            f"Video VAE '{Path(video_vae).name}' is not a MiniMax H3 Video VAE "
            "(missing decoder.transformer_blocks.0.attn.to_qkv.weight)."
        )
    if audio_vae is not None and headers.is_audio_vae_file(audio_vae) is False:
        raise ValueError(
            f"Audio VAE '{Path(audio_vae).name}' is not a MiniMax H3 Audio VAE "
            "(missing dec_in_proj.weight). Select minimax_h3_audio_vae_fp32.safetensors."
        )
    effective_precision = _resolve_vae_decode_precision(video_vae, vae_precision)

    directory = Path(directory)
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    log_path = directory / "decode.log"

    cmd = [
        str(executable), "decode",
        *[str(spec) for spec in latent_specs],
        "-o", str(output_mp4),
        "--device", str(int(device)),
        "--video-vae-decode", str(Path(video_vae).resolve()),
        "--video-codec", video_codec,
        "--crf", str(int(crf)),
        "--pix-fmt", pix_fmt,
        "--offline",
    ]
    if effective_precision is not None:
        cmd += ["--quant", f"vae-video-dec={effective_precision}"]
    if audio_vae is not None:
        cmd += ["--audio-vae", str(Path(audio_vae).resolve())]
    if video_preset:
        cmd += ["--video-preset", str(video_preset).strip()]
    if vram_cap_mib and int(vram_cap_mib) > 0:
        cmd += ["--vram-budget", f"{int(vram_cap_mib)}mb"]
    if ram_cap_mib and int(ram_cap_mib) > 0:
        cmd += ["--ram-budget", f"{int(ram_cap_mib)}mb"]

    if report is not None:
        report({"phase": "decode", "total": len(latent_specs)})
    started = time.monotonic()
    process_settings = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    with log_path.open("wb") as decode_log:
        process = subprocess.Popen(
            cmd, cwd=runtime.root, env=_cli_decode_env(runtime),
            stdout=decode_log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, **process_settings,
        )
        try:
            while process.poll() is None:
                model_management.throw_exception_if_processing_interrupted()
                time.sleep(0.075)
        finally:
            _stop(process)

    if process.returncode or not output_mp4.is_file():
        detail = _tail(log_path)
        LOGGER.error("Tela CLI decode failed:\n%s", detail)
        last = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "")
        reason = memory_failure(detail)
        if reason:
            raise WorkerMemoryError(reason, last)
        raise RuntimeError(
            f"Tela CLI decode exited with code {process.returncode}: {last or 'No output video was created.'}"
        )
    return {
        "decode_ms": round((time.monotonic() - started) * 1000),
        "log": str(log_path),
        "codec": video_codec,
        "vae_precision": effective_precision or "auto",
    }


def decode_latent_bundle(directory, runtime, bundle_source, target_mp4, *, device, video_vae, audio_vae=None,
                         vae_precision="auto", video_codec="auto", crf=16, pix_fmt="yuv420p", video_preset="",
                         vram_cap_mib=0, ram_cap_mib=0, override_audio=None, return_audio=False,
                         return_images=False, save_base_video=False, report=None):
    """Stream-decode a Latent Bundle (manifest or single safetensors) into ComfyUI VIDEO / optional AUDIO & IMAGES."""
    from comfy_api.latest import InputImpl

    interrupt = model_management.throw_exception_if_processing_interrupted
    directory = Path(directory)
    target_mp4 = Path(target_mp4)
    groups = bundle_source["groups"]
    if not groups:
        raise ValueError("Latent bundle contains no latent segments.")

    use_override_audio = override_audio is not None
    use_bundle_soundtrack = (not use_override_audio) and bundle_source.get("soundtrack") is not None
    has_audio_latent = any(g.get("audio_latent") for g in groups)
    effective_audio_vae = None if (use_override_audio or use_bundle_soundtrack or not has_audio_latent) else audio_vae

    needs_mux = use_override_audio or use_bundle_soundtrack
    raw_mp4 = directory / "decoded-raw.mp4" if needs_mux else target_mp4

    can_single_pass = len(groups) == 1 or all(video_io.is_tela_stitch_overlap(g["skip"]) for g in groups[1:])
    total_decode_ms = 0
    if can_single_pass:
        specs = [str(groups[0]["file"])]
        for group in groups[1:]:
            specs.append(f"{group['file']}:overlap={int(group['skip'])}")
        info = run_cli_decode(
            directory, runtime, specs, raw_mp4,
            device=device, video_vae=video_vae, audio_vae=effective_audio_vae,
            vae_precision=vae_precision, video_codec=video_codec, crf=crf, pix_fmt=pix_fmt,
            video_preset=video_preset, vram_cap_mib=vram_cap_mib, ram_cap_mib=ram_cap_mib, report=report,
        )
        total_decode_ms = info["decode_ms"]
    else:
        clips = []
        for idx, group in enumerate(groups):
            interrupt()
            seg_dir = directory / f"seg-{idx}"
            seg_dir.mkdir(parents=True, exist_ok=True)
            seg_raw = seg_dir / f"raw-{idx}.mp4"
            seg_audio_vae = effective_audio_vae if group.get("audio_latent") else None
            info = run_cli_decode(
                seg_dir, runtime, [str(group["file"])], seg_raw,
                device=device, video_vae=video_vae, audio_vae=seg_audio_vae,
                vae_precision=vae_precision, video_codec=video_codec, crf=crf, pix_fmt=pix_fmt,
                video_preset=video_preset, vram_cap_mib=vram_cap_mib, ram_cap_mib=ram_cap_mib, report=report,
            )
            total_decode_ms += info["decode_ms"]
            seg_trim = directory / f"clip-{idx}.mp4"
            video_io.trim_clip_leading_frames(seg_raw, int(group["skip"]), seg_trim, interrupt, crf=crf, pix_fmt=pix_fmt)
            clips.append(seg_trim)
        listing = directory / "concat.txt"
        listing.write_text("".join(f"file {clip.name}\n" for clip in clips), encoding="ascii")
        partial = raw_mp4.with_name(f"{raw_mp4.stem}.concat{raw_mp4.suffix}")
        try:
            video_io._run([
                video_io.media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
                "-f", "concat", "-safe", "1", "-i", str(listing),
                "-c", "copy", "-movflags", "+faststart", str(partial),
            ], interrupt)
            partial.replace(raw_mp4)
        finally:
            partial.unlink(missing_ok=True)

    if use_override_audio:
        waveform, rate = audio_tensor(override_audio)
        samples_arr = waveform[0, :, :round(bundle_source["frames"] * rate / FPS)].detach().float().cpu().T.numpy()
        pcm_path = directory / "override.pcm"
        try:
            with pcm_path.open("wb") as out_pcm:
                video_io.write_pcm(out_pcm, samples_arr, rate, 0, 0, bundle_source["frames"])
            video_io.remux_video_with_pcm(raw_mp4, pcm_path, rate, samples_arr.shape[1], target_mp4, interrupt)
        finally:
            pcm_path.unlink(missing_ok=True)
    elif use_bundle_soundtrack:
        video_io.remux_video_with_pcm(
            raw_mp4, bundle_source["soundtrack"],
            bundle_source["soundtrack_rate"], bundle_source["soundtrack_channels"],
            target_mp4, interrupt,
        )

    if save_base_video and bundle_source.get("manifest_path"):
        video_io.update_bundle_decoded_video(bundle_source["directory"], target_mp4, interrupt)

    audio_out = None
    if return_audio:
        extracted = video_io.extract_video_audio(target_mp4, directory / "decoded-audio.pcm", interrupt)
        if extracted is not None:
            pcm_path, rate, channels = extracted
            try:
                samples = np.fromfile(pcm_path, dtype="<f4").reshape(-1, channels)
                audio_out = {"waveform": torch.from_numpy(samples.T).unsqueeze(0).contiguous(), "sample_rate": rate}
                del samples
            finally:
                _try_unlink(pcm_path)

    images_out = None
    if return_images:
        rgb = video_io.extract_frames_rgb(
            target_mp4, 0, bundle_source["frames"], bundle_source["width"], bundle_source["height"], interrupt,
        )
        pictures = torch.empty(rgb.shape, dtype=torch.float32)
        for start in range(0, rgb.shape[0], 16):
            end = min(rgb.shape[0], start + 16)
            pictures[start:end].copy_(torch.from_numpy(np.array(rgb[start:end], copy=True))).div_(255.0)
        del rgb
        images_out = pictures

    video_out = InputImpl.VideoFromFile(str(target_mp4))
    return video_out, audio_out, images_out, {
        "decode_ms": total_decode_ms,
        "codec": video_codec,
        "vae_precision": vae_precision,
        "streamed": True,
        "single_pass_stitch": can_single_pass,
        "segments": len(groups),
    }


def load_comfy_latent(path):
    """Load the video tensor from a tela_av_latent_v1 .safetensors file into a ComfyUI LATENT dict."""
    arr = video_io.load_video_latent(path)
    return {"samples": torch.from_numpy(arr).unsqueeze(0)}


def file_outputs(directory, target, audio_info, *, return_audio, return_latent):
    from comfy_api.latest import InputImpl

    latent = None
    if return_latent:
        latent_path = directory / "latent.npy"
        latent = {"samples": torch.from_numpy(np.load(latent_path, allow_pickle=False)).unsqueeze(0)}
        _try_unlink(latent_path)
    audio = None
    if return_audio and audio_info:
        pcm, rate, channels = audio_info
        samples = np.fromfile(pcm, dtype="<f4").reshape(-1, channels)
        audio = {"waveform": torch.from_numpy(samples.T).unsqueeze(0).contiguous(), "sample_rate": rate}
        del samples
        _try_unlink(pcm)
    return (latent, audio, None), InputImpl.VideoFromFile(str(target))
