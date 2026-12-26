import ctypes as c
import hashlib
import io
import json
from pathlib import Path
import struct
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

import numpy as np
from safetensors.numpy import load_file, save_file

import checkpoint
import native_worker
import runtime
import sampling


class PreviewCaptureTests(unittest.TestCase):
    def test_native_rgb_capture_and_preview_failures(self):
        job = dict(width=32, height=16, frames=22, pictures=[], guides=[], audio_refs=[], seed=1, prompt="",
                   options=["preview=/模型/taeh3_decoder_int8.safetensors"], preview_frames=3)
        rgb = np.arange(7 * 16 * 32 * 3, dtype=np.uint8).reshape(7, 16, 32, 3)
        final = np.full((22, 16, 32, 3), 42, dtype=np.uint8)
        latent = np.zeros((24, 7, 1, 2), dtype=np.float32)
        for mode in ("native", "single", "missing", "empty", "invalid", "disabled"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                api = MagicMock(utf8_paths=True)
                opened = []
                buffer = rgb.copy()

                def open_engine(options, count, callback, context):
                    opened.append(options[0].decode())
                    self.progress = callback
                    return 0 if mode == "invalid" and len(opened) == 1 else 123

                def spec(engine, ptr):
                    out = c.cast(ptr, c.POINTER(native_worker.OutputSpec)).contents
                    out.family, out.latent_c, out.fps = b"h3", 24, 24
                    return 0

                def get_frames(engine, ptr, n, w, h, fps):
                    self.assertEqual(engine, 123)
                    if mode != "empty":
                        c.cast(ptr, c.POINTER(native_worker.RGB))[0] = buffer.ctypes.data_as(native_worker.RGB)
                        for field, value in zip((n, w, h), (7, 32, 16)):
                            c.cast(field, c.POINTER(c.c_int))[0] = value
                    return 0

                def render(engine, inputs, ptr):
                    event = native_worker.Progress(stage=native_worker.STEP_X0, steps=1, step=0)
                    self.progress(None, c.byref(event))
                    buffer.fill(0)  # The engine reuses its buffer as soon as STEP_X0 returns.
                    out = c.cast(ptr, c.POINTER(native_worker.Outputs)).contents
                    out.frames = final.ctypes.data_as(native_worker.RGB)
                    out.frame_count, out.height, out.width = final.shape[:3]
                    out.latent, out.latent_floats = latent.ctypes.data_as(native_worker.PCM), latent.size
                    return 0

                api.open_ex.side_effect = open_engine
                api.error.return_value = b"preview: invalid TAEH3 model"
                api.get_output_spec.side_effect = spec
                api.get_preview_frames = None if mode == "missing" else MagicMock(side_effect=get_frames)
                api.render.side_effect = render
                settings = dict(job)
                if mode == "disabled":
                    settings.update(preview_frames=0, options=["preview=off"])
                if mode == "single":
                    settings.update(preview_frames=1)
                native_worker.render(directory, settings, api)
                events = [json.loads(line) for line in (directory / "events.ndjson").read_text().splitlines()]
                errors = [e for e in events if e["phase"] == "preview_error"]
                self.assertEqual(len(errors), int(mode in ("missing", "empty", "invalid")))
                diagnostics = [e for e in events if e["phase"] == "preview_diagnostic"]
                self.assertEqual(len(diagnostics), int(mode == "empty"))
                self.assertEqual(events[-1]["phase"], "done")
                np.testing.assert_array_equal(np.load(directory / "frames.npy"), final)
                path = directory / "preview-1.npy"
                if mode in ("native", "single"):
                    self.assertTrue(opened[0].startswith(job["options"][0] + ":fps="))
                    np.testing.assert_array_equal(np.load(path), rgb[[0] if mode == "single" else [0, 3, 6]])
                else:
                    self.assertFalse(path.exists())
                if mode in ("missing", "disabled", "invalid"):
                    self.assertEqual(opened[-1], "preview=off")
                    if api.get_preview_frames is not None:
                        api.get_preview_frames.assert_not_called()


class SamplingTests(unittest.TestCase):
    def test_scoped_workload_uses_peak_window_references(self):
        guide = (960, 544, 90)
        loads = (((), (guide,), ()),) * 3
        work = sampling.Workload(960, 544, 226, reference_loads=loads)
        options = dict(policy="manual", manual_frames=90, overlap=22, exact_count=3, vram_reserve=0)
        plan = sampling.plan_windows(work, 3, (5600, 32768), **options)
        self.assertEqual(plan.blend, "average")
        self.assertLess(plan.gpu_mib, 5600)
        with self.assertRaisesRegex(ValueError, "Insufficient estimated CUDA VRAM"):
            shared = sampling.Workload(960, 544, 226, guides=(guide,) * 3)
            sampling.plan_windows(shared, 3, (5600, 32768), **options)

    def test_send_only_mentioned_references_and_remap(self):
        pictures = [("unused", None, None), ("hero", "hero", None)]
        videos = [("unused", None, None), ("guide", "guide", 0)]
        guides = [(("unused", 10, None, None), None), (("guide", 10, None, "sound"), 0)]
        audios = [("voice", "voice", None)]
        manifest = sampling.reference_manifest(pictures, videos) + sampling.audio_manifest(guides, videos, audios)
        parts = sampling.resolve_reference_prompts(["{{hero}} {{guide.audio}}"], manifest)
        selected = sampling.select_references(parts, manifest, pictures, guides, audios)
        self.assertEqual(selected[:4], ([pictures[1]], [guides[1]], [], ["<Picture 1> <Audio 1>"]))
        self.assertEqual(selected[-1]["<Video 2>"], "<Video 1>")
        parts = sampling.resolve_reference_prompts(["{{guide}}"], manifest)
        self.assertIsNone(sampling.select_references(parts, manifest, pictures, guides, audios)[1][0][0][3])
        parts = sampling.resolve_reference_prompts(["{{guide}} {{voice}}"], manifest)
        with self.assertRaisesRegex(ValueError, "one video and one independent audio"):
            sampling.select_references(parts, manifest, pictures, guides, audios)

    def test_window_reference_aliases_and_stable_numbering(self):
        pictures = [
            ("hero", "角色", None),
            ("street", "场景", 0),
            ("room", "场景", 1),
        ]
        videos = [("motion", "动作", 1)]
        manifest = sampling.reference_manifest(pictures, videos)
        self.assertEqual(
            sampling.resolve_reference_prompts(["{{角色}} {{场景}}", "{{角色}} {{场景}} {{动作}}"], manifest),
            ["<Picture 1> <Picture 2>", "<Picture 1> <Picture 3> <Video 1>"],
        )
        self.assertEqual([ref["tag"] for ref in sampling.visible_references(manifest, 1)],
                         ["<Picture 1>", "<Picture 3>", "<Video 1>"])
        with self.assertRaisesRegex(ValueError, "only available in window 1"):
            sampling.resolve_reference_prompts(["<Picture 1>", "<Picture 2>"], manifest)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            sampling.resolve_reference_prompts(["{{动作}}"], manifest)
        with self.assertRaisesRegex(ValueError, "no connected reference"):
            sampling.resolve_reference_prompts(["<Video 2>"], manifest)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            sampling.resolve_reference_prompts(["{{角色}}"], sampling.reference_manifest(
                [*pictures, ("another", "角色", 0)], videos))

    def test_automatic_reference_names_and_vram_clamp(self):
        pictures = sampling.connected_references({"ref_image_2": ["a", "b"]}, "全局图像", expand=lambda images: images)
        self.assertEqual([item[1] for item in pictures], ["全局图像 3", "全局图像 3.2"])
        manifest = sampling.reference_manifest(pictures, [])
        self.assertEqual(sampling.resolve_reference_prompts(["@{全局图像 3.2}"], manifest), ["<Picture 2>"])
        self.assertEqual(sampling.clamp_vram(16384, 12288, 5120), (11264, 5120))
        self.assertEqual(sampling.clamp_vram(16384, 0, 5120), (0, 5120))

    def test_linked_window_settings_and_memory(self):
        windows = [("one", 90, 22, "pin", "match_inputs"), ("two", 0, 0, "inherit", "inherit")]
        self.assertEqual(sampling.window_settings(windows), (["one", "two"], 90, 22, "pin", 2))
        self.assertEqual(sampling.window_settings(None), ([], 0, 22, "auto", None))
        with self.assertRaisesRegex(ValueError, "one window length"):
            sampling.window_settings([*windows, ("three", 107, 0, "inherit", "inherit")])
        self.assertEqual(sampling.gb_to_mib(0.5), 512)
        self.assertEqual(sampling.gb_to_mib(2), 2048)

    def test_external_sampler_selection(self):
        class Selected:
            @staticmethod
            def sample_euler():
                pass
            sampler_function = sample_euler

        self.assertEqual(sampling.sampler_name(Selected()), "euler")
        self.assertEqual(sampling.sampler_name("piflow"), "piflow")
        self.assertEqual(sampling.sampler_name("res_2s"), "res_2s")
        for name in ("euler_ancestral", "res_multistep", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "er_sde"):
            self.assertEqual(sampling.sampler_name(name), name)
        with self.assertRaisesRegex(ValueError, "supported Tela sampler"):
            sampling.sampler_name("unsupported")

    def test_audio_lock_window_validation(self):
        self.assertIsNone(sampling.parse_audio_lock_window(""))
        self.assertIsNone(sampling.parse_audio_lock_window("   "))
        self.assertEqual(sampling.parse_audio_lock_window("0.4s-2.8s", duration_ms=3750), "0.4s-2.8s")
        self.assertEqual(sampling.parse_audio_lock_window(" 400ms - 2800ms ", duration_ms=3750), "400ms-2800ms")
        self.assertEqual(sampling.parse_audio_lock_window("0s-10s", duration_ms=3750), "0s-10s")
        for bad in ("400-2800", "400.5ms-800ms", "2s-1s", "1s-1s", "-1s-2s", "1s-2s-3s", "0.4s-2s\x00"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sampling.parse_audio_lock_window(bad, duration_ms=3750)
        with self.assertRaisesRegex(ValueError, "past output duration"):
            sampling.parse_audio_lock_window("4s-5s", duration_ms=3750)

    def test_pins_keep_unmentioned_pictures_and_native_anchor_numbers(self):
        pictures = [("ref", "全局图像 1", None), ("pin", "全局图像 2", None)]
        self.assertEqual(sampling.frame_pins("none, 24", pictures, 39, first=True), {(None, "全局图像 2"): 24})
        for value in ("none, 0", "12, 12", "none, 39", "24"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sampling.frame_pins(value, pictures, 39, first=True)
        manifest = sampling.reference_manifest([*pictures, ("first", None, None), ("last", None, None)], [])
        manifest[1]["required"] = True
        for anchor in manifest[2:]:
            anchor["anchor"] = True
        kept, _, _, parts, _ = sampling.select_references(
            ["<Picture 4>"], manifest, pictures, [], [], native_anchors=True)
        self.assertEqual(kept, [pictures[1]])
        self.assertEqual(parts, ["<Picture 3>"])
        anchors = sampling.reference_manifest([("first", None, None), ("last", None, None)], [])
        for anchor in anchors:
            anchor["anchor"] = True
        _, _, _, parts, _ = sampling.select_references(["<Picture 2>"], anchors, [], [], [], native_anchors=True)
        self.assertEqual(parts, ["<Picture 2>"])

    def test_forced_audio_keeps_unmentioned_soundtrack(self):
        audio = [("wave", "全局音频 1", None)]
        manifest = sampling.audio_manifest([], [], audio)
        kept = sampling.select_references(["prompt"], manifest, [], [], audio, forced_audio=True)
        self.assertEqual(kept[2], audio)
        self.assertEqual(kept[4], {"<Audio 1>": "<Audio 1>"})

    def test_routes(self):
        self.assertEqual(sampling.reference_mode(), "T2VA")
        self.assertEqual(sampling.reference_mode(last=True), "FL2VA")
        self.assertEqual(sampling.reference_mode(audios=True, capability="Hybrid"), "Ref2VA")
        self.assertEqual(sampling.reference_mode(first=True, videos=True, audios=True), "Hybrid")
        with self.assertRaisesRegex(ValueError, "last_frame"):
            sampling.reference_mode(last=True, capability="Ref2VA")
        with self.assertRaisesRegex(ValueError, "reference_audios"):
            sampling.reference_mode(audios=True, capability="FL2VA")

    def test_prompt_order_and_literal_pipe(self):
        linked = sampling.ordered({"prompt_10": "c", "prompt_2": "b", "prompt_1": None})
        self.assertEqual(sampling.prompt_parts(["a || d", *linked]), ["a", "d", "b", "c"])
        self.assertEqual(sampling.render_prompt(["a | b"]), "a | b\n")
        self.assertEqual(sampling.prompt_parts(["first", "second", ""], strict=True),
                         ["first", "second", "second"])
        with self.assertRaisesRegex(ValueError, "at most one prompt"):
            sampling.prompt_parts(["x || y"], strict=True)
        with self.assertRaisesRegex(ValueError, "Tela Window 1"):
            sampling.prompt_parts(["", "second"], strict=True)
        with self.assertRaisesRegex(ValueError, "connected Tela Window"):
            sampling.prompt_parts([" "])

    def test_alignment_and_resource_check(self):
        self.assertEqual(sampling.layout(158, 90, 22), ((0, 90), (68, 158)))
        self.assertEqual(sampling.layout(141, 90, 22), ((0, 90), (51, 141)))
        self.assertEqual(sampling.layout(175, 107, 39), ((0, 107), (68, 175)))
        self.assertEqual(sampling.total_frames_for_windows(1, 90, 22), 90)
        self.assertEqual(sampling.total_frames_for_windows(2, 90, 22), 158)
        self.assertEqual(sampling.total_frames_for_windows(3, 90, 22), 226)
        loras = sampling.parse_loras('[{"on": true, "lora": "a.safetensors", "strength": 0.85}, {"on": false, "lora": "b.safetensors", "strength": 0.5, "mode": "merge"}]')
        self.assertEqual(loras, [
            {"on": True, "lora": "a.safetensors", "strength": 0.85, "mode": "branch"},
            {"on": False, "lora": "b.safetensors", "strength": 0.5, "mode": "merge"},
        ])
        work = sampling.Workload(960, 544, 158)
        small_ref = sampling.Workload(960, 544, 90, pictures=2, picture_megapixels=0.25)
        large_ref = sampling.Workload(960, 544, 90, pictures=2, picture_megapixels=2.0)
        self.assertGreater(large_ref.estimate(90, False)[0], small_ref.estimate(90, False)[0])
        ample = (24000, 32000)
        self.assertEqual(len(sampling.plan_windows(work, 1, ample).windows), 1)
        auto = sampling.plan_windows(work, 2, ample)
        self.assertEqual(auto.windows, ((0, 90), (68, 158)))
        self.assertEqual([item["prompt"] for item in auto.display(2)["windows"]], [1, 2])
        with self.assertRaisesRegex(ValueError, "3 prompts"):
            sampling.plan_windows(work, 3, ample, policy="manual", manual_frames=90)
        with self.assertRaisesRegex(ValueError, "system RAM"):
            sampling.plan_windows(work, 1, (24000, 2049))
        with self.assertRaisesRegex(ValueError, "CUDA VRAM"):
            sampling.plan_windows(work, 1, ample, vram_limit=512)
        limited = sampling.plan_windows(work, 1, ample, vram_limit=auto.gpu_mib)
        self.assertGreater(len(limited.windows), 1)

    def test_step_scopes(self):
        work = sampling.Workload(960, 544, 158)
        params = {"policy": "manual", "manual_frames": 90}
        single = sampling.plan_windows(sampling.Workload(960, 544, 90), 1, (24000, 32000))
        pin = sampling.plan_windows(work, 2, (24000, 32000), blend="pin", **params)
        joint = sampling.plan_windows(work, 2, (24000, 32000), blend="average", **params)
        warmup = sampling.plan_windows(work, 2, (24000, 32000), blend="warmup", **params)
        self.assertEqual(sampling.step_location(4, 8, pin)["window"], 2)
        self.assertEqual(sampling.step_location(5, 8, joint)["step"], 3)
        self.assertTrue(sampling.step_location(7, 8, warmup)["joint"])
        # res_2s emits 2-stage NFE units (2 * steps - 1 per window).
        self.assertEqual(
            [sampling.step_location(u, 7, single, sampler="res_2s") for u in (1, 3, 5, 6)],
            [{"step": s, "steps": 4} for s in (1, 2, 3, 4)],
        )
        self.assertEqual(sampling.step_location(0, 1, single, sampler="res_2s"), {"step": 1, "steps": 1})
        self.assertEqual(
            sampling.step_location(13, 14, pin, sampler="res_2s"),
            {"step": 4, "steps": 4, "window": 2, "windows": 2},
        )
        self.assertEqual(
            [sampling.step_location(u, 14, joint, sampler="res_2s")["step"] for u in (3, 7, 11, 13)],
            [1, 2, 3, 4],
        )
        self.assertEqual(
            sampling.step_location(15, 22, warmup, sampler="res_2s"),
            {"step": 4, "steps": 6, "window": 2, "windows": 2},
        )
        self.assertEqual(
            sampling.step_location(19, 22, warmup, sampler="res_2s"),
            {"step": 5, "steps": 6, "joint": True, "windows": 2},
        )
        self.assertEqual(
            sampling.step_location(21, 22, warmup, sampler="res_2s"),
            {"step": 6, "steps": 6, "joint": True, "windows": 2},
        )

    def test_dials_and_controlnet_validation(self):
        dials = sampling.parse_dials('[{"on": true, "dial": "cinematic.safetensors", "strength": 1.25, "hold": true}, {"on": false, "dial": "b.safetensors", "strength": -0.5}]')
        self.assertEqual(dials, [
            {"on": True, "dial": "cinematic.safetensors", "strength": 1.25, "hold": True},
            {"on": False, "dial": "b.safetensors", "strength": -0.5, "hold": False},
        ])
        with self.assertRaisesRegex(ValueError, "Dial strength"):
            sampling.parse_dials([{"dial": "a.safetensors", "strength": float("nan")}])
        sampling.validate_controlnet(1.5, 0.0, 0.75)
        sampling.validate_controlnet(0.0, 0.5, 0.5)
        for args in ((-0.1, 0.0, 1.0), (1.0, 0.8, 0.5), (1.0, -0.1, 0.5), (1.0, 0.0, 1.1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                sampling.validate_controlnet(*args)

    def test_prompt_only_refs_resolution(self):
        pictures = [("p1", "角色", None), ("p2", "背景", None), ("p3", "锚点", None)]
        videos = [("v1", "动作", None)]
        manifest = sampling.reference_manifest(pictures, videos) + [{"tag": "<Audio 1>", "name": "人声", "window": None}]
        manifest[2]["required"] = True
        self.assertEqual(sampling.resolve_prompt_only_refs("", manifest, 3, 1), (None, set(), set()))
        opt, sheets, guides = sampling.resolve_prompt_only_refs("@{角色}, <Video 1>", manifest, 3, 1)
        self.assertEqual((opt, sheets, guides), ("s0,g0", {0}, {0}))
        mapping = {"<Picture 2>": "<Picture 1>", "<Video 1>": "<Video 1>"}
        opt, sheets, guides = sampling.resolve_prompt_only_refs("背景, 角色, g0", manifest, 1, 1, mapping=mapping)
        self.assertEqual((opt, sheets, guides), ("s0,g0", {0}, {0}))
        for bad in ("<Audio 1>", "人声", "锚点", "s5", "g2", "不存在"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sampling.resolve_prompt_only_refs(bad, manifest, 3, 1, pinned_tags={"<Picture 3>"})

    def test_exact_window_count_disables_autosplitting_and_checks_manual_geometry(self):
        work = sampling.Workload(960, 544, 158)
        ample = (24000, 32000)
        strict = sampling.plan_windows(work, 1, ample, exact_count=2)
        self.assertEqual(strict.windows, ((0, 90), (68, 158)))
        with self.assertRaisesRegex(ValueError, "exactly 1 windows"):
            sampling.plan_windows(work, 1, ample, vram_limit=strict.gpu_mib, exact_count=1)
        with self.assertRaisesRegex(ValueError, "exactly 3 windows"):
            sampling.plan_windows(work, 1, ample, policy="manual", manual_frames=90, exact_count=3)
        with self.assertRaisesRegex(ValueError, "3 prompts"):
            sampling.plan_windows(work, 3, ample, exact_count=2)


class QuantTests(unittest.TestCase):
    STEM = "blocks.0.mlp.fc2"
    MARKER = STEM + ".comfy_quant"

    def write_model(self, path, encoding):
        data = {
            self.STEM + ".weight": np.arange(8, dtype=np.int8).reshape(2, 4),
            self.STEM + ".weight_scale": np.asarray([[1], [2]], dtype=np.float32),
            "other.weight": np.arange(200, dtype=np.float32),
        }
        if encoding is not None:
            data[self.MARKER] = np.frombuffer(encoding, dtype=np.uint8)
        save_file(data, str(path), metadata={"comfyui_tela.model_capability": "Hybrid", "test": "x"})
        return data

    def test_repair_copy_and_overwrite_preserve_payloads(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weights.safetensors"
            raw = b'{"params":{"convrot_groupsize":256,"convrot":true},"format":"int8_tensorwise"}'
            tensors = self.write_model(path, raw)
            before = path.read_bytes()
            report = checkpoint.inspect(path)
            self.assertEqual(report["capability"], "Hybrid")
            self.assertEqual(report["repairable"], 1)
            copy = checkpoint.repair(path, report["revision"])
            self.assertEqual(path.read_bytes(), before)
            self.assertTrue((path.parent / copy["file"]).exists())
            with self.assertRaisesRegex(ValueError, "already exists"):
                checkpoint.repair(path, report["revision"])
            checkpoint.repair(path, report["revision"], overwrite=True)
            for written in (path, path.parent / copy["file"]):
                fixed = load_file(str(written))
                for key, tensor in tensors.items():
                    self.assertEqual(fixed[key].tobytes(), checkpoint.CANONICAL_QUANT if key == self.MARKER else tensor.tobytes())
                self.assertEqual(checkpoint.inspect(written)["repairable"], 0)
                self.assertEqual(checkpoint.inspect(written)["capability"], "Hybrid")
            with self.assertRaisesRegex(ValueError, "changed"):
                checkpoint.repair(path, report["revision"], overwrite=True)

    def test_missing_and_different_semantics_are_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weights.safetensors"
            for data in (None, b'{"format":"int8_tensorwise","convrot":false}'):
                self.write_model(path, data)
                report = checkpoint.inspect(path)
                self.assertEqual((report["repairable"], report["blocked"]), (0, 1))
                with self.assertRaisesRegex(ValueError, "No automatically repairable"):
                    checkpoint.repair(path, report["revision"])

    def test_corrupt_header_is_rejected(self):
        with tempfile.TemporaryFile() as f:
            header = b'{"tensor":{"dtype":"I8","shape":[2],"data_offsets":[1,2]}}'
            f.write(struct.pack("<Q", len(header)) + header + b"xx")
            f.seek(0)
            with self.assertRaisesRegex(ValueError, "offsets"):
                checkpoint.read_header(f)


class RuntimeTests(unittest.TestCase):
    def test_stale_custom_path_falls_back_to_installed_engine(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            installed = base / f"v{runtime.VERSION}" / "bin" / runtime._exe_name()
            installed.parent.mkdir(parents=True)
            installed.touch()
            with patch.object(runtime, "_platform"), patch.object(runtime, "INSTALL_DIR", base), \
                 patch.dict(runtime.os.environ, {"TELA_EXECUTABLE": ""}), \
                 patch.object(runtime, "get_custom_executable", return_value=str(base / "missing")), \
                 patch.object(runtime, "_check", side_effect=[runtime.RuntimeMissing("missing"), installed]):
                self.assertEqual(runtime.discover(), installed)

    def test_unverified_manual_archive_is_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tela.zip"
            path.write_bytes(b"not the official release")
            with patch.object(runtime, "_platform"), patch.object(runtime.sys, "platform", "win32"), \
                 patch.object(runtime, "_extract") as extract:
                with self.assertRaisesRegex(ValueError, "official Tela"):
                    runtime.install_archive(path)
                extract.assert_not_called()

    def test_verified_archive_keeps_previous_engine_if_activation_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            archive = base / "tela.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("engine/bin/tela.exe", b"new engine")
            checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
            target = base / f"v{runtime.VERSION}"
            existing = target / "bin" / "tela.exe"
            existing.parent.mkdir(parents=True)
            existing.write_bytes(b"old engine")

            def probe(executable):
                if executable == existing:
                    raise RuntimeError("Unable to open activated engine")
                return runtime.Runtime(executable, executable, executable.parent.parent, runtime.VERSION)

            with patch.object(runtime, "_platform"), patch.object(runtime.sys, "platform", "win32"), \
                 patch.object(runtime, "INSTALL_DIR", base), patch.object(runtime, "_check", side_effect=probe), \
                 patch.dict(runtime.RELEASES, {"win32": (archive.name, checksum)}):
                with self.assertRaisesRegex(RuntimeError, "Unable to open"):
                    runtime.install_archive(archive)
            self.assertEqual(existing.read_bytes(), b"old engine")

    def test_compatible_patch_releases_require_abi_5_and_native_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tokenizer = root / "assets" / "qwen2-tokenizer"
            tokenizer.mkdir(parents=True)
            for filename in ("vocab.json", "merges.txt"):
                (tokenizer / filename).touch()
            for version in ("0.5.5", "0.5.6", "0.5.7", "0.5.12", "0.5.16", "0.5.19", "0.5.20", "0.5.21", "0.5.22", "0.5.26", "0.6.0", "0.6.1"):
                with self.subTest(version=version):
                    cli = CompletedProcess([], 0, f"sfumato tela {version} (abi v5)\n", "")
                    native = CompletedProcess([], 0, "5\n", "")
                    with patch.object(runtime, "_run", side_effect=[cli, native]) as run:
                        result = runtime._validate(root / f"tela-{version}", root / "library", (), (), "")
                        self.assertEqual(result.version, version)
                        self.assertEqual(run.call_count, 2)
            for version, abi in (("0.5.4", 5), ("0.7.0", 5), ("0.5.7-rc1", 5), ("0.5.8", 6)):
                with self.subTest(version=version, abi=abi):
                    cli = CompletedProcess([], 0, f"sfumato tela {version} (abi v{abi})\n", "")
                    with patch.object(runtime, "_run", return_value=cli) as run:
                        with self.assertRaisesRegex(RuntimeError, "use a stable Tela version"):
                            runtime._validate(root / f"tela-{version}", root / "library", (), (), "")
                        self.assertEqual(run.call_count, 1)
            cli = CompletedProcess([], 0, "sfumato tela 0.5.9 (abi v5)\n", "")
            invalid = CompletedProcess([], 1, "", "Incompatible structure size")
            with patch.object(runtime, "_run", side_effect=[cli, invalid]):
                with self.assertRaisesRegex(RuntimeError, "Incompatible structure size"):
                    runtime._validate(root / "tela-0.5.9", root / "library", (), (), "")

    def test_bad_download_checksum_does_not_pass(self):
        class Response(io.BytesIO):
            headers = {"Content-Length": "3"}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "archive"
            with patch.object(runtime, "urlopen", side_effect=[Response(b"bad"), Response(b"zip")]):
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    runtime._download(output, "archive", hashlib.sha256(b"zip").hexdigest(), lambda event: None)
                runtime._download(output, "archive", hashlib.sha256(b"zip").hexdigest(), lambda event: None)
                self.assertEqual(output.read_bytes(), b"zip")

    def test_zip_extraction_and_invalid_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "runtime.zip"
            dest = Path(directory) / "stage"
            dest.mkdir()
            with zipfile.ZipFile(archive, "w") as zip_file:
                zip_file.writestr("bin/tela.exe", b"expected")
            runtime._extract(archive, dest)
            self.assertEqual((dest / "bin" / "tela.exe").read_bytes(), b"expected")
            with zipfile.ZipFile(archive, "w") as zip_file:
                zip_file.writestr("../unexpected", b"bad")
            with self.assertRaisesRegex(RuntimeError, "Invalid path"):
                runtime._extract(archive, dest)

    def test_cuda_variant_selection_and_upgrade_flow(self):
        with patch.dict(runtime.os.environ, {"TELA_CUDA": "cu134"}):
            self.assertEqual(runtime._cuda_variant(), "cu134")
            self.assertIn("cu134", runtime._release_asset("linux")[0])
        with patch.dict(runtime.os.environ, {"TELA_CUDA": "cu128"}):
            self.assertEqual(runtime._cuda_variant(), "cu128")
            self.assertIn("cu128", runtime._release_asset("win32")[0])
        with patch.dict(runtime.os.environ, {"TELA_CUDA": "cu999"}):
            with self.assertRaisesRegex(ValueError, "TELA_CUDA"):
                runtime._cuda_variant()
        smi_13 = CompletedProcess([], 0, "| NVIDIA-SMI 580.12  Driver Version: 580.12  CUDA Version: 13.4 |\n", "")
        smi_12 = CompletedProcess([], 0, "| NVIDIA-SMI 570.12  Driver Version: 570.12  CUDA Version: 12.8 |\n", "")
        with patch.dict(runtime.os.environ, {"TELA_CUDA": ""}), patch.object(runtime.subprocess, "run", return_value=smi_13):
            self.assertEqual(runtime._cuda_variant(), "cu134")
        with patch.dict(runtime.os.environ, {"TELA_CUDA": ""}), patch.object(runtime.subprocess, "run", return_value=smi_12):
            self.assertEqual(runtime._cuda_variant(), "cu128")
        with patch.dict(runtime.os.environ, {"TELA_CUDA": ""}), patch.object(runtime.subprocess, "run", side_effect=OSError):
            self.assertEqual(runtime._cuda_variant(), "cu128")
        self.assertEqual(len(runtime._accepted_checksums("linux")), 2)
        self.assertEqual(len(runtime._accepted_checksums("win32")), 2)
        with patch.dict(runtime.os.environ, {"TELA_EXECUTABLE": ""}), \
             patch.object(runtime, "get_custom_executable", return_value=""):
            self.assertTrue(runtime.update_available("0.5.16"))
            self.assertTrue(runtime.update_available("0.5.19"))
            self.assertFalse(runtime.update_available(runtime.VERSION))
        with patch.dict(runtime.os.environ, {"TELA_EXECUTABLE": "/custom/tela"}):
            self.assertFalse(runtime.update_available("0.5.16"))
            with self.assertRaisesRegex(RuntimeError, "TELA_EXECUTABLE"):
                runtime.ensure(0, upgrade=True)
        old = runtime.Runtime(Path("/tmp/tela"), Path("/tmp/libh3.so"), Path("/tmp"), "0.5.16")
        new = runtime.Runtime(Path("/tmp/tela19"), Path("/tmp/libh3.so"), Path("/tmp"), runtime.VERSION)
        with patch.dict(runtime.os.environ, {"TELA_EXECUTABLE": "", "TELA_AUTO_DOWNLOAD": "1"}), \
             patch.object(runtime, "get_custom_executable", return_value=""), \
             patch.object(runtime, "discover", return_value=old), \
             patch.object(runtime, "doctor", return_value={"version": "0.5.16"}), \
             patch.object(runtime, "_install", return_value=(new, {"version": runtime.VERSION})) as install:
            self.assertEqual(runtime.ensure(0, upgrade=False)[0], old)
            install.assert_not_called()
            self.assertEqual(runtime.ensure(0, upgrade=True)[0], new)
            install.assert_called_once()

    def test_check_discovers_libtela_and_falls_back_to_libh3(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            exe = root / "bin" / "tela"
            exe.parent.mkdir(parents=True)
            exe.touch()
            lib_dir = root / "lib"
            lib_dir.mkdir()
            libh3 = lib_dir / "libh3.so"
            libh3.touch()
            with patch.object(runtime.sys, "platform", "linux"), \
                 patch.object(runtime, "_validate", side_effect=lambda e, l, *_: l):
                self.assertEqual(runtime._check(exe), libh3.resolve())
                libtela = lib_dir / "libtela.so"
                libtela.touch()
                self.assertEqual(runtime._check(exe), libtela.resolve())


class NativeWorkerTests(unittest.TestCase):
    def _mock_lib(self, prefix):
        class Fn:
            def __init__(self, value=None):
                self.value = value
                self.argtypes = None
                self.restype = None
            def __call__(self, *args):
                return self.value

        class Lib:
            pass

        lib = Lib()
        setattr(lib, f"{prefix}_abi_version", Fn(5))
        for name, struct_cls in (
            ("inputs", native_worker.Inputs), ("outputs", native_worker.Outputs),
            ("picture", native_worker.Picture), ("video", native_worker.Video),
            ("audio_ref", native_worker.AudioRef), ("output_spec", native_worker.OutputSpec),
            ("progress_event", native_worker.Progress),
        ):
            setattr(lib, f"{prefix}_{name}_bytes", Fn(c.sizeof(struct_cls)))
        for name in ("open_ex", "get_output_spec", "render", "set_progress", "error", "close"):
            setattr(lib, f"{prefix}_{name}", Fn())
        return lib

    def test_dual_prefix_abi_binding_and_utf8_option_encoding(self):
        lib = self._mock_lib("tela")
        lib.tela_get_preview_frames = MagicMock()
        abi_new, api_new = native_worker.bind_api(lib)
        self.assertEqual(len(api_new.get_preview_frames.argtypes), 6)
        self.assertIs(api_new.get_preview_frames.argtypes[1], c.POINTER(native_worker.RGB))
        self.assertEqual((abi_new, api_new.prefix, api_new.utf8_paths), (5, "tela", True))
        abi_old, api_old = native_worker.bind_api(self._mock_lib("h3"))
        self.assertIsNone(api_old.get_preview_frames)
        self.assertEqual((abi_old, api_old.prefix, api_old.utf8_paths), (5, "h3", False))
        with self.assertRaisesRegex(RuntimeError, "tela_abi_version"):
            native_worker.bind_api(object())
        with patch.object(native_worker.os, "name", "nt"):
            encoded = native_worker._native_option("checkpoint=C:\\模型\\h3.safetensors", utf8_paths=True)
            self.assertEqual(encoded, "checkpoint=C:\\模型\\h3.safetensors".encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
