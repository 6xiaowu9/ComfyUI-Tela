import ctypes as c
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import checkpoint
import native_worker
import sampling
import video_io


def _write_raw_safetensors(path, tensors, metadata=None):
    header = {}
    if metadata:
        header["__metadata__"] = metadata
    payload = bytearray()
    for name, dtype, shape, raw in tensors:
        start = len(payload)
        payload.extend(raw)
        header[name] = {"dtype": dtype, "shape": list(shape), "data_offsets": [start, len(payload)]}
    encoded = json.dumps(header, separators=(",", ":")).encode("utf-8")
    encoded += b" " * (-len(encoded) % 8)
    with path.open("wb") as stream:
        stream.write(struct.pack("<Q", len(encoded)))
        stream.write(encoded)
        stream.write(payload)


class Tela0521Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_unpruned_adaln_detection(self):
        pruned = self.root / "pruned.safetensors"
        _write_raw_safetensors(pruned, [
            ("model.diffusion_model.adaln_t_table", "F32", [1], b"\x00" * 4),
            ("model.diffusion_model.time_embedder.proj_in.weight", "F32", [1], b"\x00" * 4),
        ])
        self.assertFalse(checkpoint.inspect(pruned)["unpruned_adaln"])

        unpruned_prefixed = self.root / "unpruned_prefixed.safetensors"
        _write_raw_safetensors(unpruned_prefixed, [
            ("model.diffusion_model.time_embedder.proj_in.weight", "F32", [1], b"\x00" * 4),
        ])
        self.assertTrue(checkpoint.inspect(unpruned_prefixed)["unpruned_adaln"])

        unpruned_bare = self.root / "unpruned_bare.safetensors"
        _write_raw_safetensors(unpruned_bare, [
            ("time_embedder.proj_in.weight", "F32", [1], b"\x00" * 4),
        ])
        self.assertTrue(checkpoint.inspect(unpruned_bare)["unpruned_adaln"])

    def test_guidance_and_slg_builder(self):
        default = sampling.build_guidance_options()
        self.assertIsNone(default["guidance"])
        self.assertIsNone(default["slg"])
        self.assertFalse(default["needs_cfg"])
        self.assertFalse(default["has_slg"])

        apg = sampling.build_guidance_options(
            cfg_mode="apg", apg_eta=0.5, apg_norm_threshold=4.0, apg_momentum=-0.25,
            tcfg=True, cfg_norm_strength=0.8, cfg_norm_stage="post",
            slg_blocks="7, 8..10", slg_scale=2.0, slg_start=0.05, slg_end=0.35, slg_rescale=0.0,
        )
        self.assertEqual(apg["guidance"], "apg:0.5:4:-0.25,tcfg,norm=0.8:post")
        self.assertEqual(apg["slg"], "7,8..10:scale=2:range=0.05..0.35")
        self.assertTrue(apg["needs_cfg"])
        self.assertTrue(apg["has_slg"])

        slg_only = sampling.build_guidance_options(slg_blocks="12")
        self.assertIsNone(slg_only["guidance"])
        self.assertFalse(slg_only["needs_cfg"])
        self.assertEqual(slg_only["slg"], "12:scale=3:range=0.01..0.15")

        for bad in (
            {"cfg_mode": "unknown"},
            {"cfg_norm_stage": "mid"},
            {"apg_norm_threshold": -1.0},
            {"cfg_norm_strength": -0.1},
            {"slg_blocks": "50"},
            {"slg_blocks": "10..7"},
            {"slg_blocks": "abc"},
            {"slg_blocks": "7,"},
            {"slg_blocks": "7", "slg_start": 0.6, "slg_end": 0.4},
            {"slg_blocks": "7", "slg_rescale": 1.5},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sampling.build_guidance_options(**bad)

    def test_media_tool_env_override(self):
        fake_bin = self.root / "custom-ffmpeg"
        fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        fake_bin.chmod(0o755)
        with patch.dict(os.environ, {"TELA_FFMPEG": str(fake_bin)}):
            self.assertEqual(video_io.media_tool("ffmpeg"), str(fake_bin))

        with patch.dict(os.environ, {"TELA_FFMPEG": str(self.root / "missing-ffmpeg")}):
            with self.assertRaisesRegex(RuntimeError, "TELA_FFMPEG"):
                video_io.media_tool("ffmpeg")

    def test_native_worker_dub_outputs_without_frames(self):
        pcm = np.zeros((3200, 2), dtype=np.float32)
        pcm[:, 0] = 0.25
        pcm[:, 1] = -0.25
        out = native_worker.Outputs(
            frames=None, frame_count=22, width=320, height=192,
            audio=pcm.ctypes.data_as(native_worker.PCM),
            audio_samples=len(pcm), audio_rate=32000,
        )
        rate, w, h, frames = native_worker._write_dub_outputs(self.root, out, np)
        self.assertEqual((rate, w, h, frames), (32000, 320, 192, 22))
        saved = np.load(self.root / "audio.npy", allow_pickle=False)
        self.assertEqual(saved.shape, (3200, 2))
        self.assertAlmostEqual(float(saved[0, 0]), 0.25, places=6)

        empty = native_worker.Outputs()
        with self.assertRaisesRegex(RuntimeError, "no generated audio"):
            native_worker._write_dub_outputs(self.root, empty, np)

    def test_extend_audio_alignment_and_group_media(self):
        self.assertFalse(sampling.extend_audio_aligned(22))
        self.assertTrue(sampling.extend_audio_aligned(39))
        self.assertFalse(sampling.extend_audio_aligned(56))
        self.assertTrue(sampling.extend_audio_aligned(90))
        self.assertTrue(sampling.extend_audio_aligned(141))

        work = sampling.Workload(960, 544, 226, file_output=True)
        windows = sampling.layout(226, 90, 22)
        groups = sampling.plan_groups(work, windows, (24000, 32000), group_size=2, manual_frames=90, overlap=22)
        self.assertEqual(len(groups), 2)
        prompts = [f"beat {i}" for i in range(len(windows))]

        # Extend works on FL2VA/T2VA checkpoints without injecting a Ref2VA guide video.
        g1 = sampling.group_media(
            groups[1], 226, prompts, [], [], [], [], None, None, {}, set(), set(),
            "generate", None, "FL2VA", "extend",
        )
        self.assertEqual(g1.mode, "T2VA")
        self.assertEqual(g1.guides, ())

        # A pin inside the extend overlap region is rejected upfront.
        pics = [(object(), "pic", 2)]
        with self.assertRaisesRegex(ValueError, "conflicts with the group boundary"):
            sampling.group_media(
                groups[1], 226, prompts, pics, [], [], [], None, None,
                {(2, "pic"): groups[1].start + 10}, set(), set(),
                "generate", None, None, "extend",
            )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
    def test_remux_dub_and_extend_continuation_roundtrip(self):
        # 1. Verify lossless video remux for TelaVideoDub
        src_video = self.root / "src.mp4"
        frames = np.full((22, 64, 64, 3), 120, dtype=np.uint8)
        video_io.encode_rgb(src_video, frames)
        dub_audio = np.zeros((round(22 * 32000 / 24), 2), dtype=np.float32)
        dub_target = self.root / "dubbed.mp4"
        video_io.remux_dub(src_video, dub_audio, 32000, dub_target, lambda: None)
        probe = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,nb_frames",
            "-of", "json", str(dub_target),
        ]))
        streams = {s["codec_type"]: s for s in probe["streams"]}
        self.assertEqual(streams["video"]["codec_name"], "h264")
        self.assertEqual(int(streams["video"]["nb_frames"]), 22)
        self.assertEqual(streams["audio"]["codec_name"], "aac")

        # 2. Verify grouped extend continuation with overlap=22 (video-only :no-audio) and overlap=39 (video+audio)
        for overlap, expect_audio_lock in ((22, False), (39, True)):
            with self.subTest(overlap=overlap):
                total = sampling.total_frames_for_windows(3, 90, overlap, grouped=True)
                work = sampling.Workload(64, 64, total, file_output=True)
                windows = sampling.layout(total, 90, overlap)
                groups = sampling.plan_groups(work, windows, (24000, 32000), group_size=2,
                                              manual_frames=90, overlap=overlap)
                self.assertEqual(len(groups), 2)
                seen_opts = []

                def fake_render(index, workdir, settings, _prompts):
                    seen_opts.append((index, settings.get("extend_option"), settings.get("extend_index"), settings.get("extend_audio")))
                    f_count = settings["frames"]
                    rgb = np.full((f_count, 64, 64, 3), 40 + index * 50, dtype=np.uint8)
                    video_io.encode_rgb(workdir / "clip.mp4", rgb[settings["skip"]:])
                    pcm = np.zeros((round(f_count * 32000 / 24), 2), dtype=np.float32)
                    np.save(workdir / "audio.npy", pcm, allow_pickle=False)
                    if settings.get("extend_index") is not None:
                        ext_frames = rgb[settings["extend_index"]:]
                        ext_audio = (pcm[:round(len(ext_frames) * 32000 / 24)], 32000) if settings.get("extend_audio") else None
                        video_io.encode_extend_clip(workdir / "extend.mkv", ext_frames, ext_audio)
                    return {"audio_rate": 32000, "peak_mib": 100}

                job = {"frames": total, "width": 64, "height": 64, "seed": 7, "sampler": "euler", "options": []}
                out_mp4 = self.root / f"grouped-extend-{overlap}.mp4"
                result, _ = video_io.render_groups(
                    groups, job, ["p0", "p1", "p2"], self.root, out_mp4, fake_render,
                    lambda: None, generated_audio=True, continuation="extend",
                )
                self.assertEqual(result["groups"], 2)
                video_io.verify(out_mp4, total, lambda: None, dimensions=(64, 64))
                self.assertIsNone(seen_opts[0][1])
                self.assertEqual(seen_opts[0][3], expect_audio_lock)
                ext_opt = seen_opts[1][1]
                self.assertTrue(ext_opt.startswith("extend=") and f".mkv:{overlap}" in ext_opt)
                if expect_audio_lock:
                    self.assertFalse(ext_opt.endswith(":no-audio"))
                else:
                    self.assertTrue(ext_opt.endswith(":no-audio"))


if __name__ == "__main__":
    unittest.main()
