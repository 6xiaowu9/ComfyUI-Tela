"""Bounded RGB encoding and file-only assembly shared by the worker and host."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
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


def archive_render(dest, video, groups, files, entries, job, continuation, interrupt):
    """Publish the base video and all native tensors together, before deleting recovery data."""
    from safetensors import safe_open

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
            with safe_open(str(path), framework="np") as tensors:
                if tensors.get_slice("video").get_shape() != expected:
                    raise RuntimeError(f"Unexpected H3 latent dimensions in {path.name}.")
                audio = "audio" in tensors.keys()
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
