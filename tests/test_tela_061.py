import ctypes as c
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import checkpoint
import native_worker
import runtime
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


class Tela061Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_semver_helpers_and_cross_minor_discovery(self):
        self.assertEqual(runtime.parse_version("0.5.26"), (0, 5, 26))
        self.assertEqual(runtime.parse_version("0.6.1"), (0, 6, 1))
        self.assertIsNone(runtime.parse_version("0.6.1-rc1"))
        self.assertIsNone(runtime.supported_version("0.5.4"))
        self.assertIsNone(runtime.supported_version("0.7.0"))
        self.assertEqual(runtime.supported_version("0.6.1"), (0, 6, 1))
        self.assertTrue(runtime.version_at_least("0.6.1", (0, 5, 24)))
        self.assertTrue(runtime.version_at_least("0.6.0", (0, 6, 0)))
        self.assertFalse(runtime.version_at_least("0.5.26", (0, 6, 0)))

        # spectral_option_for_engine accepts semver tuples for 0.6.x.
        self.assertEqual(sampling.spectral_option_for_engine("speed:0.01:0", (0, 6, 1)), "speed:0.01:0")
        self.assertEqual(sampling.spectral_option_for_engine("fixed:0.65@0,1.0@2", (0, 6, 1)), "on:0.65@0,1.0@2")

        # installed_versions discovers both v0.5.x and v0.6.x folders.
        for ver in ("0.5.26", "0.6.0", "0.6.1", "0.7.0"):
            exe = self.root / f"v{ver}" / "bin" / runtime._exe_name()
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"exe")
        with patch.object(runtime, "INSTALL_DIR", self.root):
            found = sorted(runtime.installed_versions(), key=runtime.supported_version, reverse=True)
            self.assertEqual(found, ["0.6.1", "0.6.0", "0.5.26"])

    def test_prefix_noise_aug_validation(self):
        self.assertEqual(sampling.validate_prefix_noise_aug(None), 0.0)
        self.assertEqual(sampling.validate_prefix_noise_aug(0), 0.0)
        self.assertAlmostEqual(sampling.validate_prefix_noise_aug(0.08), 0.08)
        self.assertAlmostEqual(sampling.validate_prefix_noise_aug(0.5), 0.5)
        for bad in (-0.01, 0.51, float("nan"), float("inf"), True, "0.1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sampling.validate_prefix_noise_aug(bad)

    def test_checkpoint_quantization_metadata_fallback(self):
        qmeta = json.dumps({
            "format_version": "1.0",
            "layers": {
                "blocks.0.attn.qkv_proj": {"format": "int8_tensorwise", "convrot": True, "convrot_groupsize": 256},
                "model.diffusion_model.blocks.1.attn.out_proj": {
                    "format": "int8_tensorwise", "convrot": True, "convrot_groupsize": 256,
                },
            },
        })
        ok_path = self.root / "qmeta_ok.safetensors"
        _write_raw_safetensors(
            ok_path,
            [
                ("model.diffusion_model.blocks.0.attn.qkv_proj.weight", "I8", [4, 256], b"\x00" * 1024),
                ("model.diffusion_model.blocks.0.attn.qkv_proj.weight_scale", "F32", [4, 1], b"\x00" * 16),
                ("blocks.1.attn.out_proj.weight", "I8", [4, 256], b"\x00" * 1024),
                ("blocks.1.attn.out_proj.weight_scale", "F32", [4, 1], b"\x00" * 16),
            ],
            metadata={"_quantization_metadata": qmeta},
        )
        rep = checkpoint.inspect(ok_path)
        self.assertEqual(rep["blocked"], 0)
        self.assertEqual(rep["repairable"], 0)
        self.assertTrue(rep["uses_quantization_metadata"])

        # Per-tensor .comfy_quant takes precedence over malformed/non-convrot _quantization_metadata.
        override_path = self.root / "qmeta_override.safetensors"
        _write_raw_safetensors(
            override_path,
            [
                ("blocks.0.attn.qkv_proj.weight", "I8", [4, 256], b"\x00" * 1024),
                ("blocks.0.attn.qkv_proj.weight_scale", "F32", [4, 1], b"\x00" * 16),
                ("blocks.0.attn.qkv_proj.comfy_quant", "U8", [len(checkpoint.CANONICAL_QUANT)], checkpoint.CANONICAL_QUANT),
            ],
            metadata={"_quantization_metadata": json.dumps({"layers": {"blocks.0.attn.qkv_proj": {"format": "int8_tensorwise", "convrot": False}}})},
        )
        rep_override = checkpoint.inspect(override_path)
        self.assertEqual(rep_override["blocked"], 0)
        self.assertFalse(rep_override["uses_quantization_metadata"])

        # Malformed or non-ConvRot _quantization_metadata fails closed.
        for name, bad_meta in (
            ("bad_json.safetensors", "{not json"),
            ("no_layers.safetensors", json.dumps({"format_version": "1.0"})),
            ("non_dict_entry.safetensors", json.dumps({"layers": {"blocks.0.attn.qkv_proj": "bad"}})),
            ("no_convrot.safetensors", json.dumps({"layers": {"blocks.0.attn.qkv_proj": {"format": "int8_tensorwise", "convrot": False}}})),
        ):
            with self.subTest(case=name):
                p = self.root / name
                _write_raw_safetensors(
                    p,
                    [
                        ("blocks.0.attn.qkv_proj.weight", "I8", [4, 256], b"\x00" * 1024),
                        ("blocks.0.attn.qkv_proj.weight_scale", "F32", [4, 1], b"\x00" * 16),
                    ],
                    metadata={"_quantization_metadata": bad_meta},
                )
                bad_rep = checkpoint.inspect(p)
                self.assertEqual(bad_rep["blocked"], 1)
                self.assertEqual(bad_rep["repairable"], 0)

    def test_native_worker_writes_lossless_extend_safetensors(self):
        # 90 frames -> latent_t = 27; extend_index = 51 -> tail 39 frames (latent_t = 12, audio_ticks = 65).
        frames = np.zeros((90, 32, 64, 3), dtype=np.uint8)
        video_lat = np.arange(24 * 27 * 2 * 4, dtype=np.float32).reshape(24, 27, 2, 4)
        audio_lat = np.arange(32 * 2 * 150, dtype=np.float32).reshape(32, 2, 150)
        out = native_worker.Outputs(
            width=64, height=32, frame_count=90,
            frames=frames.ctypes.data_as(native_worker.RGB),
            latent=video_lat.ctypes.data_as(native_worker.PCM),
            latent_floats=video_lat.size,
        )

        # Case 1: 39-frame overlap with audio lock
        dir1 = self.root / "ext39"
        dir1.mkdir()
        job1 = dict(width=64, height=32, frames=90, file_output=True, skip=0, return_latent=False,
                    extend_index=51, extend_latent=True, extend_audio=True)
        with patch("video_io.encode_rgb"):
            native_worker._write_outputs(dir1, job1, out, np, audio_lat)
        ext1 = dir1 / "extend.safetensors"
        self.assertTrue(ext1.is_file())
        self.assertFalse((dir1 / "extend.mkv").exists())
        with ext1.open("rb") as f:
            hdr = checkpoint.read_header(f)
            self.assertEqual(hdr.metadata, {"format": "tela_av_latent_v1", "family": "h3"})
            self.assertEqual(hdr.tensors["video"]["shape"], [24, 12, 2, 4])
            self.assertEqual(hdr.tensors["audio"]["shape"], [32, 2, 65])
            v0, v1 = hdr.tensors["video"]["data_offsets"]
            f.seek(hdr.payload_start + v0)
            got_video = np.frombuffer(f.read(v1 - v0), dtype="<f4").reshape(24, 12, 2, 4)
            np.testing.assert_array_equal(got_video, video_lat[:, 15:, :, :])
            a0, a1 = hdr.tensors["audio"]["data_offsets"]
            f.seek(hdr.payload_start + a0)
            got_audio = np.frombuffer(f.read(a1 - a0), dtype="<f4").reshape(32, 2, 65)
            np.testing.assert_array_equal(got_audio, audio_lat[:, :, -65:])

        # Case 2: 22-frame overlap without audio lock (video-only)
        dir2 = self.root / "ext22"
        dir2.mkdir()
        job2 = dict(width=64, height=32, frames=90, file_output=True, skip=0, return_latent=False,
                    extend_index=68, extend_latent=True, extend_audio=False)
        with patch("video_io.encode_rgb"):
            native_worker._write_outputs(dir2, job2, out, np, audio_lat)
        with (dir2 / "extend.safetensors").open("rb") as f:
            hdr2 = checkpoint.read_header(f)
            self.assertEqual(hdr2.tensors["video"]["shape"], [24, 7, 2, 4])
            self.assertNotIn("audio", hdr2.tensors)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
    def test_grouped_lossless_latent_extend_roundtrip_and_cleanup(self):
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
                    seen_opts.append((
                        index, settings.get("extend_option"), settings.get("extend_index"),
                        settings.get("extend_latent"), settings.get("extend_audio"),
                    ))
                    f_count = settings["frames"]
                    rgb = np.full((f_count, 64, 64, 3), 40 + index * 50, dtype=np.uint8)
                    video_io.encode_rgb(workdir / "clip.mp4", rgb[settings["skip"]:])
                    pcm = np.zeros((round(f_count * 32000 / 24), 2), dtype=np.float32)
                    np.save(workdir / "audio.npy", pcm, allow_pickle=False)
                    if settings.get("extend_index") is not None:
                        self.assertTrue(settings["extend_latent"])
                        slice_t = sampling.latent_length(f_count - settings["extend_index"])
                        tensors = {"video": np.zeros((24, slice_t, 4, 4), dtype=np.float32)}
                        native_worker._save_av_latent(
                            workdir / "extend.safetensors", tensors,
                            {"format": "tela_av_latent_v1", "family": "h3"},
                        )
                    return {"audio_rate": 32000, "peak_mib": 100}

                job = {"frames": total, "width": 64, "height": 64, "seed": 7, "sampler": "euler", "options": []}
                out_mp4 = self.root / f"grouped-latent-extend-{overlap}.mp4"
                result, _ = video_io.render_groups(
                    groups, job, ["p0", "p1", "p2"], self.root, out_mp4, fake_render,
                    lambda: None, generated_audio=True, continuation="extend", extend_latent=True,
                )
                self.assertEqual(result["groups"], 2)
                video_io.verify(out_mp4, total, lambda: None, dimensions=(64, 64))
                self.assertIsNone(seen_opts[0][1])
                self.assertTrue(seen_opts[0][3])
                self.assertEqual(seen_opts[0][4], expect_audio_lock)
                ext_opt = seen_opts[1][1]
                self.assertTrue(ext_opt.startswith("extend="))
                self.assertIn(f".safetensors:{overlap}:tail", ext_opt)
                if expect_audio_lock:
                    self.assertFalse(ext_opt.endswith(":no-audio"))
                else:
                    self.assertTrue(ext_opt.endswith(":no-audio"))

        # clear_incomplete removes extend-*.safetensors as well.
        job_dir = self.root / "__tela" / "jobs" / ("a" * 64)
        job_dir.mkdir(parents=True)
        (job_dir / "job.lock").touch()
        ext_file = job_dir / "extend-0.safetensors"
        ext_file.write_bytes(b"stub")
        video_io.clear_incomplete(job_dir)
        self.assertFalse(ext_file.exists())


if __name__ == "__main__":
    unittest.main()
