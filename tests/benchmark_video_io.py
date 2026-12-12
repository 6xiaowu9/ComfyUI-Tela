"""CPU-only output-path regression bench. Run from repository root with ComfyUI's Python."""

import ctypes
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import native_worker
import sampling
import video_io

WIDTH, HEIGHT = 640, 352


def synthetic_worker(directory, length, skip):
    # Touch every page. No checkpoint, CUDA allocation or VAE is simulated.
    rgb = np.empty((length, HEIGHT, WIDTH, 3), dtype=np.uint8)
    rgb[:] = (np.arange(length) % 220)[:, None, None, None]
    latent = np.zeros((24, sampling.latent_length(length), HEIGHT // 16, WIDTH // 16), dtype=np.float32)
    result = native_worker.Outputs(width=WIDTH, height=HEIGHT, frame_count=length,
                                   frames=rgb.ctypes.data_as(native_worker.RGB),
                                   latent=latent.ctypes.data_as(native_worker.PCM), latent_floats=latent.size)
    job = dict(width=WIDTH, height=HEIGHT, frames=length, skip=skip, file_output=True, return_latent=False)
    native_worker._write_outputs(directory, job, result, np)


def measure(count):
    length = sampling.total_frames_for_windows(count, 90, 22, grouped=True)
    groups = sampling.plan_groups(sampling.Workload(WIDTH, HEIGHT, length, file_output=True),
                                  sampling.layout(length, 90, 22), (24000, 32000), group_size=6)
    root = psutil.Process()
    peak = 0
    stop = threading.Event()

    def observe():
        nonlocal peak
        while not stop.is_set():
            rss = root.memory_info().rss
            for process in root.children(recursive=True):
                try:
                    rss += process.memory_info().rss
                except psutil.NoSuchProcess:
                    pass
            peak = max(peak, rss)
            stop.wait(0.05)

    def render(index, workdir, job, prompts):
        subprocess.run([sys.executable, __file__, str(workdir), str(job["frames"]), str(job["skip"])], check=True)
        return {"audio_rate": 32000, "peak_mib": 0}

    root.children()  # Check process-monitoring permission before starting.
    monitor = threading.Thread(target=observe)
    start = time.monotonic()
    monitor.start()
    try:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            video_io.render_groups(groups, {"seed": 42, "frames": length, "options": []}, ["test"] * count,
                                   directory, directory / "assembled.mp4", render, lambda: None)
    finally:
        stop.set()
        monitor.join()
    print(f"{count} windows / {length} frames / {len(groups)} groups: {peak / 2**20:.1f} MiB RSS, "
          f"{time.monotonic() - start:.1f}s", flush=True)
    return peak


if __name__ == "__main__":
    if len(sys.argv) == 4:
        synthetic_worker(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]))
    else:
        video_io.check_tools()
        measure(6)
        for n in range(3):
            baseline = measure(12)
            peaks = [measure(24), measure(60)]
            if max(peaks) > baseline * 1.10:
                raise SystemExit("RSS increased by over 10% compared with 12 windows")
