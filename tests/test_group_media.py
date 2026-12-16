"""Group-local routing, budget and recovery tests. No CUDA or model weights needed."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace, ModuleType
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

import sampling
import video_io


def plan():
    work = sampling.Workload(64, 32, 362, file_output=True)
    return sampling.plan_groups(work, sampling.layout(362, 90, 22), (24000, 32000), group_size=2)


class RoutingTests(unittest.TestCase):
    def test_scoped_remap_and_audio_clock(self):
        pics = [(None, "global", None)] + [(None, "local", i) for i in range(5)]
        guides = [(("video", 10, None, "audio"), i) for i in range(5)]
        parts = [f"<Picture 1> <Picture {i+2}> <Video {i+1}> <Audio {i+1}>" for i in range(5)]
        second = sampling.group_media(plan()[1], 362, parts, pics, guides, [], [], "first", "last",
                                      {(2, "local"): 141}, {0, 4}, {3}, "generate", None, None, "anchor")
        self.assertEqual(second.mode, "Hybrid")
        self.assertEqual(second.prompts, tuple(parts[:2]))
        self.assertEqual(second.pins, {(0, "local"): 5})
        self.assertEqual([p[2] for p in second.pictures], [None, 0, 1])
        self.assertEqual(second.prompt_refs, "s0,s2,g1")
        self.assertIsNone(second.first)
        self.assertIsNone(second.last)
        last = sampling.group_media(plan()[2], 362, parts, pics, guides, [], [], "first", "last",
                                    {}, set(), set(), "none", None, None, "independent")
        self.assertEqual(last.last, "last")
        self.assertEqual(last.prompts, (parts[0],))

    def test_forced_audio_lock_and_anchor_conflict(self):
        groups = plan()
        modes = [sampling.group_audio_mode("forced", "6s-8s", g.start, g.plan.input_frames) for g in groups]
        self.assertEqual(modes, ["forced:6000ms-6583ms", "forced:333ms-2333ms", "generate"])
        with self.assertRaisesRegex(ValueError, "conflicts"):
            sampling.group_media(groups[1], 362, ["p"] * 5, [(None, "pin", 2)], [], [], [], None, None,
                                 {(2, "pin"): 136}, set(), set(), "none", None, None, "anchor")
        with self.assertRaisesRegex(ValueError, "mask"):
            sampling.group_media(groups[1], 362, ["p"] * 5, [], [], ["wave"], [3], None, None,
                                 {}, set(), set(), "generate", None, None, "independent")

    def test_disk_requirements_are_summed_on_same_volume(self):
        with tempfile.TemporaryDirectory() as root, patch("video_io.shutil.disk_usage") as usage:
            usage.return_value.free = 99
            requirements = [("temp", Path(root), 50), ("output", Path(root) / "new", 50)]
            with self.assertRaisesRegex(RuntimeError, "temp, output"):
                video_io.check_volumes(requirements)
            usage.return_value.free = 100
            self.assertEqual(video_io.check_volumes(requirements)[0]["needed"], 100)

    def test_cleanup_is_scoped_to_an_inactive_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "__tela" / "jobs"
            with video_io.workspace(root, root, ["test"]) as job:
                (job / "clip-1.mp4").touch()
                (job / "other.mp4").touch()
                with self.assertRaises(RuntimeError):
                    video_io.clear_incomplete(job)
            video_io.clear_incomplete(job)
            self.assertFalse((job / "clip-1.mp4").exists())
            self.assertTrue((job / "other.mp4").exists())
            with self.assertRaises(ValueError):
                video_io.clear_incomplete(root)

    def test_group_workspace_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with video_io.workspace(root, root, ["same"]):
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    with video_io.workspace(root, root, ["same"]):
                        self.fail("unexpected concurrent writer")


@unittest.skipUnless(importlib.util.find_spec("comfy_api"), "Requires ComfyUI on PYTHONPATH")
class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch
        from comfy_api.latest import InputImpl
        import runtime

        cls.torch, cls.inputs = torch, InputImpl
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("test_tela.backend", root / "backend.py")
        cls.backend = importlib.util.module_from_spec(spec)
        mocked = {"test_tela": ModuleType("test_tela"), "test_tela.runtime": runtime,
                  "test_tela.sampling": sampling, "test_tela.video_io": video_io, "comfy": MagicMock()}
        with patch.dict(sys.modules, mocked):
            spec.loader.exec_module(cls.backend)
        cls.backend.system_memory.virtual_memory_available.return_value = 32000 * sampling.MIB

    def test_reference_sizes_reach_native_picture(self):
        import native_worker
        picture = self.torch.zeros((32, 64, 3))
        with tempfile.TemporaryDirectory() as tmp:
            for mode, expected in (("auto", 0.0), ("match", 1.5), ("max", 32 * 64 / sampling.MIB)):
                pics, guides, audios, _ = self.backend.write_media(
                    Path(tmp), 90, "Ref2VA", [(picture, "global", None), (picture, "local", 2)],
                    [], [], None, None, mode, 1.5)
                inputs, keep = native_worker._inputs(dict(width=1536, height=1024, frames=90, prompt="", seed=1,
                                                         pictures=pics, guides=guides, audio_refs=audios), np)
                self.assertEqual(inputs.sheet_count, 2)
                self.assertEqual([inputs.sheets[i].megapixels for i in range(2)], [expected] * 2)
                self.assertEqual([inputs.sheets[i].window_mask for i in range(2)], [0, 4])
                del inputs, keep

    @unittest.skipUnless(video_io.shutil.which("ffmpeg"), "Needs FFmpeg")
    def test_relay_file_trim_retains_source_clock(self):
        import native_worker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.mp4"
            rgb = np.zeros((36, 32, 64, 3), dtype=np.uint8)
            rgb[:, :, 32:] = np.arange(36)[:, None, None, None] * 6
            video_io.encode_rgb(source, rgb)
            video = self.inputs.VideoFromFile(str(source)).as_trimmed(0.5, 0.667).as_cropped(32, 0, 32, 32)
            with patch.object(self.inputs.VideoFromFile, "save_to", side_effect=AssertionError("re-encoded")):
                job = self.backend.relay_source(video, root)
            self.assertEqual((job["frames"], job["fps"], job["width"]), (16, "24", 32))
            job["chunk_frames"] = 6
            values = [int(frame.mean()) for batch, skip in native_worker._relay_chunks(job, np)
                      for frame in batch[skip:]]
            np.testing.assert_allclose(values, np.arange(12, 28) * 6, atol=4)

    def test_relay_model_selection(self):
        b = self.backend
        model = "sub/relayvsr_x4_lightx2v_int8_convrot.safetensors"
        vae = "relayvsr_flash_vae_x4_fp32.safetensors"
        files = {"diffusion_models": [model], "vae": [vae]}
        with patch.object(b.folder_paths, "get_filename_list", side_effect=lambda cat: files.get(cat, [])), \
                patch.object(b.folder_paths, "get_full_path_or_raise", side_effect=lambda cat, file: file):
            self.assertEqual(b.relay_path("auto", "x4"), Path(model).absolute())
            self.assertEqual(b.relay_path("auto", "x4", vae=True), Path(vae).absolute())
            with self.assertRaisesRegex(ValueError, "does not match"):
                b.relay_path(model, "x2")
            with self.assertRaisesRegex(ValueError, "Flash VAE"):
                b.relay_path("auto", "x2", vae=True)
            with self.assertRaises(ValueError):
                b.relay_path("../model.safetensors", "x4")

    def test_native_rgb_to_jpeg(self):
        import base64
        from io import BytesIO
        from PIL import Image

        frames = np.full((2, 128, 256, 3), (220, 10, 50), dtype=np.uint8)
        snapshot = self.backend.PreviewEncoder(max_resolution=128).encode(frames)
        self.assertEqual(snapshot["decoder"], "taeh3")
        self.assertEqual(len(snapshot["frames"]), 2)
        with Image.open(BytesIO(base64.b64decode(snapshot["frames"][0].split(",")[1]))) as image:
            self.assertEqual(image.size, (128, 64))
            self.assertEqual(image.format, "JPEG")
            self.assertGreater(image.getpixel((0, 0))[0], 200)

    def test_native_low_step_warning_is_forwarded_once(self):
        b = self.backend
        message = ("running 6 steps on 基础.safetensors with no LoRA can produce under-denoised video "
                   "and quiet audio; pair with a turbo/distilled LoRA (or --dwd-adapter / FastH3-Omni), "
                   "or raise --steps to 20-30 with --cfg.")
        skipped = "portrait.safetensors: loaded 2 adapter(s); skipped 3 unmatched/incompatible tensor(s) (1.0% of params, e.g. adaln)"
        for label, log, sampling in (
            ("partial LoRA", f"{skipped}\n{skipped}\n", True),
            ("base", f"[warn] {message}\n[warn] {message}\n", True),
            ("custom sigmas", f"[warn] {message}\n", False),
            ("turbo", "running 6 steps on turbo.safetensors\n", True),
            ("LoRA", "loaded LoRA at strength 1.0\n", True),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                events = []

                def launch(*args, stdout, **kwargs):
                    stdout.write(log.encode())
                    stdout.flush()
                    sample = '{"phase":"sample","total":6}\n' if sampling else ""
                    (root / "events.ndjson").write_text(sample + '{"phase":"done","timings_match":true}\n')
                    return MagicMock(returncode=0)

                with patch.object(b.subprocess, "Popen", side_effect=launch), patch.object(b, "_stop"):
                    b.run_worker(root, MagicMock(), {"preview_frames": 0}, None, events.append)
                warnings = [e["message"] for e in events if e["phase"] == "warning"]
                self.assertEqual(warnings, [item for item in (message, skipped) if item in log])

    def test_error_classifier(self):
        classify = self.backend.memory_failure
        self.assertEqual(classify("RuntimeError: GPU 0 (NVIDIA GPU) out of memory: 1 GiB free"), "VRAM")
        self.assertEqual(classify("numpy._core._exceptions._ArrayMemoryError: Unable to allocate"), "RAM")
        for log in ("std::bad_alloc", "out of memory", "No space left on device", "FFmpeg: CUDA out of memory"):
            self.assertIsNone(classify(log))

    def test_retry_is_bounded_and_preserves_requested_timeline(self):
        b = self.backend
        settings = dict(frames=158, seed=10, device=0, preview_frames=8,
                        options=["vram-budget=8000mb", "ram-budget=12000mb", "window-frames=90", "preview=/taeh3.safetensors"])
        failure = b.WorkerMemoryError("VRAM", "test")
        for second in (failure, {"completed": 5}):
            with tempfile.TemporaryDirectory() as root, patch.object(b, "run_worker", side_effect=[failure, second]) as run, \
                    patch.object(b, "doctor", return_value={"vram_mib": 12000, "ram_mib": 24000}):
                args = (Path(root), None, settings, plan()[0].plan, MagicMock())
                if second is failure:
                    with self.assertRaises(b.WorkerMemoryError):
                        b.run_group(*args, retry=True, reserve=(512, 2048))
                else:
                    self.assertEqual(b.run_group(*args, retry=True, reserve=(512, 2048))["retried"], "VRAM")
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args.args[2], dict(settings, preview_frames=0,
                                 options=["vram-budget=7488mb", "ram-budget=12000mb", "window-frames=90", "preview=off"]))

    def test_archive_uses_only_successful_retry(self):
        b = self.backend

        def worker(folder, *args, **kwargs):
            if folder.name != "retry":
                (folder / "latent.safetensors").write_bytes(b"partial")
                raise b.WorkerMemoryError("VRAM", "test")
            (folder / "latent.safetensors").write_bytes(b"complete")
            return {"completed": 5}

        settings = dict(device=0, preview_frames=8, options=["vram-budget=8000mb"], archive_latents=True)
        with tempfile.TemporaryDirectory() as tmp, patch.object(b, "run_worker", side_effect=worker), \
                patch.object(b, "doctor", return_value={"vram_mib": 12000, "ram_mib": 24000}):
            b.run_group(Path(tmp), None, settings, plan()[0].plan, MagicMock(), retry=True, reserve=(512, 2048))
            self.assertEqual((Path(tmp) / "latent.safetensors").read_bytes(), b"complete")

    def test_forced_audio_slice_and_digest(self):
        b = self.backend
        wave = self.torch.arange(480000, dtype=self.torch.float32).reshape(1, 1, -1)
        group = plan()[1]
        track = b.slice_audio((wave, 32000), group.start, group.plan.input_frames)
        self.assertEqual(track[0][0, 0, 0].item(), round(136 * 32000 / 24))
        self.assertNotEqual(b.media_digest(track), b.media_digest((wave, 32000)))

    def test_memory_recovery_is_disabled_for_unrelated_errors(self):
        b = self.backend
        with patch.object(b, "run_worker", side_effect=RuntimeError("disk full")) as run:
            with self.assertRaisesRegex(RuntimeError, "disk full"):
                b.run_group(None, None, {}, None, None, retry=True, reserve=(0, 0))
            self.assertEqual(run.call_count, 1)

    def test_file_guide_reads_only_group_range(self):
        if not video_io.shutil.which("ffmpeg"):
            self.skipTest("Needs FFmpeg")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "reference.mp4"
            rgb = np.empty((362, 32, 64, 3), dtype="uint8")
            rgb[:] = (np.arange(362) % 200 + 20)[:, None, None, None]
            video_io.encode_rgb(path, rgb)
            b = self.backend
            video = self.inputs.VideoFromFile(str(path))
            guide = b.prepare_guide(video, None, 362, None, True)
            self.assertIsInstance(guide[0], b.FileGuide)
            media = SimpleNamespace(guides=[(guide, None)], audios=[], audio_mode="none")
            guides, _ = b.group_inputs(media, plan()[1], 362)
            _, files, _, _ = b.write_media(Path(root), 158, "Ref2VA", [], guides, [], None, None)
            mapped = np.load(files[0]["file"])
            np.testing.assert_allclose(mapped[:, 0, 0], rgb[136:294, 0, 0], atol=2)
