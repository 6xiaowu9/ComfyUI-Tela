"""ComfyUI media adapters and cancellable Tela worker orchestration."""

import base64
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from io import BytesIO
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

from comfy import latent_formats, model_management, sd, utils
import folder_paths
import latent_preview

from .runtime import WORKER
from .sampling import FPS, frame_length, step_location


LOGGER = logging.getLogger(__name__)


def cuda_device():
    device = model_management.get_torch_device()
    if getattr(device, "type", None) != "cuda" or not torch.cuda.is_available() or torch.version.hip:
        raise RuntimeError("Tela H3 sampling needs ComfyUI on an NVIDIA CUDA device.")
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
        "ffmpeg", "-y", "-v", "error", "-nostdin",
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
        if ref_image_size == "max":
            megapixels = (rgb.shape[0] * rgb.shape[1]) / 1048576.0
        elif ref_image_size == "match":
            megapixels = float(target_megapixels)
        else:
            megapixels = 0.0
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
            source = images[start:end] if indices is None else images[indices[start:end]]
            mapped[start:end] = _rgb(source).numpy()
        del mapped
        guides.append({"file": str(path), "audio": _save_audio(directory, f"video-audio-{i}", sound, frames) if sound else None,
                       "window_mask": 0 if scope is None else 1 << scope})
    audio_refs = [_save_audio(directory, f"audio-{i}", audio, frames) for i, audio in enumerate(audios)]
    return refs, guides, audio_refs, options


class PreviewEncoder:
    max_snapshot_bytes = 4 * 1024 * 1024
    def __init__(self, preview_method="auto", max_resolution=1024, jpeg_quality=80, taeh3_model="auto", preview_frames=16, device=None):
        self.method = preview_method
        self.active_method = preview_method
        self.taeh3_model = taeh3_model or "auto"
        self.preview_frames = max(1, int(preview_frames or 16))
        self.max_resolution = max(128, int(max_resolution or 1024))
        self.jpeg_quality = max(30, min(100, int(jpeg_quality or 80)))
        self.device = device if device is not None else torch.device("cpu")
        self.decoder = None
        self.taeh3_vae = None

    def _find_taeh3(self):
        if self.taeh3_model and self.taeh3_model != "auto":
            path = folder_paths.get_full_path("vae_approx", self.taeh3_model)
            if not path:
                raise ValueError(f"{self.taeh3_model} was not found in models/vae_approx.")
            return path
        for filename in ("taeh3.safetensors", "taeh3_decoder.safetensors"):
            path = folder_paths.get_full_path("vae_approx", filename)
            if path:
                return path
        for item in folder_paths.get_filename_list("vae_approx"):
            lower = item.lower()
            if "taeh3" in lower and lower.endswith((".safetensors", ".pth", ".pt")):
                path = folder_paths.get_full_path("vae_approx", item)
                if path:
                    return path
        return None

    def _resize_frame(self, img):
        w, h = img.size
        longest = max(w, h)
        if longest > self.max_resolution:
            img.thumbnail((self.max_resolution, self.max_resolution), Image.Resampling.LANCZOS)
        return img

    def encode(self, samples):
        if self.decoder is None and self.taeh3_vae is None:
            fmt = latent_formats.MiniMaxH3Video()
            taeh3_path = self._find_taeh3() if self.method in ("auto", "taeh3") else None
            if self.method == "taeh3" and not taeh3_path:
                raise ValueError("No TAEH3 model found in models/vae_approx. Select one in TAEH3 Model.")
            if taeh3_path:
                model = sd.VAE(utils.load_torch_file(taeh3_path), device=self.device)
                model.throw_exception_if_invalid()
                if not getattr(model.first_stage_model, "is_h3", False):
                    raise ValueError("Select a MiniMax H3 TAEH3 decoder in TAEH3 Model.")
                model.first_stage_model.show_progress_bar = False
                self.taeh3_vae = model
                self.active_method = "taeh3"
            else:
                self.decoder = latent_preview.Latent2RGBPreviewer(fmt.latent_rgb_factors, fmt.latent_rgb_factors_bias)
                self.active_method = "latent_rgb"
        frames = []
        size = 0
        with torch.inference_mode():
            latent_seq = torch.from_numpy(samples)  # (T, C, H, W)
            if self.taeh3_vae is not None:
                if self.preview_frames == 1:
                    latent_seq = latent_seq[:1]
                else:
                    # Each H3 latent frame decodes to ~3.4 video frames; keep just enough latent frames to span the clip.
                    max_latent = max(2, (self.preview_frames + 2) // 3)
                    if len(latent_seq) > max_latent:
                        latent_idx = np.linspace(0, len(latent_seq) - 1, max_latent).round().astype(int)
                        latent_seq = latent_seq[latent_idx]
                batch = latent_seq.unsqueeze(0).transpose(1, 2).to(self.device)  # (1, C, T, H, W)
                source = self.taeh3_vae.decode(batch)[0].cpu()  # (T_out, H_out, W_out, 3)
            else:
                source = latent_seq
            if not len(source):
                raise ValueError("The preview decoder returned no video frames.")
            indices = np.linspace(0, len(source) - 1, min(self.preview_frames, len(source))).round().astype(int)
            for index in indices:
                frame = source[index]
                if self.taeh3_vae is not None:
                    image = latent_preview.preview_to_image(frame, do_scale=False)
                else:
                    image = self.decoder.decode_latent_to_preview(frame[None, :, None])
                with BytesIO() as stream:
                    self._resize_frame(image).save(stream, format="JPEG", quality=self.jpeg_quality)
                    encoded = "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
                    if size + len(encoded) > self.max_snapshot_bytes:
                        break
                    frames.append(encoded)
                    size += len(encoded)
        if not frames:
            raise ValueError("Preview exceeds the size limit. Lower Max Resolution or JPEG Quality.")
        return {"frames": frames, "decoder": self.active_method}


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


def _events(stream):
    while True:
        pos = stream.tell()
        line = stream.readline()
        if not line.endswith("\n"):
            stream.seek(pos)
            return
        yield json.loads(line)


def run_worker(directory, runtime, job, plan, report, preview_method="auto",
               preview_max_resolution=768, preview_jpeg_quality=80, preview_taeh3_model="auto"):
    config = directory / "job.json"
    config.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    log_path = directory / "tela.log"
    event_path = directory / "events.ndjson"
    event_path.touch()
    preview_pool = None
    if job["preview_frames"]:
        previewer = PreviewEncoder(preview_method, preview_max_resolution, preview_jpeg_quality,
                                   preview_taeh3_model, job["preview_frames"])
        preview_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tela-preview")
    preview_future = None
    preview_meta = None
    pending_preview = None
    preview_enabled = preview_pool is not None
    done = None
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
                    if preview_future and preview_future.done():
                        try:
                            report({"phase": "preview", **preview_meta, **preview_future.result()})
                        except Exception as error:
                            report({"phase": "preview_error", "message": str(error)})
                            preview_enabled = False
                            pending_preview = None
                            (directory / "preview.disabled").touch()
                        preview_future = None
                    for event in _events(events):
                        phase = event["phase"]
                        captured = False
                        if phase == "step":
                            event.update(step_location(event["index"], event["total"], plan,
                                                       sampler=job.get("sampler", "euler")))
                            bar.update_absolute(event["index"] + 1, event["total"])
                            captured = event.pop("preview", False)
                        elif phase == "sample":
                            _verify_windows(log_path, plan)
                            bar.update_absolute(0, max(1, event["total"]))
                        elif phase == "done":
                            done = event
                            continue
                        report(event)
                        if captured:
                            preview_file = directory / f"preview-{event['completed']}.npy"
                            if not preview_enabled:
                                preview_file.unlink(missing_ok=True)
                                continue
                            try:
                                samples = np.load(preview_file, allow_pickle=False)
                            except (OSError, ValueError, EOFError) as error:
                                report({"phase": "preview_error", "message": str(error)})
                            else:
                                meta = {key: event[key] for key in
                                        ("step", "steps", "completed", "window", "windows", "joint") if key in event}
                                pending_preview = (meta, samples)
                            finally:
                                preview_file.unlink(missing_ok=True)
                    if pending_preview and preview_enabled and preview_future is None:
                        preview_meta, pending_samples = pending_preview
                        pending_preview = None
                        preview_future = preview_pool.submit(previewer.encode, pending_samples)
                    if exited and (preview_future is None and pending_preview is None or process.returncode):
                        break
                    time.sleep(0.075)
            finally:
                _stop(process)
        if process.returncode or done is None:
            detail = _tail(log_path)
            LOGGER.error("Tela worker failed:\n%s", detail)
            last = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "")
            raise RuntimeError(f"Tela worker exited with code {process.returncode}: {last or 'No result was returned.'}")
        _verify_windows(log_path, plan, require_report=len(plan.windows) > 1)
    finally:
        if preview_pool:
            preview_pool.shutdown(wait=False, cancel_futures=True)
    if not done["timings_match"]:
        report({"phase": "warning", "message": "Tela's live step events differ from its final timing report."})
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


def outputs(directory, result, frames, fixed_audio, *, audio_mode="generate"):
    latent = {"samples": torch.from_numpy(np.load(directory / "latent.npy", allow_pickle=False)).unsqueeze(0)}
    pictures = torch.from_numpy(np.load(directory / "frames.npy", mmap_mode="c", allow_pickle=False)).float().div_(255)
    audio_path = directory / "audio.npy"
    if fixed_audio:
        waveform, rate = fixed_audio
        samples = round(frames * rate / FPS)
        waveform = waveform[..., :samples].detach().to(device="cpu", dtype=torch.float32)
        waveform = torch.nn.functional.pad(waveform, (0, max(0, samples - waveform.shape[-1])))
    elif audio_mode == "none":
        return latent, None, pictures
    elif audio_path.exists():
        waveform = torch.from_numpy(np.load(audio_path, allow_pickle=False)).transpose(0, 1).unsqueeze(0).contiguous()
        rate = result["audio_rate"]
    else:
        rate = result["audio_rate"]
        waveform = torch.zeros(1, 2, round(frames * rate / FPS), dtype=torch.float32)
    return latent, {"waveform": waveform, "sample_rate": rate}, pictures
