import ctypes
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

import native_worker
import sampling
import video_io


def grouped(count, size, width=64, height=32, **settings):
    frames = sampling.total_frames_for_windows(count, 90, 22, grouped=True)
    work = sampling.Workload(width, height, frames, file_output=True)
    return sampling.plan_groups(work, sampling.layout(frames, 90, 22), (32000, 64000),
                                group_size=size, manual_frames=90, overlap=22, **settings)


class PlannerTests(unittest.TestCase):
    def test_native_decode_reserve_and_live_headroom(self):
        for total, expected in [(0, 0), (1024, 256), (3072, 512), (16384, 2048),
                                (32676, 4085), (65536, 4096)]:
            self.assertEqual(sampling.host_reserve_mib(total), expected)
        work = sampling.Workload(928, 1664, 260, file_output=True)
        reserve = sampling.host_reserve_mib(32676)
        with self.assertRaisesRegex(ValueError, "4085 MiB reserved"):
            sampling.plan_windows(work, 1, (32000, 4720), ram_reserve=reserve)
        plan = sampling.plan_windows(work, 1, (32000, 16000), ram_reserve=reserve)
        self.assertEqual(plan.decode_rgb_mib, 1149)
        plan.check_decode_ram(5234, "sample")
        with self.assertRaisesRegex(RuntimeError, "Short by 514 MiB"):
            plan.check_decode_ram(4720, "sample")

    def test_global_grid_and_tail(self):
        for count in (24, 25, 60):
            groups = grouped(count, 6)
            covered = 0
            for g in groups:
                self.assertEqual(g.start + g.skip, covered)
                covered = g.start + g.plan.input_frames
                self.assertLessEqual(g.plan.input_frames, 430)
            self.assertEqual(covered, 90 + (count - 1) * 68)
        with self.assertRaisesRegex(ValueError, "maximum"):
            sampling.total_frames_for_windows(60, 90, 22)
        self.assertEqual([len(g.plan.windows) for g in grouped(60, 0)], [52, 8])

    def test_budget_changes_group_size_not_window_length(self):
        cap = grouped(6, 6, 1600, 960)[0].plan.ram_mib
        groups = grouped(24, 0, 1600, 960, ram_limit=cap)
        self.assertEqual([g.plan.input_frames for g in groups], [430] * 4)
        self.assertTrue(all(g.plan.host_cap_mib == cap for g in groups))
        with self.assertRaisesRegex(ValueError, "RAM"):
            grouped(6, 0, ram_limit=1)
        with self.assertRaisesRegex(ValueError, "VRAM"):
            grouped(6, 0, vram_limit=1)
        images = sampling.Workload(1600, 960, 1654)
        video = sampling.Workload(1600, 960, 1654, file_output=True)
        self.assertGreater(images.estimate(90, True)[1], video.estimate(90, True)[1])

    def test_worker_skips_full_arrays(self):
        frames = np.zeros((22, 32, 64, 3), dtype=np.uint8)
        latent = np.zeros((24, 7, 2, 4), dtype=np.float32)
        output = native_worker.Outputs(width=64, height=32, frame_count=22,
                                      frames=frames.ctypes.data_as(native_worker.RGB),
                                      latent=latent.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                                      latent_floats=latent.size)
        job = dict(width=64, height=32, frames=22, file_output=True, skip=3, return_latent=False)
        with tempfile.TemporaryDirectory() as tmp, patch("video_io.encode_rgb") as encode:
            directory = Path(tmp)
            native_worker._write_outputs(directory, job, output, np)
            self.assertEqual(list(directory.iterdir()), [])
            view = encode.call_args.args[1]
            self.assertEqual(len(view), 19)
            self.assertTrue(np.shares_memory(view, frames))
            native_worker._write_outputs(directory, dict(job, return_latent=True), output, np)
            np.testing.assert_array_equal(np.load(directory / "latent.npy"), latent)

    def test_archived_tensors_match_tela_av_format(self):
        from safetensors import safe_open
        video = np.arange(24 * 7 * 2 * 4, dtype=np.float32).reshape(24, 7, 2, 4)
        sound = np.arange(32 * 2 * 40, dtype=np.float32).reshape(32, 2, 40)

        def get_audio(engine, pointer, count, dims, ndim):
            ctypes.cast(pointer, ctypes.POINTER(native_worker.PCM))[0] = sound.ctypes.data_as(native_worker.PCM)
            ctypes.cast(count, ctypes.POINTER(ctypes.c_size_t))[0] = sound.size
            dims[:3] = sound.shape
            ctypes.cast(ndim, ctypes.POINTER(ctypes.c_int))[0] = 3
            return 0

        api = Mock(get_audio_latent=get_audio)
        audio = native_worker._audio_latent(api, None, np)
        self.assertTrue(np.shares_memory(sound, audio))
        self.assertIsNone(native_worker._audio_latent(Mock(get_audio_latent=None), None, np))
        frames = np.zeros((22, 32, 64, 3), dtype=np.uint8)
        out = native_worker.Outputs(width=64, height=32, frame_count=22,
                                    frames=frames.ctypes.data_as(native_worker.RGB),
                                    latent=video.ctypes.data_as(native_worker.PCM), latent_floats=video.size)
        job = dict(width=64, height=32, frames=22, file_output=True, skip=5, return_latent=False, archive_latents=True)
        with tempfile.TemporaryDirectory() as tmp, patch("video_io.encode_rgb"):
            directory = Path(tmp)
            native_worker._write_outputs(directory, job, out, np, audio)
            self.assertFalse((directory / "latent.npy").exists())
            with safe_open(str(directory / "latent.safetensors"), framework="np") as f:
                self.assertEqual(f.metadata(), {"family": "h3", "format": "tela_av_latent_v1"})
                np.testing.assert_array_equal(f.get_tensor("video"), video)
                np.testing.assert_array_equal(f.get_tensor("audio"), sound)

    def test_global_pcm_rounding(self):
        rate = 32000
        with tempfile.TemporaryFile() as f:
            for g in grouped(25, 6):
                source = np.arange(600000, dtype=np.float32)[:, None] + round(g.start * rate / 24)
                video_io.write_pcm(f, source, rate, g.start, g.skip, g.plan.input_frames)
            f.seek(0)
            np.testing.assert_array_equal(np.fromfile(f, "<f4"), np.arange(round(1722 * rate / 24)))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
class FileRenderTests(unittest.TestCase):
    def setUp(self):
        try:
            video_io.check_tools()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "out.mp4"
        self.groups = grouped(5, 2)
        self.calls = []
        self.job = {"seed": 3, "frames": 362, "options": []}

    def render(self, index, directory, job, prompts):
        self.calls.append(index)
        g = self.groups[index]
        self.assertEqual(prompts, list(range(5))[g.offset:g.offset + 2])
        self.assertEqual(job["seed"], 3 + g.offset)
        if index and job["options"]:
            anchor = Path(job["options"][-1].split("=", 1)[1])
            self.assertEqual(int(anchor.read_text()), g.start)
        if "anchor_index" in job:
            (directory / "anchor.png").write_text(str(g.start + job["anchor_index"]))
        values = np.arange(g.start + job["skip"], g.start + job["frames"]) % 200 + 20
        frames = np.empty((len(values), 32, 64, 3), dtype=np.uint8)
        frames[:] = values[:, None, None, None]
        video_io.encode_rgb(directory / "clip.mp4", frames)
        np.save(directory / "audio.npy", np.zeros((220000, 2), dtype=np.float32))
        return {"audio_rate": 32000, "peak_mib": 1}

    def run_job(self, render, **kwargs):
        return video_io.render_groups(self.groups, self.job, list(range(5)), self.root, self.target,
                                      render, lambda: None, **kwargs)

    def test_resume_and_frame_order(self):
        def fail(index, *args):
            if index == 2:
                raise RuntimeError("interrupted")
            return self.render(index, *args)

        opts = dict(generated_audio=True, continuation="anchor", resume_root=self.root / "cache", signature=["a"])
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.run_job(fail, **opts)
        self.assertFalse(self.target.exists())
        self.calls.clear()
        result, audio = self.run_job(self.render, **opts)
        self.assertEqual(self.calls, [2])
        self.assertEqual(result["resumed"], 2)
        self.assertEqual(audio[0].stat().st_size, round(362 * 32000 / 24) * 8)
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(self.target),
                                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 32, 64, 3)
        np.testing.assert_allclose(frames[:, 0, 0, 0], np.arange(362) % 200 + 20, atol=2)
        self.assertFalse(list(self.root.rglob("manifest.json")))

    def test_archive_failure_resume_and_overlap_index(self):
        from safetensors.numpy import save_file, load_file
        self.job.update(archive_latents=True, sampler="euler", width=64, height=32)
        dest = self.root / "archives" / "test"
        cache = self.root / "cache"
        opts = dict(generated_audio=True, continuation="anchor", resume_root=cache,
                    signature=["archive"], archive_dir=dest)

        def render(index, directory, job, prompts):
            self.assertTrue(job["archive_latents"])
            shape = (24, sampling.latent_length(job["frames"]), 2, 4)
            save_file({"video": np.full(shape, index, dtype=np.float32)}, str(directory / "latent.safetensors"))
            return self.render(index, directory, job, prompts)

        with patch("video_io.shutil.copyfile", side_effect=OSError("archive volume full")):
            with self.assertRaisesRegex(OSError, "archive volume"):
                self.run_job(render, **opts)
        self.assertFalse(dest.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(len(list(cache.rglob("*.safetensors"))), 3)
        next(cache.rglob("latent-1.safetensors")).write_bytes(b"corrupted")
        self.calls.clear()
        result, audio = self.run_job(render, **opts)
        self.assertEqual(self.calls, [1, 2])
        self.assertEqual(result["resumed"], 1)
        self.assertFalse(list(cache.rglob("*.safetensors")))
        manifest = json.loads((dest / "manifest.json").read_text())
        self.assertEqual(video_io.digest(dest / manifest["video"]), video_io.digest(self.target))
        start = 0
        for i, (record, group) in enumerate(zip(manifest["groups"], self.groups, strict=True)):
            self.assertEqual(record["output_start"], start)
            self.assertEqual(record["start_frame"] + record["skip"], start)
            self.assertEqual(record["skip"], 22 if i else 0)
            self.assertEqual(int(record["seed"]), 3 + group.offset)
            path = dest / record["file"]
            self.assertEqual(video_io.digest(path), record["sha256"])
            latent = load_file(str(path))["video"]
            self.assertTrue((latent == i).all())
            self.assertEqual(sampling.frame_length(latent.shape[1]), group.plan.input_frames)
            start = record["output_end_exclusive"]
        self.assertEqual(start, manifest["frames"])

    def test_repair_corrupt_clip_and_mux_fixed_track(self):
        opts = dict(resume_root=self.root / "cache", signature=["b"],
                    fixed_audio=(np.ones((40, 1), dtype=np.float32), 44100))
        with patch("video_io.assemble", side_effect=RuntimeError("mux failed")):
            with self.assertRaisesRegex(RuntimeError, "mux failed"):
                self.run_job(self.render, **opts)
        next(self.root.rglob("clip-1.mp4")).write_bytes(b"broken")
        self.calls.clear()
        result, audio = self.run_job(self.render, **opts)
        self.assertEqual(result["resumed"], 1)
        self.assertEqual(self.calls, [1, 2])
        pcm = np.fromfile(audio[0], "<f4")
        self.assertEqual(len(pcm), round(362 * 44100 / 24))
        self.assertEqual(pcm.sum(), 40)

    def test_overlap_guide_is_the_next_groups_prefix(self):
        def render(index, directory, job, prompts):
            if index:
                overlap = np.load(job["overlap_file"])
                np.testing.assert_array_equal(overlap, np.arange(self.groups[index].start,
                                                               self.groups[index].start + job["skip"]))
            if "overlap_index" in job:
                values = self.groups[index].start + np.arange(job["overlap_index"], job["frames"])
                np.save(directory / "overlap.npy", values)
            return self.render(index, directory, job, prompts)

        self.run_job(render, continuation="overlap_video")

    def test_more_than_one_native_render_limit(self):
        groups = grouped(60, 6)
        self.groups = groups
        self.job["frames"] = 4102

        def render(index, directory, job, prompts):
            self.assertEqual(prompts, list(range(index * 6, index * 6 + 6)))
            frames = np.zeros((job["frames"] - job["skip"], 32, 64, 3), dtype=np.uint8)
            video_io.encode_rgb(directory / "clip.mp4", frames)
            return {"audio_rate": 32000, "peak_mib": 100}

        result, _ = video_io.render_groups(groups, self.job, list(range(60)), self.root, self.target,
                                            render, lambda: None)
        self.assertEqual(result["groups"], 10)
        info = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                        "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(self.target)])
        times = np.array([float(t) for t in info.splitlines()])
        np.testing.assert_allclose(times, np.arange(4102) / 24, atol=0.00005, rtol=0)

    def test_rgb_output_is_limited_bt709(self):
        video_io.encode_rgb(self.target, np.zeros((5, 32, 64, 3), dtype=np.uint8))
        info = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
            "stream=color_range,color_space,color_transfer,color_primaries", "-of", "json", str(self.target)
        ]))
        self.assertEqual(info["streams"][0], dict(color_range="tv", color_space="bt709",
                                                  color_transfer="bt709", color_primaries="bt709"))

    def test_cancellation_keeps_no_partial_video(self):
        video_io.encode_rgb(self.root / "clip.mp4", np.zeros((5, 32, 64, 3), dtype=np.uint8))

        def cancel():
            raise InterruptedError("cancelled")

        with self.assertRaises(InterruptedError):
            video_io.assemble(self.root, [self.root / "clip.mp4"], self.target, 5, None, cancel)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.root.glob("*.partial.mp4")))

    @unittest.skipUnless(importlib.util.find_spec("comfy_api"), "Requires ComfyUI on PYTHONPATH")
    def test_comfy_file_round_trip_without_image_expansion(self):
        from comfy_api.latest import InputImpl, Types

        self.run_job(self.render, generated_audio=True)
        saved = self.root / "saved.mp4"
        with patch.object(InputImpl.VideoFromFile, "get_components", side_effect=AssertionError("expanded")):
            video = InputImpl.VideoFromFile(str(self.target))
            video.save_to(str(saved), format=Types.VideoContainer.MP4, codec=Types.VideoCodec.AUTO)
            self.assertEqual(InputImpl.VideoFromFile(str(saved)).get_frame_count(), self.job["frames"])
        audio = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
                                         "-show_entries", "stream=duration", "-of", "csv=p=0", str(saved)])
        self.assertLess(abs(float(audio) - self.job["frames"] / 24), 1 / 24)

    def test_no_audio(self):
        _, audio = self.run_job(self.render)
        self.assertIsNone(audio)
        self.assertTrue(self.target.exists())
