"""Process-isolated binding to the public Tela H3 ABI 5.

The GPU, model and native allocations belong to this worker until it exits.
The ComfyUI process can cancel an active render without interrupting ctypes.
"""

import ctypes as c
import json
import math
import os
from pathlib import Path
import struct
import sys
import time


RGB = c.POINTER(c.c_uint8)
PCM = c.POINTER(c.c_float)


class Picture(c.Structure):
    _fields_ = [("rgb", RGB), ("width", c.c_int), ("height", c.c_int),
                ("megapixels", c.c_double), ("window_mask", c.c_uint64)]


class Video(c.Structure):
    _fields_ = [("rgb", RGB), ("frames", c.c_int), ("width", c.c_int), ("height", c.c_int),
                ("fps", c.c_float), ("megapixels", c.c_double), ("audio", PCM),
                ("audio_samples", c.c_int), ("audio_rate", c.c_int), ("audio_channels", c.c_int),
                ("window_mask", c.c_uint64)]


class AudioRef(c.Structure):
    _fields_ = [("pcm", PCM), ("samples", c.c_int), ("rate", c.c_int), ("channels", c.c_int)]


class Inputs(c.Structure):
    _fields_ = [("guide", RGB), ("guide_frames", c.c_int), ("guide_width", c.c_int),
                ("guide_height", c.c_int), ("guide_fps", c.c_float), ("sheet", RGB),
                ("sheet_width", c.c_int), ("sheet_height", c.c_int), ("prompt", c.c_char_p),
                ("audio", PCM), ("audio_samples", c.c_int), ("audio_rate", c.c_int), ("audio_channels", c.c_int),
                ("width", c.c_int), ("height", c.c_int), ("frames", c.c_int), ("seed", c.c_uint64),
                ("request", c.c_char_p), ("sheets", c.POINTER(Picture)), ("sheet_count", c.c_int),
                ("prompt_neg", c.c_char_p), ("cfg_scale", c.c_float), ("guides", c.POINTER(Video)),
                ("guide_count", c.c_int), ("audio_refs", c.POINTER(AudioRef)), ("audio_ref_count", c.c_int)]


class Outputs(c.Structure):
    _fields_ = [("frames", RGB), ("frame_count", c.c_int), ("width", c.c_int), ("height", c.c_int),
                ("audio", PCM), ("audio_samples", c.c_int), ("audio_rate", c.c_int), ("latent", PCM),
                ("latent_floats", c.c_size_t), ("is_cache_hit", c.c_int), ("encode_ms", c.c_double),
                ("pack_ms", c.c_double), ("sample_ms", c.c_double), ("decode_ms", c.c_double),
                ("restore_ms", c.c_double), ("step_ms", c.POINTER(c.c_double)), ("steps", c.c_int),
                ("peak_bytes", c.c_size_t)]


class OutputSpec(c.Structure):
    _fields_ = [("fps", c.c_float), ("latent_c", c.c_int), ("latent_t", c.c_int),
                ("latent_h", c.c_int), ("latent_w", c.c_int), ("family", c.c_char_p)]


class Progress(c.Structure):
    _fields_ = [
        ("stage", c.c_int), ("step", c.c_int), ("steps", c.c_int), ("block", c.c_int), ("blocks", c.c_int),
        ("frames", c.c_int), ("width", c.c_int), ("height", c.c_int),
        ("video_t", c.c_int), ("video_h", c.c_int), ("video_w", c.c_int), ("packed_rows", c.c_int),
        ("resident_blocks", c.c_int), ("total_blocks", c.c_int), ("is_spark", c.c_int), ("spark_topk", c.c_float),
        ("cc", c.c_int), ("gpu_name", c.c_char_p), ("quant", c.c_char_p), ("vram_budget", c.c_size_t),
        ("stream_bytes", c.c_size_t), ("stage_ms", c.c_double), ("encode_ms", c.c_double),
        ("dit_ms", c.c_double), ("decode_ms", c.c_double), ("denoised", PCM), ("is_device", c.c_int),
        ("cuda_stream", c.c_void_p), ("label", c.c_char_p), ("decoded_rgb", RGB), ("decoded_w", c.c_int),
        ("decoded_h", c.c_int), ("latent_channels", c.c_int), ("step_tflops", c.c_double),
    ]


CALLBACK = c.CFUNCTYPE(None, c.c_void_p, c.POINTER(Progress))
ENCODE_START, ENCODE_DONE, SAMPLE_START, BLOCK, STEP_X0, DECODE_START, DECODE_DONE, DONE, CALIBRATE = range(9)


class NativeAPI:
    def __init__(self, library, prefix):
        self.library = library
        self.prefix = prefix
        self.utf8_paths = prefix == "tela"
        self.abi_version = getattr(library, f"{prefix}_abi_version")
        self.open_ex = getattr(library, f"{prefix}_open_ex")
        self.get_output_spec = getattr(library, f"{prefix}_get_output_spec")
        self.get_audio_latent = getattr(library, f"{prefix}_get_audio_latent", None)
        self.get_preview_frames = getattr(library, f"{prefix}_get_preview_frames", None)
        self.render = getattr(library, f"{prefix}_render")
        self.set_progress = getattr(library, f"{prefix}_set_progress")
        self.error = getattr(library, f"{prefix}_error")
        self.close = getattr(library, f"{prefix}_close")


def bind_api(library):
    prefix = "tela" if hasattr(library, "tela_abi_version") else "h3" if hasattr(library, "h3_abi_version") else None
    if prefix is None:
        raise RuntimeError("Tela library does not export tela_abi_version or h3_abi_version.")
    api = NativeAPI(library, prefix)
    api.abi_version.restype = c.c_uint32
    abi = api.abi_version()
    if abi != 5:
        raise RuntimeError(f"Expected Tela ABI 5, found {abi}.")
    for name, structure in (
        ("inputs", Inputs), ("outputs", Outputs), ("picture", Picture), ("video", Video),
        ("audio_ref", AudioRef), ("output_spec", OutputSpec), ("progress_event", Progress),
    ):
        measure = getattr(library, f"{prefix}_{name}_bytes")
        measure.restype = c.c_size_t
        if measure() != c.sizeof(structure):
            raise RuntimeError(f"Tela reported an incompatible ABI structure size: {name}")
    api.open_ex.argtypes = [c.POINTER(c.c_char_p), c.c_int, CALLBACK, c.c_void_p]
    api.open_ex.restype = c.c_void_p
    api.get_output_spec.argtypes = [c.c_void_p, c.POINTER(OutputSpec)]
    api.get_output_spec.restype = c.c_int
    if api.get_audio_latent is not None:
        api.get_audio_latent.argtypes = [c.c_void_p, c.POINTER(PCM), c.POINTER(c.c_size_t),
                                        c.POINTER(c.c_int), c.POINTER(c.c_int)]
        api.get_audio_latent.restype = c.c_int
    if api.get_preview_frames is not None:
        api.get_preview_frames.argtypes = [c.c_void_p, c.POINTER(RGB), c.POINTER(c.c_int), c.POINTER(c.c_int),
                                           c.POINTER(c.c_int), c.POINTER(c.c_float)]
        api.get_preview_frames.restype = c.c_int
    api.render.argtypes = [c.c_void_p, c.POINTER(Inputs), c.POINTER(Outputs)]
    api.render.restype = c.c_int
    api.set_progress.argtypes = [c.c_void_p, CALLBACK, c.c_void_p]
    api.set_progress.restype = None
    api.error.argtypes = [c.c_void_p]
    api.error.restype = c.c_char_p
    api.close.argtypes = [c.c_void_p]
    api.close.restype = None
    return abi, api


def bind(library):
    abi, _ = bind_api(library)
    return abi


def _native_option(option, *, utf8_paths=False):
    if utf8_paths:
        return option.encode("utf-8")
    key, _, value = option.partition("=")
    if os.name == "nt" and key in {
        "checkpoint", "text-encoder", "video-vae", "video-vae-decode", "audio-vae",
        "tokenizer", "first-frame", "last-frame", "lora", "plato-key", "upscaler",
    }:
        try:
            encoded = value.encode("mbcs")
            if encoded.decode("mbcs") == value:
                return key.encode("ascii") + b"=" + encoded
        except UnicodeError:
            pass
        raise ValueError(f"Tela's Windows binary cannot represent the {key} path in the system ANSI code page.")
    return option.encode("utf-8")


def _native_error(api, engine):
    value = api.error(engine) or b"Unknown Tela error."
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return value.decode("mbcs" if os.name == "nt" else "utf-8", errors="replace")


def _inputs(job, np):
    keep = []

    def array(name):
        data = np.load(name, mmap_mode="r", allow_pickle=False)
        keep.append(data)
        return data

    def audio(info):
        if not info:
            return AudioRef()
        samples = array(info["file"])
        return AudioRef(samples.ctypes.data_as(PCM), samples.shape[0], info["rate"], samples.shape[1])

    pictures = []
    for picture in job["pictures"]:
        rgb = array(picture["file"])
        pictures.append(Picture(rgb.ctypes.data_as(RGB), rgb.shape[1], rgb.shape[0],
                                float(picture.get("megapixels", 0.0)), picture["window_mask"]))
    guides = []
    for guide in job["guides"]:
        rgb = array(guide["file"])
        sound = audio(guide.get("audio"))
        guides.append(Video(rgb.ctypes.data_as(RGB), rgb.shape[0], rgb.shape[2], rgb.shape[1],
                            24, 0, sound.pcm, sound.samples, sound.rate, sound.channels, guide["window_mask"]))
    audio_refs = [audio(info) for info in job["audio_refs"]]
    pictures = (Picture * len(pictures))(*pictures)
    guides = (Video * len(guides))(*guides)
    audio_refs = (AudioRef * len(audio_refs))(*audio_refs)
    inputs = Inputs(
        width=job["width"], height=job["height"], frames=job["frames"], seed=job["seed"],
        prompt=job["prompt"].encode("utf-8"),
        prompt_neg=job["negative_prompt"].encode("utf-8") if job.get("negative_prompt") else None,
        cfg_scale=job.get("cfg", 1.0),
        sheets=pictures if len(pictures) else None, sheet_count=len(pictures),
        guides=guides if len(guides) else None, guide_count=len(guides),
        audio_refs=audio_refs if len(audio_refs) else None, audio_ref_count=len(audio_refs),
    )
    return inputs, keep


def _capture_preview(api, engine, directory, seq, job, np, ev=None):
    # Engine-owned RGB24 expires at the next step. Finish the copy inside STEP_X0.
    rgb, count, width, height = RGB(), c.c_int(), c.c_int(), c.c_int()
    if api.get_preview_frames(engine, c.byref(rgb), c.byref(count), c.byref(width), c.byref(height), None):
        raise RuntimeError(_native_error(api, engine))
    if not rgb or not count.value:
        if ev is not None and ev.decoded_rgb and ev.decoded_w > 0 and ev.decoded_h > 0:
            w, h = ev.decoded_w, ev.decoded_h
            if 0 < w <= job["width"] and 0 < h <= job["height"]:
                frames = np.ctypeslib.as_array(ev.decoded_rgb, shape=(1, h, w, 3))
                np.save(directory / f"preview-{seq}.npy", frames, allow_pickle=False)
                return True
        return False
    n, w, h = count.value, width.value, height.value
    if not (0 < n <= job["frames"] and 0 < w <= job["width"] and 0 < h <= job["height"]):
        raise ValueError("Tela returned invalid TAEH3 preview dimensions.")
    limit = job["preview_frames"]
    frames = np.ctypeslib.as_array(rgb, shape=(n, h, w, 3))
    if n > limit:
        frames = frames[np.linspace(0, n - 1, limit).round().astype(int)]
    np.save(directory / f"preview-{seq}.npy", frames, allow_pickle=False)
    return True


def _audio_latent(api, engine, np):
    # Optional ABI 5 extension. The returned buffer belongs to the live engine.
    if api.get_audio_latent is None:
        return None
    data, count, dims, ndim = PCM(), c.c_size_t(), (c.c_int * 4)(), c.c_int()
    if api.get_audio_latent(engine, c.byref(data), c.byref(count), dims, c.byref(ndim)):
        raise RuntimeError(_native_error(api, engine))
    if not data and not count.value:
        return None
    shape = tuple(dims[:3])
    if not data or ndim.value != 3 or shape[:2] != (32, 2) or shape[2] < 1 or math.prod(shape) != count.value:
        raise RuntimeError("Invalid Tela H3 audio latent.")
    return np.ctypeslib.as_array(data, shape=shape)


def _write_dub_outputs(directory, output, np):
    if not output.audio or output.audio_samples <= 0 or output.audio_rate <= 0:
        raise RuntimeError("Tela Video Dub returned no generated audio.")
    audio = np.ctypeslib.as_array(output.audio, shape=(output.audio_samples * 2,)).reshape(-1, 2)
    np.save(directory / "audio.npy", audio, allow_pickle=False)
    return output.audio_rate, int(output.width), int(output.height), int(output.frame_count)


def _save_av_latent(path, tensors, metadata):
    try:
        from safetensors.numpy import save_file
    except ModuleNotFoundError:
        header = {"__metadata__": dict(metadata)}
        chunks = []
        offset = 0
        for name, array in tensors.items():
            raw = array.astype("<f4", copy=False).tobytes(order="C")
            header[name] = {"dtype": "F32", "shape": list(array.shape), "data_offsets": [offset, offset + len(raw)]}
            chunks.append(raw)
            offset += len(raw)
        encoded = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        encoded += b" " * (-len(encoded) % 8)
        with Path(path).open("wb") as output:
            output.write(struct.pack("<Q", len(encoded)))
            output.write(encoded)
            for chunk in chunks:
                output.write(chunk)
    else:
        save_file(tensors, str(path), metadata=metadata)


def _write_extend_latent(directory, job, latent, shape, audio_latent, np):
    start_idx = int(job["extend_index"])
    ext_frame_count = job["frames"] - start_idx
    if ext_frame_count < 5 or (ext_frame_count - 5) % 17 != 0:
        raise ValueError(f"Extend latent requires 5+17k frames, got {ext_frame_count}.")
    slice_t = (ext_frame_count - 5) // 17 * 5 + 2
    start_t = shape[1] - slice_t
    if start_t < 0 or start_t % 5 != 0:
        raise ValueError("Extend latent slice is not on an H3 phase-0 boundary.")
    tensors = {"video": np.ascontiguousarray(latent[:, start_t:, :, :], dtype=np.float32)}
    if job.get("extend_audio") and audio_latent is not None:
        want_ticks = (ext_frame_count // 3) * 5
        if audio_latent.shape[2] >= want_ticks > 0:
            tensors["audio"] = np.ascontiguousarray(audio_latent[:, :, -want_ticks:], dtype=np.float32)
    _save_av_latent(directory / "extend.safetensors", tensors,
                    {"format": "tela_av_latent_v1", "family": "h3"})


def _write_outputs(directory, job, output, np, audio_latent=None):
    shape = (24, (job["frames"] - 5) // 17 * 5 + 2, job["height"] // 16, job["width"] // 16)
    if job.get("decode_off"):
        if not output.latent or output.latent_floats != math.prod(shape):
            raise RuntimeError("Tela returned incomplete or mismatched H3 latent.")
        latent = np.ctypeslib.as_array(output.latent, shape=(output.latent_floats,)).reshape(shape)
        tensors = {"video": latent}
        if audio_latent is not None and job.get("save_audio_latent", True):
            tensors["audio"] = audio_latent
        _save_av_latent(directory / "latent.safetensors", tensors,
                        {"format": "tela_av_latent_v1", "family": "h3"})
        if job.get("return_latent"):
            np.save(directory / "latent.npy", latent, allow_pickle=False)
        if job.get("extend_index") is not None and job.get("extend_latent"):
            _write_extend_latent(directory, job, latent, shape, audio_latent, np)
        return 0
    if ((output.width, output.height, output.frame_count) != (job["width"], job["height"], job["frames"])
            or not output.frames or not output.latent or output.latent_floats != math.prod(shape)):
        raise RuntimeError("Tela returned incomplete or mismatched H3 frames or latent.")
    fp_shape = (output.frame_count, output.height, output.width, 3)
    frames = np.ctypeslib.as_array(output.frames, shape=(math.prod(fp_shape),)).reshape(fp_shape)
    latent = np.ctypeslib.as_array(output.latent, shape=(output.latent_floats,)).reshape(shape)
    if job.get("file_output"):
        if __package__:
            from .video_io import encode_rgb
        else:
            from video_io import encode_rgb
        encode_rgb(directory / "clip.mp4", frames[job["skip"]:])
        if job.get("anchor_index") is not None:
            from PIL import Image
            Image.fromarray(frames[job["anchor_index"]]).save(directory / "anchor.png")
        if job.get("overlap_index") is not None:
            np.save(directory / "overlap.npy", frames[job["overlap_index"]:], allow_pickle=False)
    else:
        np.save(directory / "frames.npy", frames, allow_pickle=False)
    if job.get("return_latent", True):
        np.save(directory / "latent.npy", latent, allow_pickle=False)
    if job.get("archive_latents"):
        tensors = {"video": latent}
        if audio_latent is not None:
            tensors["audio"] = audio_latent
        _save_av_latent(directory / "latent.safetensors", tensors,
                        {"format": "tela_av_latent_v1", "family": "h3"})
    rate = 32000
    audio_array = None
    if output.audio and output.audio_samples > 0 and output.audio_rate > 0:
        audio_array = np.ctypeslib.as_array(output.audio, shape=(output.audio_samples * 2,)).reshape(-1, 2)
        np.save(directory / "audio.npy", audio_array, allow_pickle=False)
        rate = output.audio_rate
    if job.get("file_output") and job.get("extend_index") is not None:
        start_idx = int(job["extend_index"])
        ext_frame_count = job["frames"] - start_idx
        if job.get("extend_latent"):
            _write_extend_latent(directory, job, latent, shape, audio_latent, np)
        else:
            if __package__:
                from .video_io import encode_extend_clip
            else:
                from video_io import encode_extend_clip
            ext_frames = frames[start_idx:]
            ext_audio = None
            if job.get("extend_audio") and audio_array is not None:
                sample_start = round(start_idx * rate / 24)
                sample_count = round(len(ext_frames) * rate / 24)
                ext_audio = (audio_array[sample_start:sample_start + sample_count], int(rate))
            encode_extend_clip(directory / "extend.mkv", ext_frames, ext_audio)
    return rate


def _relay_chunks(job, np):
    """Share one keyframe between calls. Feed the encoder each source frame once."""
    if not job.get("video"):
        yield np.load(job["image"], allow_pickle=False), 0
        return

    import av
    batch = np.empty((job["chunk_frames"], job["height"], job["width"], 3), dtype=np.uint8)
    with av.open(job["video"]) as container:
        count = skip = decoded = 0
        trim, crop = job.get("trim"), job.get("crop")
        stream = container.streams.video[0]
        if trim:
            start = int(trim[0] / stream.time_base)
            if start:
                container.seek(start, stream=stream)
        for frame in container.decode(stream):
            if trim:
                if frame.pts < start:
                    continue
                if decoded >= job["frames"]:
                    break
            rgb = frame.to_ndarray(format="rgb24")
            if crop:
                x, y, w, h = crop
                rgb = rgb[y:y+h, x:x+w]
            if rgb.shape != batch.shape[1:]:
                raise ValueError("RelayVSR requires a fixed input resolution.")
            batch[count] = rgb
            count += 1
            decoded += 1
            if count == len(batch):
                yield batch, skip
                batch[0] = batch[-1]
                count = skip = 1
        if count > skip:
            yield batch[:count], skip


def _render_relay(directory, job, api, engine, emit, np):
    from fractions import Fraction
    if __package__:
        from .video_io import encode_chunks
    else:
        from video_io import encode_chunks

    fps = Fraction(job["fps"])
    w, h = job["width"], job["height"]
    out_w, out_h = w * job["scale"], h * job["scale"]
    completed = peak = 0

    def upscale():
        nonlocal completed, peak
        for batch, skip in _relay_chunks(job, np):
            rgb = batch.ctypes.data_as(RGB)
            inputs = Inputs(frames=len(batch), seed=job["seed"])
            if job.get("video"):
                inputs.guide, inputs.guide_frames = rgb, len(batch)
                inputs.guide_width, inputs.guide_height, inputs.guide_fps = w, h, float(fps)
            else:
                inputs.sheet, inputs.sheet_width, inputs.sheet_height = rgb, w, h
            result = Outputs()
            if api.render(engine, c.byref(inputs), c.byref(result)):
                raise RuntimeError(_native_error(api, engine))
            shape = (len(batch), out_h, out_w, 3)
            if (not result.frames or (result.frame_count, result.height, result.width) != shape[:3]):
                raise RuntimeError("RelayVSR returned incomplete frames or the wrong scale.")
            peak = max(peak, result.peak_bytes)
            # This pointer belongs to Tela and expires on the next render.
            yield np.ctypeslib.as_array(result.frames, shape=shape)[skip:]
            completed += len(batch) - skip
            emit({"phase": "upscale", "completed": completed, "total": job["frames"]})

    if job.get("video"):
        encode_chunks(directory / "clip.mp4", upscale(), out_w, out_h, fps, job["video"], job["audio_codec"], job.get("trim"))
    else:
        for frames in upscale():
            np.save(directory / "image-output.npy", frames, allow_pickle=False)
    if completed != job["frames"]:
        raise RuntimeError(f"RelayVSR decoded {completed} frames, expected {job['frames']}. Check the source timeline.")
    emit({"phase": "done", "completed": completed, "peak_mib": round(peak / 1048576), "timings_match": True})


def render(directory, job, api):
    import numpy as np

    relay = job.get("relayvsr", False)
    inputs, keep_alive = (None, None) if relay else _inputs(job, np)
    preview_frames = job["preview_frames"]
    captured = False
    engine = None
    options = list(job["options"])
    if job.get("decode_off") and not any(opt.startswith("decode=") for opt in options):
        options.append("decode=off")
    if job.get("one_shot") and not any(opt.startswith(("one-shot=", "oneshot=")) for opt in options):
        options.append("one-shot=on")
    preview_index = next((i for i, opt in enumerate(options) if opt.startswith("preview=")), None)
    if preview_index is None or options[preview_index] == "preview=off":
        preview_frames = 0
    elif not preview_frames:
        options[preview_index] = "preview=off"
    elif api.get_preview_frames is not None:
        # Ask Tela to limit temporal upsampling before transferring RGB to the host.
        # For multi-window renders, size TAEH3 fps against one window so each
        # stitched window retains smooth preview motion.
        span = job.get("preview_window_frames") or job["frames"]
        span = max(1, min(job["frames"], int(span)))
        fps = min(24, max(1, round(24 * preview_frames / span)))
        options[preview_index] += f":fps={fps}"

    def open_engine():
        args = (c.c_char_p * len(options))(*(
            _native_option(value, utf8_paths=api.utf8_paths) for value in options
        ))
        return api.open_ex(args, len(args), CALLBACK() if relay else progress, None)

    with (directory / "events.ndjson").open("w", encoding="utf-8", buffering=1) as events:
        def emit(data):
            events.write(json.dumps(data, allow_nan=False) + "\n")

        times = []
        raw_native_times = []
        sample_clock = None
        callback_error = None
        stages = {ENCODE_START: "encode", SAMPLE_START: "sample", DECODE_START: "decode", CALIBRATE: "calibrate"}

        @CALLBACK
        def progress(_context, pointer):
            nonlocal callback_error, preview_frames, captured, sample_clock
            if not pointer:
                return
            ev = pointer.contents
            try:
                if ev.stage in stages:
                    if ev.stage == SAMPLE_START:
                        sample_clock = time.monotonic()
                    emit({"phase": stages[ev.stage], "total": ev.steps})
                elif ev.stage == STEP_X0:
                    now = time.monotonic()
                    native_ms = ev.stage_ms if math.isfinite(ev.stage_ms) and ev.stage_ms > 0 else None
                    raw_native_times.append(native_ms)
                    if native_ms is not None:
                        ms = native_ms
                        estimated = False
                    elif sample_clock is not None:
                        ms = round(max(0.0, (now - sample_clock) * 1000.0), 3)
                        estimated = True
                    else:
                        ms = None
                        estimated = False
                    sample_clock = now
                    times.append(ms)
                    step = {"phase": "step", "index": ev.step, "total": ev.steps,
                            "completed": len(times), "ms": ms}
                    if estimated:
                        step["estimated"] = True
                    try:
                        if preview_frames and engine and not (directory / "preview.disabled").exists():
                            step["preview"] = _capture_preview(api, engine, directory, len(times), job, np, ev)
                            captured |= step["preview"]
                            if not step["preview"] and len(times) == 1:
                                opt_str = options[preview_index] if preview_index is not None else "none"
                                msg = (
                                    f"No preview frames on step 1 "
                                    f"(decoded={ev.decoded_w}x{ev.decoded_h}, denoised={bool(ev.denoised)}, "
                                    f"opt={opt_str})"
                                )
                                print(f"[comfyui-tela] {msg}", file=sys.stderr, flush=True)
                                emit({
                                    "phase": "preview_diagnostic", "message": msg,
                                    "denoised": bool(ev.denoised),
                                    "decoded_w": int(ev.decoded_w), "decoded_h": int(ev.decoded_h),
                                })
                    except (OSError, RuntimeError, ValueError, MemoryError, OverflowError) as error:
                        preview_frames = 0
                        emit({"phase": "preview_error", "message": str(error)})
                    emit(step)
            except Exception as error:
                callback_error = str(error)

        if preview_frames and api.get_preview_frames is None:
            options[preview_index] = "preview=off"
            preview_frames = 0
            emit({"phase": "preview_error", "message": "Tela does not export tela_get_preview_frames. Install Tela 0.5.22+."})
        started = time.monotonic()
        engine = open_engine()
        if not engine and preview_frames:
            message = _native_error(api, None)
            if "preview" in message.lower() or "taeh3" in message.lower():
                emit({"phase": "preview_error", "message": message})
                options[preview_index] = "preview=off"
                preview_frames = 0
                engine = open_engine()
        open_ms = round((time.monotonic() - started) * 1000)
        if not engine:
            raise RuntimeError(_native_error(api, None))
        try:
            spec = OutputSpec()
            if api.get_output_spec(engine, c.byref(spec)):
                raise RuntimeError(_native_error(api, engine))
            if relay:
                if spec.family != b"relayvsr":
                    raise ValueError("Select a RelayVSR checkpoint and matching Flash VAE.")
                return _render_relay(directory, job, api, engine, emit, np)
            if (spec.family, spec.latent_c, spec.fps) != (b"h3", 24, 24):
                raise RuntimeError("Select a Tela-compatible MiniMax H3 audio-video checkpoint.")
            result = Outputs()
            sample_clock = time.monotonic()
            if api.render(engine, c.byref(inputs), c.byref(result)):
                raise RuntimeError(_native_error(api, engine))
            inputs = None
            keep_alive = None
            if callback_error:
                raise RuntimeError(f"Tela callback transport failed: {callback_error}")
            if preview_frames and not captured:
                emit({"phase": "preview_error", "message": "Tela returned no native TAEH3 frames. Check the model and engine log."})
            native_times = [round(float(result.step_ms[i]), 3) for i in range(result.steps)] if result.step_ms else []
            # Tela's defer_sync path emits stage_ms=0.0 during STEP_X0 and populates result.step_ms after GPU sync.
            timings_match = len(native_times) == len(raw_native_times) and all(
                observed is None or math.isclose(observed, returned, abs_tol=0.1)
                for observed, returned in zip(raw_native_times, native_times)
            )
            emit({"phase": "output"})
            if job.get("dub"):
                rate, out_w, out_h, out_frames = _write_dub_outputs(directory, result, np)
                emit({"phase": "done", "open_ms": open_ms, "audio_rate": rate, "width": out_w, "height": out_h,
                      "frames": out_frames, "completed": len(native_times), "step_ms": native_times,
                      "timings_match": timings_match, "peak_mib": round(result.peak_bytes / 1048576)})
            else:
                need_audio_latent = bool(
                    (job.get("decode_off") and job.get("save_audio_latent", True))
                    or job.get("archive_latents")
                    or (job.get("extend_latent") and job.get("extend_audio"))
                )
                audio_latent = _audio_latent(api, engine, np) if need_audio_latent else None
                rate = _write_outputs(directory, job, result, np, audio_latent)
                emit({"phase": "done", "open_ms": open_ms, "audio_rate": rate, "completed": len(native_times),
                      "step_ms": native_times, "timings_match": timings_match,
                      "peak_mib": round(result.peak_bytes / 1048576)})
        finally:
            api.set_progress(engine, CALLBACK(), None)
            api.close(engine)
            del keep_alive


def main():
    verify = sys.argv[1] == "--verify"
    config = None if verify else Path(sys.argv[1])
    job = None if verify else json.loads(config.read_text(encoding="utf-8"))
    library_path = Path(sys.argv[2] if verify else job["library"]).resolve()
    directory_handle = os.add_dll_directory(str(library_path.parent)) if os.name == "nt" else None
    try:
        library = c.CDLL(str(library_path))
        abi, api = bind_api(library)
        if verify:
            print(abi)
        else:
            render(config.parent, job, api)
    finally:
        if directory_handle:
            directory_handle.close()


if __name__ == "__main__":
    # ComfyUI's isolated Windows Python may omit the script directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
