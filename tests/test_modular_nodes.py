import asyncio
import importlib
import importlib.util
import inspect
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
PKG = "comfyui_tela_testpkg"


def _build_stubs():
    stubs = {}

    class _Item:
        def __init__(self, kind, id_name, **kwargs):
            self.kind = kind
            self.id = id_name
            self.kwargs = kwargs

    def _make_type(kind):
        class _Type:
            @staticmethod
            def Input(id_name, *args, **kwargs):
                return _Item(kind, id_name, args=args, **kwargs)

            @staticmethod
            def Output(id_name, *args, **kwargs):
                return _Item(kind, id_name, args=args, **kwargs)
        return _Type

    io_mod = types.SimpleNamespace(
        ComfyNode=type("ComfyNode", (), {}),
        Schema=lambda **kwargs: types.SimpleNamespace(**kwargs),
        NodeOutput=lambda *args, **kwargs: types.SimpleNamespace(args=args, kwargs=kwargs),
        Custom=lambda name: _make_type(name),
        Combo=_make_type("COMBO"),
        Int=_make_type("INT"),
        Float=_make_type("FLOAT"),
        Boolean=_make_type("BOOLEAN"),
        String=_make_type("STRING"),
        Image=_make_type("IMAGE"),
        Video=_make_type("VIDEO"),
        Audio=_make_type("AUDIO"),
        Latent=_make_type("LATENT"),
        Sampler=_make_type("SAMPLER"),
        Sigmas=_make_type("SIGMAS"),
        MultiType=types.SimpleNamespace(
            Input=lambda first, types_list, **kwargs: _Item(
                "MULTI", first.id if isinstance(first, _Item) else first, inner=first, types=types_list, **kwargs
            )
        ),
        Autogrow=types.SimpleNamespace(
            TemplatePrefix=lambda item, **kwargs: (item, kwargs),
            Input=lambda id_name, **kwargs: _Item("AUTOGROW", id_name, **kwargs),
        ),
        Hidden=types.SimpleNamespace(unique_id="UNIQUE_ID", dynprompt="DYNPROMPT"),
    )
    comfy_api = types.ModuleType("comfy_api")
    comfy_api_latest = types.ModuleType("comfy_api.latest")
    comfy_api_latest.io = io_mod
    comfy_api_latest.ComfyExtension = type("ComfyExtension", (), {})
    comfy_api.latest = comfy_api_latest

    comfy_mod = types.ModuleType("comfy")
    for name in ("latent_formats", "model_management", "model_sampling", "samplers", "sd", "system_memory", "utils"):
        sub = types.ModuleType(f"comfy.{name}")
        setattr(comfy_mod, name, sub)
        stubs[f"comfy.{name}"] = sub
    comfy_mod.model_management.InterruptProcessingException = type("InterruptProcessingException", (Exception,), {})

    class _RouteTable:
        def __init__(self):
            self.handlers = {}

        def get(self, path):
            return lambda fn: self.handlers.setdefault(("GET", path), fn)

        def post(self, path):
            return lambda fn: self.handlers.setdefault(("POST", path), fn)

    aiohttp_mod = types.ModuleType("aiohttp")
    aiohttp_mod.web = types.SimpleNamespace(
        json_response=lambda data, status=200: types.SimpleNamespace(data=data, status=status),
    )

    folder_paths = types.ModuleType("folder_paths")
    folder_paths.get_filename_list = lambda _cat: []
    folder_paths.models_dir = None

    server_mod = types.ModuleType("server")
    server_mod.PromptServer = types.SimpleNamespace(instance=types.SimpleNamespace(routes=_RouteTable(), client_id=None))

    numpy_mod = types.ModuleType("numpy")
    pil_mod = types.ModuleType("PIL")
    pil_mod.Image = types.SimpleNamespace()
    torch_mod = types.ModuleType("torch")

    stubs.update({
        "comfy_api": comfy_api,
        "comfy_api.latest": comfy_api_latest,
        "comfy": comfy_mod,
        "aiohttp": aiohttp_mod,
        "folder_paths": folder_paths,
        "server": server_mod,
        "numpy": numpy_mod,
        "PIL": pil_mod,
        "torch": torch_mod,
    })
    return stubs


def _load_package():
    stubs = _build_stubs()
    saved = {name: sys.modules.get(name) for name in list(sys.modules) if name == PKG or name.startswith(PKG + ".")}
    for name in stubs:
        saved.setdefault(name, sys.modules.get(name))
        sys.modules[name] = stubs[name]
    try:
        spec = importlib.util.spec_from_file_location(
            PKG, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
        )
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[PKG] = pkg
        spec.loader.exec_module(pkg)
        node = importlib.import_module(f"{PKG}.node")
        runtime = importlib.import_module(f"{PKG}.runtime")
        return pkg, node, runtime, saved
    except BaseException:
        _restore_modules(saved)
        raise


def _restore_modules(saved):
    for name in list(sys.modules):
        if name == PKG or name.startswith(PKG + "."):
            sys.modules.pop(name, None)
    for name, original in saved.items():
        if original is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = original


def _input_default(item):
    if item.kind == "MULTI" and hasattr(item.kwargs.get("inner"), "kwargs"):
        return item.kwargs["inner"].kwargs.get("default")
    return item.kwargs.get("default")


class ModularNodesAndRoutesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg, cls.node, cls.runtime, cls._saved = _load_package()

    @classmethod
    def tearDownClass(cls):
        _restore_modules(cls._saved)

    def test_extension_registers_status_and_advanced_options_nodes(self):
        ext = asyncio.run(self.pkg.comfy_entrypoint())
        nodes = asyncio.run(ext.get_node_list())
        ids = {cls.define_schema().node_id for cls in nodes}
        expected = {
            "ComfyTelaH3Sampler", "ComfyTelaLatentDecode", "ComfyTelaWindow", "ComfyTelaAdvancedOptions",
            "ComfyTelaLoraLoader", "ComfyTelaDialLoader", "ComfyTelaControlNet", "ComfyTelaGuidance", "ComfyTelaSpectralTracing",
            "ComfyTelaPreview", "ComfyTelaStatus",
            "ComfyTelaEngineManager", "ComfyTelaModelInspector", "ComfyTelaRelayVSR", "ComfyTelaVideoDub",
        }
        self.assertEqual(ids, expected)

    def test_preview_is_native_only_and_prefers_local_int8(self):
        n = self.node
        b = n.backend
        int8 = "taeh3_decoder_int8.safetensors"
        stock = "taeh3.safetensors"
        files = {"vae_approx": [stock, "other.safetensors", "taeh3.pt"], "vae": [int8]}
        with patch.object(b.folder_paths, "get_filename_list", side_effect=lambda cat: files[cat]), \
                patch.object(b.folder_paths, "get_full_path_or_raise", side_effect=lambda cat, file: file, create=True):
            inputs = {i.id: i for i in n.TelaPreview.define_schema().inputs}
            self.assertNotIn("preview_method", inputs)
            self.assertEqual(inputs["taeh3_model"].kwargs["options"], ["auto", stock, int8])
            self.assertEqual(b.taeh3_path("auto").name, int8)
            self.assertEqual(b.taeh3_path(stock).name, stock)
            with self.assertRaisesRegex(ValueError, "unavailable"):
                b.taeh3_path("other.safetensors")
            files.update(vae=[], vae_approx=[])
            self.assertIs(n.TelaPreview.validate_inputs(stock), True)
            with self.assertRaisesRegex(ValueError, "unavailable"):
                b.taeh3_path(stock)
            with self.assertRaisesRegex(ValueError, int8):
                b.taeh3_path("auto")
        prompt = types.SimpleNamespace(original_prompt={
            "2": {"class_type": "Reroute", "inputs": {"input": ["1", 3]}},
            "3": {"class_type": n.PREVIEW_ID, "inputs": {"preview": ["2", 0], "preview_frames": 4}},
        })
        self.assertEqual(n._preview_settings(prompt, "1")["preview_frames"], 4)
        self.assertEqual(n._preview_settings(prompt, "4")["preview_frames"], 0)
        data = {"history": [{"frames": ["jpeg"]}], "config": n._preview_config()}
        ui = n.TelaPreview.execute(data, fps=12).kwargs["ui"]["tela_preview"][0]
        self.assertNotIn("error", ui)
        self.assertEqual(ui["fps"], 12)
        changed = n.TelaPreview.execute(data, preview_frames=2).kwargs["ui"]["tela_preview"][0]
        self.assertIn("sampler again", changed["error"])

    def test_sampler_and_advanced_options_schema_and_defaults(self):
        schema = self.node.TelaH3Sampler.define_schema()
        input_map = {item.id: item for item in schema.inputs}
        input_ids = list(input_map)
        self.assertEqual(input_ids, [
            "checkpoint", "text_encoder", "video_vae", "audio_vae",
            "width", "height", "windows",
            "attention", "scheduler", "ref_image_size",
            "execution_mode", "group_size", "continuation", "return_latent", "archive_latents",
            "seed", "steps",
            "first_frame", "last_frame", "reference_images", "reference_videos", "reference_audios",
            "source_audio", "sampler", "sigmas",
            "loras", "dials", "controlnet", "guidance", "advanced_options", "spectral",
        ])
        self.assertEqual(_input_default(input_map["ref_image_size"]), "auto")
        self.assertEqual(_input_default(input_map["execution_mode"]), "native")
        self.assertEqual(_input_default(input_map["group_size"]), 6)
        self.assertEqual(_input_default(input_map["continuation"]), "overlap_video")
        self.assertIs(_input_default(input_map["return_latent"]), False)
        self.assertIs(_input_default(input_map["archive_latents"]), False)

        output_ids = [item.id for item in schema.outputs]
        self.assertEqual(output_ids, ["video_latent", "audio", "images", "preview", "video", "status", "tela_latent"])

        adv_schema = self.node.TelaAdvancedOptions.define_schema()
        adv_map = {item.id: item for item in adv_schema.inputs}
        adv_inputs = list(adv_map)
        self.assertEqual(len(adv_inputs), len(set(adv_inputs)))
        self.assertTrue(set(adv_inputs).isdisjoint(set(input_ids)))
        self.assertEqual(adv_inputs, [
            "native_sampler", "window_count", "reference_selection", "audio_mode", "output_mode",
            "vram_limit_gb", "ram_budget_gb", "video_vram_reserve_gb", "video_ram_reserve_gb",
            "cfg", "negative_prompt", "video_shift", "audio_shift",
            "swiglu_quant", "spark_reblock_reuse", "plato_key",
            "keyframe_until", "prompt_only_refs",
            "use_guide_audio", "audio_lock_window",
            "resume_groups", "retry_group_oom",
            "refiner_residency", "cuda_graph", "step_cache", "prefix_noise_aug",
            "reuse_cached_latent",
        ])
        self.assertEqual(_input_default(adv_map["native_sampler"]), "euler")
        self.assertEqual(_input_default(adv_map["window_count"]), "match_inputs")
        self.assertEqual(_input_default(adv_map["reference_selection"]), "mentioned")
        self.assertEqual(_input_default(adv_map["audio_mode"]), "generate")
        self.assertEqual(_input_default(adv_map["output_mode"]), "auto")
        self.assertEqual(_input_default(adv_map["video_vram_reserve_gb"]), 0.0)
        self.assertEqual(_input_default(adv_map["video_ram_reserve_gb"]), 0.0)
        self.assertIs(_input_default(adv_map["swiglu_quant"]), False)
        self.assertEqual(_input_default(adv_map["refiner_residency"]), "auto")
        self.assertEqual(_input_default(adv_map["cuda_graph"]), "off")
        self.assertEqual(_input_default(adv_map["step_cache"]), "off")
        self.assertEqual(_input_default(adv_map["prefix_noise_aug"]), 0.0)
        self.assertTrue(adv_map["negative_prompt"].kwargs.get("force_input"))
        self.assertTrue(adv_map["negative_prompt"].kwargs.get("optional"))

        # Sampler execute() defaults match when TelaAdvancedOptions is disconnected.
        params = inspect.signature(self.node.TelaH3Sampler.execute).parameters
        self.assertEqual(params["native_sampler"].default, "euler")
        self.assertEqual(params["window_count"].default, "match_inputs")
        self.assertEqual(params["reference_selection"].default, "mentioned")
        self.assertEqual(params["audio_mode"].default, "generate")
        self.assertEqual(params["output_mode"].default, "auto")
        self.assertEqual(params["continuation"].default, "overlap_video")
        self.assertEqual(params["video_vram_reserve_gb"].default, 0.0)
        self.assertEqual(params["video_ram_reserve_gb"].default, 0.0)
        self.assertIs(params["swiglu_quant"].default, False)
        self.assertEqual(params["refiner_residency"].default, "auto")
        self.assertEqual(params["cuda_graph"].default, "off")
        self.assertEqual(params["step_cache"].default, "off")
        self.assertIs(params["reuse_cached_latent"].default, True)
        self.assertIsNone(params["guidance"].default)

    def test_advanced_options_validates_and_emits_typed_dict(self):
        defaults = self.node.TelaAdvancedOptions.execute().args[0]
        self.assertEqual(defaults["_kind"], "advanced")
        self.assertEqual(defaults["native_sampler"], "euler")
        self.assertEqual(defaults["window_count"], "match_inputs")
        self.assertEqual(defaults["reference_selection"], "mentioned")
        self.assertEqual(defaults["audio_mode"], "generate")
        self.assertEqual(defaults["output_mode"], "auto")
        self.assertEqual(defaults["video_vram_reserve_gb"], 0.0)
        self.assertEqual(defaults["video_ram_reserve_gb"], 0.0)
        self.assertIs(defaults["swiglu_quant"], False)
        self.assertEqual(defaults["negative_prompt"], "")

        out = self.node.TelaAdvancedOptions.execute(
            native_sampler="res_2s", window_count="auto", reference_selection="connected",
            audio_mode="forced", output_mode="video",
            vram_limit_gb=12.0, ram_budget_gb=32.0, cfg=2.5, negative_prompt="blurry",
            video_shift=10.0, swiglu_quant=True, refiner_residency="host", cuda_graph="auto",
            keyframe_until=0.4, audio_lock_window="0.4s-1.2s", step_cache="liteca",
        ).args[0]
        self.assertEqual(out["native_sampler"], "res_2s")
        self.assertEqual(out["negative_prompt"], "blurry")
        self.assertIs(out["swiglu_quant"], True)
        self.assertEqual(out["refiner_residency"], "host")
        self.assertEqual(out["cuda_graph"], "auto")
        self.assertEqual(out["step_cache"], "liteca")

        for bad in (
            {"native_sampler": "unknown_sampler"},
            {"window_count": "fixed"},
            {"reference_selection": "all"},
            {"audio_mode": "mute"},
            {"output_mode": "gif"},
            {"refiner_residency": "disk"},
            {"cuda_graph": "force"},
            {"step_cache": "tea"},
            {"cfg": 0.5},
            {"video_shift": 0.0},
            {"keyframe_until": 1.5},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.node.TelaAdvancedOptions.execute(**bad)

        with self.assertRaises(ValueError):
            self.node._unpack_options({"_kind": "other"}, "advanced", "Tela Advanced Options")
        with self.assertRaises(ValueError):
            self.node._unpack_options("bad", "advanced", "Tela Advanced Options")

    def test_spectral_options_and_default_window_path(self):
        n = self.node
        config = n.TelaSpectralTracing.execute
        plan = types.SimpleNamespace(windows=[(0, 90)], window_frames=90, overlap=22, blend="pin")
        options = n.sampling.render_window_options
        adapt = n.sampling.spectral_option_for_engine
        for opt in (None, config(mode="off").args[0]["option"]):
            self.assertEqual(options(plan, opt), ["window-frames=90", "window-overlap=22", "window-blend=pin"])
        self.assertEqual(options(plan, config().args[0]["option"]), ["spectral=on:0.01:0"])
        self.assertEqual(config(delta=0.02, min_scale=0.6).args[0]["option"], "on:0.02:0.6")
        self.assertEqual(config("on", delta=0.25, min_scale=0.0).args[0]["option"], "on:0.25:0")
        self.assertEqual(config("speed", delta=0.02, min_scale=0.5).args[0]["option"], "speed:0.02:0.5")
        for schedule in ("0.65@0,1.0@2", "30x52@0,46x80@2"):
            self.assertEqual(config("fixed", schedule=schedule).args[0]["option"], "on:" + schedule)
            self.assertEqual(config("speed_fixed", schedule=schedule).args[0]["option"], "speed:" + schedule)
            self.assertEqual(adapt("on:" + schedule, 23), "fixed:" + schedule)
            self.assertEqual(adapt("on:" + schedule, 24), "on:" + schedule)
            self.assertEqual(adapt("fixed:" + schedule, 26), "on:" + schedule)
            self.assertEqual(adapt("speed:" + schedule, 24), "speed:" + schedule)
        with self.assertRaisesRegex(ValueError, "0.5.24"):
            adapt("speed:0.01:0", 23)
        with self.assertRaisesRegex(ValueError, "0.5.23"):
            adapt("on:0.01:0", 22)
        for schedule in ("", "0.65@1", "1@0,1@0", "31x52@0", "0@0", "2@0", "1@0,0.5@1", "30x52@0,28x54@1"):
            with self.assertRaises(ValueError):
                config("fixed", schedule=schedule)
        for delta, minimum in [(0, 0), (0.26, 0), (1, 0), (0.1, -1), (0.1, 1.1)]:
            with self.assertRaises(ValueError):
                config("on", delta, minimum)
        plan.windows.append((68, 158))
        with self.assertRaisesRegex(ValueError, "one native window"):
            options(plan, "on")

    def test_decode_guard_stops_before_long_sampling(self):
        import tempfile
        from unittest.mock import MagicMock
        n = self.node
        b = n.backend
        plan = n.sampling.plan_windows(n.sampling.Workload(928, 1664, 260, file_output=True),
                                       1, (32000, 16000), ram_reserve=4085)
        for phase, free in [("before worker", [4720]), ("sampling start", [16000, 4720]),
                            ("first step", [16000, 9000, 4720])]:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                events = [{'phase': 'sample', 'total': 25}, {'phase': 'step', 'index': 0, 'total': 25}]
                (root / "events.ndjson").write_text("".join(json.dumps(e) + "\n" for e in events))
                proc = MagicMock()
                proc.poll.return_value = None
                with (patch.object(b.system_memory, "virtual_memory_available", create=True,
                                   side_effect=[x << 20 for x in free]),
                      patch.object(b, "model_management"), patch.object(b, "utils"),
                      patch.object(b.subprocess, "Popen", return_value=proc) as launch,
                      patch.object(b, "_stop") as stop, self.assertRaisesRegex(RuntimeError, phase)):
                    b.run_worker(root, MagicMock(), {"preview_frames": 0}, plan, lambda e: None)
                if phase == "before worker":
                    launch.assert_not_called()
                else:
                    stop.assert_called_once_with(proc)

    def test_controlnet_and_spectral_worker_arguments_and_legacy_fallback(self):
        n = self.node
        engine = types.SimpleNamespace(version="0.5.26", root=ROOT, library="libtela")
        resources = dict(version=engine.version, vram_mib=24000, ram_mib=64000, has_image_tools=True)
        hidden = types.SimpleNamespace(unique_id="1", dynprompt=None)
        config = n.TelaSpectralTracing.execute().args[0]
        fixed_cfg = n.TelaSpectralTracing.execute("fixed", schedule="0.65@0,1.0@2").args[0]
        speed_cfg = n.TelaSpectralTracing.execute("speed", delta=0.02, min_scale=0.5).args[0]
        windows = [("test", 90, 22, "inherit", "inherit", [], [], "2", [], "")]

        def render(spectral=None, **kwargs):
            return n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                           attention="spark", spectral=spectral, **kwargs).args[5]

        with (patch.object(n.TelaH3Sampler, "hidden", hidden, create=True),
              patch.object(n, "model_management", InterruptProcessingException=InterruptedError),
              patch.object(n.system_memory, "virtual_memory_available", return_value=64000 << 20, create=True),
              patch.object(n.folder_paths, "get_temp_directory", return_value=ROOT, create=True),
              patch.object(n.backend, "model_path", return_value=Path(__file__)),
              patch.object(n.headers, "inspect", return_value=dict(capability=None, blocked=0, repairable=0)),
              patch.object(n.backend, "cuda_device", return_value=0),
              patch.object(n.runtime, "ensure", return_value=(engine, resources)),
              patch.object(n.backend, "run_worker", return_value={"phase": "done"}) as worker,
              patch.object(n.backend, "outputs", return_value=(None, None, None))):
            control = dict(path="union.safetensors", media=object(), strength=0.8, start=0, end=0.75)
            with patch.object(n.backend, "write_control_media", return_value="pose.mkv"):
                render(controlnet=control)
            job = worker.call_args.args[2]
            self.assertEqual(job["frames"], 90)
            self.assertIn("controlnet=union.safetensors:0.8:0:0.75", job["options"])
            self.assertIn("control=pose.mkv", job["options"])
            self.assertFalse(any(opt.startswith("window-") for opt in job["options"]))

            self.assertEqual(render(config)["spectral"], "on:0.01:0")
            job = worker.call_args.args[2]
            self.assertEqual(job["frames"], 90)
            self.assertIn("spectral=on:0.01:0", job["options"])
            self.assertIn("spark=on", job["options"])
            self.assertFalse(any(opt.startswith("window-") for opt in job["options"]))

            self.assertEqual(render(fixed_cfg)["spectral"], "on:0.65@0,1.0@2")
            self.assertIn("spectral=on:0.65@0,1.0@2", worker.call_args.args[2]["options"])
            self.assertEqual(render(speed_cfg)["spectral"], "speed:0.02:0.5")
            self.assertIn("spectral=speed:0.02:0.5", worker.call_args.args[2]["options"])

            engine.version = resources["version"] = "0.5.23"
            self.assertEqual(render(fixed_cfg)["spectral"], "fixed:0.65@0,1.0@2")
            self.assertIn("spectral=fixed:0.65@0,1.0@2", worker.call_args.args[2]["options"])
            with self.assertRaisesRegex(ValueError, "0.5.24"):
                render(speed_cfg)

            engine.version = resources["version"] = "0.5.22"
            with self.assertRaisesRegex(ValueError, "0.5.23"):
                render(config)
            self.assertIsNone(render()["spectral"])
            options = worker.call_args.args[2]["options"]
            self.assertIn("window-frames=90", options)
            self.assertFalse(any(opt.startswith("spectral=") for opt in options))

    def test_liteca_step_cache_cfg_guard_and_v1_metadata(self):
        import struct
        import tempfile

        n = self.node
        engine = types.SimpleNamespace(version="0.6.1", root=ROOT, library="libtela")
        resources = dict(version=engine.version, vram_mib=24000, ram_mib=64000, has_image_tools=True)
        hidden = types.SimpleNamespace(unique_id="1", dynprompt=None)
        windows = [("test", 90, 22, "inherit", "inherit", [], [], "2", [], "")]
        liteca_adv = n.TelaAdvancedOptions.execute(step_cache="liteca").args[0]
        aug_adv = n.TelaAdvancedOptions.execute(prefix_noise_aug=0.08).args[0]

        with (patch.object(n.TelaH3Sampler, "hidden", hidden, create=True),
              patch.object(n, "model_management", InterruptProcessingException=InterruptedError),
              patch.object(n.system_memory, "virtual_memory_available", return_value=64000 << 20, create=True),
              patch.object(n.folder_paths, "get_temp_directory", return_value=ROOT, create=True),
              patch.object(n.backend, "model_path", return_value=Path(__file__)),
              patch.object(n.headers, "inspect", return_value=dict(capability=None, blocked=0, repairable=0)),
              patch.object(n.backend, "cuda_device", return_value=0),
              patch.object(n.runtime, "ensure", return_value=(engine, resources)),
              patch.object(n.backend, "run_worker", return_value={"phase": "done"}) as worker,
              patch.object(n.backend, "outputs", return_value=(None, None, None))):
            # Active LiteCa on 25-step euler passes step-cache=liteca even on 0.6.1 (cross-minor version).
            summary = n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                              advanced_options=liteca_adv).args[5]
            self.assertEqual(summary["step_cache"], "liteca")
            self.assertIn("step-cache=liteca", worker.call_args.args[2]["options"])

            # Tela 0.6.0+ prefix-noise-aug passes through and is rejected on Video Dub or < 0.6.0.
            aug_summary = n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                                  advanced_options=aug_adv).args[5]
            self.assertAlmostEqual(aug_summary["prefix_noise_aug"], 0.08)
            self.assertIn("prefix-noise-aug=0.08", worker.call_args.args[2]["options"])
            with self.assertRaisesRegex(ValueError, "Tela Video Dub"):
                n.TelaVideoDub.execute(
                    video=object(), prompt="rain", checkpoint="a.safetensors",
                    text_encoder="b.safetensors", video_vae="c.safetensors", audio_vae="d.safetensors",
                    advanced_options=aug_adv,
                )
            engine.version = resources["version"] = "0.5.26"
            with self.assertRaisesRegex(ValueError, "0.6.0"):
                n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                        advanced_options=aug_adv)
            engine.version = resources["version"] = "0.6.1"

            # Soft bypasses emit a warning and omit step-cache=liteca.
            low_step = n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 8,
                                               advanced_options=liteca_adv).args[5]
            self.assertEqual(low_step["step_cache"], "off")
            self.assertNotIn("step-cache=liteca", worker.call_args.args[2]["options"])
            self.assertTrue(any("at least 10 steps" in w for w in low_step["warnings"]))

            lcm_adv = n.TelaAdvancedOptions.execute(native_sampler="lcm", step_cache="liteca").args[0]
            stoch = n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                            advanced_options=lcm_adv).args[5]
            self.assertEqual(stoch["step_cache"], "off")
            self.assertTrue(any("deterministic 1-stage sampler" in w for w in stoch["warnings"]))

            # Hard conflicts fail before model access.
            with self.assertRaisesRegex(ValueError, "Spectral Tracing"):
                n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                        advanced_options=liteca_adv,
                                        spectral=n.TelaSpectralTracing.execute().args[0])
            with self.assertRaisesRegex(ValueError, "ControlNet"):
                n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                        advanced_options=liteca_adv, controlnet={})

            # CFG > 1.0 requires non-empty negative prompt upfront.
            cfg_no_neg = n.TelaAdvancedOptions.execute(cfg=4.5, negative_prompt="   ").args[0]
            with self.assertRaisesRegex(ValueError, "non-empty Negative Prompt"):
                n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                        advanced_options=cfg_no_neg)
            with self.assertRaisesRegex(ValueError, "non-empty Negative Prompt"):
                n.TelaVideoDub.execute(
                    video=object(), prompt="rain", checkpoint="a.safetensors",
                    text_encoder="b.safetensors", video_vae="c.safetensors", audio_vae="d.safetensors",
                    advanced_options=cfg_no_neg,
                )

            # Older engine rejects LiteCa cleanly.
            engine.version = resources["version"] = "0.5.23"
            with self.assertRaisesRegex(ValueError, "0.5.24"):
                n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                        advanced_options=liteca_adv)

        # _quantization_metadata checkpoints require Tela 0.6.0+.
        with (patch.object(n.TelaH3Sampler, "hidden", hidden, create=True),
              patch.object(n, "model_management", InterruptProcessingException=InterruptedError),
              patch.object(n.system_memory, "virtual_memory_available", return_value=64000 << 20, create=True),
              patch.object(n.folder_paths, "get_temp_directory", return_value=ROOT, create=True),
              patch.object(n.backend, "model_path", return_value=Path(__file__)),
              patch.object(n.headers, "inspect", return_value=dict(
                  capability=None, blocked=0, repairable=0, uses_quantization_metadata=True)),
              patch.object(n.backend, "cuda_device", return_value=0),
              patch.object(n.runtime, "ensure", return_value=(engine, resources)),
              patch.object(n.backend, "run_worker", return_value={"phase": "done"}),
              patch.object(n.backend, "outputs", return_value=(None, None, None))):
            engine.version = resources["version"] = "0.5.26"
            with self.assertRaisesRegex(ValueError, "0.6.0"):
                n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25)
            engine.version = resources["version"] = "0.6.1"
            n.TelaH3Sampler.execute("", "", "", "", 960, 544, windows, 42, 25)

        # Grouped extend selects lossless latent extend on 0.6.0+ and falls back on 0.5.26.
        video_adv = n.TelaAdvancedOptions.execute(output_mode="video").args[0]
        grouped_windows = [
            ("beat 1", 90, 39, "pin", "match_inputs", [], [], "2", [], ""),
            ("beat 2", 0, 0, "inherit", "inherit", [], [], "3", [], ""),
            ("beat 3", 0, 0, "inherit", "inherit", [], [], "4", [], ""),
        ]
        with (patch.object(n.TelaH3Sampler, "hidden", hidden, create=True),
              patch.object(n, "model_management", InterruptProcessingException=InterruptedError,
                           throw_exception_if_processing_interrupted=lambda: None),
              patch.object(n.system_memory, "virtual_memory_available", return_value=64000 << 20, create=True),
              patch.object(n.folder_paths, "get_temp_directory", return_value=ROOT, create=True),
              patch.object(n.backend, "model_path", return_value=Path(__file__)),
              patch.object(n.headers, "inspect", return_value=dict(capability=None, blocked=0, repairable=0)),
              patch.object(n.backend, "cuda_device", return_value=0),
              patch.object(n.runtime, "ensure", return_value=(engine, resources)),
              patch.object(n.video_io, "check_tools"),
              patch.object(n.video_io, "check_volumes", return_value=[]),
              patch.object(n.video_io, "render_groups", return_value=({"phase": "done", "groups": 2}, None)) as render_groups,
              patch.object(n.backend, "file_outputs", return_value=((None, None, None), None)),
              patch.dict(sys.modules, {"comfy_api.latest": types.SimpleNamespace(
                  io=sys.modules["comfy_api.latest"].io,
                  ComfyExtension=sys.modules["comfy_api.latest"].ComfyExtension,
                  InputImpl=types.SimpleNamespace(VideoFromFile=object),
              )})):
            engine.version = resources["version"] = "0.6.1"
            n.TelaH3Sampler.execute("", "", "", "", 960, 544, grouped_windows, 42, 25,
                                    execution_mode="grouped", group_size=2, continuation="extend",
                                    advanced_options=video_adv)
            self.assertTrue(render_groups.call_args.kwargs["extend_latent"])

            engine.version = resources["version"] = "0.5.26"
            n.TelaH3Sampler.execute("", "", "", "", 960, 544, grouped_windows, 42, 25,
                                    execution_mode="grouped", group_size=2, continuation="extend",
                                    advanced_options=video_adv)
            self.assertFalse(render_groups.call_args.kwargs["extend_latent"])
            engine.version = resources["version"] = "0.6.1"

        # Engine log parser surfaces liteca_disable warnings.
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "tela.log"
            log_file.write_text("[tela:perf] liteca_disable=stochastic_sampler\n", encoding="utf-8")
            parsed = list(n.backend._engine_warnings(log_file))
            self.assertEqual(parsed, [("liteca_disabled", "LiteCa Step Cache was bypassed by Tela (stochastic_sampler).")])

            # Checkpoint inspector cleanly accepts Tela 0.5.26 v1 tela.* quant metadata.
            ckpt = Path(tmp) / "quant_v1.safetensors"
            header = {
                "__metadata__": {"tela.quant_version": "1", "tela.format": "int4", "comfyui_tela.model_capability": "Ref2VA"},
                "blocks.0.attn.qkv_proj.weight": {"dtype": "U8", "shape": [2, 2], "data_offsets": [0, 4]},
            }
            raw_header = json.dumps(header).encode("utf-8")
            ckpt.write_bytes(struct.pack("<Q", len(raw_header)) + raw_header + b"\x00\x00\x00\x00")
            inspected = n.headers.inspect(ckpt)
            self.assertEqual(inspected["capability"], "Ref2VA")
            self.assertEqual(inspected["blocked"], 0)
            self.assertEqual(inspected["repairable"], 0)

    def test_defer_sync_step_timings_and_live_render_info_events(self):
        import ctypes as c
        import tempfile
        import native_worker

        # 1. Verify native_worker measures wall-clock live ms when defer_sync emits stage_ms=0.0
        #    and returns exact result.step_ms without triggering a timings_match warning.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            cb_holder = {}
            step_array = (c.c_double * 2)(1250.5, 1180.25)
            frame_buf = (c.c_uint8 * (5 * 32 * 32 * 3))()
            latent_buf = (c.c_float * (24 * 2 * 2 * 2))()

            def fake_open_ex(_args, _count, fn, ctx):
                cb_holder["fn"] = fn
                cb_holder["ctx"] = ctx
                return 1

            def fake_get_output_spec(_engine, spec_ptr):
                spec_ptr._obj.fps = 24.0
                spec_ptr._obj.latent_c = 24
                spec_ptr._obj.family = b"h3"
                return 0

            def fake_render(_engine, _inputs, out_ptr):
                fn, ctx = cb_holder["fn"], cb_holder["ctx"]
                ev = native_worker.Progress(stage=native_worker.SAMPLE_START, steps=2)
                fn(ctx, c.byref(ev))
                for idx in range(2):
                    ev = native_worker.Progress(stage=native_worker.STEP_X0, step=idx, steps=2, stage_ms=0.0)
                    fn(ctx, c.byref(ev))
                out = out_ptr._obj
                out.frames = frame_buf
                out.frame_count = 5
                out.width = 32
                out.height = 32
                out.latent = latent_buf
                out.latent_floats = len(latent_buf)
                out.step_ms = step_array
                out.steps = 2
                out.peak_bytes = 256 << 20
                return 0

            fake_api = types.SimpleNamespace(
                utf8_paths=True,
                open_ex=fake_open_ex,
                get_output_spec=fake_get_output_spec,
                get_audio_latent=None,
                get_preview_frames=None,
                render=fake_render,
                set_progress=lambda *_a: None,
                error=lambda *_a: b"",
                close=lambda *_a: None,
            )
            job = {
                "options": ["preview=off"], "width": 32, "height": 32, "frames": 5, "seed": 1,
                "prompt": "test", "pictures": [], "guides": [], "audio_refs": [], "preview_frames": 0,
            }
            clocks = iter([10.0, 10.1, 10.2, 10.2, 11.45, 12.63])
            with patch.object(native_worker.time, "monotonic", side_effect=lambda: next(clocks)), \
                    patch.object(native_worker, "_write_outputs", return_value=32000):
                native_worker.render(directory, job, fake_api)
            events = [json.loads(line) for line in (directory / "events.ndjson").read_text(encoding="utf-8").splitlines()]
            step_events = [e for e in events if e["phase"] == "step"]
            self.assertEqual(len(step_events), 2)
            self.assertAlmostEqual(step_events[0]["ms"], 1250.0, delta=1.0)
            self.assertAlmostEqual(step_events[1]["ms"], 1180.0, delta=1.0)
            self.assertTrue(all(e.get("estimated") for e in step_events))
            done = [e for e in events if e["phase"] == "done"][0]
            self.assertTrue(done["timings_match"])
            self.assertEqual(done["step_ms"], [1250.5, 1180.25])

        # 2. Verify TelaH3Sampler emits full live metadata in start/plan and backfills step_ms into history.
        n = self.node
        engine = types.SimpleNamespace(version="0.5.26", root=ROOT, library="libtela")
        resources = dict(version=engine.version, vram_mib=24000, ram_mib=64000, has_image_tools=True, gpu="RTX 4070 Ti")
        hidden = types.SimpleNamespace(unique_id="1", dynprompt=None)
        windows = [("test", 90, 22, "inherit", "inherit", [], [], "2", [], "")]
        emitted = []

        def fake_worker(_dir, _eng, _job, _plan, report, **_kw):
            report({"phase": "step", "index": 0, "total": 2, "completed": 1, "step": 1, "steps": 2, "ms": 1200.0, "estimated": True})
            report({"phase": "step", "index": 1, "total": 2, "completed": 2, "step": 2, "steps": 2, "ms": 1100.0, "estimated": True})
            return {"phase": "done", "completed": 2, "step_ms": [1250.5, 1180.25]}

        with (patch.object(n.PromptServer.instance, "client_id", "test-client", create=True),
              patch.object(n.PromptServer.instance, "send_sync", side_effect=lambda _ev, payload, _cid: emitted.append(payload), create=True),
              patch.object(n.TelaH3Sampler, "hidden", hidden, create=True),
              patch.object(n, "model_management", InterruptProcessingException=InterruptedError),
              patch.object(n.system_memory, "virtual_memory_available", return_value=64000 << 20, create=True),
              patch.object(n.folder_paths, "get_temp_directory", return_value=ROOT, create=True),
              patch.object(n.backend, "model_path", return_value=Path(__file__)),
              patch.object(n.headers, "inspect", return_value=dict(capability=None, blocked=0, repairable=0)),
              patch.object(n.backend, "cuda_device", return_value=0),
              patch.object(n.runtime, "ensure", return_value=(engine, resources)),
              patch.object(n.backend, "run_worker", side_effect=fake_worker),
              patch.object(n.backend, "outputs", return_value=(None, None, None))):
            summary = n.TelaH3Sampler.execute("ckpt.safetensors", "", "", "", 960, 544, windows, 42, 15).args[5]

        start_ev = next(e for e in emitted if e.get("phase") == "start")
        self.assertEqual((start_ev["width"], start_ev["height"], start_ev["steps"], start_ev["seed"]), (960, 544, 15, 42))
        plan_ev = next(e for e in emitted if e.get("phase") == "plan")
        self.assertEqual((plan_ev["width"], plan_ev["height"], plan_ev["sampler"], plan_ev["step_count"], plan_ev["total_steps"]),
                         (960, 544, "euler", 15, 15))
        timings_ev = next(e for e in emitted if e.get("phase") == "step_timings")
        self.assertEqual(timings_ev["step_ms"], [1250.5, 1180.25])
        self.assertEqual([s["ms"] for s in summary["steps"]], [1250.5, 1180.25])
        self.assertTrue(all("estimated" not in s for s in summary["steps"]))

    def test_spectral_conflicts_before_model_access(self):
        n = self.node
        sampler = n.TelaH3Sampler
        hidden = types.SimpleNamespace(unique_id="1", dynprompt=None)
        with patch.object(sampler, "hidden", hidden, create=True), patch.object(n.backend, "model_path") as model:
            for windows, kwargs in [
                ([("a",), ("b",)], {}), ({"window_0": [("a",)], "window_1": [("b",)]}, {}),
                ([("a || b",)], {}), ([("a",)], {"execution_mode": "grouped"}),
                ([("a",)], {"controlnet": {}}), ([("a",)], {"keyframe_until": 0.5}),
                ([("a",)], {"guidance": {"slg": "7..9"}}), ([("a",)], {"native_sampler": "res_2s"}),
            ]:
                with self.subTest(kwargs=kwargs, windows=windows), self.assertRaisesRegex(ValueError, "Spectral"):
                    sampler.execute("", "", "", "", 960, 544, windows, 42, 25,
                                    spectral=n.TelaSpectralTracing.execute().args[0], **kwargs)
            model.assert_not_called()

    def test_tela_guidance_and_video_dub_nodes(self):
        g_schema = self.node.TelaGuidance.define_schema()
        self.assertEqual(g_schema.node_id, "ComfyTelaGuidance")
        self.assertEqual([item.id for item in g_schema.outputs], ["guidance"])

        default_g = self.node.TelaGuidance.execute().args[0]
        self.assertEqual(default_g["_kind"], "guidance")
        self.assertIsNone(default_g["guidance"])
        self.assertIsNone(default_g["slg"])
        self.assertFalse(default_g["needs_cfg"])
        self.assertFalse(default_g["has_slg"])

        full_g = self.node.TelaGuidance.execute(
            cfg_mode="zero-star", zero_star_init_zero=True, tcfg=True,
            cfg_norm_strength=1.0, cfg_norm_stage="pre",
            slg_blocks="7..9, 12", slg_scale=2.5, slg_start=0.1, slg_end=0.5, slg_rescale=0.2,
        ).args[0]
        self.assertEqual(full_g["guidance"], "zero-star:zero-init,tcfg,norm=1:pre")
        self.assertEqual(full_g["slg"], "7..9,12:scale=2.5:range=0.1..0.5:rescale=0.2")
        self.assertTrue(full_g["needs_cfg"])
        self.assertTrue(full_g["has_slg"])

        dub_schema = self.node.TelaVideoDub.define_schema()
        self.assertEqual(dub_schema.node_id, "ComfyTelaVideoDub")
        self.assertEqual([item.id for item in dub_schema.outputs], ["video", "audio", "status"])
        with self.assertRaisesRegex(ValueError, "non-empty prompt"):
            self.node.TelaVideoDub.execute(
                video=object(), prompt="   ", checkpoint="a.safetensors",
                text_encoder="b.safetensors", video_vae="c.safetensors", audio_vae="d.safetensors",
            )
        with self.assertRaisesRegex(ValueError, "Audio Mode = none"):
            self.node.TelaVideoDub.execute(
                video=object(), prompt="rain", checkpoint="a.safetensors",
                text_encoder="b.safetensors", video_vae="c.safetensors", audio_vae="d.safetensors",
                advanced_options={"_kind": "advanced", "audio_mode": "none"},
            )
        with self.assertRaisesRegex(ValueError, "CFG > 1.0"):
            self.node.TelaVideoDub.execute(
                video=object(), prompt="rain", checkpoint="a.safetensors",
                text_encoder="b.safetensors", video_vae="c.safetensors", audio_vae="d.safetensors",
                guidance=full_g,
            )

    def test_status_display_outputs_json_and_fingerprint(self):
        status_schema = self.node.TelaStatusDisplay.define_schema()
        self.assertEqual([item.id for item in status_schema.inputs], ["status"])
        self.assertEqual([item.id for item in status_schema.outputs], ["json"])

        summary = {"mode": "T2VA", "engine": "0.5.22", "frames": 90, "note": "中文",
                   "warnings": ["running 8 steps on 基础.safetensors with no LoRA can produce under-denoised video and quiet audio"]}
        out = self.node.TelaStatusDisplay.execute(summary)
        self.assertEqual(json.loads(out.args[0]), summary)
        self.assertIn("中文", out.args[0])
        self.assertEqual(out.kwargs["ui"], {"tela_status": [summary]})

        fp_default = self.node.TelaH3Sampler.fingerprint_inputs()
        self.assertNotEqual(fp_default, fp_default)  # NaN because default output_mode is auto
        fp_bad = self.node.TelaH3Sampler.fingerprint_inputs(advanced_options="not-a-dict")
        self.assertNotEqual(fp_bad, fp_bad)

    def test_engine_routes_cuda_pause_and_cancel(self):
        self.node._ROUTE_SERVERS.clear()
        self.node.register_routes()
        handlers = sys.modules["server"].PromptServer.instance.routes.handlers

        def make_request(query=None, body="", remote="127.0.0.1", host="127.0.0.1:8188"):
            async def _text():
                return body
            return types.SimpleNamespace(
                query=query or {}, text=_text, remote=remote, host=host,
                headers={}, content_type="application/json",
            )

        fake_cuda = {
            "variant": "cu128", "detected_variant": "cu128", "source": "nvidia-smi",
            "locked": False, "driver_cuda": "12.8", "driver_version": "570.12",
            "supported": ["cu128", "cu134"], "warning": "",
        }
        fake_engine = self.runtime.Runtime(Path("/x/tela.exe"), Path("/x/tela.dll"), Path("/x"), "0.5.20")
        paused_status = {
            "phase": "paused", "version": "0.5.19", "asset": "tela-windows-x86_64-cu128.zip",
            "variant": "cu128", "bytes": 100, "total": 1000, "message": "Paused",
        }
        with patch.object(self.runtime, "cuda_info", return_value=fake_cuda), \
                patch.object(self.runtime, "install_status", return_value=paused_status), \
                patch.object(self.runtime, "pending_download", return_value=paused_status), \
                patch.object(self.runtime, "installed_versions", return_value=["0.5.20"]), \
                patch.object(self.runtime, "installed_variants", return_value={"0.5.20": "cu128"}), \
                patch.object(self.runtime, "discover", return_value=fake_engine), \
                patch.object(self.node.backend, "cuda_device", return_value=0), \
                patch.object(self.runtime, "doctor", return_value={"version": "0.5.20", "abi": 5, "gpu": "RTX"}):
            resp = asyncio.run(handlers[("GET", "/comfy-tela/engine")](make_request({"progress": "1"})))
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.data["version"], "0.5.20")  # Active version preserved
            self.assertTrue(resp.data["paused_state"])
            self.assertEqual(resp.data["paused"]["version"], "0.5.19")
            self.assertEqual(resp.data["cuda"]["driver_cuda"], "12.8")
            self.assertTrue(resp.data["allow_upload"])

            remote_resp = asyncio.run(handlers[("GET", "/comfy-tela/engine")](make_request(remote="192.168.1.50", host="192.168.1.10:8188")))
            self.assertTrue(remote_resp.data["allow_upload"])
            self.assertFalse(remote_resp.data["allow_local"])

            dual_stack_resp = asyncio.run(handlers[("GET", "/comfy-tela/engine")](make_request(remote="::ffff:127.0.0.1", host="0.0.0.0:8188")))
            self.assertTrue(dual_stack_resp.data["allow_local"])

            with patch.dict(self.node.os.environ, {"TELA_ALLOW_ENGINE_UPLOAD": "0"}):
                disabled_resp = asyncio.run(handlers[("GET", "/comfy-tela/engine")](make_request()))
                self.assertFalse(disabled_resp.data["allow_upload"])

        with patch.object(self.runtime, "pause_download", side_effect=RuntimeError("No active engine download to pause.")):
            resp = asyncio.run(handlers[("POST", "/comfy-tela/engine/pause")](make_request()))
            self.assertEqual(resp.status, 409)

        with patch.object(self.runtime, "cancel_download", return_value={"phase": "cancelling"}):
            resp = asyncio.run(handlers[("POST", "/comfy-tela/engine/cancel")](make_request(body=json.dumps({}))))
            self.assertEqual(resp.status, 202)
            self.assertEqual(resp.data["phase"], "cancelling")


    def test_preview_chart_hidpi_and_multiwindow_fallback(self):
        js = (Path(__file__).resolve().parents[1] / "web" / "tela.js").read_text(encoding="utf-8")
        self.assertNotIn("function showTiming(", js)
        self.assertNotIn(".tela-timing {", js)
        self.assertIn("function syncChartCanvas(", js)
        self.assertIn("ctx.setTransform(dpr, 0, 0, dpr, 0, 0);", js)
        self.assertIn("const eventNode = findGraphNode(event.node);", js)

        import ctypes as c
        import tempfile
        import native_worker

        saved = {}

        class FakeCtypesLib:
            @staticmethod
            def as_array(ptr, shape):
                return ("array", shape, bool(ptr))

        class FakeNP:
            ctypeslib = FakeCtypesLib()

            @staticmethod
            def save(path, arr, allow_pickle=False):
                saved["path"] = Path(path)
                saved["arr"] = arr

        class FakeAPI:
            @staticmethod
            def get_preview_frames(engine, rgb_p, count_p, w_p, h_p, _):
                return 0

        buf = (c.c_uint8 * (1 * 8 * 16 * 3))()
        ev = native_worker.Progress()
        ev.decoded_rgb = c.cast(buf, native_worker.RGB)
        ev.decoded_w = 16
        ev.decoded_h = 8
        with tempfile.TemporaryDirectory() as tmp:
            ok = native_worker._capture_preview(
                FakeAPI(), object(), Path(tmp), 3,
                {"frames": 90, "width": 64, "height": 64, "preview_frames": 16},
                FakeNP(), ev,
            )
        self.assertTrue(ok)
        self.assertEqual(saved["path"].name, "preview-3.npy")
        self.assertEqual(saved["arr"], ("array", (1, 8, 16, 3), True))

    def test_preview_vram_warning_and_multiwindow_stitching(self):
        import ctypes as c
        import shutil
        import subprocess
        import tempfile
        from unittest.mock import MagicMock
        import native_worker

        n = self.node
        b = n.backend

        # 1. _preview_vram_warning covers log-reported TAE disable and silent tae_headroom==0.
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "tela.log"
            log.write_text("[tela:preview] disabling TAE preview for this render: VRAM budget exceeded\n", encoding="utf-8")
            msg = b._preview_vram_warning(log)
            self.assertIn("insufficient VRAM headroom", msg)
            self.assertIn("VRAM budget exceeded", msg)

            log.write_text("[tela:preview] disabling TAE preview for this render: unsupported shape\n", encoding="utf-8")
            msg_other = b._preview_vram_warning(log)
            self.assertIn("unsupported shape", msg_other)

            log.write_text("[tela:dit] sampling\n", encoding="utf-8")
            msg_diag = b._preview_vram_warning(log, {"denoised": True, "decoded_w": 0, "decoded_h": 0})
            self.assertIn("insufficient VRAM headroom", msg_diag)
            self.assertIsNone(b._preview_vram_warning(log, {"denoised": False, "decoded_w": 0}))

        # 2. run_worker emits preview_warning on step-1 headroom skip and suppresses generic fallback error.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            events = [
                {"phase": "sample", "total": 4},
                {"phase": "preview_diagnostic", "message": "No preview frames on step 1",
                 "denoised": True, "decoded_w": 0, "decoded_h": 0},
                {"phase": "step", "index": 0, "total": 4, "completed": 1, "ms": 100.0},
                {"phase": "preview_error", "message": "Tela returned no native TAEH3 frames. Check the model and engine log."},
                {"phase": "done", "completed": 1, "timings_match": True, "peak_mib": 100},
            ]
            (root / "events.ndjson").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            proc = MagicMock()
            proc.poll.return_value = 0
            proc.returncode = 0
            seen = []
            with (patch.object(b.system_memory, "virtual_memory_available", create=True, return_value=64000 << 20),
                  patch.object(b, "model_management"),
                  patch.object(b, "utils"),
                  patch.object(b.subprocess, "Popen", return_value=proc)):
                b.run_worker(root, MagicMock(), {"preview_frames": 16}, None, seen.append)
            phases = [e["phase"] for e in seen]
            self.assertIn("preview_warning", phases)
            self.assertNotIn("preview_error", phases)

        # 3. TelaPreview preserves warning without replacing it with generic config error.
        cfg = n._preview_config()
        out = n.TelaPreview.execute({"history": [], "warning": "Insufficient VRAM headroom", "config": cfg}).kwargs["ui"]["tela_preview"][0]
        self.assertEqual(out["warning"], "Insufficient VRAM headroom")
        self.assertNotIn("error", out)

        # 4. native_worker sizes preview fps to preview_window_frames on multi-window renders.
        opened = []
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            frame_buf = (c.c_uint8 * (5 * 32 * 32 * 3))()
            latent_buf = (c.c_float * (24 * 2 * 2 * 2))()
            api = MagicMock(utf8_paths=True)

            def open_ex(opts, count, _cb, _ctx):
                opened.extend(opts[i].decode() for i in range(count))
                return 1

            def spec(_e, ptr):
                s = c.cast(ptr, c.POINTER(native_worker.OutputSpec)).contents
                s.family, s.latent_c, s.fps = b"h3", 24, 24
                return 0

            def render_fn(_e, _in, ptr):
                r = c.cast(ptr, c.POINTER(native_worker.Outputs)).contents
                r.frames = c.cast(frame_buf, native_worker.RGB)
                r.frame_count, r.height, r.width = 5, 32, 32
                r.latent, r.latent_floats = c.cast(latent_buf, native_worker.PCM), len(latent_buf)
                return 0

            api.open_ex.side_effect = open_ex
            api.get_output_spec.side_effect = spec
            api.get_preview_frames = MagicMock(return_value=0)
            api.render.side_effect = render_fn
            job = dict(width=32, height=32, frames=430, preview_window_frames=90, preview_frames=16,
                       pictures=[], guides=[], audio_refs=[], seed=1, prompt="",
                       options=["preview=/tmp/taeh3.safetensors"])
            with patch.object(native_worker, "_write_outputs", return_value=32000):
                # Override output check by returning 5 frames? Just inspect open_ex option before render mismatch.
                try:
                    native_worker.render(directory, job, api)
                except RuntimeError:
                    pass
            # round(24 * 16 / 90) == 4 (rather than round(24 * 16 / 430) == 1)
            self.assertIn("preview=/tmp/taeh3.safetensors:fps=4", opened)

        # 5. Verify web/tela.js composePreviewSnapshot stitches windows, trims overlap, preserves evicted windows, and handles joint.
        if shutil.which("node"):
            js = (Path(__file__).resolve().parents[1] / "web" / "tela.js").read_text(encoding="utf-8")
            start = js.index("function previewFrames(data)")
            end = js.index("function playPreview(", start)
            snippet = js[start:end]
            test_script = snippet + """
const assert = require("assert");
const planWindows = [
    { start: 0, end: 90, overlap: 0 },
    { start: 68, end: 158, overlap: 22 },
    { start: 136, end: 226, overlap: 22 },
];
const mk = (prefix, n) => Array.from({ length: n }, (_, i) => `${prefix}_${i}`);
const viewer = {
    planWindows,
    baseWindows: new Map([[1, { window: 1, windows: 3, step: 25, steps: 25, completed: 25, frames: mk("w1f", 8) }]]),
    snapshots: [
        { window: 2, windows: 3, step: 1, steps: 25, completed: 26, frames: mk("w2s1", 8) },
        { window: 2, windows: 3, step: 25, steps: 25, completed: 50, frames: mk("w2f", 8) },
        { window: 3, windows: 3, step: 2, steps: 25, completed: 52, frames: mk("w3s2", 8) },
        { joint: true, windows: 3, step: 3, steps: 25, completed: 53, frames: mk("joint", 12) },
    ],
};
// Step 26 (W2 step 1): W1 final (8) + W2s1 trimmed by round(8 * 22/90)=2 -> 6 frames => 14 total
const c0 = composePreviewSnapshot(viewer, 0);
assert.strictEqual(c0.readyWindows, 2);
assert.strictEqual(c0.totalWindows, 3);
assert.deepStrictEqual(c0.frames, [...mk("w1f", 8), ...mk("w2s1", 8).slice(2)]);
// Step 52 (W3 step 2): W1 final (8) + W2 final trimmed (6) + W3s2 trimmed (6) => 20 total
const c2 = composePreviewSnapshot(viewer, 2);
assert.strictEqual(c2.readyWindows, 3);
assert.deepStrictEqual(c2.frames, [...mk("w1f", 8), ...mk("w2f", 8).slice(2), ...mk("w3s2", 8).slice(2)]);
// Joint step overrides stitching directly
const c3 = composePreviewSnapshot(viewer, 3);
assert.deepStrictEqual(c3.frames, mk("joint", 12));
console.log("STITCH_OK");
"""
            res = subprocess.run(["node", "-e", test_script], capture_output=True, text=True, check=True)
            self.assertIn("STITCH_OK", res.stdout)

if __name__ == "__main__":
    unittest.main()
