import ctypes as c
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import native_worker
import sampling
import video_io
if __package__:
    from .test_modular_nodes import _load_package, _restore_modules
else:
    from test_modular_nodes import _load_package, _restore_modules


class StreamingDecodeUnitTests(unittest.TestCase):
    def test_sampling_preflight_streaming_and_latent_only_drop_rgb_buffer(self):
        # 928x1664, 583 frames (3 windows): legacy RGB cache is ~2576 MiB,
        # while official CLI streaming decode only needs ~177 MiB host RGB staging.
        stream_bytes = sampling.stream_decode_rgb_bytes(928, 1664, 583)
        self.assertEqual(stream_bytes, 2 * 20 * 928 * 1664 * 3)
        self.assertAlmostEqual(stream_bytes / sampling.MIB, 176.72, delta=0.1)

        model_buf = 2048 * sampling.MIB
        mem_work = sampling.Workload(928, 1664, 583, model_buffer_bytes=model_buf, file_output=True, decode_mode="memory")
        stream_work = sampling.Workload(928, 1664, 583, model_buffer_bytes=model_buf, file_output=True, decode_mode="stream")
        off_work = sampling.Workload(928, 1664, 583, model_buffer_bytes=model_buf, file_output=True, decode_mode="off")

        _, mem_stages = mem_work.stage_estimates(209, windowed=True)
        _, stream_stages = stream_work.stage_estimates(209, windowed=True)
        _, off_stages = off_work.stage_estimates(209, windowed=True)

        self.assertGreater(mem_stages["decode"] - stream_stages["decode"], 3000 * sampling.MIB)
        self.assertNotIn("decode", off_stages)
        self.assertNotIn("decode", off_work.vram_stages(209))

        plan_stream = sampling.plan_windows(stream_work, 3, (24000, 16000), policy="manual", manual_frames=209, overlap=22)
        self.assertEqual(plan_stream.decode_rgb_mib, 0)
        # Sampling worker guard passes without requiring 2.52 GiB extra RGB headroom.
        plan_stream.check_decode_ram(plan_stream.ram_reserve_mib + 100, "sampling start")

    def test_native_worker_decode_off_writes_av_latent_without_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shape = (24, sampling.latent_length(39), 2, 4)  # 32x64, 39f
            latent_np = np.arange(int(np.prod(shape)), dtype=np.float32).reshape(shape)
            audio_np = np.ones((32, 2, 35), dtype=np.float32) * 0.25

            out = native_worker.Outputs()
            out.frames = None
            out.frame_count = 0
            out.width = 0
            out.height = 0
            out.latent = latent_np.ctypes.data_as(native_worker.PCM)
            out.latent_floats = latent_np.size

            job = {
                "width": 64, "height": 32, "frames": 39,
                "decode_off": True, "save_audio_latent": True,
                "return_latent": False, "file_output": True,
                "extend_index": 17, "extend_latent": True, "extend_audio": True,
            }
            rate = native_worker._write_outputs(directory, job, out, np, audio_latent=audio_np)
            self.assertEqual(rate, 0)
            self.assertFalse((directory / "frames.npy").exists())
            self.assertFalse((directory / "clip.mp4").exists())
            latent_file = directory / "latent.safetensors"
            self.assertTrue(latent_file.is_file())

            vshape, has_audio, meta = video_io.inspect_av_latent(latent_file)
            self.assertEqual(vshape, list(shape))
            self.assertTrue(has_audio)
            self.assertEqual(meta["format"], "tela_av_latent_v1")
            loaded = video_io.load_video_latent(latent_file)
            np.testing.assert_allclose(loaded, latent_np)

            ext_file = directory / "extend.safetensors"
            self.assertTrue(ext_file.is_file())
            ext_shape, _, _ = video_io.inspect_av_latent(ext_file)
            self.assertEqual(ext_shape, [24, sampling.latent_length(22), 2, 4])

    def test_unified_latent_bundle_persists_resumes_and_hits_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle_dir = root / "tela_latents" / "abcd1234"
            work_root = root / "work"
            work_root.mkdir()

            work = sampling.Workload(64, 32, 39, file_output=True, decode_mode="stream")
            plan = sampling.plan_windows(work, 1, (24000, 32000), policy="single")
            groups = [
                sampling.RenderGroup(0, 0, 0, plan),
                sampling.RenderGroup(1, 17, 22, plan),
            ]
            job = {
                "width": 64, "height": 32, "frames": 56, "seed": 42, "sampler": "euler",
                "options": ["vram-budget=8000mb"], "audio_mode": "generate",
                "archive_info": {"engine": "0.6.1", "checkpoint": "h3.safetensors", "video_vae": "v.safetensors"},
            }
            sig_hash = video_io.signature_digest({"seed": 42, "frames": 56})

            calls = []

            def make_latent(idx, dst):
                shape = (24, sampling.latent_length(39), 2, 4)
                arr = np.full(shape, float(idx + 1), dtype=np.float32)
                native_worker._save_av_latent(dst, {"video": arr}, {"format": "tela_av_latent_v1", "family": "h3"})

            # 1. Fail on group 2 after group 1 succeeds -> group 1 stays persisted on disk.
            def fail_second(index, workdir, settings, prompts):
                calls.append(index)
                self.assertTrue(settings["decode_off"])
                make_latent(index, workdir / "latent.safetensors")
                if index == 0:
                    make_latent(index, workdir / "extend.safetensors")
                    return {"peak_mib": 4000, "completed": 10}
                raise RuntimeError("simulated decode/sample crash on group 2")

            with self.assertRaisesRegex(RuntimeError, "simulated"):
                video_io.sample_latent_bundle(
                    groups, job, ["p1", "p2"], work_root, bundle_dir, sig_hash, fail_second, lambda: None,
                    continuation="extend", extend_latent=True, reuse_cached=True,
                )
            self.assertEqual(calls, [0, 1])
            manifest = video_io.read_manifest(bundle_dir)
            self.assertEqual(manifest["status"], "sampling")
            self.assertEqual(len(manifest["groups"]), 1)

            # 2. Retry with same signature -> resumes from group 2 without re-sampling group 1!
            calls.clear()

            def succeed_all(index, workdir, settings, prompts):
                calls.append(index)
                make_latent(index, workdir / "latent.safetensors")
                return {"peak_mib": 4200, "completed": 10}

            summary, bundle = video_io.sample_latent_bundle(
                groups, job, ["p1", "p2"], work_root, bundle_dir, sig_hash, succeed_all, lambda: None,
                continuation="extend", extend_latent=True, reuse_cached=True,
            )
            self.assertEqual(calls, [1])
            self.assertFalse(summary["cache_hit"])
            self.assertEqual(summary["resumed"], 1)
            self.assertEqual(len(bundle["groups"]), 2)
            self.assertEqual(video_io.read_manifest(bundle_dir)["status"], "sampled")

            # 3. Third run with identical signature -> 100% cache hit, ZERO sampling calls!
            calls.clear()
            hit_summary, hit_bundle = video_io.sample_latent_bundle(
                groups, job, ["p1", "p2"], work_root, bundle_dir, sig_hash, succeed_all, lambda: None,
                continuation="extend", extend_latent=True, reuse_cached=True,
            )
            self.assertEqual(calls, [])
            self.assertTrue(hit_summary["cache_hit"])
            self.assertEqual(hit_bundle["manifest_path"], bundle["manifest_path"])

            # 4. Corrupting latent-0 invalidates cache and forces re-sampling.
            (bundle_dir / "latent-0.safetensors").write_bytes(b"corrupted")
            calls.clear()
            rebuilt_summary, _ = video_io.sample_latent_bundle(
                groups, job, ["p1", "p2"], work_root, bundle_dir, sig_hash, succeed_all, lambda: None,
                continuation="extend", extend_latent=True, reuse_cached=True,
            )
            self.assertEqual(calls, [0, 1])
            self.assertFalse(rebuilt_summary["cache_hit"])

            # 5. Resolve a single raw .safetensors path directly as well as manifest.json.
            single = video_io.resolve_bundle_source(bundle_dir / "latent-0.safetensors")
            self.assertEqual(single["kind"], "safetensors")
            self.assertEqual((single["width"], single["height"], single["frames"]), (64, 32, 39))


class StreamingNodeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg, cls.node, cls.runtime, cls._saved = _load_package()

    @classmethod
    def tearDownClass(cls):
        _restore_modules(cls._saved)

    def test_sampler_streaming_cache_hit_and_latent_decode_node(self):
        n = self.node
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "output"
            temp_dir = root / "temp"
            out_dir.mkdir()
            temp_dir.mkdir()

            fake_cli = root / "tela"
            fake_cli.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_model = root / "h3.safetensors"
            fake_model.write_bytes(b"ckpt")
            fake_vae = root / "minimax_h3_video_vae_int8_convrot.safetensors"
            fake_vae.write_bytes(b"vae")
            fake_avae = root / "minimax_h3_audio_vae_fp32.safetensors"
            fake_avae.write_bytes(b"avae")

            engine = types.SimpleNamespace(
                version="0.6.1", root=root, library=fake_model, executable=fake_cli,
                env=lambda: {},
            )
            resources = dict(version="0.6.1", vram_mib=24000, ram_mib=64000, has_image_tools=True, gpu="RTX")
            windows = [("a cat walking", 22, 5, "inherit", "inherit", [], [], "2", [], "")]

            # Slot 6 wired -> auto picks latent_only!
            latent_only_prompt = types.SimpleNamespace(
                original_prompt={
                    "1": {"class_type": n.NODE_ID, "inputs": {}},
                    "2": {"class_type": n.LATENT_DECODE_ID, "inputs": {"tela_latent": ["1", 6]}},
                },
                get_display_node_id=lambda nid: nid,
            )
            hidden_sampler = types.SimpleNamespace(unique_id="1", dynprompt=latent_only_prompt)
            hidden_decoder = types.SimpleNamespace(unique_id="2", dynprompt=latent_only_prompt)

            worker_calls = []

            def fake_run_group(workdir, eng, settings, plan, report, **kwargs):
                worker_calls.append(settings)
                self.assertTrue(settings.get("decode_off"))
                self.assertTrue(settings.get("one_shot"))
                shape = (24, sampling.latent_length(settings["frames"]), settings["height"] // 16, settings["width"] // 16)
                arr = np.zeros(shape, dtype=np.float32)
                audio = np.zeros((32, 2, 10), dtype=np.float32)
                native_worker._save_av_latent(
                    workdir / "latent.safetensors", {"video": arr, "audio": audio},
                    {"format": "tela_av_latent_v1", "family": "h3"},
                )
                return {"phase": "done", "peak_mib": 6000, "completed": 5, "audio_rate": 0}

            decode_calls = []

            def fake_cli_decode(directory, eng, specs, output_mp4, **kwargs):
                decode_calls.append((specs, kwargs))
                Path(output_mp4).write_bytes(b"fake-mp4")
                return {"decode_ms": 120, "log": str(Path(directory) / "decode.log"),
                        "codec": kwargs.get("video_codec", "auto"), "vae_precision": kwargs.get("vae_precision", "int8")}

            def fake_model_path(cat, name):
                if cat == "vae" and "audio" in str(name):
                    return fake_avae
                if cat == "vae":
                    return fake_vae
                return fake_model

            fake_comfy_latest = types.SimpleNamespace(
                io=sys.modules["comfy_api.latest"].io,
                ComfyExtension=sys.modules["comfy_api.latest"].ComfyExtension,
                InputImpl=types.SimpleNamespace(VideoFromFile=lambda p: {"video_file": p}),
            )

            fake_mm = types.SimpleNamespace(
                InterruptProcessingException=InterruptedError,
                throw_exception_if_processing_interrupted=lambda: None,
                free_memory=lambda *a, **k: None,
                get_torch_device=lambda: "cuda:0",
                soft_empty_cache=lambda: None,
            )

            with (patch.object(n.TelaH3Sampler, "hidden", hidden_sampler, create=True),
                  patch.object(n.TelaLatentDecode, "hidden", hidden_decoder, create=True),
                  patch.object(n, "model_management", fake_mm),
                  patch.object(n.backend, "model_management", fake_mm),
                  patch.object(n.backend.torch, "is_tensor", lambda v: False, create=True),
                  patch.object(n.system_memory, "virtual_memory_available", return_value=64000 << 20, create=True),
                  patch.object(n.folder_paths, "get_temp_directory", return_value=str(temp_dir), create=True),
                  patch.object(n.folder_paths, "get_output_directory", return_value=str(out_dir), create=True),
                  patch.object(n.backend, "model_path", side_effect=fake_model_path),
                  patch.object(n.headers, "inspect", return_value=dict(capability=None, blocked=0, repairable=0)),
                  patch.object(n.backend, "cuda_device", return_value=0),
                  patch.object(n.runtime, "ensure", return_value=(engine, resources)),
                  patch.object(n.video_io, "check_tools"),
                  patch.object(n.video_io, "check_volumes", return_value=[]),
                  patch.object(n.backend, "run_group", side_effect=fake_run_group),
                  patch.object(n.backend, "run_cli_decode", side_effect=fake_cli_decode),
                  patch.dict(sys.modules, {"comfy_api.latest": fake_comfy_latest})):
                # First sampler run: samples once with decode_off=True, skips decode because only slot 6 is wired.
                res1 = n.TelaH3Sampler.execute(
                    "h3.safetensors", "qwen.safetensors", fake_vae.name, fake_avae.name,
                    64, 32, windows, 42, 5,
                )
                self.assertEqual(len(worker_calls), 1)
                self.assertEqual(len(decode_calls), 0)
                self.assertIsNone(res1.args[4])  # video is None in latent_only
                summary1 = res1.args[5]
                handle1 = res1.args[6]
                self.assertFalse(summary1["cache_hit"])
                self.assertEqual(handle1["_kind"], "tela_latent")
                self.assertTrue(Path(handle1["manifest_path"]).is_file())

                # Second sampler run with identical seed/params: hits disk cache, 0 worker calls!
                res2 = n.TelaH3Sampler.execute(
                    "h3.safetensors", "qwen.safetensors", fake_vae.name, fake_avae.name,
                    64, 32, windows, 42, 5,
                )
                self.assertEqual(len(worker_calls), 1)
                self.assertTrue(res2.args[5]["cache_hit"])
                self.assertTrue(res2.args[6]["cache_hit"])

                # Now decode via TelaLatentDecode using the wired handle!
                dec_out = n.TelaLatentDecode.execute(
                    tela_latent=handle1, vae_precision="int4", video_codec="h264_nvenc", crf=18,
                )
                self.assertEqual(len(decode_calls), 1)
                specs, dec_kwargs = decode_calls[0]
                self.assertEqual(len(specs), 1)
                self.assertEqual(dec_kwargs["vae_precision"], "int4")
                self.assertEqual(dec_kwargs["video_codec"], "h264_nvenc")
                self.assertEqual(dec_kwargs["crf"], 18)
                self.assertIn("video_file", dec_out.args[0])
                # Archive manifest updated with base.mp4 and status='decoded'.
                manifest = video_io.read_manifest(handle1["manifest_path"])
                self.assertEqual(manifest["status"], "decoded")
                self.assertTrue((Path(handle1["bundle_dir"]) / "base.mp4").is_file())

                # Re-decode standalone by passing relative latent_path (manifest.json) without sampler wire!
                dec_out2 = n.TelaLatentDecode.execute(
                    latent_path=dec_out.args[3], vae_precision="fp16", video_codec="libx264", crf=14,
                )
                self.assertEqual(len(decode_calls), 2)
                self.assertEqual(decode_calls[1][1]["vae_precision"], "fp16")
                self.assertIn("video_file", dec_out2.args[0])

                # Legacy single-node workflow (VIDEO slot 4 wired): reuses cached latent + streams decode!
                video_prompt = types.SimpleNamespace(
                    original_prompt={
                        "1": {"class_type": n.NODE_ID, "inputs": {}},
                        "3": {"class_type": "SaveVideo", "inputs": {"video": ["1", 4]}},
                    },
                    get_display_node_id=lambda nid: nid,
                )
                with patch.object(n.TelaH3Sampler, "hidden",
                                  types.SimpleNamespace(unique_id="1", dynprompt=video_prompt), create=True):
                    res_vid = n.TelaH3Sampler.execute(
                        "h3.safetensors", "qwen.safetensors", fake_vae.name, fake_avae.name,
                        64, 32, windows, 42, 5,
                    )
                    self.assertEqual(len(worker_calls), 1)  # Still cached!
                    self.assertEqual(len(decode_calls), 3)  # Decoded via CLI streaming!
                    self.assertIn("video_file", res_vid.args[4])
                    self.assertTrue(res_vid.args[5]["stream_decode"])
                    self.assertTrue(res_vid.args[5]["cache_hit"])

    def test_run_cli_decode_command_and_oom_classification(self):
        b = self.node.backend
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "tela"
            exe.write_text("#!/bin/sh\n", encoding="utf-8")
            vae = root / "video_vae.safetensors"
            vae.write_bytes(b"v")
            avae = root / "audio_vae.safetensors"
            avae.write_bytes(b"a")
            out_mp4 = root / "out.mp4"
            rt = types.SimpleNamespace(executable=exe, root=root, env=lambda: {})

            def fake_popen(cmd, **kwargs):
                out_mp4.write_bytes(b"mp4")
                proc = MagicMock()
                proc.poll.return_value = 0
                proc.returncode = 0
                return proc

            with (patch.object(b, "model_management", throw_exception_if_processing_interrupted=lambda: None),
                  patch.object(b.subprocess, "Popen", side_effect=fake_popen) as popen):
                info = b.run_cli_decode(
                    root, rt, ["seg0.safetensors", "seg1.safetensors:overlap=22"], out_mp4,
                    device=0, video_vae=vae, audio_vae=avae, vae_precision="int4",
                    video_codec="h264_nvenc", crf=18, pix_fmt="yuv420p", video_preset="p4",
                    vram_cap_mib=12000, ram_cap_mib=24000,
                )
            cmd = popen.call_args.args[0]
            self.assertEqual(cmd[:4], [str(exe), "decode", "seg0.safetensors", "seg1.safetensors:overlap=22"])
            self.assertIn("--quant", cmd)
            self.assertIn("vae-video-dec=int4", cmd)
            self.assertIn("--video-codec", cmd)
            self.assertIn("h264_nvenc", cmd)
            self.assertIn("--vram-budget", cmd)
            self.assertIn("12000mb", cmd)
            self.assertIn("--ram-budget", cmd)
            self.assertIn("24000mb", cmd)
            self.assertIn("--offline", cmd)
            self.assertEqual(info["vae_precision"], "int4")

            # CUDA OOM from CLI decode is classified as WorkerMemoryError("VRAM", ...).
            def fail_oom_popen(cmd, **kwargs):
                kwargs["stdout"].write(b"CUDA error: out of memory\n")
                kwargs["stdout"].flush()
                proc = MagicMock()
                proc.poll.return_value = 1
                proc.returncode = 1
                return proc

            out_mp4.unlink()
            with (patch.object(b, "model_management", throw_exception_if_processing_interrupted=lambda: None),
                  patch.object(b.subprocess, "Popen", side_effect=fail_oom_popen),
                  self.assertRaises(b.WorkerMemoryError) as ctx):
                b.run_cli_decode(root, rt, ["seg0.safetensors"], out_mp4, device=0, video_vae=vae)
            self.assertEqual(ctx.exception.kind, "VRAM")

            # Real safetensors header probing: FP16 Video VAE auto-selects fp16, rejects int8,
            # and rejects passing a Video VAE as Audio VAE.
            import struct

            def write_st(path, tensors):
                header = {}
                off = 0
                for name, dtype, nbytes in tensors:
                    header[name] = {"dtype": dtype, "shape": [1], "data_offsets": [off, off + nbytes]}
                    off += nbytes
                raw = json.dumps(header).encode("utf-8")
                path.write_bytes(struct.pack("<Q", len(raw)) + raw + (b"\x00" * off))

            fp16_vae = root / "minimax_h3_video_vae_fp16.safetensors"
            int8_vae = root / "minimax_h3_video_vae_int8_convrot.safetensors"
            real_avae = root / "minimax_h3_audio_vae_fp32.safetensors"
            write_st(fp16_vae, [("decoder.transformer_blocks.0.attn.to_qkv.weight", "F16", 2)])
            write_st(int8_vae, [("decoder.transformer_blocks.0.attn.to_qkv.weight", "I8", 1)])
            write_st(real_avae, [("dec_in_proj.weight", "F32", 4)])

            # Passing Video VAE as Audio VAE fails fast with clear error.
            with self.assertRaisesRegex(ValueError, "dec_in_proj.weight"):
                b.run_cli_decode(root, rt, ["seg0.safetensors"], out_mp4, device=0,
                                 video_vae=fp16_vae, audio_vae=fp16_vae)

            # FP16 Video VAE + explicit int8 fails fast before spawning CLI.
            with self.assertRaisesRegex(ValueError, "fp16"):
                b.run_cli_decode(root, rt, ["seg0.safetensors"], out_mp4, device=0,
                                 video_vae=fp16_vae, audio_vae=real_avae, vae_precision="int8")

            # FP16 Video VAE + auto selects --quant vae-video-dec=fp16.
            with (patch.object(b, "model_management", throw_exception_if_processing_interrupted=lambda: None),
                  patch.object(b.subprocess, "Popen", side_effect=fake_popen) as popen):
                fp16_info = b.run_cli_decode(
                    root, rt, ["seg0.safetensors"], out_mp4, device=0,
                    video_vae=fp16_vae, audio_vae=real_avae, vae_precision="auto",
                )
            self.assertEqual(fp16_info["vae_precision"], "fp16")
            self.assertIn("vae-video-dec=fp16", popen.call_args.args[0])

            # INT8 Video VAE + auto selects --quant vae-video-dec=int8.
            out_mp4.unlink()
            with (patch.object(b, "model_management", throw_exception_if_processing_interrupted=lambda: None),
                  patch.object(b.subprocess, "Popen", side_effect=fake_popen) as popen):
                int8_info = b.run_cli_decode(
                    root, rt, ["seg0.safetensors"], out_mp4, device=0,
                    video_vae=int8_vae, audio_vae=real_avae, vae_precision="auto",
                )
            self.assertEqual(int8_info["vae_precision"], "int8")
            self.assertIn("vae-video-dec=int8", popen.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
