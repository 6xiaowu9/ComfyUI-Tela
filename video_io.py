"""Bounded RGB encoding and file-only assembly shared by the worker and host."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from contextlib import contextmanager
from fractions import Fraction

import numpy as np

if __package__:
    from .sampling import FPS, extend_audio_aligned, latent_length
else:  # native_worker.py runs in a standalone Python process
    from sampling import FPS, extend_audio_aligned, latent_length


_TOOL_ENV = {"ffmpeg": "TELA_FFMPEG", "ffprobe": "TELA_FFPROBE"}


def media_tool(name):
    env_var = _TOOL_ENV.get(name)
    override = os.environ.get(env_var, "").strip() if env_var else ""
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise RuntimeError(f"{env_var} points to '{override}', which is not an executable file.")
    resolved = shutil.which(name)
    if not resolved:
        raise RuntimeError(f"Video output requires {name} on PATH (or set {env_var})." if env_var else f"Missing {name} on PATH.")
    return resolved


def check_tools(*, audio=False):
    ffmpeg = media_tool("ffmpeg")
    media_tool("ffprobe")
    encoders = subprocess.check_output([ffmpeg, "-hide_banner", "-encoders"], timeout=15)
    if b" libx264 " not in encoders:
        raise RuntimeError("Video output requires FFmpeg with libx264.")
    if audio and b" aac " not in encoders:
        raise RuntimeError("Video with audio requires FFmpeg with AAC encoding.")


def bitrate_kbps(width, height, fps=FPS):
    # Allow up to two bits per pixel per frame, with headroom for small clips.
    return max(8000, width * height * fps * 2 // 1000)


def disk_estimate(frames, count, width, height, rate, *, anchor, fps=FPS):
    # Both segments and final file coexist. Allow one VBV buffer per segment.
    fps = Fraction(fps)
    video = bitrate_kbps(width, height, fps) * 1000 // 8 * (frames / fps + count)
    pcm = max(48000, rate) * 8 * frames / fps
    anchors = width * height * 4 * count if anchor else 0
    return int(2.2 * video + 3 * pcm + anchors + 16 * 1024 * 1024)


def check_volumes(requirements):
    """Sum concurrent files on the same filesystem, including not-yet-created paths."""
    volumes = {}
    for label, path, size in requirements:
        directory = Path(path).resolve()
        while not directory.exists() and directory.parent != directory:
            directory = directory.parent
        if not directory.is_dir():
            raise RuntimeError(f"Invalid Tela {label} directory: {directory}")
        disk = volumes.setdefault(directory.stat().st_dev, {"labels": [], "needed": 0,
                                                            "free": shutil.disk_usage(directory).free})
        disk["labels"].append(label)
        disk["needed"] += size
    for disk in volumes.values():
        if disk["needed"] > disk["free"]:
            raise RuntimeError(f"Insufficient disk space for {', '.join(disk['labels'])}. "
                               f"Estimated {disk['needed'] // 1048576} MiB, available {disk['free'] // 1048576} MiB.")
    return list(volumes.values())


def encode_rgb(path, frames):
    height, width = frames.shape[1:3]
    encode_chunks(path, (frames,), width, height, FPS)


def encode_extend_clip(path, frames, audio=None):
    """Write a lossless MKV bridge clip (RGB PNG + optional 32-bit float PCM) for Tela --extend."""
    height, width = frames.shape[1:3]
    pcm_path = None
    audio_args = ["-an"]
    try:
        if audio is not None:
            samples, rate = audio
            if len(samples) > 0:
                channels = samples.shape[1] if samples.ndim == 2 else 1
                pcm_path = path.with_suffix(".extend.pcm")
                np.asarray(samples, dtype="<f4").tofile(pcm_path)
                audio_args = [
                    "-f", "f32le", "-ar", str(int(rate)), "-ac", str(int(channels)), "-i", str(pcm_path),
                    "-map", "0:v:0", "-map", "1:a:0", "-c:a", "pcm_f32le",
                ]
        args = [
            media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS), "-i", "pipe:0",
            *audio_args, "-c:v", "png", str(path),
        ]
        if not frames.flags.c_contiguous:
            frames = np.ascontiguousarray(frames)
        with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
            with proc.stdin:
                for start in range(0, len(frames), 16):
                    proc.stdin.write(memoryview(frames[start:start + 16]).cast("B"))
            if proc.wait():
                raise RuntimeError("FFmpeg failed while writing the extend continuation clip.")
    finally:
        if pcm_path is not None:
            pcm_path.unlink(missing_ok=True)


def encode_chunks(path, chunks, width, height, fps, audio_source=None, audio_codec=None, trim=None):
    fps = Fraction(fps)
    maxrate = f"{bitrate_kbps(width, height, fps)}k"
    audio = ["-an"]
    if audio_source and audio_codec:
        audio = ["-ss", str(trim[0]), "-t", str(trim[1])] if trim else []
        audio += ["-i", str(audio_source), "-map", "0:v", "-map", "1:a:0", "-c:a"]
        audio += ["copy"] if audio_codec == "aac" and not trim else ["aac", "-b:a", "192k"]
    timescale = fps.numerator * max(1, 24000 // fps.numerator)
    threads = str(min(8, max(2, os.cpu_count() or 4)))
    args = [media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0", *audio, "-c:v", "libx264",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,setparams=color_primaries=bt709:color_trc=bt709",
            "-color_range", "tv",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-pix_fmt", "yuv420p", "-threads", threads, "-bf", "0", "-preset", "veryfast", "-crf", "17",
            "-maxrate", maxrate, "-bufsize", maxrate, "-video_track_timescale", str(timescale), str(path)]
    # stderr goes to the worker log, never an unread pipe.
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        with proc.stdin:
            for frames in chunks:
                if not frames.flags.c_contiguous:
                    frames = np.ascontiguousarray(frames)
                for start in range(0, len(frames), 16):
                    proc.stdin.write(memoryview(frames[start:start + 16]).cast("B"))
        if proc.wait():
            raise RuntimeError("FFmpeg H.264 encoding failed. Check encoder and free disk space.")


def _run(args, interrupt):
    with tempfile.TemporaryFile() as log, subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=log, stderr=log) as proc:
        try:
            while proc.poll() is None:
                interrupt()
                try:
                    proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                proc.kill()
        log.seek(0)
        data = log.read(4096).decode(errors="replace")
        if proc.returncode:
            raise RuntimeError(f"{args[0]} failed: {data}")
        return data


def verify(path, frames, interrupt, *, fps=FPS, dimensions=None):
    info = _run([media_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=nb_frames,duration,codec_name,width,height,avg_frame_rate", "-of", "json", str(path)], interrupt)
    stream = json.loads(info)["streams"][0]
    if (stream.get("codec_name") != "h264" or int(stream.get("nb_frames", 0)) != frames
            or Fraction(stream["avg_frame_rate"]) != fps
            or abs(float(stream["duration"]) * fps - frames) > 0.01
            or dimensions and (stream["width"], stream["height"]) != dimensions):
        raise RuntimeError(f"Invalid Tela video. Expected {frames} frames at {fps} fps, size {dimensions}.")


def write_pcm(output, samples, rate, start, skip, frames):
    """Write the unique interval, rounding both ends on the global sample clock."""
    first = round((start + skip) * rate / FPS)
    count = round((start + frames) * rate / FPS) - first
    offset = first - round(start * rate / FPS)
    subset = samples[offset:offset + count]
    np.asarray(subset, dtype="<f4").tofile(output)
    missing = count - len(subset)
    if missing:
        # A short fixed track may need minutes of silence. Avoid allocating it.
        output.truncate(output.tell() + missing * samples.shape[1] * 4)


def assemble(directory, clips, target, frames, audio, interrupt):
    # Only internally generated names appear in the concat file.
    listing = directory / "segments.txt"
    listing.write_text("".join(f"file {clip.name}\n" for clip in clips), encoding="ascii")
    args = [media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "1", "-i", str(listing)]
    if audio:
        pcm, rate, channels = audio
        args += ["-f", "f32le", "-ar", str(rate), "-ac", str(channels), "-i", str(pcm),
                 "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    partial = target.with_suffix(".partial.mp4")
    try:
        _run([*args, "-c:v", "copy", "-video_track_timescale", "24000", str(partial)], interrupt)
        verify(partial, frames, interrupt)
        interrupt()
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def remux_dub(source_video, audio_samples, rate, target, interrupt):
    """Losslessly copy the source video bitstream and mux newly generated stereo audio."""
    pcm = target.with_name(f"{target.stem}.dub.pcm")
    partial = target.with_name(f"{target.stem}.partial{target.suffix}")
    try:
        np.asarray(audio_samples, dtype="<f4").tofile(pcm)
        channels = audio_samples.shape[1] if audio_samples.ndim == 2 else 1
        args = [
            media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
            "-i", str(source_video),
            "-f", "f32le", "-ar", str(int(rate)), "-ac", str(int(channels)), "-i", str(pcm),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            str(partial),
        ]
        _run(args, interrupt)
        interrupt()
        partial.replace(target)
    finally:
        pcm.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


@contextmanager
def workspace(temp, resume_root, signature):
    if resume_root is None:
        with tempfile.TemporaryDirectory(prefix="tela-video-", dir=temp) as name:
            yield Path(name)
        return
    key = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    directory = resume_root / key
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with locked_job(directory):
        yield directory


@contextmanager
def locked_job(directory):
    if directory.is_symlink() or (directory / "job.lock").is_symlink():
        raise ValueError("Invalid Tela job directory.")
    # Kernel locks are released on a crash, unlike an exclusive marker file.
    with (directory / "job.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("This Tela video job is already running.") from exc
        yield directory


def clear_incomplete(directory):
    """Local operator action, never exposed as a URL or workflow input."""
    directory = Path(directory)
    if (directory.parent.name != "jobs" or directory.parent.parent.name != "__tela"
            or not re.fullmatch(r"[0-9a-f]{64}", directory.name) or not (directory / "job.lock").is_file()):
        raise ValueError("Expected the full path to one __tela/jobs/<job hash> directory.")
    with locked_job(directory):
        for path in directory.iterdir():
            if re.fullmatch(r"(?:clip-\d+\.(?:mp4|tmp)|sound-\d+\.(?:pcm|tmp)|anchor-\d+\.(?:png|tmp)"
                            r"|overlap-\d+\.(?:npy|tmp)|extend-\d+\.(?:mkv|safetensors|tmp)|latent-\d+\.(?:safetensors|tmp)"
                            r"|manifest\.(?:json|tmp)|segments\.txt)", path.name):
                path.unlink()


def restore(directory, records, groups, seed, interrupt):
    path = directory / "manifest.json"
    if not path.exists():
        return []
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    if not isinstance(saved, dict) or saved.get("job") != directory.name or not isinstance(saved.get("groups"), list):
        return []
    valid = []
    for group, files, entry in zip(groups, records, saved["groups"]):
        interrupt()
        if not isinstance(entry, dict) or any(not isinstance(entry.get(k), int)
                                              for k in ("rate", "peak_mib", "frames", "start", "skip", "seed")):
            break
        if (entry["start"] != group.start or entry["frames"] != group.plan.input_frames or entry["rate"] <= 0
                or entry["skip"] != group.skip or entry["seed"] != (seed + group.offset) % (1 << 64)):
            break
        if any(not p.is_file() or p.is_symlink() for p in files) or entry.get("hashes") != [digest(p) for p in files]:
            break
        valid.append(entry)
    return valid


def checkpoint(directory, entries):
    pending = directory / "manifest.tmp"
    pending.write_text(json.dumps({"version": 1, "job": directory.name, "groups": entries}), encoding="utf-8")
    pending.replace(directory / "manifest.json")


def inspect_av_latent(path):
    """Return (video_shape, has_audio, metadata) from a tela_av_latent_v1 .safetensors file."""
    path = Path(path)
    try:
        from safetensors import safe_open
    except ModuleNotFoundError:
        with path.open("rb") as stream:
            prefix = stream.read(8)
            if len(prefix) != 8:
                raise ValueError(f"Invalid safetensors file (missing header length): {path.name}")
            size, = struct.unpack("<Q", prefix)
            header = json.loads(stream.read(size).decode("utf-8"))
        metadata = header.pop("__metadata__", {}) or {}
        if "video" not in header:
            raise ValueError(f"Latent file {path.name} is missing the 'video' tensor.")
        return list(header["video"]["shape"]), "audio" in header, dict(metadata)
    with safe_open(str(path), framework="np") as tensors:
        keys = set(tensors.keys())
        if "video" not in keys:
            raise ValueError(f"Latent file {path.name} is missing the 'video' tensor.")
        return list(tensors.get_slice("video").get_shape()), "audio" in keys, dict(tensors.metadata() or {})


def load_video_latent(path):
    """Load the float32 'video' tensor [24, T, H/16, W/16] from a .safetensors latent file."""
    path = Path(path)
    try:
        from safetensors import safe_open
    except ModuleNotFoundError:
        with path.open("rb") as stream:
            size, = struct.unpack("<Q", stream.read(8))
            header = json.loads(stream.read(size).decode("utf-8"))
            entry = header.get("video")
            if not entry or entry.get("dtype") != "F32":
                raise ValueError(f"Latent file {path.name} has missing or non-F32 'video' tensor.")
            start, end = entry["data_offsets"]
            stream.seek(8 + size + start)
            raw = stream.read(end - start)
        return np.frombuffer(raw, dtype="<f4").reshape(entry["shape"]).copy()
    with safe_open(str(path), framework="np") as tensors:
        return np.array(tensors.get_tensor("video"), dtype=np.float32, copy=True)


def h3_frames_from_latent_t(latent_t):
    """Inverse of sampling.latent_length() on the H3 17n+5 grid (plus 1-frame still)."""
    if latent_t == 1:
        return 1
    if latent_t < 2 or (latent_t - 2) % 5 != 0:
        raise ValueError(f"Invalid H3 video latent temporal length: {latent_t}")
    return (latent_t - 2) // 5 * 17 + 5


def is_tela_stitch_overlap(frames):
    """Return True when overlap frames can be passed to `tela decode :overlap=N` (5+17k)."""
    return isinstance(frames, int) and frames >= 5 and (frames - 5) % 17 == 0


def signature_digest(signature):
    return hashlib.sha256(json.dumps(signature, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def write_manifest_atomic(directory, manifest):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    pending = directory / "manifest.tmp"
    pending.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(directory / "manifest.json")


def read_manifest(path):
    path = Path(path)
    manifest_file = path / "manifest.json" if path.is_dir() else path
    if not manifest_file.is_file():
        return None
    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return data if isinstance(data, dict) else None


def bundle_directory(archive_root, signature_hash):
    """Map a 64-hex signature digest to a stable directory under archive_root."""
    archive_root = Path(archive_root)
    short = archive_root / signature_hash[:16]
    existing = read_manifest(short)
    if existing is not None and existing.get("signature_hash") not in (None, signature_hash):
        return archive_root / signature_hash
    return short


def resolve_bundle_source(raw_path, output_root=None):
    """Resolve a manifest.json, bundle directory, or .safetensors path into a normalized decode descriptor."""
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError("Specify a Tela latent manifest.json, bundle directory, or .safetensors path.")
    candidate = Path(text).expanduser()
    if not candidate.is_absolute() and output_root is not None:
        rel = Path(output_root) / candidate
        if rel.exists():
            candidate = rel
    candidate = candidate.resolve()
    if not candidate.exists():
        raise ValueError(f"Tela latent path not found: {candidate}")

    if candidate.is_dir() or candidate.name.lower().endswith(".json"):
        manifest_path = (candidate / "manifest.json") if candidate.is_dir() else candidate
        manifest = read_manifest(manifest_path)
        if not manifest or not isinstance(manifest.get("groups"), list) or not manifest["groups"]:
            raise ValueError(f"Invalid or empty Tela latent manifest: {manifest_path}")
        bundle_dir = manifest_path.parent
        groups = []
        for entry in manifest["groups"]:
            rel_file = entry.get("file")
            if not rel_file:
                raise ValueError(f"Manifest group entry is missing 'file': {manifest_path}")
            fpath = (bundle_dir / rel_file).resolve()
            if not fpath.is_file():
                raise ValueError(f"Latent file referenced by manifest is missing: {fpath}")
            vshape, has_audio, _ = inspect_av_latent(fpath)
            if len(vshape) != 4 or vshape[0] != 24:
                raise ValueError(f"Unexpected H3 latent shape {vshape} in {fpath.name}.")
            groups.append({
                "file": fpath,
                "frames": int(entry.get("frames") or h3_frames_from_latent_t(vshape[1])),
                "skip": int(entry.get("skip") or 0),
                "start_frame": int(entry.get("start_frame") or 0),
                "audio_latent": bool(entry.get("audio_latent", has_audio)),
                "sha256": entry.get("sha256", ""),
            })
        soundtrack_rel = manifest.get("soundtrack")
        soundtrack_path = (bundle_dir / soundtrack_rel).resolve() if soundtrack_rel else None
        if soundtrack_path is not None and not soundtrack_path.is_file():
            soundtrack_path = None
        return {
            "kind": "manifest",
            "directory": bundle_dir,
            "manifest_path": manifest_path,
            "manifest": manifest,
            "groups": groups,
            "width": int(manifest["width"]),
            "height": int(manifest["height"]),
            "frames": int(manifest["frames"]),
            "video_vae": str(manifest.get("video_vae") or ""),
            "audio_vae": str(manifest.get("audio_vae") or ""),
            "audio_mode": str(manifest.get("audio_mode") or "generate"),
            "fixed_soundtrack": bool(manifest.get("fixed_soundtrack")),
            "soundtrack": soundtrack_path,
            "soundtrack_rate": int(manifest.get("soundtrack_rate") or 0),
            "soundtrack_channels": int(manifest.get("soundtrack_channels") or 0),
            "audio_lock_window": str(manifest.get("audio_lock_window") or ""),
        }

    if candidate.suffix.lower() != ".safetensors":
        raise ValueError(f"Expected a manifest.json, bundle folder, or .safetensors file, got: {candidate.name}")
    vshape, has_audio, _ = inspect_av_latent(candidate)
    if len(vshape) != 4 or vshape[0] != 24:
        raise ValueError(f"Unexpected H3 video latent shape {vshape} in {candidate.name}.")
    frames = h3_frames_from_latent_t(vshape[1])
    height = vshape[2] * 16
    width = vshape[3] * 16
    return {
        "kind": "safetensors",
        "directory": candidate.parent,
        "manifest_path": None,
        "manifest": None,
        "groups": [{
            "file": candidate,
            "frames": frames,
            "skip": 0,
            "start_frame": 0,
            "audio_latent": has_audio,
            "sha256": "",
        }],
        "width": width,
        "height": height,
        "frames": frames,
        "video_vae": "",
        "audio_vae": "",
        "audio_mode": "generate" if has_audio else "none",
        "fixed_soundtrack": False,
        "soundtrack": None,
        "soundtrack_rate": 0,
        "soundtrack_channels": 0,
        "audio_lock_window": "",
    }


def validate_bundle_cache(directory, signature_hash, groups, seed, width, height, interrupt, *,
                          expected_fixed_soundtrack=False):
    """Validate cached latent groups on disk. Returns (valid_group_entries, is_complete)."""
    directory = Path(directory)
    manifest = read_manifest(directory)
    if not manifest or manifest.get("signature_hash") != signature_hash:
        return [], False
    if (manifest.get("width") != width or manifest.get("height") != height
            or not isinstance(manifest.get("groups"), list)):
        return [], False
    if bool(manifest.get("fixed_soundtrack")) != bool(expected_fixed_soundtrack):
        return [], False
    if expected_fixed_soundtrack:
        st_name = manifest.get("soundtrack")
        if not st_name or not (directory / st_name).is_file():
            return [], False
    valid = []
    for index, (group, entry) in enumerate(zip(groups, manifest["groups"])):
        interrupt()
        if not isinstance(entry, dict):
            break
        expected_name = f"latent-{index}.safetensors"
        expected_seed = str((seed + group.offset) % (1 << 64))
        if (entry.get("file") != expected_name
                or entry.get("start_frame") != group.start
                or entry.get("frames") != group.plan.input_frames
                or entry.get("skip") != group.skip
                or str(entry.get("seed")) != expected_seed):
            break
        fpath = directory / expected_name
        if not fpath.is_file() or fpath.is_symlink():
            break
        if entry.get("sha256") != digest(fpath):
            break
        expected_shape = [24, latent_length(group.plan.input_frames), height // 16, width // 16]
        try:
            vshape, _, _ = inspect_av_latent(fpath)
        except (ValueError, OSError):
            break
        if vshape != expected_shape:
            break
        valid.append(entry)
    is_complete = (len(valid) == len(groups)
                   and manifest.get("status") in ("sampled", "decoded"))
    return valid, is_complete


def remux_video_with_pcm(video_path, pcm_path, rate, channels, target, interrupt):
    """Losslessly copy video bitstream and mux raw f32le PCM into target MP4."""
    target = Path(target)
    partial = target.with_name(f"{target.stem}.mux{target.suffix}")
    try:
        args = [
            media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
            "-i", str(video_path),
            "-f", "f32le", "-ar", str(int(rate)), "-ac", str(int(channels)), "-i", str(pcm_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(partial),
        ]
        _run(args, interrupt)
        interrupt()
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def extract_video_audio(video_path, pcm_path, interrupt):
    """Extract audio stream from video_path to f32le stereo PCM. Returns (pcm_path, rate, channels) or None."""
    info_raw = _run([
        media_tool("ffprobe"), "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=sample_rate,channels", "-of", "json", str(video_path),
    ], interrupt)
    streams = json.loads(info_raw).get("streams") or []
    if not streams:
        return None
    rate = int(streams[0].get("sample_rate") or 0)
    if rate <= 0:
        return None
    channels = 2
    _run([
        media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
        "-i", str(video_path), "-vn", "-ac", str(channels), "-ar", str(rate),
        "-f", "f32le", str(pcm_path),
    ], interrupt)
    return Path(pcm_path), rate, channels


def extract_frame_png(video_path, frame_index, output_png, interrupt):
    """Extract a single frame at 0-based frame_index from video_path into PNG."""
    _run([
        media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
        "-i", str(video_path),
        "-vf", f"select=eq(n\\,{int(frame_index)})",
        "-vsync", "0", "-frames:v", "1",
        str(output_png),
    ], interrupt)


def extract_frames_rgb(video_path, start_frame, count, width, height, interrupt):
    """Decode [start_frame, start_frame+count) from video_path into a uint8 [N, H, W, 3] array."""
    args = [media_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", str(video_path)]
    if start_frame > 0:
        args += ["-vf", f"select=gte(n\\,{int(start_frame)})", "-vsync", "0"]
    if count > 0:
        args += ["-frames:v", str(int(count))]
    args += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    frame_bytes = width * height * 3
    chunks = []
    with tempfile.TemporaryFile() as err_log, subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err_log) as proc:
        try:
            while True:
                interrupt()
                block = proc.stdout.read(max(frame_bytes, 1024 * 1024))
                if not block:
                    break
                chunks.append(block)
            rc = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
        if rc:
            err_log.seek(0)
            detail = err_log.read(4096).decode(errors="replace")
            raise RuntimeError(f"FFmpeg frame extraction failed: {detail}")
    raw = b"".join(chunks)
    if not raw or len(raw) % frame_bytes != 0:
        raise RuntimeError(f"Unexpected RGB frame byte count ({len(raw)}) extracting from {Path(video_path).name}.")
    n_frames = len(raw) // frame_bytes
    return np.frombuffer(raw, dtype=np.uint8).reshape(n_frames, height, width, 3).copy()


def trim_clip_leading_frames(src_video, skip_frames, dst_video, interrupt, *, crf=16, pix_fmt="yuv420p"):
    """Drop leading skip_frames cleanly when a grouped clip cannot be latent-stitched."""
    if skip_frames <= 0:
        shutil.copyfile(src_video, dst_video)
        return
    start_s = f"{skip_frames / FPS:.6f}"
    args = [
        media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
        "-i", str(src_video),
        "-vf", f"select=gte(n\\,{int(skip_frames)}),setpts=PTS-STARTPTS",
        "-af", f"atrim=start={start_s},asetpts=PTS-STARTPTS",
        "-c:v", "libx264", "-crf", str(int(crf)), "-pix_fmt", pix_fmt,
        "-c:a", "aac", "-b:a", "192k",
        str(dst_video),
    ]
    try:
        _run(args, interrupt)
    except RuntimeError:
        # Silent clip without audio stream
        _run([
            media_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
            "-i", str(src_video),
            "-vf", f"select=gte(n\\,{int(skip_frames)}),setpts=PTS-STARTPTS",
            "-an", "-c:v", "libx264", "-crf", str(int(crf)), "-pix_fmt", pix_fmt,
            str(dst_video),
        ], interrupt)


def update_bundle_decoded_video(bundle_dir, video_path, interrupt):
    """Copy decoded MP4 to bundle_dir/base.mp4 and mark manifest status='decoded'."""
    bundle_dir = Path(bundle_dir)
    manifest = read_manifest(bundle_dir)
    if manifest is None:
        return
    interrupt()
    pending = bundle_dir / "base.tmp.mp4"
    try:
        shutil.copyfile(video_path, pending)
        pending.replace(bundle_dir / "base.mp4")
    finally:
        pending.unlink(missing_ok=True)
    manifest["video"] = "base.mp4"
    manifest["status"] = "decoded"
    write_manifest_atomic(bundle_dir, manifest)


def _slice_extend_latent_file(src_latent, dst_ext, total_frames, next_offset):
    """Slice trailing overlap frames from a full latent.safetensors into extend.safetensors."""
    arr = load_video_latent(src_latent)
    ext_frames = total_frames - next_offset
    slice_t = latent_length(ext_frames)
    start_t = arr.shape[1] - slice_t
    if start_t < 0 or start_t % 5 != 0:
        raise ValueError("Extend latent slice is not on an H3 phase-0 boundary.")
    tensors = {"video": np.ascontiguousarray(arr[:, start_t:, :, :], dtype=np.float32)}
    if __package__:
        from . import native_worker as _nw
    else:
        import native_worker as _nw
    _nw._save_av_latent(dst_ext, tensors, {"format": "tela_av_latent_v1", "family": "h3"})


def sample_latent_bundle(groups, job, parts, directory, bundle_dir, signature_hash, render, interrupt, *,
                         continuation="independent", fixed_audio=None, reuse_cached=True,
                         extend_audio_lock=False, extend_latent=False, decode_group_fn=None):
    """Sample all groups with decode=off into a unified persistent Latent Bundle (manifest.json + latent-*.safetensors).

    When reuse_cached=True and the bundle on disk matches signature_hash with valid SHA-256 hashes,
    completed groups (or the entire render) are reused without re-running DiT sampling.
    """
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    anchor = continuation == "anchor"
    overlap = continuation == "overlap_video"
    extend = continuation == "extend"
    use_extend_latent = bool(extend and extend_latent)
    has_fixed_audio = fixed_audio is not None

    with locked_job(bundle_dir):
        if reuse_cached:
            valid_entries, is_complete = validate_bundle_cache(
                bundle_dir, signature_hash, groups, job["seed"], job["width"], job["height"], interrupt,
                expected_fixed_soundtrack=has_fixed_audio,
            )
        else:
            valid_entries, is_complete = [], False

        if is_complete:
            manifest = read_manifest(bundle_dir)
            summary = {
                "phase": "done",
                "cache_hit": True,
                "peak_mib": max((int(e.get("peak_mib", 0)) for e in valid_entries), default=0),
                "min_free_mib": {},
                "group_stats": [
                    {k: v for k, v in e.items() if k != "sha256"} for e in valid_entries
                ],
                "groups": len(groups),
                "resumed": len(valid_entries),
                "audio_rate": int(manifest.get("soundtrack_rate") or 0),
                "manifest_path": str(bundle_dir / "manifest.json"),
            }
            return summary, resolve_bundle_source(bundle_dir / "manifest.json")

        soundtrack_name = None
        soundtrack_rate = 0
        soundtrack_channels = 0
        if has_fixed_audio:
            samples, rate = fixed_audio
            soundtrack_name = "soundtrack.pcm"
            soundtrack_rate = int(rate)
            soundtrack_channels = int(samples.shape[1] if samples.ndim == 2 else 1)
            pending_pcm = bundle_dir / "soundtrack.pcm.tmp"
            try:
                with pending_pcm.open("wb") as out_pcm:
                    write_pcm(out_pcm, samples, soundtrack_rate, 0, 0, job["frames"])
                pending_pcm.replace(bundle_dir / soundtrack_name)
            finally:
                pending_pcm.unlink(missing_ok=True)

        base_manifest = {
            "version": 2,
            "signature_hash": signature_hash,
            "status": "sampling",
            "video": None,
            "fps": FPS,
            "frames": job["frames"],
            "width": job["width"],
            "height": job["height"],
            "continuation": continuation,
            "sampler": job["sampler"],
            "fixed_soundtrack": has_fixed_audio,
            "soundtrack": soundtrack_name,
            "soundtrack_rate": soundtrack_rate,
            "soundtrack_channels": soundtrack_channels,
            **job.get("archive_info", {}),
        }

        entries = list(valid_entries)
        resumed = len(entries)
        continuation_files = {}

        # Rebuild continuation bridge artifact for the last resumed group if needed.
        if resumed > 0 and resumed < len(groups) and (anchor or overlap or extend):
            prev_idx = resumed - 1
            prev_latent = bundle_dir / f"latent-{prev_idx}.safetensors"
            next_offset = groups[resumed].start - groups[prev_idx].start
            if extend and use_extend_latent:
                ext_path = bundle_dir / f"extend-{prev_idx}.safetensors"
                if not ext_path.is_file():
                    _slice_extend_latent_file(prev_latent, ext_path, groups[prev_idx].plan.input_frames, next_offset)
                continuation_files[prev_idx] = ext_path
            elif (anchor or overlap) and decode_group_fn is not None:
                bridge_clip = directory / f"bridge-{prev_idx}.mp4"
                decode_group_fn(prev_latent, bridge_clip)
                if anchor:
                    anchor_png = directory / f"anchor-{prev_idx}.png"
                    extract_frame_png(bridge_clip, next_offset, anchor_png, interrupt)
                    continuation_files[prev_idx] = anchor_png
                else:
                    ov_frames = groups[prev_idx].plan.input_frames - next_offset
                    ov_arr = extract_frames_rgb(bridge_clip, next_offset, ov_frames, job["width"], job["height"], interrupt)
                    ov_npy = directory / f"overlap-{prev_idx}.npy"
                    np.save(ov_npy, ov_arr, allow_pickle=False)
                    continuation_files[prev_idx] = ov_npy

        write_manifest_atomic(bundle_dir, {**base_manifest, "groups": entries})

        for index in range(resumed, len(groups)):
            interrupt()
            group = groups[index]
            length = group.plan.input_frames
            end = group.offset + len(group.plan.windows)
            prompts = parts[group.offset:end] if len(groups) > 1 else parts
            settings = dict(
                job,
                frames=length,
                file_output=True,
                decode_off=True,
                save_audio_latent=not has_fixed_audio and job.get("audio_mode", "generate") != "none",
                skip=group.skip,
                seed=(job["seed"] + group.offset) % (1 << 64),
            )
            if (anchor or overlap or extend) and index + 1 < len(groups):
                next_offset = groups[index + 1].start - group.start
                if extend:
                    settings["extend_index"] = next_offset
                    settings["extend_latent"] = use_extend_latent
                    settings["extend_audio"] = bool(extend_audio_lock and extend_audio_aligned(groups[index + 1].skip))
            if index and anchor:
                settings["options"] = [*job["options"], f"first-frame={continuation_files[index - 1]}"]
            if index and overlap:
                settings["overlap_file"] = str(continuation_files[index - 1])
            if index and extend:
                lock_audio = bool(extend_audio_lock and extend_audio_aligned(group.skip))
                tail = ":tail" if use_extend_latent else ""
                settings["extend_option"] = (
                    f"extend={continuation_files[index - 1]}:{group.skip}{tail}" + ("" if lock_audio else ":no-audio")
                )
            with tempfile.TemporaryDirectory(dir=directory) as name:
                work = Path(name)
                result = render(index, work, settings, prompts)
                src_latent = work / "latent.safetensors"
                if not src_latent.is_file():
                    raise RuntimeError(f"Tela worker did not produce latent.safetensors for group {index + 1}.")
                vshape, has_audio_latent, _ = inspect_av_latent(src_latent)
                expected_shape = [24, latent_length(length), job["height"] // 16, job["width"] // 16]
                if vshape != expected_shape:
                    raise RuntimeError(f"Unexpected H3 latent shape {vshape} (expected {expected_shape}).")
                dst_latent = bundle_dir / f"latent-{index}.safetensors"
                pending_latent = dst_latent.with_suffix(".tmp")
                try:
                    shutil.move(src_latent, pending_latent)
                    pending_latent.replace(dst_latent)
                finally:
                    pending_latent.unlink(missing_ok=True)
                if extend and index + 1 < len(groups):
                    src_ext = work / "extend.safetensors"
                    dst_ext = bundle_dir / f"extend-{index}.safetensors"
                    if src_ext.is_file():
                        pending_ext = dst_ext.with_suffix(".tmp")
                        try:
                            shutil.move(src_ext, pending_ext)
                            pending_ext.replace(dst_ext)
                        finally:
                            pending_ext.unlink(missing_ok=True)
                    elif use_extend_latent:
                        next_offset = groups[index + 1].start - group.start
                        _slice_extend_latent_file(dst_latent, dst_ext, length, next_offset)
                    continuation_files[index] = dst_ext
                elif (anchor or overlap) and index + 1 < len(groups):
                    if decode_group_fn is None:
                        raise RuntimeError(f"Grouped {continuation} continuation requires a streaming decoder.")
                    next_offset = groups[index + 1].start - group.start
                    bridge_clip = directory / f"bridge-{index}.mp4"
                    decode_group_fn(dst_latent, bridge_clip)
                    if anchor:
                        anchor_png = directory / f"anchor-{index}.png"
                        extract_frame_png(bridge_clip, next_offset, anchor_png, interrupt)
                        continuation_files[index] = anchor_png
                    else:
                        ov_frames = length - next_offset
                        ov_arr = extract_frames_rgb(bridge_clip, next_offset, ov_frames, job["width"], job["height"], interrupt)
                        ov_npy = directory / f"overlap-{index}.npy"
                        np.save(ov_npy, ov_arr, allow_pickle=False)
                        continuation_files[index] = ov_npy
                entry = {
                    "file": dst_latent.name,
                    "sha256": digest(dst_latent),
                    "audio_latent": has_audio_latent,
                    "seed": str(settings["seed"]),
                    "window_offset": group.offset,
                    "windows": len(group.plan.windows),
                    "start_frame": group.start,
                    "frames": length,
                    "skip": group.skip,
                    "output_start": group.start + group.skip,
                    "output_end_exclusive": group.start + length,
                    "peak_mib": int(result.get("peak_mib", 0)),
                    "min_free_mib": result.get("min_free_mib", {}),
                }
                for key in ("worker_ms", "startup_ms", "open_ms", "retried", "stage_free_mib"):
                    if key in result:
                        entry[key] = result[key]
                entries.append(entry)
                write_manifest_atomic(bundle_dir, {**base_manifest, "groups": entries})

        # Clean up temporary extend bridge files once all groups have been sampled.
        for idx in range(len(groups)):
            (bundle_dir / f"extend-{idx}.safetensors").unlink(missing_ok=True)

        final_manifest = {**base_manifest, "status": "sampled", "groups": entries}
        write_manifest_atomic(bundle_dir, final_manifest)
        observed = [e["min_free_mib"] for e in entries[resumed:] if isinstance(e.get("min_free_mib"), dict)]
        free_min = {key: min(e[key] for e in observed if key in e) for key in ("ram", "vram")
                    if any(key in e for e in observed)}
        summary = {
            "phase": "done",
            "cache_hit": False,
            "peak_mib": max((int(e.get("peak_mib", 0)) for e in entries), default=0),
            "min_free_mib": free_min,
            "group_stats": [{k: v for k, v in e.items() if k != "sha256"} for e in entries],
            "groups": len(groups),
            "resumed": resumed,
            "audio_rate": soundtrack_rate,
            "manifest_path": str(bundle_dir / "manifest.json"),
        }
        return summary, resolve_bundle_source(bundle_dir / "manifest.json")


def archive_render(dest, video, groups, files, entries, job, continuation, interrupt):
    """Publish the base video and all native tensors together, before deleting recovery data."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    manifest = {"version": 1, "video": "base.mp4", "fps": FPS, "frames": job["frames"],
                "width": job["width"], "height": job["height"], "continuation": continuation,
                "sampler": job["sampler"], "groups": [], **job.get("archive_info", {})}
    with tempfile.TemporaryDirectory(prefix=".tela-", dir=dest.parent) as tmp:
        pending = Path(tmp) / "archive"
        pending.mkdir()
        for group, path, entry in zip(groups, files, entries, strict=True):
            interrupt()
            frames = group.plan.input_frames
            expected = [24, latent_length(frames), job["height"] // 16, job["width"] // 16]
            vshape, audio, _ = inspect_av_latent(path)
            if vshape != expected:
                raise RuntimeError(f"Unexpected H3 latent dimensions in {path.name}.")
            output = pending / path.name
            shutil.copyfile(path, output)
            manifest["groups"].append({
                "file": path.name, "sha256": digest(output), "audio_latent": audio,
                "seed": str(entry["seed"]), "window_offset": group.offset, "windows": len(group.plan.windows),
                "start_frame": group.start, "frames": frames, "skip": group.skip,
                "output_start": group.start + group.skip, "output_end_exclusive": group.start + frames,
            })
        interrupt()
        shutil.copyfile(video, pending / "base.mp4")
        (pending / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        interrupt()
        pending.rename(dest)


def render_groups(groups, job, parts, directory, target, render, interrupt, *, resume_root=None,
                  signature=None, generated_audio=False, fixed_audio=None, continuation="independent",
                  archive_dir=None, extend_audio_lock=None, extend_latent=False):
    """Render in fresh worker directories; keep only validated artifacts between groups."""
    anchor = continuation == "anchor"
    overlap = continuation == "overlap_video"
    extend = continuation == "extend"
    use_extend_latent = bool(extend and extend_latent)
    allow_extend_audio = generated_audio if extend_audio_lock is None else bool(extend_audio_lock)
    latent_index = 2 if generated_audio else 1
    with workspace(directory, resume_root, signature) as store:
        records = []
        for index in range(len(groups)):
            files = [store / f"clip-{index}.mp4"]
            if generated_audio:
                files.append(store / f"sound-{index}.pcm")
            if archive_dir:
                files.append(store / f"latent-{index}.safetensors")
            if (anchor or overlap or extend) and index + 1 < len(groups):
                name = (f"anchor-{index}.png" if anchor
                        else f"overlap-{index}.npy" if overlap
                        else f"extend-{index}.safetensors" if use_extend_latent
                        else f"extend-{index}.mkv")
                files.append(store / name)
            records.append(files)
        entries = restore(store, records, groups, job["seed"], interrupt)
        resumed = len(entries)
        if resume_root:
            checkpoint(store, entries)
        for index in range(resumed, len(groups)):
            interrupt()
            group = groups[index]
            length = group.plan.input_frames
            end = group.offset + len(group.plan.windows)
            prompts = parts[group.offset:end] if len(groups) > 1 else parts
            settings = dict(job, frames=length, file_output=True, skip=group.skip,
                            seed=(job["seed"] + group.offset) % (1 << 64))
            if (anchor or overlap or extend) and index + 1 < len(groups):
                next_offset = groups[index + 1].start - group.start
                if anchor:
                    settings["anchor_index"] = next_offset
                elif overlap:
                    settings["overlap_index"] = next_offset
                else:
                    settings["extend_index"] = next_offset
                    settings["extend_latent"] = use_extend_latent
                    settings["extend_audio"] = bool(allow_extend_audio and extend_audio_aligned(groups[index + 1].skip))
            if index and anchor:
                settings["options"] = [*job["options"], f"first-frame={records[index - 1][-1]}"]
            if index and overlap:
                settings["overlap_file"] = str(records[index - 1][-1])
            if index and extend:
                lock_audio = bool(allow_extend_audio and extend_audio_aligned(group.skip))
                tail = ":tail" if use_extend_latent else ""
                settings["extend_option"] = (
                    f"extend={records[index - 1][-1]}:{group.skip}{tail}" + ("" if lock_audio else ":no-audio")
                )
            with tempfile.TemporaryDirectory(dir=directory) as name:
                work = Path(name)
                result = render(index, work, settings, prompts)
                clip = work / "clip.mp4"
                verify(clip, length - group.skip, interrupt)
                rate = result["audio_rate"]
                sources = [clip]
                if generated_audio:
                    pcm = work / "sound.pcm"
                    audio = work / "audio.npy"
                    samples = np.load(audio, allow_pickle=False) if audio.exists() else np.empty((0, 2))
                    with pcm.open("wb") as output:
                        write_pcm(output, samples, rate, group.start, group.skip, length)
                    expected = round((group.start + length) * rate / FPS) - round((group.start + group.skip) * rate / FPS)
                    if pcm.stat().st_size != expected * 8:
                        raise RuntimeError("Incomplete group PCM audio.")
                    sources.append(pcm)
                if archive_dir:
                    sources.append(work / "latent.safetensors")
                if settings.get("anchor_index") is not None:
                    sources.append(work / "anchor.png")
                if settings.get("overlap_index") is not None:
                    sources.append(work / "overlap.npy")
                if settings.get("extend_index") is not None:
                    sources.append(work / ("extend.safetensors" if use_extend_latent else "extend.mkv"))
                for src, dst in zip(sources, records[index], strict=True):
                    # The persistent cache and ComfyUI temp may be on different volumes.
                    pending = dst.with_suffix(".tmp")
                    try:
                        shutil.move(src, pending)
                        pending.replace(dst)
                    finally:
                        pending.unlink(missing_ok=True)
                entry = {"rate": rate, "peak_mib": result["peak_mib"], "start": group.start,
                         "min_free_mib": result.get("min_free_mib", {}),
                         "frames": length, "skip": group.skip, "seed": settings["seed"]}
                for key in ("worker_ms", "startup_ms", "open_ms", "retried", "stage_free_mib"):
                    if key in result:
                        entry[key] = result[key]
                entries.append(entry)
                if resume_root:
                    entry["hashes"] = [digest(p) for p in records[index]]
                    checkpoint(store, entries)
        audio_info = None
        pcm = directory / "soundtrack.pcm"
        if fixed_audio is not None:
            samples, rate = fixed_audio
            with pcm.open("wb") as output:
                write_pcm(output, samples, rate, 0, 0, job["frames"])
            audio_info = pcm, rate, samples.shape[1]
        elif generated_audio:
            rate = entries[0]["rate"]
            if any(entry["rate"] != rate for entry in entries):
                raise RuntimeError("Tela changed the generated audio sample rate between groups.")
            with pcm.open("wb") as output:
                for files in records:
                    interrupt()
                    with files[1].open("rb") as source:
                        shutil.copyfileobj(source, output)
            audio_info = pcm, rate, 2
        assemble(store, [files[0] for files in records], target, job["frames"], audio_info, interrupt)
        if archive_dir:
            try:
                archive_render(archive_dir, target, groups, [row[latent_index] for row in records],
                               entries, job, continuation, interrupt)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
        if resume_root:
            # The final VIDEO lives outside this store. Keep only incomplete jobs.
            (store / "manifest.json").unlink()
            for files in records:
                for path in files:
                    path.unlink()
            (store / "segments.txt").unlink()
        observed = [e["min_free_mib"] for e in entries[resumed:] if e.get("min_free_mib")]
        free_min = {key: min(e[key] for e in observed) for key in ("ram", "vram")} if observed else {}
        return {"phase": "done", "peak_mib": max(e["peak_mib"] for e in entries), "min_free_mib": free_min,
                "group_stats": [{k: v for k, v in entry.items() if k != "hashes"} for entry in entries],
                "groups": len(groups), "resumed": resumed, "audio_rate": audio_info[1] if audio_info else 0}, audio_info


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Clear one interrupted Tela render without touching completed videos.")
    parser.add_argument("--clear-incomplete", type=Path, required=True, metavar="JOB_DIRECTORY")
    clear_incomplete(parser.parse_args().clear_incomplete)
