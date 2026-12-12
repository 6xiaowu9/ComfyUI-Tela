"""The single public ComfyUI node and its in-node controls."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from aiohttp import web
from comfy import model_management, model_sampling, samplers
from comfy import system_memory
from comfy_api.latest import io
import folder_paths
from server import PromptServer

from . import backend, checkpoint as headers, runtime, sampling


NODE_ID = "ComfyTelaH3Sampler"
WINDOW_ID = "ComfyTelaWindow"
LORA_LOADER_ID = "ComfyTelaLoraLoader"
DIAL_LOADER_ID = "ComfyTelaDialLoader"
CONTROLNET_ID = "ComfyTelaControlNet"
ENGINE_ID = "ComfyTelaEngineManager"
INSPECTOR_ID = "ComfyTelaModelInspector"
PREFIX = "/comfy-tela"
EVENT = "comfy-tela.status"
SELECT = "(select a safetensors file)"
NONE = "(none)"
_ROUTE_SERVERS = set()
WINDOWS = io.Custom("TELA_WINDOWS")
LORAS = io.Custom("TELA_LORAS")
DIALS = io.Custom("TELA_DIALS")
CONTROLNET = io.Custom("TELA_CONTROLNET")
LIVE_PREVIEW = io.Custom("TELA_LIVE_PREVIEW")
PREVIEW_ID = "ComfyTelaPreview"
PREVIEW_HISTORY_LIMIT = 8
SCHEDULERS = ("tela", "simple", "normal", "sgm_uniform", "karras", "exponential")


def _enum(input_id, choices, **options):
    # A native combo can also be supplied by a standard ComfyUI STRING node.
    return io.MultiType.Input(io.Combo.Input(input_id, options=choices, **options), [io.String],
                              display_name=options.get("display_name"), advanced=options.get("advanced"))


def _models(input_id, directory, preferred, label):
    choices = [name for name in folder_paths.get_filename_list(directory) if name.lower().endswith(".safetensors")]
    return _enum(input_id, [SELECT, *choices], display_name=label, default=preferred if preferred in choices else SELECT)


def _plato_keys(input_id, label):
    return _enum(
        input_id, [NONE, *backend.plato_key_choices()], display_name=label, default=NONE,
        optional=True, advanced=True,
        tooltip="Optional Plato Key projection .safetensors for smaller Qwen3-VL text encoders (Tela 0.5.19+). Searches models/plato_keys and models/text_encoders.",
    )


class TelaWindow(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id=WINDOW_ID, display_name="Tela Window", category="Tela/H3", inputs=[
            WINDOWS.Input("previous", display_name="Previous Windows", optional=True),
            io.String.Input("prompt", display_name="Prompt", multiline=True, default=""),
            io.Int.Input("length", display_name="Length", default=90, min=5, max=sampling.MAX_INPUT_FRAMES, step=17,
                         tooltip="Window length in frames on the H3 17n+5 grid (e.g. 5, 22, 39, 56, 73, 90, 107)."),
            io.Int.Input("overlap", display_name="Window Overlap (frames)", default=22, min=1, max=sampling.MAX_WINDOW_FRAMES),
            _enum("blend", ["inherit", "auto", "pin", "average", "warmup"], display_name="Overlap Blend", default="inherit"),
            _ports("reference_images", "ref_image_", io.Image.Input("reference"), 9, "Window Reference Images"),
            _ports("reference_videos", "ref_video_", io.MultiType.Input("reference", [io.Video, io.Image]), 3, "Window Reference Videos"),
            _ports("reference_audios", "ref_audio_", io.Audio.Input("reference"), 3, "Window Reference Audio"),
            io.Boolean.Input("enable_keyframe_pins", display_name="Enable Keyframe Pins", default=False, optional=True, advanced=True,
                             tooltip="Enable per-image frame pinning for Window Reference Images."),
            io.String.Input("keyframe_pins", display_name="Keyframe Pins", default="", optional=True, advanced=True,
                            tooltip="Zero-based frame numbers within this window or none, one per connected Window Reference Image, e.g. none,24."),
        ], outputs=[WINDOWS.Output("windows", display_name="Windows")], hidden=[io.Hidden.unique_id],
            not_idempotent=True)

    @classmethod
    def execute(cls, prompt, length=90, overlap=22, blend="inherit", previous=None,
                reference_images=None, reference_videos=None, reference_audios=None,
                enable_keyframe_pins=False, keyframe_pins=""):
        images = sampling.connected_references(reference_images, "图像", expand=backend.image_batch)
        videos = sampling.connected_references(reference_videos, "视频")
        audios = sampling.connected_references(reference_audios, "音频")
        active_pins = keyframe_pins if enable_keyframe_pins else ""
        entry = (prompt, length, overlap, blend, "inherit", images, videos,
                 cls.hidden.unique_id if cls.hidden else None, audios, active_pins)
        windows = (*tuple(previous or ()), entry)
        sampling.window_settings(windows)
        return io.NodeOutput(windows)


class TelaLoraLoader(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=LORA_LOADER_ID, display_name="Tela LoRA Loader", category="Tela/H3",
            inputs=[
                LORAS.Input("previous", display_name="Previous LoRAs", optional=True),
                io.String.Input("loras_json", display_name="LoRAs", default="[]", optional=True, socketless=True),
            ],
            outputs=[LORAS.Output("loras", display_name="LoRAs")],
        )

    @classmethod
    def fingerprint_inputs(cls, loras_json="[]", **_inputs):
        signature = []
        try:
            entries = sampling.parse_loras(loras_json)
        except ValueError:
            return float("nan")
        for item in entries:
            if not item["on"]:
                continue
            try:
                stat = backend.model_path("loras", item["lora"]).stat()
            except (OSError, ValueError):
                return float("nan")
            signature.append((item["lora"], item["strength"], item["mode"], stat.st_mtime_ns, stat.st_size, stat.st_ino))
        return signature

    @classmethod
    def execute(cls, loras_json="[]", previous=None):
        entries = sampling.parse_loras(loras_json)
        combined = (*tuple(previous or ()), *entries)
        return io.NodeOutput(combined)


class TelaDialLoader(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=DIAL_LOADER_ID, display_name="Tela Dial Loader", category="Tela/H3",
            description="Stack training-free steering vectors (--dial) for Tela 0.5.20+.",
            inputs=[
                DIALS.Input("previous", display_name="Previous Dials", optional=True),
                io.String.Input("dials_json", display_name="Dials", default="[]", optional=True, socketless=True),
            ],
            outputs=[DIALS.Output("dials", display_name="Dials")],
        )

    @classmethod
    def fingerprint_inputs(cls, dials_json="[]", **_inputs):
        signature = []
        try:
            entries = sampling.parse_dials(dials_json)
        except ValueError:
            return float("nan")
        for item in entries:
            if not item["on"]:
                continue
            try:
                stat = backend.dial_path(item["dial"]).stat()
            except (OSError, ValueError):
                return float("nan")
            signature.append((item["dial"], item["strength"], item["hold"], stat.st_mtime_ns, stat.st_size, stat.st_ino))
        return signature

    @classmethod
    def execute(cls, dials_json="[]", previous=None):
        entries = sampling.parse_dials(dials_json)
        combined = (*tuple(previous or ()), *entries)
        return io.NodeOutput(combined)


class TelaControlNet(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=CONTROLNET_ID, display_name="Tela ControlNet", category="Tela/H3",
            description="Configure MiniMax-H3 Fun ControlNet (depth, pose, Canny) for Tela 0.5.20+ (single window).",
            inputs=[
                _enum("controlnet", [SELECT, *backend.controlnet_choices()], display_name="ControlNet Model",
                      default=SELECT,
                      tooltip="Pruned ControlNet .safetensors from models/model_patches or models/controlnet."),
                io.MultiType.Input("control_media", [io.Video, io.Image], display_name="Control Media",
                                   tooltip="Depth, pose, or Canny control image or video (24 fps)."),
                io.Float.Input("strength", display_name="Strength", default=1.0, min=0.0, max=10.0, step=0.05),
                io.Float.Input("start", display_name="Start", default=0.0, min=0.0, max=1.0, step=0.01,
                               tooltip="Normalized schedule start in [0, 1]."),
                io.Float.Input("end", display_name="End", default=1.0, min=0.0, max=1.0, step=0.01,
                               tooltip="Normalized schedule end in [0, 1]."),
            ],
            outputs=[CONTROLNET.Output("controlnet", display_name="ControlNet")],
        )

    @classmethod
    def fingerprint_inputs(cls, controlnet=SELECT, strength=1.0, start=0.0, end=1.0, **_inputs):
        if not isinstance(controlnet, str):
            return float("nan")
        try:
            stat = backend.controlnet_path(controlnet).stat()
        except (OSError, ValueError):
            return float("nan")
        return (controlnet, float(strength), float(start), float(end), stat.st_mtime_ns, stat.st_size, stat.st_ino)

    @classmethod
    def execute(cls, controlnet, control_media, strength=1.0, start=0.0, end=1.0):
        path = backend.controlnet_path(controlnet).resolve()
        sampling.validate_controlnet(strength, start, end)
        return io.NodeOutput({
            "path": str(path),
            "strength": float(strength),
            "start": float(start),
            "end": float(end),
            "media": control_media,
        })


def _prompt_node_map(dynprompt):
    nodes = {}
    if not dynprompt:
        return nodes
    if hasattr(dynprompt, "all_node_ids") and hasattr(dynprompt, "get_node"):
        for nid in dynprompt.all_node_ids():
            node_data = dynprompt.get_node(nid)
            if isinstance(node_data, dict):
                nodes[str(nid)] = node_data
        return nodes
    for attr in ("original_prompt", "ephemeral_prompt"):
        mapping = getattr(dynprompt, attr, None)
        if isinstance(mapping, dict):
            for nid, node_data in mapping.items():
                if isinstance(node_data, dict):
                    nodes.setdefault(str(nid), node_data)
    if hasattr(dynprompt, "get_prompt"):
        mapping = dynprompt.get_prompt() or {}
        if isinstance(mapping, dict):
            for nid, node_data in mapping.items():
                if isinstance(node_data, dict):
                    nodes.setdefault(str(nid), node_data)
    return nodes


def _resolve_preview_source(nodes, link):
    seen = set()
    cur = link
    while isinstance(cur, (list, tuple)) and len(cur) == 2:
        src_id, slot = str(cur[0]), str(cur[1])
        if src_id in seen:
            break
        seen.add(src_id)
        src = nodes.get(src_id)
        if not src or src.get("class_type") != "Reroute":
            return src_id, slot
        cur = next(iter((src.get("inputs") or {}).values()), None)
    return None, None


def _preview_settings(dynprompt, unique_id):
    settings = {"preview_method": "auto", "taeh3_model": "auto", "preview_frames": 0, "max_resolution": 1024, "jpeg_quality": 80}
    target = str(unique_id)
    nodes = _prompt_node_map(dynprompt)
    for node_data in nodes.values():
        if node_data.get("class_type") != PREVIEW_ID:
            continue
        inputs = node_data.get("inputs") or {}
        src_id, slot = _resolve_preview_source(nodes, inputs.get("preview"))
        if src_id == target and slot == "3":
            return _preview_config(**inputs)
    return settings


def _preview_config(preview_method="auto", taeh3_model="auto", preview_frames=16,
                    max_resolution=1024, jpeg_quality=80, **_):
    settings = {
        "preview_method": preview_method if preview_method in ("auto", "taeh3", "latent_rgb") else "auto",
        "taeh3_model": (taeh3_model.strip() or "auto") if isinstance(taeh3_model, str) else "auto",
        "preview_frames": 16, "max_resolution": 1024, "jpeg_quality": 80,
    }
    for key, value, lo, hi in (("preview_frames", preview_frames, 1, 120), ("max_resolution", max_resolution, 128, 2048),
                               ("jpeg_quality", jpeg_quality, 30, 100)):
        if isinstance(value, (int, float)):
            settings[key] = max(lo, min(hi, int(value)))
    return settings


class TelaPreview(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        approx_models = [name for name in folder_paths.get_filename_list("vae_approx")
                         if name.lower().endswith((".safetensors", ".pth", ".pt"))]
        return io.Schema(node_id=PREVIEW_ID, display_name="Tela Live Preview", category="Tela/H3",
                         is_output_node=True, inputs=[
                             LIVE_PREVIEW.Input("preview", display_name="Live Preview"),
                             io.Combo.Input("preview_method", options=["auto", "taeh3", "latent_rgb"],
                                            display_name="Preview Method", default="auto", optional=True, socketless=True,
                                            tooltip="auto uses the selected TAEH3 model when available, otherwise latent_rgb."),
                             io.Combo.Input("taeh3_model", options=["auto", *approx_models],
                                            display_name="TAEH3 Model", default="auto", optional=True, socketless=True,
                                            tooltip="Select a TAEH3 decoder from models/vae_approx, or keep auto."),
                             io.Int.Input("preview_frames", display_name="Preview Frames", default=16, min=1, max=120, optional=True, socketless=True,
                                          tooltip="Maximum frames per sampling step. 1 shows the first frame. TAEH3 samples decoded frames; Latent2RGB samples latent frames."),
                             io.Int.Input("fps", display_name="Preview FPS", default=8, min=1, max=60, optional=True, socketless=True),
                             io.Int.Input("max_resolution", display_name="Max Resolution", default=1024, min=128, max=2048, step=64, optional=True, socketless=True),
                             io.Int.Input("jpeg_quality", display_name="JPEG Quality", default=80, min=30, max=100, optional=True, socketless=True),
                             io.Boolean.Input("loop", display_name="Loop", default=True, optional=True, socketless=True),
                         ])

    @classmethod
    def execute(cls, preview, preview_method="auto", taeh3_model="auto", preview_frames=16, fps=8,
                max_resolution=1024, jpeg_quality=80, loop=True):
        config = _preview_config(preview_method, taeh3_model, preview_frames, max_resolution, jpeg_quality)
        ui = {key: value for key, value in preview.items() if key not in ("latent", "config")}
        if "latent" in preview and (preview.get("config") != config or not ui.get("history")):
            ui.update(history=[], error=None)
            try:
                samples = preview["latent"]["samples"][0].movedim(1, 0).numpy()
                try:
                    encoder = backend.PreviewEncoder(**config, device=model_management.get_torch_device())
                    encoded = encoder.encode(samples)
                except Exception:
                    encoder = backend.PreviewEncoder(**config)
                    encoded = encoder.encode(samples)
                ui["history"] = [{**encoded, "final": True}]
            except model_management.InterruptProcessingException:
                raise
            except Exception as error:
                ui["error"] = str(error)
        return io.NodeOutput(ui={"tela_preview": [{**ui, "fps": fps, "loop": loop}]})


class TelaEngineManager(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=ENGINE_ID, display_name="Tela Engine Manager", category="Tela/H3",
            description="Check, install, or configure a manually downloaded Tela engine binary.",
            is_output_node=True, inputs=[],
        )

    @classmethod
    def execute(cls):
        return io.NodeOutput()


class TelaModelInspector(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=INSPECTOR_ID, display_name="Tela Model Inspector", category="Tela/H3",
            description="Inspect and repair .comfy_quant metadata on MiniMax H3 checkpoints.",
            is_output_node=True,
            inputs=[_models("checkpoint", "diffusion_models", "", "Model")],
        )

    @classmethod
    def execute(cls, checkpoint):
        return io.NodeOutput()


def _ports(input_id, prefix, item, count, label, *, minimum=0, optional=True):
    return io.Autogrow.Input(
        input_id, template=io.Autogrow.TemplatePrefix(item, prefix=prefix, min=minimum, max=count), optional=optional,
        display_name=label,
    )


class TelaH3Sampler(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=NODE_ID, display_name="Tela H3 Sampler", category="Tela/H3",
            description="Generate MiniMax H3 video and audio with official Tela. The resolved inputs choose the reference route.",
            has_intermediate_output=True,
            hidden=[io.Hidden.unique_id, io.Hidden.dynprompt],
            inputs=[
                _models("checkpoint", "diffusion_models", "", "Model"),
                LORAS.Input("loras", display_name="LoRAs", optional=True,
                            tooltip="Connect Tela LoRA Loader to apply one or more LoRAs in order."),
                _models("text_encoder", "text_encoders", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "Text Encoder"),
                _models("video_vae", "vae", "minimax_h3_video_vae_int8_convrot.safetensors", "Video VAE"),
                _models("audio_vae", "vae", "minimax_h3_audio_vae_fp32.safetensors", "Audio VAE"),
                io.Int.Input("width", display_name="Width", default=960, min=32, max=4096, step=32,
                             tooltip="Output video width (divisible by 32)."),
                io.Int.Input("height", display_name="Height", default=544, min=32, max=4096, step=32,
                             tooltip="Output video height (divisible by 32)."),
                _ports("windows", "window_", WINDOWS.Input("window"), 32, "Windows", minimum=1, optional=False),
                io.Combo.Input("native_sampler", options=list(sampling.SAMPLERS), display_name="Sampler", default="euler",
                               optional=True, socketless=True,
                               tooltip="Choose a Tela sampler. A connected Legacy Sampler takes precedence."),
                _enum("attention", ["auto", "dense", "spark"], display_name="Attention", default="auto", optional=True),
                _enum("window_count", ["auto", "match_inputs"], display_name="Window Count", default="auto", optional=True,
                      tooltip="match_inputs uses exactly one render window per connected Tela Window entry."),
                _enum("scheduler", list(SCHEDULERS), display_name="Scheduler", default="tela", optional=True,
                      tooltip="tela uses the native schedule. Connected Custom Sigmas take precedence."),
                _enum("ref_image_size", ["auto", "match", "max"], display_name="Ref Image Size", default="auto",
                      optional=True, advanced=True,
                      tooltip="auto uses Tela's native default size; match matches the output video pixel budget; max preserves full resolution."),
                io.Image.Input("first_frame", display_name="First Frame", optional=True),
                io.Image.Input("last_frame", display_name="Last Frame", optional=True),
                _ports("reference_images", "ref_image_", io.Image.Input("reference"), 9, "Reference Images"),
                _ports("reference_videos", "ref_video_", io.MultiType.Input("reference", [io.Video, io.Image]), 3, "Reference Videos"),
                _ports("reference_audios", "ref_audio_", io.Audio.Input("reference"), 3, "Reference Audio"),
                _enum("reference_selection", ["mentioned", "connected"], display_name="Reference Selection",
                      default="mentioned", optional=True, tooltip="mentioned sends only references used by the window prompts."),
                io.Audio.Input("source_audio", display_name="Output Soundtrack", optional=True),
                io.Int.Input("seed", display_name="Seed", default=1, min=0, max=0xFFFFFFFFFFFFFFFF, control_after_generate=True),
                io.Int.Input("steps", display_name="Steps", default=25, min=1, max=100),
                io.MultiType.Input("sampler", [io.Sampler, io.String], display_name="Legacy Sampler", optional=True,
                                   advanced=True, tooltip="Existing connections override the built-in Sampler setting."),
                io.Sigmas.Input("sigmas", display_name="Custom Sigmas", optional=True, tooltip="Overrides steps."),
                io.Float.Input("video_shift", display_name="Video Shift", default=12, min=0.1, max=40, step=0.1, optional=True, advanced=True),
                io.Float.Input("audio_shift", display_name="Audio Shift", default=3, min=0.1, max=40, step=0.1,
                               optional=True, advanced=True, tooltip="Audio clock shift, including when Custom Sigmas are supplied."),
                io.Float.Input("vram_limit_gb", display_name="VRAM Budget (GB)", default=0, min=0, max=1024, step=0.25, optional=True,
                               tooltip="0 uses available VRAM. Positive values cap the render's VRAM budget."),
                io.Float.Input("ram_budget_gb", display_name="RAM Budget (GB)", default=0, min=0, max=1024, step=0.25,
                               optional=True, tooltip="Tela's native RAM budget. 0 uses the engine default."),
                io.Boolean.Input("use_guide_audio", display_name="Use Reference Video Audio", default=False, optional=True, advanced=True),
                _enum("audio_mode", ["generate", "none", "forced"], display_name="Audio Mode", default="generate",
                      optional=True, tooltip="Generate audio, render without native audio, or condition on one existing soundtrack."),
                io.Float.Input("cfg", display_name="CFG", default=1, min=1, max=100, step=0.1, optional=True, advanced=True,
                               tooltip="Classifier-free guidance. Values above 1 require a single sampling window."),
                io.Float.Input("keyframe_until", display_name="Keyframe Until", default=0, min=0, max=1, step=0.01,
                               optional=True, advanced=True, tooltip="0 keeps keyframes throughout. Otherwise releases them below this sigma."),
                io.String.Input("negative_prompt", display_name="Negative Prompt", default="", multiline=True, optional=True,
                                advanced=True, tooltip="Used when CFG is greater than 1."),
                io.Boolean.Input("swiglu_quant", display_name="SwiGLU Quant", default=True, optional=True, advanced=True,
                                 tooltip="Fused SwiGLU activation quantization (Tela 0.5.19+). Disable for finer skin/grain texture on INT8 checkpoints."),
                io.String.Input("audio_lock_window", display_name="Audio Lock Window", default="", optional=True, advanced=True,
                                tooltip="Partial dialogue lock window in Forced Audio Mode (Tela 0.5.19+), e.g. 0.4s-2.8s or 400ms-2800ms."),
                _plato_keys("plato_key", "Plato Key"),
                DIALS.Input("dials", display_name="Dials", optional=True,
                            tooltip="Connect Tela Dial Loader to apply training-free steering vectors (Tela 0.5.20+)."),
                CONTROLNET.Input("controlnet", display_name="ControlNet", optional=True,
                                 tooltip="Connect Tela ControlNet for depth/pose/Canny structure control (Tela 0.5.20+, single window)."),
                io.Boolean.Input("spark_reblock_reuse", display_name="Spark Reblock Reuse", default=True, optional=True,
                                 advanced=True,
                                 tooltip="Reuse the previous sparse step's block ordering under Spark attention (Tela 0.5.20+). Disable on few-step distilled runs to recompute each step."),
                io.String.Input("prompt_only_refs", display_name="Prompt-Only Refs", default="", optional=True,
                                advanced=True,
                                tooltip="Comma-separated image/video refs sent only to the prompt encoder, skipping Video VAE & DiT ref tokens (Tela 0.5.20+), e.g. 全局图像 1, <Video 1>, or s0,g0."),
            ],
            outputs=[
                io.Latent.Output("video_latent", display_name="Video Latent"),
                io.Audio.Output("audio", display_name="Audio"),
                io.Image.Output("images", display_name="Images"),
                LIVE_PREVIEW.Output("preview", display_name="Live Preview"),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, **inputs):
        paths = []
        for category, field in (("diffusion_models", "checkpoint"), ("text_encoders", "text_encoder"),
                                ("vae", "video_vae"), ("vae", "audio_vae")):
            if field == "audio_vae" and inputs.get("audio_mode") == "none":
                continue
            value = inputs.get(field)
            if not isinstance(value, str):
                # A linked model is only known at execution time.
                return float("nan")
            try:
                stat = backend.model_path(category, value).stat()
            except (OSError, ValueError):
                return float("nan")
            paths.append((stat.st_mtime_ns, stat.st_size, stat.st_ino))
        plato = inputs.get("plato_key")
        if plato and plato != NONE:
            if not isinstance(plato, str):
                return float("nan")
            try:
                stat = backend.plato_key_path(plato).stat()
            except (OSError, ValueError):
                return float("nan")
            paths.append((stat.st_mtime_ns, stat.st_size, stat.st_ino))
        return paths

    @classmethod
    def execute(cls, checkpoint, text_encoder, video_vae, audio_vae, width, height, windows, seed, steps, sampler=None,
                loras=None, window_count="auto", sigmas=None, first_frame=None, last_frame=None, reference_images=None,
                reference_videos=None, reference_audios=None, source_audio=None, video_shift=12, attention="auto",
                vram_limit_gb=0, use_guide_audio=False,
                scheduler="tela", reference_selection="mentioned", ref_image_size="auto", ram_budget_gb=0,
                audio_mode="generate", cfg=1.0, negative_prompt="", audio_shift=3.0, keyframe_until=0,
                native_sampler="euler", swiglu_quant=True, audio_lock_window="", plato_key=NONE,
                dials=None, controlnet=None, spark_reblock_reuse=True, prompt_only_refs=""):
        server = PromptServer.instance
        client = server.client_id
        unique_id = cls.hidden.unique_id
        node_id = str(cls.hidden.dynprompt.get_display_node_id(unique_id) if cls.hidden.dynprompt else unique_id)
        execution = uuid4().hex
        history = []
        preview_history = []
        warnings = []
        preview_error = None
        preview_cfg = _preview_settings(cls.hidden.dynprompt if cls.hidden else None, unique_id)

        def report(event):
            nonlocal preview_error
            if event["phase"] == "preview":
                preview_history.append({key: value for key, value in event.items() if key != "phase"})
                if len(preview_history) > PREVIEW_HISTORY_LIMIT:
                    preview_history.pop(0)
                event = {**event, "history_start": preview_history[0]["completed"]}
            if event["phase"] == "preview_error":
                preview_error = event["message"]
            if event["phase"] == "warning":
                warnings.append(event["message"])
            if event["phase"] == "step":
                history.append({key: value for key, value in event.items() if key != "phase"})
            if client is not None:
                server.send_sync(EVENT, {**event, "node": node_id, "run": execution}, client)

        def install_report(event):
            model_management.throw_exception_if_processing_interrupted()
            report(event)

        report({"phase": "start", "checkpoint": checkpoint})
        try:
            model = backend.model_path("diffusion_models", checkpoint)
            report_quant = headers.inspect(model)
            if isinstance(windows, dict):
                entries = tuple(entry for group in sampling.ordered(windows) for entry in group)
            else:
                entries = tuple(windows or ())
            if not entries:
                raise ValueError("Connect at least one Tela Window.")
            pictures = sampling.connected_references(reference_images, "全局图像", expand=backend.image_batch)
            videos = sampling.connected_references(reference_videos, "全局视频")
            for index, entry in enumerate(entries):
                pictures.extend((value, name, index) for value, name, _ in entry[5])
                videos.extend((value, name, index) for value, name, _ in entry[6])
            scoped = any(scope is not None for _, _, scope in (*pictures, *videos))
            if scoped and len(entries) > 64:
                raise ValueError("Scoped references support up to 64 Tela Window entries.")
            capability = report_quant["capability"]
            if reference_selection not in ("connected", "mentioned"):
                raise ValueError("Choose Connected or Mentioned for Reference Selection.")
            if report_quant["repairable"] or report_quant["blocked"]:
                report({"phase": "quant", "report": report_quant})
                count = report_quant["repairable"] + report_quant["blocked"]
                raise ValueError(f"Found {count} incompatible .comfy_quant markers. Use Inspect Model on this node.")
            sampler = sampling.sampler_name(native_sampler if sampler is None else sampler)
            if attention not in ("auto", "dense", "spark"):
                raise ValueError("Invalid attention setting.")
            if not (0.1 <= video_shift <= 40 and 0.1 <= audio_shift <= 40):
                raise ValueError("Video Shift and Audio Shift must be in [0.1, 40].")
            if audio_mode not in ("generate", "none", "forced"):
                raise ValueError("Choose generate, none, or forced for Audio Mode.")
            if not 1 <= cfg <= 100 or "\x00" in negative_prompt:
                raise ValueError("CFG must be in [1, 100] and Negative Prompt cannot contain NUL bytes.")
            if not 0 <= keyframe_until <= 1:
                raise ValueError("Keyframe Until must be in [0, 1].")
            if ref_image_size not in ("auto", "match", "max"):
                raise ValueError("Choose auto, match, or max for Ref Image Size.")
            if not 0 <= seed <= 0xFFFFFFFFFFFFFFFF:
                raise ValueError("Seed is outside the unsigned 64-bit range.")
            vram_limit, ram_budget = map(
                sampling.gb_to_mib, (0 if vram_limit_gb is None else vram_limit_gb, ram_budget_gb))
            vram_reserve, ram_reserve = 512, 2048
            text = backend.model_path("text_encoders", text_encoder)
            plato_path = backend.plato_key_path(plato_key) if plato_key and plato_key != NONE else None
            vae = backend.model_path("vae", video_vae)
            sound_model = backend.model_path("vae", audio_vae) if audio_mode != "none" else None
            active_loras = []
            for item in sampling.parse_loras(list(loras or ())):
                if item["on"] and item["strength"] != 0:
                    active_loras.append((backend.model_path("loras", item["lora"]).resolve(), item["strength"], item["mode"]))
            active_dials = []
            for item in sampling.parse_dials(list(dials or ())):
                if item["on"] and item["strength"] != 0:
                    active_dials.append((backend.dial_path(item["dial"]).resolve(), item["strength"], item["hold"]))
            if controlnet is not None:
                if not isinstance(controlnet, dict) or not controlnet.get("path") or controlnet.get("media") is None:
                    raise ValueError("Connect a valid Tela ControlNet node.")
                sampling.validate_controlnet(controlnet.get("strength", 1.0), controlnet.get("start", 0.0), controlnet.get("end", 1.0))
            window_prompts, window_frames, window_overlap, window_blend, exact_count = sampling.window_settings(entries)
            if window_count not in ("auto", "match_inputs"):
                raise ValueError("Invalid Window Count setting. Choose auto or match_inputs.")
            if window_count == "match_inputs" or scoped:
                exact_count = len(entries)
            window_frames = window_frames or 90
            frames = sampling.total_frames_for_windows(len(entries), window_frames, window_overlap)
            audio_lock = sampling.parse_audio_lock_window(audio_lock_window, duration_ms=frames * 1000.0 / sampling.FPS)
            if audio_lock is not None and audio_mode != "forced":
                raise ValueError("Audio Lock Window requires Audio Mode set to forced.")
            parts = sampling.prompt_parts(window_prompts, strict=exact_count is not None)
            if scheduler not in SCHEDULERS:
                raise ValueError("Unknown Scheduler. Choose Tela or one of the listed ComfyUI schedules.")
            custom_sigmas = sigmas is not None
            if sigmas is None and scheduler != "tela":
                sampling.schedule(steps, None)
                flow = model_sampling.ModelSamplingDiscreteFlow()
                flow.set_parameters(shift=video_shift)
                sigmas = samplers.calculate_sigmas(flow, scheduler, steps)
            knots = sampling.schedule(steps, sigmas)
            if custom_sigmas:
                report({"phase": "steps", "steps": len(sigmas) - 1})
            first = backend.keyframe(first_frame, "first_frame")
            last = backend.keyframe(last_frame, "last_frame")
            windows_layout = sampling.layout(frames, window_frames, window_overlap)
            used_pins = ({0} if first is not None else set()) | ({frames - 1} if last is not None else set())
            frame_pins = {}
            for index, entry in enumerate(entries):
                win_pins_str = entry[9] if len(entry) > 9 else ""
                if win_pins_str and win_pins_str.strip():
                    win_start, win_end = windows_layout[index] if index < len(windows_layout) else (0, frames)
                    win_pics = [pic for pic in pictures if pic[2] == index]
                    frame_pins.update(sampling.frame_pins(
                        win_pins_str, win_pics, frames,
                        offset=win_start, window_frames=win_end - win_start, used=used_pins,
                    ))
            audio_refs = sampling.connected_references(reference_audios, "全局音频") if audio_mode != "none" else []
            if audio_mode != "none":
                for index, entry in enumerate(entries):
                    if len(entry) > 8:
                        audio_refs.extend((value, name, index) for value, name, _ in entry[8])
                scoped = scoped or any(scope is not None for _, _, scope in audio_refs)
            # Numeric audio tags depend on which earlier videos supply embedded audio.
            all_guide_audio = reference_selection == "connected" or any(
                match[1] == "Audio" for part in parts for match in sampling.REFERENCE_TAG.finditer(part))
            aliases_by_window = [
                {(match[1] or match[2]).strip() for match in sampling.REFERENCE_ALIAS.finditer(part)}
                for part in parts
            ]
            external_guide_audio = len(videos) == len(audio_refs) == 1
            guides = []
            for video, label, scope in videos:
                named_audio = any(f"{label}.audio" in aliases for index, aliases in enumerate(aliases_by_window)
                                  if scope in (None, index))
                components = backend.unpack_video(video) if (
                    audio_mode != "none" and use_guide_audio and not external_guide_audio
                    and (audio_mode == "forced" or all_guide_audio or named_audio)) else None
                guides.append(((video, components, None, components[2] if components else None), scope))
            if external_guide_audio:
                guide, scope = guides[0]
                sound, name, _ = audio_refs.pop()
                guides[0] = ((*guide[:3], sound), scope)
                report({"phase": "warning", "message": "Tela uses the single external audio track as the soundtrack of the single reference video."})
            else:
                name = None
            pins = [(image, None, None) for image in (first, last) if image is not None]
            manifest = sampling.reference_manifest([*pictures, *pins], videos)
            for item in manifest[:len(pictures)]:
                if (item["window"], item["name"]) in frame_pins:
                    item["required"] = True
            for anchor in manifest[len(pictures):len(pictures) + len(pins)]:
                anchor["anchor"] = True
            tracks = sampling.audio_manifest(guides, videos, audio_refs)
            if name and tracks:
                tracks[0]["name"] = name
            manifest.extend(tracks)

            def reference_view():
                return [{"node": entry[7], "window": index + 1,
                         "references": sampling.visible_references(manifest, index)}
                        for index, entry in enumerate(entries)]

            report({"phase": "references", "windows": reference_view()})
            parts = sampling.resolve_reference_prompts(parts, manifest)
            mapping = None
            if reference_selection == "mentioned":
                pictures, guides, audio_refs, parts, mapping = sampling.select_references(
                    parts, manifest, pictures, guides, audio_refs, forced_audio=audio_mode == "forced", native_anchors=True)
                for item in manifest:
                    item["submitted_tag"] = mapping.get(item["tag"])
                report({"phase": "references", "windows": reference_view()})
            pinned_tags = {
                f"<Picture {index}>"
                for index, (_, pic_label, pic_scope) in enumerate(pictures, 1)
                if (pic_scope, pic_label) in frame_pins
            }
            prompt_refs_opt, prompt_only_sheets, prompt_only_guides = sampling.resolve_prompt_only_refs(
                prompt_only_refs, manifest, len(pictures), len(guides), mapping=mapping, pinned_tags=pinned_tags,
            )
            window_references = reference_view()
            if len(guides) > 16 or len(audio_refs) > 16:
                raise ValueError("Tela accepts up to 16 reference videos and 16 independent audio tracks per render. Use Mentioned or remove some references.")
            guides = [
                (backend.video_components(components if components is not None else backend.unpack_video(video),
                                          frames, backend.audio_tensor(sound) if sound is not None else None), scope)
                for (video, components, _, sound), scope in guides
            ]
            audio_scopes = [scope for _, _, scope in audio_refs]
            audio_refs = [backend.audio_tensor(sound) for sound, _, _ in audio_refs]
            if audio_mode == "forced":
                guide_tracks = sum(guide[3] is not None for guide, _ in guides)
                if len(audio_refs) + guide_tracks != 1 or (guide_tracks and len(guides) != 1):
                    raise ValueError("Forced Audio Mode needs one reference audio track, or one reference video with an enabled soundtrack.")
            mode = sampling.reference_mode(first_frame is not None or bool(frame_pins), last_frame is not None, bool(pictures),
                                           bool(guides), bool(audio_refs), capability)
            report({"phase": "mode", "mode": mode, "capability": capability})
            notes = sampling.reference_limit_notes(pictures, guides, audio_refs, frames / sampling.FPS,
                                                   len(pins) if mode == "Hybrid" else 0)
            if notes:
                report({"phase": "warning", "message": "Outside MiniMax's published Ref2VA reference limits. " + " | ".join(notes)})
            fixed = backend.audio_tensor(source_audio) if source_audio is not None else None
            media_bytes = sum(image.numel() * image.element_size() for image, _, _ in pictures)
            audio_lengths = [wave.shape[-1] / rate for wave, rate in audio_refs]
            guide_audio_lengths = []
            media_bytes += sum(wave.numel() * wave.element_size() for wave, _ in audio_refs)
            if fixed is not None:
                media_bytes += fixed[0].numel() * fixed[0].element_size()
            for image in (first, last):
                if image is not None:
                    media_bytes += image.numel() * image.element_size()
            for (image, _, _, sound), scope in guides:
                media_bytes += image.numel() * image.element_size()
                if sound:
                    wave, rate = sound
                    media_bytes += wave.numel() * wave.element_size()
                    guide_audio_lengths.append((wave.shape[-1] / rate, scope))
            target_mp = (width * height) / sampling.MIB
            picture_sizes = [
                ((image.shape[0] * image.shape[1]) / sampling.MIB if ref_image_size == "max"
                 else target_mp if ref_image_size == "match" else 0.0, scope)
                for idx, (image, _, scope) in enumerate(pictures)
                if idx not in prompt_only_sheets
            ]
            picture_sizes.extend((0.0, None) for image in (first, last) if image is not None)
            guide_sizes = [((image.shape[2], image.shape[1], count), scope)
                           for idx, ((image, count, _, _), scope) in enumerate(guides)
                           if idx not in prompt_only_guides]
            tracks = list(zip(audio_lengths, audio_scopes)) + guide_audio_lengths
            reference_loads = tuple(
                ([size for size, scope in picture_sizes if scope in (None, index)],
                 [size for size, scope in guide_sizes if scope in (None, index)],
                 [seconds for seconds, scope in tracks if scope in (None, index)])
                for index in range(len(entries) if scoped else 1)
            )
            work = sampling.Workload(
                width, height, frames, media_bytes=media_bytes,
                model_buffer_bytes=sampling.MIB * 1024 + min(sampling.MIB * 2048, text.stat().st_size // 12),
                reference_loads=reference_loads, with_audio=audio_mode != "none",
            )
            device = backend.cuda_device()
            report({"phase": "resources"})
            model_management.throw_exception_if_processing_interrupted()
            model_management.free_memory(1e30, model_management.get_torch_device())
            model_management.soft_empty_cache()
            engine, resources = runtime.ensure(device, install_report)
            engine_patch = runtime._supported_patch(engine.version)
            if ram_budget and (engine_patch is None or engine_patch < 9):
                raise ValueError("RAM Budget requires Tela 0.5.9 or later.")
            if sampler == "res_2s" and (engine_patch is None or engine_patch < 19):
                raise ValueError("res_2s sampler requires Tela 0.5.19 or later.")
            if not swiglu_quant and (engine_patch is None or engine_patch < 19):
                raise ValueError("Disabling SwiGLU Quant requires Tela 0.5.19 or later.")
            if audio_lock is not None and (engine_patch is None or engine_patch < 19):
                raise ValueError("Audio Lock Window requires Tela 0.5.19 or later.")
            if plato_path is not None and (engine_patch is None or engine_patch < 19):
                raise ValueError("Plato Key requires Tela 0.5.19 or later.")
            if active_dials and (engine_patch is None or engine_patch < 20):
                raise ValueError("Dials require Tela 0.5.20 or later.")
            if controlnet is not None and (engine_patch is None or engine_patch < 20):
                raise ValueError("ControlNet requires Tela 0.5.20 or later.")
            if not spark_reblock_reuse and (engine_patch is None or engine_patch < 20):
                raise ValueError("Disabling Spark Reblock Reuse requires Tela 0.5.20 or later.")
            if prompt_refs_opt and (engine_patch is None or engine_patch < 20):
                raise ValueError("Prompt-Only Refs requires Tela 0.5.20 or later.")
            total = resources.get("vram_total_mib", resources["vram_mib"])
            vram_limit, vram_reserve = sampling.clamp_vram(total, vram_limit, vram_reserve)
            report({"phase": "vram", "total": total, "limit": vram_limit, "reserve": vram_reserve})
            native_hybrid = engine_patch is not None and engine_patch >= 12 and resources["has_image_tools"]
            if mode == "FL2VA" and not resources["has_image_tools"]:
                raise RuntimeError("Tela's native first/last-frame decoder needs ffmpeg and ffprobe on ComfyUI's PATH.")
            if controlnet is not None and not resources["has_image_tools"]:
                raise RuntimeError("Tela ControlNet media decoding needs ffmpeg and ffprobe on ComfyUI's PATH.")
            ram_mib = min(resources["ram_mib"], system_memory.virtual_memory_available() // sampling.MIB)
            window_policy = "auto" if len(entries) == 1 and len(parts) > 1 else "single" if window_frames >= frames else "manual"
            plan = sampling.plan_windows(
                work, len(parts), (resources["vram_mib"], ram_mib),
                policy=window_policy,
                manual_frames=window_frames, overlap=window_overlap, blend=window_blend, vram_limit=vram_limit,
                vram_reserve=vram_reserve, ram_reserve=ram_reserve,
                exact_count=exact_count,
            )
            if len(plan.windows) > 1:
                if sampler in sampling.HISTORY_SAMPLERS and plan.blend != "pin":
                    raise ValueError(f"{sampler} requires one window or pin blend for multi-window renders.")
                if cfg > 1:
                    raise ValueError("CFG above 1 requires one sampling window.")
                if controlnet is not None:
                    raise ValueError("ControlNet requires one sampling window.")
                if keyframe_until and (first is not None or last is not None or frame_pins):
                    raise ValueError("Keyframe Until above 0 requires one sampling window when keyframes are active.")
            plan_view = plan.display(len(parts))
            report({"phase": "plan", "plan": plan_view, "engine": resources["version"]})
            temp = Path(folder_paths.get_temp_directory()).resolve()
            temp.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(temp).free < width * height * frames * 3 + media_bytes:
                raise RuntimeError("Insufficient disk space in the ComfyUI temporary directory for Tela media.")
            with tempfile.TemporaryDirectory(prefix="comfy-tela-", dir=temp) as job_dir:
                directory = Path(job_dir)
                refs, guide_files, audio_files, extras = backend.write_media(
                    directory, frames, mode, pictures, guides, audio_refs, first, last,
                    ref_image_size=ref_image_size, target_megapixels=target_mp,
                    frame_pins=frame_pins, native_hybrid=native_hybrid,
                )
                options = [
                    f"checkpoint={model.resolve()}", f"text-encoder={text.resolve()}", f"video-vae={vae.resolve()}",
                    f"video-vae-decode={vae.resolve()}",
                    f"tokenizer={engine.root / 'assets' / 'qwen2-tokenizer'}", f"device={device}",
                    f"sampler={sampler}", knots, f"shift={video_shift:g}/{audio_shift:g}", "lora=none",
                    *(f"lora={path}:{strength:g}" + (":branch" if mode == "branch" else "") for path, strength, mode in active_loras),
                    f"audio=forced:{audio_lock}" if audio_lock else f"audio={audio_mode}",
                    f"vram-budget={plan.vram_cap_mib}mb", f"window-frames={plan.window_frames}",
                    f"window-overlap={plan.overlap}", f"window-blend={plan.blend}",
                    f"guide-megapixels={sampling.GUIDE_MEGAPIXELS:g}", "preview=off", *extras,
                ]
                if sound_model is not None:
                    options.append(f"audio-vae={sound_model.resolve()}")
                if plato_path is not None:
                    options.append(f"plato-key={plato_path.resolve()}")
                if not swiglu_quant:
                    options.append("swiglu-quant=off")
                if not spark_reblock_reuse:
                    options.append("spark-reblock-reuse=off")
                if prompt_refs_opt:
                    options.append(f"prompt-refs={prompt_refs_opt}")
                if active_dials:
                    options.append("dial=none")
                    options.extend(
                        f"dial={path}:{strength:g}" + (":hold" if hold else "")
                        for path, strength, hold in active_dials
                    )
                if controlnet is not None:
                    control_file = backend.write_control_media(directory, controlnet["media"], frames)
                    options.append(
                        f"controlnet={controlnet['path']}:{controlnet['strength']:g}:{controlnet['start']:g}:{controlnet['end']:g}"
                    )
                    options.append(f"control={control_file}")
                if ram_budget:
                    options.append(f"ram-budget={ram_budget}mb")
                if keyframe_until:
                    options.append(f"keyframe-until={keyframe_until:g}")
                if attention != "auto":
                    options.append("spark=on" if attention == "spark" else "spark=off")
                job = {
                    "library": str(engine.library), "options": options, "width": width, "height": height, "frames": frames,
                    "seed": seed, "sampler": sampler, "prompt": sampling.render_prompt(parts), "pictures": refs, "guides": guide_files,
                    "cfg": cfg, "negative_prompt": negative_prompt if cfg > 1 else "",
                    "audio_refs": audio_files, "preview_frames": preview_cfg["preview_frames"] if client is not None else 0,
                }
                result = backend.run_worker(
                    directory, engine, job, plan, report,
                    preview_method=preview_cfg["preview_method"],
                    preview_max_resolution=preview_cfg["max_resolution"],
                    preview_jpeg_quality=preview_cfg["jpeg_quality"],
                    preview_taeh3_model=preview_cfg["taeh3_model"],
                )
                outputs = backend.outputs(directory, result, frames, fixed, audio_mode=audio_mode)
            summary = {**result, "mode": mode, "capability": capability, "plan": plan_view, "steps": history,
                       "engine": resources["version"], "window_references": window_references, "warnings": warnings}
            report({key: value for key, value in summary.items() if key not in ("steps", "plan", "warnings")})
            preview = {"mode": mode, "run": execution, "steps": history, "history": preview_history,
                       "config": preview_cfg, "latent": outputs[0], "error": preview_error}
            return io.NodeOutput(*outputs, preview, ui={"tela": [summary]})
        except model_management.InterruptProcessingException:
            report({"phase": "cancelled"})
            raise
        except Exception as error:
            report({"phase": "error", "message": str(error)})
            raise


_install_task = None


async def _request_data(request):
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    return data


def register_routes():
    server = PromptServer.instance
    if id(server) in _ROUTE_SERVERS:
        return
    routes = server.routes

    @routes.get(PREFIX + "/resources")
    async def resources(request):
        try:
            total = await asyncio.to_thread(backend.cuda_total_mib)
            return web.json_response({"vram_total_mib": total})
        except (RuntimeError, OSError) as error:
            return web.json_response({"message": str(error)}, status=400)

    @routes.get(PREFIX + "/loras")
    async def list_loras(request):
        files = [name for name in folder_paths.get_filename_list("loras") if name.lower().endswith(".safetensors")]
        return web.json_response({"loras": files})

    @routes.get(PREFIX + "/dials")
    async def list_dials(request):
        return web.json_response({"dials": backend.dial_choices()})

    @routes.get(PREFIX + "/engine")
    async def engine_status(request):
        status = runtime.install_status()
        meta = {"custom_path": runtime.get_custom_executable(), "install_dir": str(runtime.INSTALL_DIR),
                "target_version": runtime.VERSION,
                "allow_upload": os.environ.get("TELA_ALLOW_ENGINE_UPLOAD") == "1"}
        if request.query.get("progress") == "1" and status["phase"] in ("download", "extract", "verify"):
            return web.json_response({**meta, **status})
        try:
            engine = await asyncio.to_thread(runtime.discover)
            device = await asyncio.to_thread(backend.cuda_device)
            info = await asyncio.to_thread(runtime.doctor, engine, device)
            return web.json_response({"phase": "ready", **meta, **info})
        except runtime.RuntimeMissing as error:
            return web.json_response({"phase": "missing", "message": str(error), **meta})
        except (ValueError, RuntimeError, OSError) as error:
            return web.json_response({"phase": "error", "message": str(error), **meta}, status=400)

    @routes.post(PREFIX + "/engine/upload")
    async def engine_upload(request):
        if os.environ.get("TELA_ALLOW_ENGINE_UPLOAD") != "1":
            return web.json_response({"phase": "error", "message": "Engine uploads are disabled. Use Auto Install or configure the engine on the server."}, status=403)
        try:
            reader = await request.multipart()
            field = await reader.next()
            if field is None or not field.filename:
                raise ValueError("Select a Tela .zip or .tar.gz archive to upload.")
            name = Path(field.filename).name
            if not runtime._is_archive(Path(name)):
                raise ValueError("Only .zip, .tar.gz, or .tgz archives can be uploaded. For an extracted exe, paste its local path instead.")
            runtime.INSTALL_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".upload-", dir=runtime.INSTALL_DIR) as temp:
                archive = Path(temp) / name
                with archive.open("wb") as output:
                    while True:
                        chunk = await field.read_chunk(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                await asyncio.to_thread(runtime.install_archive, archive)
            return await engine_status(request)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            return web.json_response({"phase": "error", "message": str(error)}, status=400)

    @routes.post(PREFIX + "/engine")
    async def engine_install(request):
        global _install_task
        upgrade = False
        try:
            raw = await request.text()
            if raw.strip():
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object.")
                upgrade = bool(data.get("upgrade"))
        except (ValueError, TypeError) as error:
            return web.json_response({"phase": "error", "message": str(error)}, status=400)
        if _install_task is None or _install_task.done():
            async def install():
                try:
                    device = await asyncio.to_thread(backend.cuda_device)
                    await asyncio.to_thread(runtime.ensure, device, upgrade=upgrade)
                except (OSError, RuntimeError, ValueError) as error:
                    return str(error)
                return None

            _install_task = asyncio.create_task(install())
        # Polling clients can show progress from the shared download while
        # the POST request waits for a verified result.
        error = await asyncio.shield(_install_task)
        return web.json_response({"phase": "error", "message": error}, status=400) if error else await engine_status(request)

    @routes.post(PREFIX + "/inspect")
    async def inspect_model(request):
        try:
            data = await _request_data(request)
            file = backend.model_path("diffusion_models", data.get("checkpoint"))
            result = await asyncio.to_thread(headers.inspect, file)
            return web.json_response(result)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            return web.json_response({"message": str(error)}, status=400)

    @routes.post(PREFIX + "/repair")
    async def repair_model(request):
        try:
            data = await _request_data(request)
            selected = data.get("checkpoint")
            file = backend.model_path("diffusion_models", selected)
            action = data.get("action")
            if action not in ("copy", "overwrite") or (action == "overwrite" and data.get("confirm") is not True):
                raise ValueError("Select the repair action and confirm before overwriting a checkpoint.")
            result = await asyncio.to_thread(headers.repair, file, data.get("revision"), overwrite=action == "overwrite")
            parent = os.path.dirname(selected)
            result["selection"] = selected if action == "overwrite" else os.path.join(parent, result["file"])
            return web.json_response(result)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            return web.json_response({"message": str(error)}, status=400)

    _ROUTE_SERVERS.add(id(server))
