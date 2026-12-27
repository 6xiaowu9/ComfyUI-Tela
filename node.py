"""ComfyUI nodes and in-node controls."""

import asyncio
import gc
import json
import math
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4

from aiohttp import web
from comfy import model_management, model_sampling, samplers
from comfy import system_memory
from comfy_api.latest import io
import folder_paths
from server import PromptServer

from . import backend, checkpoint as headers, runtime, sampling, video_io


NODE_ID = "ComfyTelaH3Sampler"
WINDOW_ID = "ComfyTelaWindow"
LORA_LOADER_ID = "ComfyTelaLoraLoader"
DIAL_LOADER_ID = "ComfyTelaDialLoader"
CONTROLNET_ID = "ComfyTelaControlNet"
GUIDANCE_ID = "ComfyTelaGuidance"
VIDEO_DUB_ID = "ComfyTelaVideoDub"
LATENT_DECODE_ID = "ComfyTelaLatentDecode"
ENGINE_ID = "ComfyTelaEngineManager"
INSPECTOR_ID = "ComfyTelaModelInspector"
STATUS_ID = "ComfyTelaStatus"
ADVANCED_OPTIONS_ID = "ComfyTelaAdvancedOptions"
PREFIX = "/comfy-tela"
EVENT = "comfy-tela.status"
SELECT = "(select a safetensors file)"
AUTO_FROM_LATENT = "(auto from latent)"
NONE = "(none)"
_ROUTE_SERVERS = set()
WINDOWS = io.Custom("TELA_WINDOWS")
LORAS = io.Custom("TELA_LORAS")
DIALS = io.Custom("TELA_DIALS")
CONTROLNET = io.Custom("TELA_CONTROLNET")
GUIDANCE = io.Custom("TELA_GUIDANCE")
SPECTRAL = io.Custom("TELA_SPECTRAL")
LIVE_PREVIEW = io.Custom("TELA_LIVE_PREVIEW")
STATUS = io.Custom("TELA_STATUS")
ADVANCED_OPTIONS = io.Custom("TELA_ADVANCED_OPTIONS")
TELA_LATENT = io.Custom("TELA_LATENT")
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


def _latent_vae_picker(input_id, label, tooltip):
    choices = [name for name in folder_paths.get_filename_list("vae") if name.lower().endswith(".safetensors")]
    return _enum(input_id, [AUTO_FROM_LATENT, *choices], display_name=label, default=AUTO_FROM_LATENT,
                 optional=True, tooltip=tooltip)


def _plato_keys(input_id, label, *, advanced=True):
    return _enum(
        input_id, [NONE, *backend.plato_key_choices()], display_name=label, default=NONE,
        optional=True, advanced=advanced,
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


class TelaSpectralTracing(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ComfyTelaSpectralTracing", display_name="Tela Spectral Tracing", category="Tela/H3",
            description="Tela 0.5.23+ coarse-to-fine diffusion (speed mode requires Tela 0.5.24+). Single native window only. 多窗口长视频请关闭或断开此节点。",
            inputs=[
                _enum("mode", list(sampling.SPECTRAL_MODES), display_name="Mode", default="on",
                      tooltip="on adapts resolution automatically. speed (0.5.24+) also shrinks dense reference images on coarse steps. fixed / speed_fixed use Schedule. off restores engine defaults."),
                io.Float.Input("delta", display_name="Delta", default=0.01, min=0.000001, max=sampling.SPECTRAL_MAX_DELTA,
                               step=0.001, tooltip="Noise threshold in (0, 0.25] for on / speed modes."),
                io.Float.Input("min_scale", display_name="Min Scale", default=0.0, min=0.0, max=1.0,
                               step=0.01, tooltip="Minimum scale for on / speed modes. Zero selects automatically."),
                io.String.Input("schedule", display_name="Schedule", default="0.65@0,1.0@2",
                                tooltip="fixed / speed_fixed modes only. Use scale@step or latent HxW@step, starting at step 0."),
            ],
            outputs=[SPECTRAL.Output("spectral", display_name="Spectral Tracing")],
        )

    @classmethod
    def execute(cls, mode="on", delta=0.01, min_scale=0.0, schedule="0.65@0,1.0@2"):
        option = sampling.spectral_option(mode, delta, min_scale, schedule)
        return io.NodeOutput({"_kind": "spectral", "option": option})


class TelaGuidance(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=GUIDANCE_ID, display_name="Tela Guidance", category="Tela/H3",
            description="Configure composable CFG guidance (--guidance) and Skip-Layer Guidance (--slg) for Tela 0.5.21+ (single window).",
            inputs=[
                _enum("cfg_mode", list(sampling.GUIDANCE_MODES), display_name="CFG Mode", default="linear",
                      tooltip="CFG combine mode (requires CFG > 1.0 when non-linear): linear, zero-star, or apg."),
                io.Boolean.Input("zero_star_init_zero", display_name="Zero-Star Init Zero", default=False,
                                 tooltip="Append :zero-init when CFG Mode is zero-star."),
                io.Float.Input("apg_eta", display_name="APG Eta", default=1.0, min=-10.0, max=10.0, step=0.05,
                               tooltip="APG parallel component scale (used when CFG Mode is apg)."),
                io.Float.Input("apg_norm_threshold", display_name="APG Norm Threshold", default=5.0, min=0.0, max=100.0, step=0.5,
                               tooltip="APG update norm clamp threshold >= 0."),
                io.Float.Input("apg_momentum", display_name="APG Momentum", default=0.0, min=-1.0, max=1.0, step=0.05,
                               tooltip="APG momentum factor."),
                io.Boolean.Input("tcfg", display_name="TCFG", default=False,
                                 tooltip="Enable Tangential CFG stage (requires CFG > 1.0)."),
                io.Float.Input("cfg_norm_strength", display_name="CFG Norm Strength", default=0.0, min=0.0, max=10.0, step=0.05,
                               tooltip="0 disables CFG norm rescaling; positive values append norm=<strength> (requires CFG > 1.0)."),
                _enum("cfg_norm_stage", list(sampling.GUIDANCE_NORM_STAGES), display_name="CFG Norm Stage", default="post",
                      tooltip="Apply CFG norm before (:pre) or after (:post) combining."),
                io.String.Input("slg_blocks", display_name="SLG Blocks", default="",
                                tooltip="Skip-Layer Guidance DiT block indices/ranges in 0..49 (e.g. 7,8,9 or 7..9). Empty disables SLG."),
                io.Float.Input("slg_scale", display_name="SLG Scale", default=3.0, min=0.0, max=20.0, step=0.1,
                               tooltip="Skip-Layer Guidance scale >= 0."),
                io.Float.Input("slg_start", display_name="SLG Start", default=0.01, min=0.0, max=1.0, step=0.01,
                               tooltip="SLG normalized range start in [0, 1]."),
                io.Float.Input("slg_end", display_name="SLG End", default=0.15, min=0.0, max=1.0, step=0.01,
                               tooltip="SLG normalized range end in [0, 1]."),
                io.Float.Input("slg_rescale", display_name="SLG Rescale", default=0.0, min=0.0, max=1.0, step=0.05,
                               tooltip="SLG variance rescale factor in [0, 1]."),
            ],
            outputs=[GUIDANCE.Output("guidance", display_name="Guidance")],
        )

    @classmethod
    def execute(cls, cfg_mode="linear", zero_star_init_zero=False,
                apg_eta=1.0, apg_norm_threshold=5.0, apg_momentum=0.0,
                tcfg=False, cfg_norm_strength=0.0, cfg_norm_stage="post",
                slg_blocks="", slg_scale=3.0, slg_start=0.01, slg_end=0.15, slg_rescale=0.0):
        built = sampling.build_guidance_options(
            cfg_mode=cfg_mode, zero_star_init_zero=bool(zero_star_init_zero),
            apg_eta=apg_eta, apg_norm_threshold=apg_norm_threshold, apg_momentum=apg_momentum,
            tcfg=bool(tcfg), cfg_norm_strength=cfg_norm_strength, cfg_norm_stage=cfg_norm_stage,
            slg_blocks=slg_blocks, slg_scale=slg_scale, slg_start=slg_start, slg_end=slg_end,
            slg_rescale=slg_rescale,
        )
        return io.NodeOutput({"_kind": "guidance", **built})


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


def _preview_settings(dynprompt, unique_id, display_id=None):
    settings = dict(_preview_config(), preview_frames=0)
    targets = {str(unique_id)}
    if display_id is not None:
        targets.add(str(display_id))
    nodes = _prompt_node_map(dynprompt)
    for node_data in nodes.values():
        if node_data.get("class_type") != PREVIEW_ID:
            continue
        inputs = node_data.get("inputs") or {}
        src_id, slot = _resolve_preview_source(nodes, inputs.get("preview"))
        if src_id in targets and slot == "3":
            return _preview_config(**inputs)
    return settings


def _preview_config(taeh3_model="auto", preview_frames=16,
                    max_resolution=1024, jpeg_quality=80, **_):
    settings = {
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
    def validate_inputs(cls, taeh3_model="auto"):
        # Saved workflows can reference a removed decoder. Resolve it against
        # ComfyUI's local model list at render time so only preview is affected.
        return True if isinstance(taeh3_model, str) else "Expected a TAEH3 model name."

    @classmethod
    def define_schema(cls):
        return io.Schema(node_id=PREVIEW_ID, display_name="Tela Live Preview", category="Tela/H3",
                         is_output_node=True, inputs=[
                             LIVE_PREVIEW.Input("preview", display_name="Live Preview"),
                             io.Combo.Input("taeh3_model", options=["auto", *backend.taeh3_choices()],
                                            display_name="TAEH3 Model", default="auto", optional=True, socketless=True,
                                            tooltip="Native TAEH3 requires Tela 0.5.22+. Auto prefers taeh3_decoder_int8.safetensors in models/vae_approx or models/vae."),
                             io.Int.Input("preview_frames", display_name="Preview Frames", default=16, min=1, max=120, optional=True, socketless=True,
                                          tooltip="Maximum frames per sampling step. 1 shows the first frame of the native TAEH3 preview."),
                             io.Int.Input("fps", display_name="Preview FPS", default=8, min=1, max=60, optional=True, socketless=True),
                             io.Int.Input("max_resolution", display_name="Max Resolution", default=1024, min=128, max=2048, step=64, optional=True, socketless=True),
                             io.Int.Input("jpeg_quality", display_name="JPEG Quality", default=80, min=30, max=100, optional=True, socketless=True),
                             io.Boolean.Input("loop", display_name="Loop", default=True, optional=True, socketless=True),
                         ])

    @classmethod
    def execute(cls, preview, taeh3_model="auto", preview_frames=16, fps=8,
                max_resolution=1024, jpeg_quality=80, loop=True):
        config = _preview_config(taeh3_model, preview_frames, max_resolution, jpeg_quality)
        ui = {key: value for key, value in preview.items() if key != "config"}
        if not ui.get("error") and (preview.get("config") != config or (not ui.get("history") and not ui.get("warning"))):
            ui["error"] = "Run the sampler again to capture native TAEH3 previews with these settings."
        return io.NodeOutput(ui={"tela_preview": [{**ui, "fps": fps, "loop": loop}]})


def _unpack_options(value, kind, label):
    if value is None:
        return {}
    if not isinstance(value, dict) or ("_kind" in value and value["_kind"] != kind):
        raise ValueError(f"Connect a valid {label} node.")
    return value


class TelaStatusDisplay(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=STATUS_ID, display_name="Tela Render Info", category="Tela/H3",
            description="Display live progress, render mode, VRAM/RAM/disk estimates, window layout, and warnings from Tela H3 Sampler's Render Info output, and emit the full summary as a JSON string.",
            is_output_node=True,
            inputs=[STATUS.Input("status", display_name="Render Info")],
            outputs=[io.String.Output("json", display_name="JSON")],
        )

    @classmethod
    def execute(cls, status):
        payload = status if isinstance(status, dict) else {}
        serialized = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        return io.NodeOutput(serialized, ui={"tela_status": [payload]})


class TelaAdvancedOptions(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=ADVANCED_OPTIONS_ID, display_name="Tela Advanced Options", category="Tela/H3",
            description="Optional advanced and infrequent overrides for Tela H3 Sampler (sampler, window count, reference selection, audio/output mode, VRAM/RAM budgets, CFG, shifts, quantization, Plato Key, keyframe release, prompt-only refs, and group retry/resume).",
            inputs=[
                io.Combo.Input("native_sampler", options=list(sampling.SAMPLERS), display_name="Sampler", default="euler",
                               optional=True, socketless=True,
                               tooltip="Choose a Tela sampler. Legacy Sampler connected on Tela H3 Sampler takes precedence."),
                _enum("window_count", ["auto", "match_inputs"], display_name="Window Count", default="match_inputs",
                      optional=True,
                      tooltip="match_inputs uses exactly one render window per connected Tela Window entry."),
                _enum("reference_selection", ["mentioned", "connected"], display_name="Reference Selection",
                      default="mentioned", optional=True,
                      tooltip="mentioned sends only references used by the window prompts."),
                _enum("audio_mode", ["generate", "none", "forced"], display_name="Audio Mode", default="generate",
                      optional=True,
                      tooltip="Generate audio, render without native audio, or condition on one existing soundtrack."),
                _enum("output_mode", ["images", "video", "video_stream", "latent_only", "auto"],
                      display_name="Output Mode", default="auto", optional=True,
                      tooltip="auto streams to Video when Video is connected, skips decode when only Tela Latent is connected, otherwise Images. video/video_stream use Tela 0.6.1+ two-stage streaming decode with persistent latents. latent_only saves latents for Tela Latent Decode."),
                io.Float.Input("vram_limit_gb", display_name="VRAM Budget (GB)", default=0.0, min=0, max=1024, step=0.25,
                               optional=True,
                               tooltip="0 uses available VRAM. Positive values cap the render's VRAM budget."),
                io.Float.Input("ram_budget_gb", display_name="RAM Budget (GB)", default=0.0, min=0, max=1024, step=0.25,
                               optional=True,
                               tooltip="Tela's native RAM budget. 0 uses the engine default."),
                io.Float.Input("video_vram_reserve_gb", display_name="VRAM Reserve (GB)", default=0.0, min=0, max=1024,
                               step=0.25, optional=True),
                io.Float.Input("video_ram_reserve_gb", display_name="RAM Reserve (GB)", default=0.0, min=0, max=1024,
                               step=0.25, optional=True,
                               tooltip="H3 uses the larger of this value and Tela's automatic host reserve for preflight."),
                io.Float.Input("cfg", display_name="CFG", default=1.0, min=1, max=100, step=0.1, optional=True,
                               tooltip="Classifier-free guidance. Values above 1 require a single sampling window."),
                io.String.Input("negative_prompt", display_name="Negative Prompt", optional=True, force_input=True,
                                tooltip="Optional negative prompt string. Used when CFG is greater than 1."),
                io.Float.Input("video_shift", display_name="Video Shift", default=12.0, min=0.1, max=40, step=0.1, optional=True),
                io.Float.Input("audio_shift", display_name="Audio Shift", default=3.0, min=0.1, max=40, step=0.1, optional=True,
                               tooltip="Audio clock shift, including when Custom Sigmas are supplied."),
                io.Boolean.Input("swiglu_quant", display_name="SwiGLU Quant", default=False, optional=True,
                                 tooltip="Fused SwiGLU activation quantization (Tela 0.5.19+). Disabled by default for finer skin/grain texture on INT8 checkpoints."),
                io.Boolean.Input("spark_reblock_reuse", display_name="Spark Reblock Reuse", default=True, optional=True,
                                 tooltip="Reuse the previous sparse step's block ordering under Spark attention (Tela 0.5.20+). Disable on few-step distilled runs to recompute each step."),
                _plato_keys("plato_key", "Plato Key", advanced=False),
                io.Float.Input("keyframe_until", display_name="Keyframe Until", default=0.0, min=0, max=1, step=0.01,
                               optional=True,
                               tooltip="0 keeps keyframes throughout. Otherwise releases them below this sigma."),
                io.String.Input("prompt_only_refs", display_name="Prompt-Only Refs", default="", optional=True,
                                tooltip="Comma-separated image/video refs sent only to the prompt encoder, skipping Video VAE & DiT ref tokens (Tela 0.5.20+), e.g. 全局图像 1, <Video 1>, or s0,g0."),
                io.Boolean.Input("use_guide_audio", display_name="Use Reference Video Audio", default=False, optional=True),
                io.String.Input("audio_lock_window", display_name="Audio Lock Window", default="", optional=True,
                                tooltip="Partial dialogue lock window in Forced Audio Mode (Tela 0.5.19+), e.g. 0.4s-2.8s or 400ms-2800ms."),
                io.Boolean.Input("resume_groups", display_name="Resume Groups", default=False, optional=True,
                                 tooltip="Keep verified groups after interruption. Reuse requires matching settings and seed."),
                io.Boolean.Input("retry_group_oom", display_name="Retry Group OOM", default=True, optional=True,
                                 tooltip="Retry a confirmed memory failure once with lower resource use and the same window layout."),
                _enum("refiner_residency", list(sampling.REFINER_RESIDENCIES), display_name="Refiner Residency",
                      default="auto", optional=True,
                      tooltip="H3 text refiner placement (Tela 0.5.21+). host keeps ~1.5 GiB in system RAM to free VRAM for :branch LoRAs."),
                _enum("cuda_graph", list(sampling.CUDA_GRAPH_MODES), display_name="CUDA Graph",
                      default="off", optional=True,
                      tooltip="Static-shape DiT CUDA Graph capture (Tela 0.5.21+): off, auto (<= 16,384 tokens), or on."),
                _enum("step_cache", list(sampling.STEP_CACHE_MODES), display_name="Step Cache",
                      default="off", optional=True,
                      tooltip="Step-level DiT cache (Tela 0.5.24+): liteca delivers 1.7x-1.8x speedup on 10+ step deterministic ODE runs (euler, piflow, res_multistep, dpmpp_2m) with zero tuning knobs."),
                io.Float.Input("prefix_noise_aug", display_name="Prefix Noise Aug", default=0.0, min=0.0, max=0.5, step=0.01,
                               optional=True,
                               tooltip="Asymmetric flow-matching noise augmentation on pinned video prefix frames (Tela 0.6.0+, e.g. 0.05-0.10 for --extend and pin/warmup windows; rejected with Video Dub)."),
                io.Boolean.Input("reuse_cached_latent", display_name="Reuse Cached Latent", default=True, optional=True,
                                 tooltip="Reuse a verified persistent Latent Bundle in output/tela_latents/ when parameters and seed match, skipping DiT sampling."),
            ],
            outputs=[ADVANCED_OPTIONS.Output("advanced_options", display_name="Advanced Options")],
        )

    @classmethod
    def fingerprint_inputs(cls, plato_key=NONE, **_inputs):
        if not plato_key or plato_key == NONE:
            return ()
        if not isinstance(plato_key, str):
            return float("nan")
        try:
            stat = backend.plato_key_path(plato_key).stat()
        except (OSError, ValueError):
            return float("nan")
        return (plato_key, stat.st_mtime_ns, stat.st_size, stat.st_ino)

    @classmethod
    def execute(cls, native_sampler="euler", window_count="match_inputs", reference_selection="mentioned",
                audio_mode="generate", output_mode="auto", vram_limit_gb=0.0, ram_budget_gb=0.0,
                video_vram_reserve_gb=0.0, video_ram_reserve_gb=0.0, cfg=1.0, negative_prompt=None,
                video_shift=12.0, audio_shift=3.0, swiglu_quant=False, spark_reblock_reuse=True,
                refiner_residency="auto", cuda_graph="off",
                plato_key=NONE, keyframe_until=0.0, prompt_only_refs="", use_guide_audio=False,
                audio_lock_window="", resume_groups=False, retry_group_oom=True, step_cache="off",
                prefix_noise_aug=0.0, reuse_cached_latent=True):
        sampling.sampler_name(native_sampler)
        if window_count not in ("auto", "match_inputs"):
            raise ValueError("Invalid Window Count setting. Choose auto or match_inputs.")
        if reference_selection not in ("connected", "mentioned"):
            raise ValueError("Choose Connected or Mentioned for Reference Selection.")
        if audio_mode not in ("generate", "none", "forced"):
            raise ValueError("Choose generate, none, or forced for Audio Mode.")
        if output_mode not in ("images", "video", "video_stream", "latent_only", "auto"):
            raise ValueError("Unknown Tela output mode.")
        if refiner_residency not in sampling.REFINER_RESIDENCIES:
            raise ValueError("Invalid Refiner Residency. Choose auto or host.")
        if cuda_graph not in sampling.CUDA_GRAPH_MODES:
            raise ValueError("Invalid CUDA Graph mode. Choose off, auto, or on.")
        if step_cache not in sampling.STEP_CACHE_MODES:
            raise ValueError("Invalid Step Cache mode. Choose off or liteca.")
        prefix_noise_aug = sampling.validate_prefix_noise_aug(prefix_noise_aug)
        for value in (vram_limit_gb, ram_budget_gb, video_vram_reserve_gb, video_ram_reserve_gb):
            sampling.gb_to_mib(0 if value is None else value)
        if not (0.1 <= video_shift <= 40 and 0.1 <= audio_shift <= 40):
            raise ValueError("Video Shift and Audio Shift must be in [0.1, 40].")
        negative_prompt = "" if negative_prompt is None else negative_prompt
        if not 1 <= cfg <= 100 or "\x00" in negative_prompt:
            raise ValueError("CFG must be in [1, 100] and Negative Prompt cannot contain NUL bytes.")
        if not 0 <= keyframe_until <= 1:
            raise ValueError("Keyframe Until must be in [0, 1].")
        return io.NodeOutput({
            "_kind": "advanced",
            "native_sampler": native_sampler,
            "window_count": window_count,
            "reference_selection": reference_selection,
            "audio_mode": audio_mode,
            "output_mode": output_mode,
            "vram_limit_gb": 0.0 if vram_limit_gb is None else vram_limit_gb,
            "ram_budget_gb": ram_budget_gb,
            "video_vram_reserve_gb": video_vram_reserve_gb,
            "video_ram_reserve_gb": video_ram_reserve_gb,
            "cfg": cfg,
            "negative_prompt": negative_prompt,
            "video_shift": video_shift,
            "audio_shift": audio_shift,
            "swiglu_quant": bool(swiglu_quant),
            "spark_reblock_reuse": bool(spark_reblock_reuse),
            "refiner_residency": refiner_residency,
            "cuda_graph": cuda_graph,
            "step_cache": step_cache,
            "prefix_noise_aug": prefix_noise_aug,
            "plato_key": plato_key,
            "keyframe_until": keyframe_until,
            "prompt_only_refs": prompt_only_refs,
            "use_guide_audio": bool(use_guide_audio),
            "audio_lock_window": audio_lock_window,
            "resume_groups": bool(resume_groups),
            "retry_group_oom": bool(retry_group_oom),
            "reuse_cached_latent": bool(reuse_cached_latent),
        })


class TelaEngineManager(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=ENGINE_ID, display_name="Tela Engine Manager", category="Tela/H3",
            description="Inspect host CUDA compatibility, download official Tela releases with pause/resume, switch versions, or load a local archive.",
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


class TelaRelayVSR(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ComfyTelaRelayVSR", display_name="Tela RelayVSR", category="Tela/Upscaling",
            description="Native RelayVSR for one image or a video. Use the output matching the input type.",
            inputs=[
                io.MultiType.Input("source", [io.Video, io.Image]),
                _enum("scale", ["x2", "x4"], default="x2"),
                _enum("model", ["auto", *backend.relay_choices()], default="auto", display_name="RelayVSR Model"),
                _enum("flash_vae", ["auto", *backend.relay_choices(True)], default="auto", display_name="Flash VAE"),
                io.Float.Input("detail", default=1.0, min=0, max=1, step=0.05),
                io.Int.Input("interval", default=15, min=1, max=120, tooltip="Keyframe stride in frames."),
                io.Int.Input("seed", default=0, min=0, max=0xffffffffffffffff),
                _enum("quant", ["auto", "int8", "bf16"], default="auto", advanced=True),
                io.Int.Input("chunk_frames", default=61, min=2, max=1024, advanced=True,
                             tooltip="Maximum frames per call, including one shared frame. Lower this to save memory."),
                io.Float.Input("vram_budget_gb", default=0, min=0, max=1024, step=0.5, advanced=True,
                               display_name="VRAM Budget (GB)", tooltip="0 uses available VRAM minus 512 MiB."),
            ],
            outputs=[io.Video.Output("video"), io.Image.Output("image")], not_idempotent=True,
        )

    @classmethod
    def execute(cls, source, scale="x2", model="auto", flash_vae="auto", detail=1.0, interval=15, seed=0,
                quant="auto", chunk_frames=61, vram_budget_gb=0):
        if scale not in ("x2", "x4") or quant not in ("auto", "int8", "bf16"):
            raise ValueError("Invalid RelayVSR scale or quantization.")
        if not (0 <= detail <= 1 and 1 <= interval <= 120 and 2 <= chunk_frames <= 1024
                and 0 <= seed < 2**64):
            raise ValueError("Invalid RelayVSR detail, interval, chunk size or seed.")
        limit = sampling.gb_to_mib(vram_budget_gb)
        checkpoint = backend.relay_path(model, scale)
        vae = backend.relay_path(flash_vae, scale, vae=True)
        device = backend.cuda_device()
        model_management.throw_exception_if_processing_interrupted()
        model_management.free_memory(1e30, model_management.get_torch_device())
        model_management.soft_empty_cache()
        gc.collect()
        engine, resources = runtime.ensure(device)
        minimum = (0, 5, 20) if scale == "x4" else (0, 5, 19)
        if not runtime.version_at_least(engine.version, minimum):
            raise ValueError(f"RelayVSR {scale} requires Tela {'.'.join(map(str, minimum))} or later.")
        vram = resources["vram_mib"] - 512
        if vram <= 0:
            raise RuntimeError("Insufficient free VRAM for RelayVSR after the 512 MiB reserve.")
        temp = Path(folder_paths.get_temp_directory()).resolve()
        temp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="tela-relay-", dir=temp) as tmp:
            directory = Path(tmp).resolve()
            media = backend.relay_source(source, directory)
            factor = int(scale[1])
            ram = min(resources["ram_mib"], system_memory.virtual_memory_available() // sampling.MIB)
            chunk = sampling.relay_chunk_frames(media, factor, chunk_frames, interval, ram)
            if "video" in media:
                codec = media["audio_codec"]
                video_io.check_tools(audio=bool(codec and (codec != "aac" or media["trim"])))
                width, height = media["width"] * factor, media["height"] * factor
                size = video_io.disk_estimate(media["frames"], 1, width, height, 48000, anchor=False, fps=media["fps"])
                video_io.check_volumes([("RelayVSR", directory, size)])
            options = [
                f"upscaler={checkpoint}:{scale}:vae={vae}:detail={detail:g}:interval={interval}:quant={quant}:seed={seed}",
                f"device={device}", f"vram-budget={min(limit or vram, vram)}mb",
            ]
            job = dict(media, library=str(engine.library), options=options, device=device, seed=seed,
                       relayvsr=True, scale=factor, chunk_frames=chunk, preview_frames=0)
            backend.run_worker(directory, engine, job, None, lambda event: None)
            return io.NodeOutput(*backend.relay_output(directory, job))


class TelaVideoDub(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=VIDEO_DUB_ID, display_name="Tela Video Dub", category="Tela/H3",
            description="Lossless Video-to-Audio dubbing (--dub) for Tela 0.5.21+. Locks 100% of video latents, skips Video VAE decode, generates synchronized audio, and remuxes with -c:v copy.",
            inputs=[
                io.Video.Input("video", display_name="Video",
                               tooltip="Source video to dub (at least 5 frames at 24 fps). Video bitstream is copied losslessly."),
                io.String.Input("prompt", display_name="Prompt", multiline=True, default="",
                                tooltip="Describe speech, sound effects, ambience, or music. Reference connected audio clips as <Audio 1>, <Audio 2>, etc."),
                _models("checkpoint", "diffusion_models", "", "Model"),
                _models("text_encoder", "text_encoders", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "Text Encoder"),
                _models("video_vae", "vae", "minimax_h3_video_vae_int8_convrot.safetensors", "Video VAE"),
                _models("audio_vae", "vae", "minimax_h3_audio_vae_fp32.safetensors", "Audio VAE"),
                _enum("attention", ["auto", "dense", "spark"], display_name="Attention", default="auto", optional=True),
                _enum("scheduler", list(SCHEDULERS), display_name="Scheduler", default="tela", optional=True,
                      tooltip="tela uses the native schedule. Connected Custom Sigmas take precedence."),
                io.Int.Input("seed", display_name="Seed", default=1, min=0, max=0xFFFFFFFFFFFFFFFF, control_after_generate=True),
                io.Int.Input("steps", display_name="Steps", default=25, min=1, max=100),
                _ports("reference_audios", "ref_audio_", io.Audio.Input("reference"), 3, "Reference Audio"),
                io.Audio.Input("lock_audio", display_name="Partial Lock Audio", optional=True,
                               tooltip="Optional audio track paired with Audio Lock Window in Tela Advanced Options to lock a time slice while regenerating surrounding audio."),
                io.MultiType.Input("sampler", [io.Sampler, io.String], display_name="Legacy Sampler", optional=True),
                io.Sigmas.Input("sigmas", display_name="Custom Sigmas", optional=True),
                LORAS.Input("loras", display_name="LoRAs", optional=True),
                DIALS.Input("dials", display_name="Dials", optional=True),
                GUIDANCE.Input("guidance", display_name="Guidance", optional=True),
                ADVANCED_OPTIONS.Input("advanced_options", display_name="Advanced Options", optional=True),
            ],
            outputs=[
                io.Video.Output("video", display_name="Video"),
                io.Audio.Output("audio", display_name="Audio"),
                STATUS.Output("status", display_name="Render Info"),
            ],
            not_idempotent=True,
        )

    @classmethod
    def execute(cls, video, prompt, checkpoint, text_encoder, video_vae, audio_vae, seed=1, steps=25,
                attention="auto", scheduler="tela", reference_audios=None, lock_audio=None,
                sampler=None, sigmas=None, loras=None, dials=None, guidance=None, advanced_options=None):
        adv_opts = _unpack_options(advanced_options, "advanced", "Tela Advanced Options")
        native_sampler = adv_opts.get("native_sampler", "euler")
        audio_mode = adv_opts.get("audio_mode", "generate")
        vram_limit_gb = adv_opts.get("vram_limit_gb", 0.0)
        ram_budget_gb = adv_opts.get("ram_budget_gb", 0.0)
        video_vram_reserve_gb = adv_opts.get("video_vram_reserve_gb", 0.0)
        cfg = adv_opts.get("cfg", 1.0)
        negative_prompt = adv_opts.get("negative_prompt", "") or ""
        video_shift = adv_opts.get("video_shift", 12.0)
        audio_shift = adv_opts.get("audio_shift", 3.0)
        swiglu_quant = adv_opts.get("swiglu_quant", False)
        spark_reblock_reuse = adv_opts.get("spark_reblock_reuse", True)
        refiner_residency = adv_opts.get("refiner_residency", "auto")
        cuda_graph = adv_opts.get("cuda_graph", "off")
        step_cache = adv_opts.get("step_cache", "off")
        prefix_noise_aug = sampling.validate_prefix_noise_aug(adv_opts.get("prefix_noise_aug", 0.0))
        plato_key = adv_opts.get("plato_key", NONE)
        audio_lock_window = adv_opts.get("audio_lock_window", "")

        guidance_cfg = _unpack_options(guidance, "guidance", "Tela Guidance")
        guidance_opt = guidance_cfg.get("guidance") if guidance_cfg else None
        slg_opt = guidance_cfg.get("slg") if guidance_cfg else None
        guidance_needs_cfg = bool(guidance_cfg.get("needs_cfg")) if guidance_cfg else False

        if not isinstance(prompt, str) or not prompt.strip() or "\x00" in prompt:
            raise ValueError("Enter a non-empty prompt for Tela Video Dub.")
        if attention not in ("auto", "dense", "spark"):
            raise ValueError("Invalid attention setting.")
        if scheduler not in SCHEDULERS:
            raise ValueError("Unknown Scheduler. Choose Tela or one of the listed ComfyUI schedules.")
        if not 0 <= seed <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("Seed is outside the unsigned 64-bit range.")
        if not (0.1 <= video_shift <= 40 and 0.1 <= audio_shift <= 40):
            raise ValueError("Video Shift and Audio Shift must be in [0.1, 40].")
        if not 1 <= cfg <= 100 or "\x00" in negative_prompt:
            raise ValueError("CFG must be in [1, 100] and Negative Prompt cannot contain NUL bytes.")
        if cfg > 1 and not negative_prompt.strip():
            raise ValueError("CFG above 1.0 requires a non-empty Negative Prompt in Tela Advanced Options.")
        if refiner_residency not in sampling.REFINER_RESIDENCIES:
            raise ValueError("Invalid Refiner Residency. Choose auto or host.")
        if cuda_graph not in sampling.CUDA_GRAPH_MODES:
            raise ValueError("Invalid CUDA Graph mode. Choose off, auto, or on.")
        if step_cache not in sampling.STEP_CACHE_MODES:
            raise ValueError("Invalid Step Cache mode. Choose off or liteca.")
        if guidance_needs_cfg and cfg <= 1:
            raise ValueError("Tela Guidance CFG stages require CFG > 1.0 in Tela Advanced Options.")
        if audio_mode == "none":
            raise ValueError("Tela Video Dub cannot be combined with Audio Mode = none.")
        if prefix_noise_aug > 0:
            raise ValueError("Prefix Noise Aug cannot be combined with Tela Video Dub (--dub).")
        active_sampler = sampling.sampler_name(native_sampler if sampler is None else sampler)

        model = backend.model_path("diffusion_models", checkpoint)
        report_quant = headers.inspect(model)
        if report_quant["repairable"] or report_quant["blocked"]:
            count = report_quant["repairable"] + report_quant["blocked"]
            raise ValueError(f"Found {count} incompatible .comfy_quant markers. Use Tela Model Inspector.")
        text = backend.model_path("text_encoders", text_encoder)
        vae = backend.model_path("vae", video_vae)
        sound_model = backend.model_path("vae", audio_vae)
        plato_path = backend.plato_key_path(plato_key) if plato_key and plato_key != NONE else None
        active_loras = [
            (backend.model_path("loras", item["lora"]).resolve(), item["strength"], item["mode"])
            for item in sampling.parse_loras(list(loras or ())) if item["on"] and item["strength"] != 0
        ]
        active_dials = [
            (backend.dial_path(item["dial"]).resolve(), item["strength"], item["hold"])
            for item in sampling.parse_dials(list(dials or ())) if item["on"] and item["strength"] != 0
        ]
        if sigmas is None and scheduler != "tela":
            sampling.schedule(steps, None)
            flow = model_sampling.ModelSamplingDiscreteFlow()
            flow.set_parameters(shift=video_shift)
            sigmas = samplers.calculate_sigmas(flow, scheduler, steps)
        knots = sampling.schedule(steps, sigmas)
        step_count = len(sigmas) - 1 if sigmas is not None else steps

        vram_limit, ram_budget = map(sampling.gb_to_mib, (0 if vram_limit_gb is None else vram_limit_gb, ram_budget_gb))
        vram_reserve = sampling.gb_to_mib(video_vram_reserve_gb)

        video_io.check_tools(audio=True)
        device = backend.cuda_device()
        model_management.throw_exception_if_processing_interrupted()
        model_management.free_memory(1e30, model_management.get_torch_device())
        model_management.soft_empty_cache()
        gc.collect()
        engine, resources = runtime.ensure(device)
        engine_ver = runtime.supported_version(engine.version)
        if not runtime.version_at_least(engine_ver, (0, 5, 21)):
            raise ValueError("Tela Video Dub (--dub) requires Tela 0.5.21 or later.")
        if step_cache == "liteca" and not runtime.version_at_least(engine_ver, (0, 5, 24)):
            raise ValueError("LiteCa Step Cache requires Tela 0.5.24 or later.")
        if report_quant.get("uses_quantization_metadata") and not runtime.version_at_least(engine_ver, (0, 6, 0)):
            raise ValueError("Checkpoints using _quantization_metadata without .comfy_quant tensors require Tela 0.6.0 or later.")
        if not resources["has_image_tools"]:
            raise RuntimeError("Tela Video Dub needs ffmpeg and ffprobe (on PATH or via TELA_FFMPEG/TELA_FFPROBE).")

        total = resources.get("vram_total_mib", resources["vram_mib"])
        vram_limit, vram_reserve = sampling.clamp_vram(total, vram_limit, vram_reserve)
        vram_cap = min(vram_limit or max(0, resources["vram_mib"] - vram_reserve), max(0, resources["vram_mib"] - vram_reserve))
        if vram_cap <= 0:
            raise RuntimeError("Insufficient free VRAM for Tela Video Dub after VRAM reserve.")

        audio_refs = [
            backend.audio_tensor(sound)
            for sound, _, _ in sampling.connected_references(reference_audios, "全局音频")
        ]
        if len(audio_refs) > 16:
            raise ValueError("Tela accepts up to 16 independent reference audio tracks per render.")

        temp = Path(folder_paths.get_temp_directory()).resolve()
        temp.mkdir(parents=True, exist_ok=True)
        execution = uuid4().hex
        warnings = []

        def report(event):
            if event.get("phase") == "warning":
                if event.get("code") in ("low_step_no_lora", "lora_skipped", "liteca_disabled") and event["message"] in warnings:
                    return
                warnings.append(event["message"])

        with tempfile.TemporaryDirectory(prefix="tela-dub-", dir=temp) as tmp:
            directory = Path(tmp).resolve()
            media = backend.dub_source(video, directory)
            audio_lock = sampling.parse_audio_lock_window(audio_lock_window, duration_ms=media["duration_ms"])
            if lock_audio is not None and audio_lock is None:
                raise ValueError("Partial Lock Audio requires Audio Lock Window (e.g. 0.4s-2.8s) in Tela Advanced Options.")
            if audio_mode == "forced" and audio_lock is None:
                raise ValueError("Tela Video Dub cannot use full Audio Mode = forced; use generate or specify Audio Lock Window.")
            if lock_audio is not None:
                lock_wav = backend.write_wav(directory / "lock-audio.wav", backend.audio_tensor(lock_audio))
                audio_opt = f"audio={lock_wav}:{audio_lock}"
            elif audio_lock is not None:
                audio_opt = f"audio=forced:{audio_lock}"
            else:
                audio_opt = "audio=generate"

            effective_step_cache = step_cache
            if step_cache == "liteca":
                liteca_reasons = sampling.liteca_bypass_reasons(
                    step_count=step_count, sampler=active_sampler,
                    has_slg=bool(slg_opt), has_audio_lock=audio_lock is not None,
                )
                if liteca_reasons:
                    report({"phase": "warning", "message": "LiteCa Step Cache bypassed: " + "; ".join(liteca_reasons) + "."})
                    effective_step_cache = "off"

            audio_files = backend.dub_audio_refs(directory, audio_refs, media["frames_24"])
            options = [
                f"checkpoint={model.resolve()}", f"text-encoder={text.resolve()}",
                f"video-vae={vae.resolve()}", f"video-vae-decode={vae.resolve()}",
                f"audio-vae={sound_model.resolve()}",
                f"tokenizer={engine.root / 'assets' / 'qwen2-tokenizer'}", f"device={device}",
                f"sampler={active_sampler}", knots, f"shift={video_shift:g}/{audio_shift:g}", "lora=none",
                *(f"lora={path}:{strength:g}" + (":branch" if mode == "branch" else "") for path, strength, mode in active_loras),
                f"dub={media['video']}", audio_opt,
                f"vram-budget={vram_cap}mb", "preview=off",
            ]
            if plato_path is not None:
                options.append(f"plato-key={plato_path.resolve()}")
            if not swiglu_quant:
                options.append("swiglu-quant=off")
            if not spark_reblock_reuse:
                options.append("spark-reblock-reuse=off")
            if refiner_residency == "host":
                options.append("refiner-residency=host")
            if cuda_graph != "off":
                options.append(f"cuda-graph={cuda_graph}")
            if effective_step_cache != "off":
                options.append(f"step-cache={effective_step_cache}")
            if guidance_opt:
                options.append(f"guidance={guidance_opt}")
            if slg_opt:
                options.append(f"slg={slg_opt}")
            if active_dials:
                options.append("dial=none")
                options.extend(
                    f"dial={path}:{strength:g}" + (":hold" if hold else "")
                    for path, strength, hold in active_dials
                )
            if ram_budget:
                options.append(f"ram-budget={ram_budget}mb")
            if attention != "auto":
                options.append("spark=on" if attention == "spark" else "spark=off")

            job = {
                "library": str(engine.library), "device": device, "options": options,
                "width": 0, "height": 0, "frames": 0, "seed": seed, "sampler": active_sampler,
                "prompt": prompt.strip(), "pictures": [], "guides": [],
                "cfg": cfg, "negative_prompt": negative_prompt if cfg > 1 else "",
                "audio_refs": audio_files, "preview_frames": 0, "dub": True,
            }
            result = backend.run_worker(directory, engine, job, None, report)
            ext = media.get("container", ".mp4")
            target = temp / f"tela-dub-{execution}{ext}"
            out_video, out_audio = backend.dub_output(directory, media["video"], result, target)
            summary = {
                **result, "run": execution, "mode": "Dub", "checkpoint": model.name,
                "gpu": resources.get("gpu"), "engine": resources["version"],
                "sampler": active_sampler, "scheduler": scheduler, "step_count": step_count,
                "seed": seed, "guidance": guidance_opt, "slg": slg_opt,
                "step_cache": effective_step_cache,
                "unpruned_adaln": bool(report_quant.get("unpruned_adaln")),
                "audio_opt": audio_opt, "warnings": warnings,
            }
            return io.NodeOutput(out_video, out_audio, summary)


def _resolve_decode_vae(selection, preferred_path, manifest_name, default_name, label, *, required=True, validator=None):
    """Resolve a Video/Audio VAE path from explicit picker, wired handle, manifest metadata, or default."""
    if selection and selection not in (AUTO_FROM_LATENT, SELECT, NONE):
        chosen = backend.model_path("vae", selection)
        if validator is not None and validator(chosen) is False:
            raise ValueError(f"Selected {label} '{chosen.name}' is not a valid MiniMax H3 {label}.")
        return chosen
    candidates = []
    if preferred_path:
        p = Path(preferred_path)
        if p.is_file():
            candidates.append(p)
    if manifest_name:
        try:
            candidates.append(backend.model_path("vae", manifest_name))
        except ValueError:
            pass
    if default_name:
        try:
            candidates.append(backend.model_path("vae", default_name))
        except ValueError:
            pass
    for p in candidates:
        if validator is None or validator(p) is not False:
            return p
    # Scan models/vae for any matching valid VAE (e.g. differently named audio/video VAE).
    if validator is not None:
        for name in folder_paths.get_filename_list("vae"):
            if not name.lower().endswith(".safetensors"):
                continue
            try:
                p = backend.model_path("vae", name)
            except ValueError:
                continue
            if validator(p) is True:
                return p
    if required:
        raise ValueError(f"Select a valid MiniMax H3 {label} .safetensors file in models/vae.")
    return None


class TelaLatentDecode(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id=LATENT_DECODE_ID, display_name="Tela Latent Decode", category="Tela/H3",
            description="Stream-decode a persistent Tela H3 Latent Bundle (manifest.json or .safetensors) via official `tela decode` CLI with minimal RAM/VRAM usage.",
            hidden=[io.Hidden.unique_id, io.Hidden.dynprompt],
            inputs=[
                TELA_LATENT.Input("tela_latent", display_name="Tela Latent", optional=True,
                                  tooltip="Connect Tela H3 Sampler's Tela Latent output to decode without re-sampling when parameters/seed are unchanged."),
                io.String.Input("latent_path", display_name="Latent Path", default="", optional=True,
                                tooltip="Optional path to a Tela latent manifest.json, archive directory, or .safetensors file (relative to ComfyUI output/ or absolute). Used when Tela Latent is disconnected."),
                _latent_vae_picker("video_vae", "Video VAE",
                                   "Auto uses the Video VAE from Tela Latent / manifest.json, or override with a specific Video VAE."),
                _latent_vae_picker("audio_vae", "Audio VAE",
                                   "Auto uses the Audio VAE from Tela Latent / manifest.json when audio latents are present."),
                _enum("vae_precision", list(backend.VAE_DECODE_PRECISIONS), display_name="Video VAE Precision",
                      default="auto", optional=True,
                      tooltip="auto detects FP16 vs INT8 Video VAE automatically; or explicitly pick int8, int8:bf16, int4, or fp16."),
                _enum("video_codec", list(backend.VIDEO_CODECS), display_name="Video Codec",
                      default="auto", optional=True,
                      tooltip="Output H.264 encoder: auto (prefers h264_nvenc when available), libx264, or h264_nvenc."),
                io.Int.Input("crf", display_name="CRF", default=16, min=0, max=51, optional=True,
                             tooltip="Constant Rate Factor / quality (0 = lossless, 16 = default high quality)."),
                _enum("pix_fmt", list(backend.VIDEO_PIX_FMTS), display_name="Pixel Format",
                      default="yuv420p", optional=True),
                io.String.Input("video_preset", display_name="Video Preset", default="", optional=True,
                                tooltip="Optional FFmpeg encoder preset (e.g. medium/fast for libx264, p4 for h264_nvenc)."),
                io.Float.Input("vram_limit_gb", display_name="VRAM Budget (GB)", default=0.0, min=0, max=1024, step=0.25,
                               optional=True),
                io.Float.Input("ram_budget_gb", display_name="RAM Budget (GB)", default=0.0, min=0, max=1024, step=0.25,
                               optional=True),
                io.Boolean.Input("save_base_video", display_name="Save Base Video To Archive", default=True,
                                 optional=True,
                                 tooltip="Update base.mp4 and status='decoded' in the latent archive directory when decoding a manifest bundle."),
                io.Audio.Input("source_audio", display_name="Override Soundtrack", optional=True,
                               tooltip="Optional external audio track to mux losslessly (-c:v copy) instead of decoded audio."),
            ],
            outputs=[
                io.Video.Output("video", display_name="Video"),
                io.Audio.Output("audio", display_name="Audio"),
                io.Image.Output("images", display_name="Images"),
                io.String.Output("manifest_path", display_name="Manifest Path"),
                STATUS.Output("status", display_name="Decode Info"),
            ],
        )

    @classmethod
    def execute(cls, tela_latent=None, latent_path="", video_vae=AUTO_FROM_LATENT, audio_vae=AUTO_FROM_LATENT,
                vae_precision="auto", video_codec="auto", crf=16, pix_fmt="yuv420p", video_preset="",
                vram_limit_gb=0.0, ram_budget_gb=0.0, save_base_video=True, source_audio=None):
        handle = _unpack_options(tela_latent, "tela_latent", "Tela H3 Sampler")
        raw_path = (handle.get("manifest_path") or "") if handle else ""
        if not raw_path:
            raw_path = str(latent_path or "").strip()
        if not raw_path:
            raise ValueError("Connect Tela Latent from Tela H3 Sampler or provide a Latent Path (manifest.json or .safetensors).")
        if vae_precision not in backend.VAE_DECODE_PRECISIONS:
            raise ValueError(f"Invalid Video VAE Precision: {vae_precision!r}")
        if video_codec not in backend.VIDEO_CODECS:
            raise ValueError(f"Invalid Video Codec: {video_codec!r}")
        if pix_fmt not in backend.VIDEO_PIX_FMTS:
            raise ValueError(f"Invalid Pixel Format: {pix_fmt!r}")
        if not 0 <= int(crf) <= 51:
            raise ValueError("CRF must be in [0, 51].")

        output_root = Path(folder_paths.get_output_directory()).resolve()
        bundle_source = video_io.resolve_bundle_source(raw_path, output_root=output_root)

        nodes = _prompt_node_map(cls.hidden.dynprompt) if getattr(cls, "hidden", None) else {}
        unique_id = cls.hidden.unique_id if getattr(cls, "hidden", None) else ""
        slots = {slot for node in nodes.values() for link in (node.get("inputs") or {}).values()
                 for src, slot in [_resolve_preview_source(nodes, link)] if src == str(unique_id)}
        return_audio = "1" in slots
        return_images = "2" in slots

        video_vae_path = _resolve_decode_vae(
            video_vae, handle.get("video_vae_path"), bundle_source.get("video_vae"),
            "minimax_h3_video_vae_int8_convrot.safetensors", "Video VAE", required=True,
            validator=headers.is_video_vae_file,
        )
        needs_audio_vae = (
            source_audio is None
            and bundle_source.get("soundtrack") is None
            and any(g.get("audio_latent") for g in bundle_source["groups"])
        )
        audio_vae_path = _resolve_decode_vae(
            audio_vae, handle.get("audio_vae_path"), bundle_source.get("audio_vae"),
            "minimax_h3_audio_vae_fp32.safetensors", "Audio VAE", required=needs_audio_vae,
            validator=headers.is_audio_vae_file,
        )

        vram_limit = sampling.gb_to_mib(vram_limit_gb)
        ram_budget = sampling.gb_to_mib(ram_budget_gb)
        video_io.check_tools(audio=needs_audio_vae or source_audio is not None or bundle_source.get("soundtrack") is not None)

        device = backend.cuda_device()
        model_management.throw_exception_if_processing_interrupted()
        model_management.free_memory(1e30, model_management.get_torch_device())
        model_management.soft_empty_cache()
        gc.collect()
        engine, resources = runtime.ensure(device)
        engine_ver = runtime.supported_version(engine.version)
        if not runtime.version_at_least(engine_ver, (0, 6, 1)) or not getattr(engine, "executable", None) or not Path(engine.executable).is_file():
            raise RuntimeError("Tela Latent Decode requires Tela 0.6.1 or later with the official tela CLI executable.")

        execution = uuid4().hex
        temp = Path(folder_paths.get_temp_directory()).resolve()
        temp.mkdir(parents=True, exist_ok=True)
        target = temp / f"tela-decode-{execution}.mp4"
        with tempfile.TemporaryDirectory(prefix="comfy-tela-decode-", dir=temp) as work_dir:
            video_out, audio_out, images_out, decode_info = backend.decode_latent_bundle(
                work_dir, engine, bundle_source, target,
                device=device, video_vae=video_vae_path, audio_vae=audio_vae_path,
                vae_precision=vae_precision, video_codec=video_codec, crf=int(crf), pix_fmt=pix_fmt,
                video_preset=video_preset, vram_cap_mib=vram_limit, ram_cap_mib=ram_budget,
                override_audio=source_audio, return_audio=return_audio, return_images=return_images,
                save_base_video=bool(save_base_video),
            )
        manifest_path = bundle_source.get("manifest_path")
        manifest_out = ""
        if manifest_path is not None:
            try:
                manifest_out = os.path.relpath(manifest_path, output_root).replace("\\", "/")
            except ValueError:
                manifest_out = str(manifest_path)
        else:
            manifest_out = str(bundle_source["groups"][0]["file"])
        summary = {
            "phase": "done",
            "mode": "LatentDecode",
            "run": execution,
            "engine": resources["version"],
            "gpu": resources.get("gpu"),
            "width": bundle_source["width"],
            "height": bundle_source["height"],
            "frames": bundle_source["frames"],
            "video_vae": video_vae_path.name,
            "audio_vae": audio_vae_path.name if audio_vae_path is not None else "",
            "latent_archive": manifest_out,
            "cache_hit": bool(handle.get("cache_hit")),
            **decode_info,
        }
        return io.NodeOutput(video_out, audio_out, images_out, manifest_out, summary, ui={"tela": [summary]})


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
                _models("text_encoder", "text_encoders", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "Text Encoder"),
                _models("video_vae", "vae", "minimax_h3_video_vae_int8_convrot.safetensors", "Video VAE"),
                _models("audio_vae", "vae", "minimax_h3_audio_vae_fp32.safetensors", "Audio VAE"),
                io.Int.Input("width", display_name="Width", default=960, min=32, max=4096, step=32,
                             tooltip="Output video width (divisible by 32)."),
                io.Int.Input("height", display_name="Height", default=544, min=32, max=4096, step=32,
                             tooltip="Output video height (divisible by 32)."),
                _ports("windows", "window_", WINDOWS.Input("window"), 32, "Windows", minimum=1, optional=False),
                _enum("attention", ["auto", "dense", "spark"], display_name="Attention", default="auto", optional=True),
                _enum("scheduler", list(SCHEDULERS), display_name="Scheduler", default="tela", optional=True,
                      tooltip="tela uses the native schedule. Connected Custom Sigmas take precedence."),
                _enum("ref_image_size", ["auto", "match", "max"], display_name="Ref Image Size",
                      default="auto", optional=True,
                      tooltip="auto uses Tela's native default size; match matches the output video pixel budget; max caps the short edge at 2048 px without enlarging smaller images."),
                _enum("execution_mode", ["native", "grouped"], display_name="Execution Mode", default="native",
                      optional=True,
                      tooltip="Grouped is experimental. Separate renders can change motion and audio at cuts."),
                io.Int.Input("group_size", display_name="Windows Per Group", default=6, min=0, max=212,
                             optional=True,
                             tooltip="Upper bound. 0 fits as many windows as the budgets allow."),
                _enum("continuation", ["independent", "anchor", "overlap_video", "extend"], display_name="Group Continuation",
                      default="overlap_video", optional=True,
                      tooltip="Anchor takes the next group's first frame from the overlap. Overlap Video guides its first window with the overlap clip. Extend (Tela 0.5.21+; lossless latent chaining on 0.6.0+) locks the overlap frames (and 39+51k audio) natively in latent space via --extend."),
                io.Boolean.Input("return_latent", display_name="Return Latent (Video)", default=False, optional=True),
                io.Boolean.Input("archive_latents", display_name="Archive Latents (Video)", default=False, optional=True,
                                 tooltip="Keep base.mp4 and full H3 latent safetensors in output/tela_latents. Always saved automatically in streaming/latent_only modes (Tela 0.6.1+)."),
                io.Int.Input("seed", display_name="Seed", default=1, min=0, max=0xFFFFFFFFFFFFFFFF, control_after_generate=True),
                io.Int.Input("steps", display_name="Steps", default=25, min=1, max=100),
                io.Image.Input("first_frame", display_name="First Frame", optional=True),
                io.Image.Input("last_frame", display_name="Last Frame", optional=True),
                _ports("reference_images", "ref_image_", io.Image.Input("reference"), 9, "Reference Images"),
                _ports("reference_videos", "ref_video_", io.MultiType.Input("reference", [io.Video, io.Image]), 3, "Reference Videos"),
                _ports("reference_audios", "ref_audio_", io.Audio.Input("reference"), 3, "Reference Audio"),
                io.Audio.Input("source_audio", display_name="Output Soundtrack", optional=True),
                io.MultiType.Input("sampler", [io.Sampler, io.String], display_name="Legacy Sampler", optional=True,
                                   tooltip="Overrides the Sampler selected in Tela Advanced Options (defaults to euler)."),
                io.Sigmas.Input("sigmas", display_name="Custom Sigmas", optional=True,
                                tooltip="Overrides Steps and Scheduler."),
                LORAS.Input("loras", display_name="LoRAs", optional=True,
                            tooltip="Connect Tela LoRA Loader to apply one or more LoRAs in order."),
                DIALS.Input("dials", display_name="Dials", optional=True,
                            tooltip="Connect Tela Dial Loader to apply training-free steering vectors (Tela 0.5.20+)."),
                CONTROLNET.Input("controlnet", display_name="ControlNet", optional=True,
                                 tooltip="Connect Tela ControlNet for depth/pose/Canny structure control (Tela 0.5.20+, single window)."),
                GUIDANCE.Input("guidance", display_name="Guidance", optional=True,
                               tooltip="Connect Tela Guidance for composable CFG (--guidance) and Skip-Layer Guidance (--slg) (Tela 0.5.21+, single window)."),
                ADVANCED_OPTIONS.Input("advanced_options", display_name="Advanced Options", optional=True,
                                       tooltip="Optional Tela Advanced Options overriding defaults (sampler, window count, reference selection, audio/output mode, VRAM/RAM budgets, CFG, negative prompt, shifts, quantization, refiner residency, CUDA graph, Plato Key, keyframe release, prompt-only refs, and group retry/resume)."),
                SPECTRAL.Input("spectral", display_name="Spectral Tracing", optional=True,
                               tooltip="Tela 0.5.23+ · Single native window only / 仅限单窗口。Disconnect for engine defaults."),
            ],
            outputs=[
                io.Latent.Output("video_latent", display_name="Video Latent"),
                io.Audio.Output("audio", display_name="Audio"),
                io.Image.Output("images", display_name="Images"),
                LIVE_PREVIEW.Output("preview", display_name="Live Preview"),
                io.Video.Output("video", display_name="Video"),
                STATUS.Output("status", display_name="Render Info"),
                TELA_LATENT.Output("tela_latent", display_name="Tela Latent"),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, **inputs):
        adv_opts = inputs.get("advanced_options")
        if adv_opts is not None and not isinstance(adv_opts, dict):
            return float("nan")
        # Auto and on-demand file outputs depend on downstream links, which
        # are not part of ComfyUI's upstream cache key.
        output_mode = (adv_opts or {}).get("output_mode", inputs.get("output_mode", "auto"))
        reuse_cached = (adv_opts or {}).get("reuse_cached_latent", inputs.get("reuse_cached_latent", True))
        if output_mode not in ("images", "latent_only") or (output_mode == "latent_only" and not reuse_cached):
            return float("nan")
        audio_mode = (adv_opts or {}).get("audio_mode", inputs.get("audio_mode", "generate"))
        paths = []
        for category, field in (("diffusion_models", "checkpoint"), ("text_encoders", "text_encoder"),
                                ("vae", "video_vae"), ("vae", "audio_vae")):
            if field == "audio_vae" and audio_mode == "none":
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
        plato = (adv_opts or {}).get("plato_key", inputs.get("plato_key"))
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
                loras=None, window_count="match_inputs", sigmas=None, first_frame=None, last_frame=None, reference_images=None,
                reference_videos=None, reference_audios=None, source_audio=None, video_shift=12, attention="auto",
                vram_limit_gb=0, use_guide_audio=False,
                scheduler="tela", reference_selection="mentioned", ref_image_size="auto", ram_budget_gb=0,
                audio_mode="generate", cfg=1.0, negative_prompt=None, audio_shift=3.0, keyframe_until=0,
                native_sampler="euler", swiglu_quant=False, audio_lock_window="", plato_key=NONE,
                dials=None, controlnet=None, guidance=None, spark_reblock_reuse=True, prompt_only_refs="",
                refiner_residency="auto", cuda_graph="off", step_cache="off", prefix_noise_aug=0.0,
                output_mode="auto", execution_mode="native", group_size=6, continuation="overlap_video",
                resume_groups=False, return_latent=False, video_vram_reserve_gb=0.0, video_ram_reserve_gb=0.0, retry_group_oom=True,
                archive_latents=False, advanced_options=None, spectral=None, reuse_cached_latent=True):
        adv_opts = _unpack_options(advanced_options, "advanced", "Tela Advanced Options")
        if adv_opts:
            native_sampler = adv_opts.get("native_sampler", native_sampler)
            window_count = adv_opts.get("window_count", window_count)
            reference_selection = adv_opts.get("reference_selection", reference_selection)
            audio_mode = adv_opts.get("audio_mode", audio_mode)
            output_mode = adv_opts.get("output_mode", output_mode)
            vram_limit_gb = adv_opts.get("vram_limit_gb", vram_limit_gb)
            ram_budget_gb = adv_opts.get("ram_budget_gb", ram_budget_gb)
            video_vram_reserve_gb = adv_opts.get("video_vram_reserve_gb", video_vram_reserve_gb)
            video_ram_reserve_gb = adv_opts.get("video_ram_reserve_gb", video_ram_reserve_gb)
            cfg = adv_opts.get("cfg", cfg)
            negative_prompt = adv_opts.get("negative_prompt", negative_prompt)
            video_shift = adv_opts.get("video_shift", video_shift)
            audio_shift = adv_opts.get("audio_shift", audio_shift)
            swiglu_quant = adv_opts.get("swiglu_quant", swiglu_quant)
            spark_reblock_reuse = adv_opts.get("spark_reblock_reuse", spark_reblock_reuse)
            refiner_residency = adv_opts.get("refiner_residency", refiner_residency)
            cuda_graph = adv_opts.get("cuda_graph", cuda_graph)
            step_cache = adv_opts.get("step_cache", step_cache)
            prefix_noise_aug = adv_opts.get("prefix_noise_aug", prefix_noise_aug)
            plato_key = adv_opts.get("plato_key", plato_key)
            keyframe_until = adv_opts.get("keyframe_until", keyframe_until)
            prompt_only_refs = adv_opts.get("prompt_only_refs", prompt_only_refs)
            use_guide_audio = adv_opts.get("use_guide_audio", use_guide_audio)
            audio_lock_window = adv_opts.get("audio_lock_window", audio_lock_window)
            resume_groups = adv_opts.get("resume_groups", resume_groups)
            retry_group_oom = adv_opts.get("retry_group_oom", retry_group_oom)
            reuse_cached_latent = adv_opts.get("reuse_cached_latent", reuse_cached_latent)
        guidance_cfg = _unpack_options(guidance, "guidance", "Tela Guidance")
        guidance_opt = guidance_cfg.get("guidance") if guidance_cfg else None
        slg_opt = guidance_cfg.get("slg") if guidance_cfg else None
        guidance_needs_cfg = bool(guidance_cfg.get("needs_cfg")) if guidance_cfg else False
        guidance_has_slg = bool(guidance_cfg.get("has_slg")) if guidance_cfg else False
        has_guidance = bool(guidance_opt or slg_opt)
        spectral_opt = _unpack_options(spectral, "spectral", "Tela Spectral Tracing").get("option")
        negative_prompt = "" if negative_prompt is None else negative_prompt
        if not 0 <= int(group_size) <= 212:
            raise ValueError("Windows Per Group must be in [0, 212].")
        server = PromptServer.instance
        client = server.client_id
        unique_id = cls.hidden.unique_id
        node_id = str(cls.hidden.dynprompt.get_display_node_id(unique_id) if cls.hidden.dynprompt else unique_id)
        execution = uuid4().hex
        history = []
        preview_history = []
        preview_base_windows = {}
        warnings = []
        preview_error = None
        preview_warning = None
        preview_cfg = _preview_settings(cls.hidden.dynprompt if cls.hidden else None, unique_id, node_id)

        def report(event):
            nonlocal preview_error, preview_warning
            if event["phase"] == "preview":
                preview_error = None
                preview_warning = None
                preview_history.append({key: value for key, value in event.items() if key != "phase"})
                if len(preview_history) > PREVIEW_HISTORY_LIMIT:
                    dropped = preview_history.pop(0)
                    if dropped.get("window") and not dropped.get("joint"):
                        preview_base_windows[str(dropped["window"])] = dropped
                event = {**event, "history_start": preview_history[0]["completed"]}
            if event["phase"] == "preview_error":
                preview_error = event["message"]
            if event["phase"] == "preview_warning":
                preview_warning = event["message"]
                if preview_warning and preview_warning not in warnings:
                    warnings.append(preview_warning)
            if event["phase"] == "warning":
                if event.get("code") in ("low_step_no_lora", "lora_skipped", "liteca_disabled") and event["message"] in warnings:
                    return
                warnings.append(event["message"])
            if event["phase"] == "step":
                history.append({key: value for key, value in event.items() if key != "phase"})
            if client is not None:
                server.send_sync(EVENT, {**event, "node": node_id, "run": execution}, client)

        def install_report(event):
            model_management.throw_exception_if_processing_interrupted()
            report(event)

        report({"phase": "start", "checkpoint": checkpoint, "width": width, "height": height,
                "seed": seed, "steps": steps, "scheduler": scheduler})
        try:
            nodes = _prompt_node_map(cls.hidden.dynprompt)
            slots = {slot for node in nodes.values() for link in (node.get("inputs") or {}).values()
                     for src, slot in [_resolve_preview_source(nodes, link)] if src == str(unique_id)}
            if output_mode not in ("images", "video", "video_stream", "latent_only", "auto") or execution_mode not in ("native", "grouped"):
                raise ValueError("Unknown Tela output or execution mode.")
            latent_slot = "6" in slots
            video_slot = "4" in slots
            image_slot = "2" in slots
            latent_only = (output_mode == "latent_only") or (output_mode == "auto" and latent_slot and not video_slot and not image_slot)
            file_output = (output_mode in ("video", "video_stream")) or (output_mode == "auto" and video_slot)
            grouped = execution_mode == "grouped"
            if isinstance(windows, dict):
                entries = tuple(entry for group in sampling.ordered(windows) for entry in group)
            else:
                entries = tuple(windows or ())
            if not entries:
                raise ValueError("Connect at least one Tela Window.")
            sampler = sampling.sampler_name(native_sampler if sampler is None else sampler)
            if step_cache not in sampling.STEP_CACHE_MODES:
                raise ValueError("Invalid Step Cache mode. Choose off or liteca.")
            if spectral_opt:
                if grouped or len(entries) != 1 or len(sampling.prompt_parts([entries[0][0]])) > 1:
                    raise ValueError(sampling.SPECTRAL_WINDOW_ERROR)
                if controlnet is not None or has_guidance or keyframe_until:
                    raise ValueError("Spectral Tracing requires no ControlNet, no active Guidance/SLG and Keyframe Until 0.")
                if sampler not in sampling.SPECTRAL_SAMPLERS:
                    raise ValueError("Spectral Tracing requires one of: " + ", ".join(sampling.SPECTRAL_SAMPLERS))
                if step_cache == "liteca":
                    raise ValueError("LiteCa Step Cache cannot be combined with Spectral Tracing.")
            if step_cache == "liteca" and controlnet is not None:
                raise ValueError("LiteCa Step Cache cannot be combined with ControlNet.")
            if archive_latents and not (file_output or latent_only):
                raise ValueError("Archive Latents requires Video or Latent output. For Images, connect Video Latent to Save Latent.")
            if ((file_output or latent_only) and image_slot) or (not file_output and video_slot):
                raise ValueError("Choose Images or Video and disconnect the unused output. Both cannot be requested together.")
            if (file_output or latent_only) and "0" in slots and not return_latent:
                raise ValueError("Enable Return Latent for native Video or disconnect Video Latent.")
            if grouped and (not (file_output or latent_only) or return_latent or continuation not in ("independent", "anchor", "overlap_video", "extend")):
                raise ValueError("Grouped requires Video output without Return Latent and a valid continuation mode.")
            if file_output:
                from comfy_api.latest import InputImpl
                if not hasattr(InputImpl, "VideoFromFile"):
                    raise RuntimeError("Update ComfyUI to use VideoFromFile.")
                video_io.check_tools(audio=source_audio is not None or audio_mode != "none")
            elif latent_only and grouped and continuation in ("anchor", "overlap_video"):
                video_io.check_tools(audio=False)
            model = backend.model_path("diffusion_models", checkpoint)
            report_quant = headers.inspect(model)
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
            if attention not in ("auto", "dense", "spark"):
                raise ValueError("Invalid attention setting.")
            if not (0.1 <= video_shift <= 40 and 0.1 <= audio_shift <= 40):
                raise ValueError("Video Shift and Audio Shift must be in [0.1, 40].")
            if audio_mode not in ("generate", "none", "forced"):
                raise ValueError("Choose generate, none, or forced for Audio Mode.")
            if not 1 <= cfg <= 100 or "\x00" in negative_prompt:
                raise ValueError("CFG must be in [1, 100] and Negative Prompt cannot contain NUL bytes.")
            if cfg > 1 and not negative_prompt.strip():
                raise ValueError("CFG above 1.0 requires a non-empty Negative Prompt in Tela Advanced Options.")
            if refiner_residency not in sampling.REFINER_RESIDENCIES:
                raise ValueError("Invalid Refiner Residency. Choose auto or host.")
            if cuda_graph not in sampling.CUDA_GRAPH_MODES:
                raise ValueError("Invalid CUDA Graph mode. Choose off, auto, or on.")
            prefix_noise_aug = sampling.validate_prefix_noise_aug(prefix_noise_aug)
            if guidance_needs_cfg and cfg <= 1:
                raise ValueError("Tela Guidance CFG stages (zero-star, apg, tcfg, norm) require CFG > 1.0 in Tela Advanced Options.")
            if guidance_has_slg and controlnet is not None:
                raise ValueError("Skip-Layer Guidance (--slg) cannot be combined with ControlNet.")
            if report_quant.get("unpruned_adaln") and controlnet is not None:
                raise ValueError("ControlNet requires a pruned H3 checkpoint; unpruned checkpoints are not supported with ControlNet.")
            if not 0 <= keyframe_until <= 1:
                raise ValueError("Keyframe Until must be in [0, 1].")
            if ref_image_size not in ("auto", "match", "max"):
                raise ValueError("Choose auto, match, or max for Ref Image Size.")
            if not 0 <= seed <= 0xFFFFFFFFFFFFFFFF:
                raise ValueError("Seed is outside the unsigned 64-bit range.")
            vram_limit, ram_budget = map(
                sampling.gb_to_mib, (0 if vram_limit_gb is None else vram_limit_gb, ram_budget_gb))
            vram_reserve, ram_reserve = map(sampling.gb_to_mib, (video_vram_reserve_gb, video_ram_reserve_gb))
            text = backend.model_path("text_encoders", text_encoder)
            plato_path = backend.plato_key_path(plato_key) if plato_key and plato_key != NONE else None
            vae = backend.model_path("vae", video_vae)
            if headers.is_video_vae_file(vae) is False:
                raise ValueError(
                    f"Video VAE '{vae.name}' is not a MiniMax H3 Video VAE "
                    "(missing decoder.transformer_blocks.0.attn.to_qkv.weight)."
                )
            sound_model = backend.model_path("vae", audio_vae) if audio_mode != "none" else None
            if sound_model is not None and headers.is_audio_vae_file(sound_model) is False:
                raise ValueError(
                    f"Audio VAE '{sound_model.name}' is not a MiniMax H3 Audio VAE "
                    "(missing dec_in_proj.weight). Select minimax_h3_audio_vae_fp32.safetensors."
                )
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
            if grouped:
                if controlnet is not None or cfg > 1 or keyframe_until or has_guidance:
                    raise ValueError("Grouped requires CFG 1, no ControlNet, no Tela Guidance/SLG, and Keyframe Until 0.")
                if (any(len(e) > 8 and e[8] for e in entries)
                        or not any("||" in text for text in window_prompts)):
                    exact_count = len(entries)
                if len(entries) == 1 and continuation == "overlap_video":
                    raise ValueError("Overlap Video requires explicit Tela Windows for overlap planning.")
            frames = sampling.total_frames_for_windows(len(entries), window_frames, window_overlap, grouped=grouped)
            audio_lock = sampling.parse_audio_lock_window(audio_lock_window, duration_ms=frames * 1000.0 / sampling.FPS)
            if audio_lock is not None and audio_mode != "forced":
                raise ValueError("Audio Lock Window requires Audio Mode set to forced.")
            parts = sampling.prompt_parts(window_prompts, strict=exact_count is not None)
            if grouped and len(entries) == 1 and len(parts) == 1:
                raise ValueError("Grouped requires multiple windows or a multi-part prompt.")
            if grouped and len(entries) > 1 and len(parts) > len(entries):
                raise ValueError("Grouped needs at least one window per prompt segment.")
            if scheduler not in SCHEDULERS:
                raise ValueError("Unknown Scheduler. Choose Tela or one of the listed ComfyUI schedules.")
            custom_sigmas = sigmas is not None
            if sigmas is None and scheduler != "tela":
                sampling.schedule(steps, None)
                flow = model_sampling.ModelSamplingDiscreteFlow()
                flow.set_parameters(shift=video_shift)
                sigmas = samplers.calculate_sigmas(flow, scheduler, steps)
            knots = sampling.schedule(steps, sigmas)
            step_count = len(sigmas) - 1 if sigmas is not None else steps
            if spectral_opt and "@" in spectral_opt:
                if any(int(stage.split("@")[1]) >= step_count for stage in spectral_opt.split(":", 1)[1].split(",")):
                    raise ValueError(f"Spectral schedule steps must be below {step_count}.")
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
                components = sound = None
                if (audio_mode != "none" and use_guide_audio and not external_guide_audio
                        and (audio_mode == "forced" or all_guide_audio or named_audio)):
                    components, sound = backend.guide_sound(video, file_output)
                guides.append(((video, components, None, sound), scope))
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
            dropped_references = {}
            if reference_selection == "mentioned":
                connected_counts = (len(pictures), len(guides), len(audio_refs))
                pictures, guides, audio_refs, parts, mapping = sampling.select_references(
                    parts, manifest, pictures, guides, audio_refs, forced_audio=audio_mode == "forced", native_anchors=True)
                for kind, before, after in (
                    ("image", connected_counts[0], len(pictures)),
                    ("video", connected_counts[1], len(guides)),
                    ("audio", connected_counts[2], len(audio_refs)),
                ):
                    if before > after:
                        dropped_references[kind] = before - after
                if dropped_references:
                    skipped = ", ".join(f"{count} {kind}" for kind, count in dropped_references.items())
                    report({"phase": "warning", "message": (
                        f"Skipped {skipped} connected reference(s) because Reference Selection is 'mentioned' and they were not "
                        "referenced in the prompt (insert them with @ in Tela Window, or switch Reference Selection to 'connected' in Tela Advanced Options)."
                    )})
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
                (backend.prepare_guide(video, components, frames,
                                       backend.audio_tensor(sound) if sound is not None else None, file_output), scope)
                for (video, components, _, sound), scope in guides
            ]
            audio_scopes = [scope for _, _, scope in audio_refs]
            audio_refs = [backend.audio_tensor(sound) for sound, _, _ in audio_refs]
            if audio_mode == "forced":
                guide_tracks = sum(guide[3] is not None for guide, _ in guides)
                if grouped and (guide_tracks or audio_scopes != [None]):
                    raise ValueError("Grouped forced audio requires one global standalone reference audio.")
                if len(audio_refs) + guide_tracks != 1 or (guide_tracks and len(guides) != 1):
                    raise ValueError("Forced Audio Mode needs one reference audio track, or one reference video with an enabled soundtrack.")
            mode = sampling.reference_mode(first_frame is not None or bool(frame_pins), last_frame is not None, bool(pictures),
                                           bool(guides), bool(audio_refs), capability)
            report({
                "phase": "mode", "mode": mode, "capability": capability,
                "controlnet": controlnet is not None, "audio_mode": audio_mode,
                "reference_selection": reference_selection, "dropped_references": dropped_references,
            })
            notes = sampling.reference_limit_notes(pictures, guides, audio_refs, frames / sampling.FPS,
                                                   len(pins) if mode == "Hybrid" else 0)
            if notes:
                report({"phase": "warning", "message": "Outside MiniMax's published Ref2VA reference limits. " + " | ".join(notes)})
            fixed = backend.audio_tensor(source_audio) if source_audio is not None else None
            media_bytes = sum(image.numel() * image.element_size() for image, _, _ in pictures)
            if file_output and "1" in slots and (fixed is not None or audio_mode != "none"):
                # The optional ComfyUI AUDIO tensor spans the global timeline.
                rate = fixed[1] if fixed else 48000
                media_bytes += round(frames * rate / sampling.FPS) * 2 * 4
            audio_lengths = [wave.shape[-1] / rate for wave, rate in audio_refs]
            guide_audio_lengths = []
            media_bytes += sum(wave.numel() * wave.element_size() for wave, _ in audio_refs)
            if fixed is not None:
                media_bytes += fixed[0].numel() * fixed[0].element_size()
            if grouped and continuation == "anchor":
                media_bytes += width * height * 3
            for image in (first, last):
                if image is not None:
                    media_bytes += image.numel() * image.element_size()
            file_guides = []
            for (image, count, _, sound), scope in guides:
                if isinstance(image, backend.FileGuide):
                    file_guides.append((image.shape[1] * image.shape[2] * 3, count, scope))
                else:
                    media_bytes += image.numel() * image.element_size()
                if sound:
                    wave, rate = sound
                    media_bytes += wave.numel() * wave.element_size()
                    guide_audio_lengths.append((wave.shape[-1] / rate, scope))
            target_mp = (width * height) / sampling.MIB
            picture_sizes = [
                (sampling.reference_megapixels(ref_image_size, *image.shape[:2], target_mp), scope)
                for idx, (image, _, scope) in enumerate(pictures)
                if idx not in prompt_only_sheets
            ]
            picture_sizes.extend((0.0, None) for image in (first, last) if image is not None)
            if grouped and continuation == "anchor" and first is None:
                picture_sizes.append((0.0, None))
            guide_sizes = [((image.shape[2], image.shape[1], count), scope)
                           for idx, ((image, count, _, _), scope) in enumerate(guides)
                           if idx not in prompt_only_guides]
            if grouped and continuation == "overlap_video":
                overlap_frames = max(a[1] - b[0] for a, b in zip(windows_layout, windows_layout[1:]))
                guide_sizes.append(((width, height, overlap_frames), None))
                media_bytes += width * height * 3 * overlap_frames
            tracks = list(zip(audio_lengths, audio_scopes)) + guide_audio_lengths
            reference_loads = tuple(
                ([size for size, scope in picture_sizes if scope in (None, index)],
                 [size for size, scope in guide_sizes if scope in (None, index)],
                 [seconds for seconds, scope in tracks if scope in (None, index)])
                for index in range(len(entries) if scoped else 1)
            )
            device = backend.cuda_device()
            report({"phase": "resources"})
            model_management.throw_exception_if_processing_interrupted()
            model_management.free_memory(1e30, model_management.get_torch_device())
            model_management.soft_empty_cache()
            gc.collect()
            engine, resources = runtime.ensure(device, install_report)
            engine_ver = runtime.supported_version(engine.version)
            preview_model = None
            if client is not None and preview_cfg["preview_frames"]:
                if not runtime.version_at_least(engine_ver, (0, 5, 22)):
                    report({"phase": "preview_error", "message": "Native TAEH3 requires Tela 0.5.22 or later."})
                else:
                    try:
                        preview_model = backend.taeh3_path(preview_cfg["taeh3_model"])
                    except (ValueError, OSError) as error:
                        report({"phase": "preview_error", "message": str(error)})
            backend.LOGGER.info(
                "Tela live preview resolved: node=%s display=%s frames=%s model=%s",
                unique_id, node_id, preview_cfg["preview_frames"], preview_model,
            )
            if preview_model:
                # Allow for native RGB and the current and pending JPEG encoder inputs.
                snapshot_bytes = width * height * 3 * min(frames, preview_cfg["preview_frames"])
                media_bytes += 3 * snapshot_bytes
                media_bytes += backend.PreviewEncoder.max_snapshot_bytes * (PREVIEW_HISTORY_LIMIT + 1)
            cli_exe = getattr(engine, "executable", None)
            has_cli_decode = (
                runtime.version_at_least(engine_ver, (0, 6, 1))
                and cli_exe is not None
                and Path(cli_exe).is_file()
            )
            supports_one_shot = runtime.version_at_least(engine_ver, (0, 6, 1))
            if output_mode == "video_stream":
                if not has_cli_decode:
                    raise ValueError("Video Stream mode requires Tela 0.6.1 or later with the official tela CLI executable.")
                if audio_lock is not None:
                    raise ValueError("Video Stream mode does not support partial Audio Lock Window. Use video mode or clear Audio Lock Window.")
                use_stream_decode = True
            elif file_output:
                use_stream_decode = bool(has_cli_decode and audio_lock is None)
            else:
                use_stream_decode = False
            if latent_only and not runtime.version_at_least(engine_ver, (0, 6, 0)):
                raise ValueError("Latent Only mode requires Tela 0.6.0 or later.")
            if latent_only and grouped and continuation in ("anchor", "overlap_video") and not has_cli_decode:
                raise ValueError(f"Grouped {continuation} continuation in Latent Only mode requires Tela 0.6.1+ with the official tela CLI executable.")
            use_latent_bundle = bool(latent_only or use_stream_decode)
            decode_mode = "off" if latent_only else ("stream" if use_stream_decode else "memory")

            work = sampling.Workload(
                width, height, frames, media_bytes=media_bytes,
                model_buffer_bytes=sampling.MIB * 1024 + min(sampling.MIB * 2048, text.stat().st_size // 12),
                reference_loads=reference_loads, with_audio=audio_mode != "none",
                file_output=file_output or latent_only, return_latent=return_latent,
                guide_rgb_sizes=tuple(file_guides), decode_mode=decode_mode,
            )
            if ram_budget and not runtime.version_at_least(engine_ver, (0, 5, 9)):
                raise ValueError("RAM Budget requires Tela 0.5.9 or later.")
            if sampler == "res_2s" and not runtime.version_at_least(engine_ver, (0, 5, 19)):
                raise ValueError("res_2s sampler requires Tela 0.5.19 or later.")
            if not swiglu_quant and not runtime.version_at_least(engine_ver, (0, 5, 19)):
                raise ValueError("Disabling SwiGLU Quant requires Tela 0.5.19 or later.")
            if audio_lock is not None and not runtime.version_at_least(engine_ver, (0, 5, 19)):
                raise ValueError("Audio Lock Window requires Tela 0.5.19 or later.")
            if plato_path is not None and not runtime.version_at_least(engine_ver, (0, 5, 19)):
                raise ValueError("Plato Key requires Tela 0.5.19 or later.")
            if active_dials and not runtime.version_at_least(engine_ver, (0, 5, 20)):
                raise ValueError("Dials require Tela 0.5.20 or later.")
            if controlnet is not None and not runtime.version_at_least(engine_ver, (0, 5, 20)):
                raise ValueError("ControlNet requires Tela 0.5.20 or later.")
            if not spark_reblock_reuse and not runtime.version_at_least(engine_ver, (0, 5, 20)):
                raise ValueError("Disabling Spark Reblock Reuse requires Tela 0.5.20 or later.")
            if prompt_refs_opt and not runtime.version_at_least(engine_ver, (0, 5, 20)):
                raise ValueError("Prompt-Only Refs requires Tela 0.5.20 or later.")
            if report_quant.get("unpruned_adaln") and not runtime.version_at_least(engine_ver, (0, 5, 21)):
                raise ValueError("Unpruned Comfy-Org H3 checkpoints require Tela 0.5.21 or later (or use a pruned checkpoint).")
            if report_quant.get("uses_quantization_metadata") and not runtime.version_at_least(engine_ver, (0, 6, 0)):
                raise ValueError("Checkpoints using _quantization_metadata without .comfy_quant tensors require Tela 0.6.0 or later.")
            spectral_wire = sampling.spectral_option_for_engine(spectral_opt, engine_ver)
            if step_cache == "liteca" and not runtime.version_at_least(engine_ver, (0, 5, 24)):
                raise ValueError("LiteCa Step Cache requires Tela 0.5.24 or later.")
            if has_guidance and not runtime.version_at_least(engine_ver, (0, 5, 21)):
                raise ValueError("Tela Guidance (--guidance / --slg) requires Tela 0.5.21 or later.")
            if refiner_residency == "host" and not runtime.version_at_least(engine_ver, (0, 5, 21)):
                raise ValueError("Host Refiner Residency requires Tela 0.5.21 or later.")
            if cuda_graph != "off" and not runtime.version_at_least(engine_ver, (0, 5, 21)):
                raise ValueError("CUDA Graph requires Tela 0.5.21 or later.")
            if grouped and continuation == "extend" and not runtime.version_at_least(engine_ver, (0, 5, 21)):
                raise ValueError("Extend group continuation requires Tela 0.5.21 or later.")
            if prefix_noise_aug > 0 and not runtime.version_at_least(engine_ver, (0, 6, 0)):
                raise ValueError("Prefix Noise Aug requires Tela 0.6.0 or later.")
            total = resources.get("vram_total_mib", resources["vram_mib"])
            vram_limit, vram_reserve = sampling.clamp_vram(total, vram_limit, vram_reserve)
            report({"phase": "vram", "total": total, "limit": vram_limit, "reserve": vram_reserve})
            native_hybrid = runtime.version_at_least(engine_ver, (0, 5, 12)) and resources["has_image_tools"]
            if mode == "FL2VA" and not resources["has_image_tools"]:
                raise RuntimeError("Tela's native first/last-frame decoder needs ffmpeg and ffprobe (on PATH or via TELA_FFMPEG/TELA_FFPROBE).")
            if controlnet is not None and not resources["has_image_tools"]:
                raise RuntimeError("Tela ControlNet media decoding needs ffmpeg and ffprobe (on PATH or via TELA_FFMPEG/TELA_FFPROBE).")
            ram_mib = min(resources["ram_mib"], system_memory.virtual_memory_available() // sampling.MIB)
            ram_reserve = max(ram_reserve, sampling.host_reserve_mib(resources.get("ram_total_mib", 0)))
            window_policy = "auto" if len(entries) == 1 and len(parts) > 1 else "single" if window_frames >= frames else "manual"
            budgets = dict(manual_frames=window_frames, overlap=window_overlap, blend=window_blend,
                           vram_limit=vram_limit, ram_limit=ram_budget, vram_reserve=vram_reserve, ram_reserve=ram_reserve)
            available = (resources["vram_mib"], ram_mib)
            use_latent_extend = grouped and continuation == "extend" and runtime.version_at_least(engine_ver, (0, 6, 0))
            if grouped:
                if continuation == "anchor" and not resources["has_image_tools"]:
                    raise RuntimeError("Group anchors require Tela image tools.")
                if continuation == "extend" and not use_latent_extend and not resources["has_image_tools"]:
                    raise RuntimeError("Extend continuation requires ffmpeg and ffprobe.")
                if window_policy == "auto":
                    grid = sampling.plan_windows(work, len(parts), available, fit_one_window=True, **budgets)
                    windows_layout = grid.windows
                    budgets["manual_frames"] = grid.window_frames
                groups = sampling.plan_groups(work, windows_layout, available, group_size=group_size, **budgets)
                expanded_parts = [parts[min(i, len(parts) - 1)] for i in range(len(windows_layout))]
                media_groups = [
                    sampling.group_media(g, frames, expanded_parts, pictures, guides, audio_refs, audio_scopes,
                                         first, last, frame_pins, prompt_only_sheets, prompt_only_guides,
                                         audio_mode, audio_lock, capability, continuation)
                    for g in groups
                ]
                if any(m.mode == "FL2VA" for m in media_groups) and not resources["has_image_tools"]:
                    raise RuntimeError("Grouped first/last frames require ffmpeg and ffprobe.")
                if continuation == "anchor" and any(m.mode == "Hybrid" for m in media_groups[1:]) and not native_hybrid:
                    raise ValueError("Anchored groups with references require Tela 0.5.12+ and image tools.")
                plan = groups[0].plan
                if len(groups) > 1:
                    if continuation == "extend":
                        if fixed is None and audio_mode == "generate" and not all(sampling.extend_audio_aligned(g.skip) for g in groups[1:]):
                            report({"phase": "warning", "message": (
                                "Extend continuation locks overlap video frames natively via --extend. "
                                "Current overlap is not on the 39+51k grid (e.g. 39, 90), so audio is not locked across group boundaries; "
                                "set Window Overlap to 39 for video+audio extend locking."
                            )})
                    else:
                        report({"phase": "warning", "message": f"Experimental {continuation} continuation across "
                                f"{len(groups)} renders. Motion and generated audio may change at cuts."})
            else:
                plan = sampling.plan_windows(work, len(parts), available, policy=window_policy,
                                             exact_count=exact_count, **budgets)
                groups = [sampling.RenderGroup(0, 0, 0, plan)]
            # ControlNet rejects explicit window options even for a single window.
            window_options = [] if controlnet is not None else sampling.render_window_options(plan, spectral_wire)
            effective_step_cache = step_cache
            if step_cache == "liteca":
                liteca_reasons = sampling.liteca_bypass_reasons(
                    step_count=step_count, sampler=sampler, has_slg=guidance_has_slg,
                    keyframe_until=keyframe_until, has_audio_lock=audio_lock is not None,
                    multi_window=grouped or len(plan.windows) > 1,
                )
                if liteca_reasons:
                    report({"phase": "warning", "message": "LiteCa Step Cache bypassed: " + "; ".join(liteca_reasons) + "."})
                    effective_step_cache = "off"
            if len(plan.windows) > 1 or grouped:
                if sampler in sampling.HISTORY_SAMPLERS and plan.blend != "pin":
                    raise ValueError(f"{sampler} requires one window or pin blend for multi-window renders.")
                if cfg > 1:
                    raise ValueError("CFG above 1 requires one sampling window.")
                if has_guidance:
                    raise ValueError("Tela Guidance (--guidance / --slg) requires one sampling window.")
                if controlnet is not None:
                    raise ValueError("ControlNet requires one sampling window.")
                if keyframe_until and (first is not None or last is not None or frame_pins):
                    raise ValueError("Keyframe Until above 0 requires one sampling window when keyframes are active.")
            if step_count <= 4 and (len(plan.windows) > 1 or (grouped and any(len(g.plan.windows) > 1 for g in groups))) and spark_reblock_reuse and attention != "dense":
                report({"phase": "warning", "message": (
                    "Few-step (<= 4) multi-window renders with Spark Reblock Reuse enabled may lose the subject in later windows. "
                    "Disable Spark Reblock Reuse in Tela Advanced Options."
                )})
            plan_view = plan.display(len(parts))
            temp = Path(folder_paths.get_temp_directory()).resolve()
            temp.mkdir(parents=True, exist_ok=True)
            resume_root = None
            if grouped and resume_groups:
                system_dir = (folder_paths.get_system_user_directory("tela")
                              if hasattr(folder_paths, "get_system_user_directory")
                              else Path(folder_paths.get_user_directory()) / "__tela")
                resume_root = Path(system_dir).resolve() / "jobs"
                resume_root.mkdir(parents=True, exist_ok=True)
            if grouped:
                peak = max(groups, key=lambda g: g.plan.ram_mib).plan
                gpu_peak = max(groups, key=lambda g: g.plan.gpu_mib).plan
                plan_view.update(ram_mib=peak.ram_mib, stages_mib=peak.stages_mib,
                                 decode_rgb_mib=max(g.plan.decode_rgb_mib for g in groups),
                                 gpu_mib=gpu_peak.gpu_mib, gpu_stages_mib=gpu_peak.gpu_stages_mib)
                plan_view.update(input_frames=frames, windows=[
                    {"start": a, "end": b, "overlap": windows_layout[i - 1][1] - a if i else 0, "prompt": min(i + 1, len(parts))}
                    for i, (a, b) in enumerate(windows_layout)])
            # Reserve for intermediate and final files, PCM and optional latent.
            disk = media_bytes + max(sum(size * min(count, g.plan.input_frames) for size, count, scope in file_guides
                                         if scope is None or g.offset <= scope < g.offset + len(g.plan.windows))
                                     for g in groups)
            requirements = []
            archive_dir = None
            bundle_root = None
            if use_latent_bundle:
                bundle_root = Path(folder_paths.get_output_directory()).resolve() / "tela_latents"
                latent_sizes = [(sampling.latent_length(g.plan.input_frames) * (width // 16) * (height // 16) * 24 * 4
                                 + g.plan.input_frames * 1024 + 65536) for g in groups]
                video_disk = (
                    video_io.disk_estimate(frames, len(groups), width, height, fixed[1] if fixed else 48000,
                                           anchor=grouped and continuation == "anchor")
                    if file_output else 0
                )
                disk += video_disk
                requirements.append(("latent archive", bundle_root.parent, sum(latent_sizes) + video_disk // 2))
                if grouped and continuation == "extend" and use_latent_extend:
                    overlap_bytes = sum(
                        sampling.latent_length(g.skip) * (width // 16) * (height // 16) * 24 * 4
                        + g.skip * 1024 + 65536
                        for g in groups if g.skip
                    )
                    requirements.append(("overlap references", bundle_root.parent, overlap_bytes))
                if file_output:
                    saves = sum(n.get("class_type") == "SaveVideo" and
                                _resolve_preview_source(nodes, n.get("inputs", {}).get("video")) == (str(unique_id), "4")
                                for n in nodes.values())
                    if saves:
                        requirements.append(("Save Video", folder_paths.get_output_directory(), saves * video_disk // 2))
                cache = Path(os.getenv("TELA_CACHE") or Path.home() / ".cache" / "tela")
                spill = Path(os.getenv("TELA_SPILL_DIR") or cache / "spill")
                if not spill.is_absolute():
                    spill = engine.root / spill
                requirements.append(("weight spill", spill, 0))
            elif file_output:
                video_disk = video_io.disk_estimate(frames, len(groups), width, height, fixed[1] if fixed else 48000,
                                                   anchor=grouped and continuation == "anchor")
                disk += video_disk
                if archive_latents:
                    archive_dir = Path(folder_paths.get_output_directory()).resolve() / "tela_latents" / execution
                    # The recovery store and the published archive coexist until the final rename.
                    latent_sizes = [(sampling.latent_length(g.plan.input_frames) * (width // 16) * (height // 16) * 24 * 4
                                     + g.plan.input_frames * 1024 + 65536) for g in groups]
                    requirements.append(("latent store", resume_root or temp, sum(latent_sizes)))
                    requirements.append(("latent archive", archive_dir.parent, sum(latent_sizes) + video_disk // 2))
                    if resume_root and resume_root.stat().st_dev != temp.stat().st_dev:
                        disk += max(latent_sizes)
                if grouped and continuation in ("overlap_video", "extend"):
                    if use_latent_extend:
                        overlap_bytes = sum(
                            sampling.latent_length(g.skip) * (width // 16) * (height // 16) * 24 * 4
                            + g.skip * 1024 + 65536
                            for g in groups if g.skip
                        )
                    else:
                        overlap_bytes = width * height * 3 * sum(g.skip for g in groups)
                    requirements.append(("overlap references", resume_root or temp, overlap_bytes))
                if resume_root:
                    requirements.append(("resume", resume_root, video_disk // 2))
                    if temp.stat().st_dev == resume_root.stat().st_dev:
                        disk -= video_disk // 2
                saves = sum(n.get("class_type") == "SaveVideo" and
                            _resolve_preview_source(nodes, n.get("inputs", {}).get("video")) == (str(unique_id), "4")
                            for n in nodes.values())
                if saves:
                    requirements.append(("Save Video", folder_paths.get_output_directory(), saves * video_disk // 2))
                # Tela decides how many weight layers spill at runtime. Report
                # potential contention without requiring a full extra checkpoint.
                cache = Path(os.getenv("TELA_CACHE") or Path.home() / ".cache" / "tela")
                spill = Path(os.getenv("TELA_SPILL_DIR") or cache / "spill")
                if not spill.is_absolute():
                    spill = engine.root / spill
                requirements.append(("weight spill", spill, 0))
            else:
                disk += width * height * frames * 3
            if not (file_output or latent_only) or return_latent:
                disk += sampling.latent_length(frames) * (width // 16) * (height // 16) * 24 * 4
            requirements.append(("temporary files", temp, disk))
            volumes = video_io.check_volumes(requirements)
            if (file_output or use_latent_bundle) and any("weight spill" in v["labels"] and v["free"] - v["needed"] < model.stat().st_size
                                                          for v in volumes):
                report({"phase": "warning", "message": "Space left for NVMe spill is below the checkpoint size. "
                        "Actual weight spill depends on native residency. Check TELA_SPILL_DIR."})
            plan_output_label = "latent_only" if latent_only else ("video_stream" if use_stream_decode else ("video" if file_output else "images"))
            plan_view.update(groups=len(groups), output=plan_output_label,
                             disk_mib=sum(v["needed"] for v in volumes) // sampling.MIB, volumes=volumes)
            total_steps = sum(len(g.plan.windows) for g in groups) * step_count
            report({"phase": "plan", "plan": plan_view, "engine": resources["version"], "gpu": resources.get("gpu"),
                    "width": width, "height": height, "frames": frames, "sampler": sampler,
                    "scheduler": scheduler, "step_count": step_count, "total_steps": total_steps,
                    "seed": seed, "spectral": spectral_wire, "step_cache": effective_step_cache})

            def backfill_step_timings(offset, step_ms):
                if not step_ms:
                    return
                clean = [round(float(ms), 3) for ms in step_ms
                         if isinstance(ms, (int, float)) and not isinstance(ms, bool) and math.isfinite(ms) and ms >= 0]
                if not clean:
                    return
                for idx, ms in enumerate(clean):
                    pos = offset + idx
                    if pos < len(history):
                        history[pos]["ms"] = ms
                        history[pos].pop("estimated", None)
                report({"phase": "step_timings", "offset": offset, "step_ms": clean, "total_steps": total_steps})
            with tempfile.TemporaryDirectory(prefix="comfy-tela-", dir=temp) as job_dir:
                directory = Path(job_dir)
                refs, guide_files, audio_files, extras = [], [], [], []
                media_sig_digest = None
                if resume_root or use_latent_bundle:
                    media_sig_digest = backend.media_digest(
                        pictures, guides, audio_refs, audio_scopes, first, last,
                        frame_pins, ref_image_size, prompt_refs_opt, fixed,
                        controlnet["media"] if controlnet is not None else None,
                    )
                if not grouped:
                    refs, guide_files, audio_files, extras = backend.write_media(
                        directory, frames, mode, pictures, guides, audio_refs, first, last,
                        ref_image_size=ref_image_size, target_megapixels=target_mp,
                        frame_pins=frame_pins, native_hybrid=native_hybrid,
                    )
                    if not resume_root:
                        pictures = []
                        guides = []
                        audio_refs = []
                        first = last = None
                        gc.collect()
                options = [
                    f"checkpoint={model.resolve()}", f"text-encoder={text.resolve()}", f"video-vae={vae.resolve()}",
                    f"video-vae-decode={vae.resolve()}",
                    f"tokenizer={engine.root / 'assets' / 'qwen2-tokenizer'}", f"device={device}",
                    f"sampler={sampler}", knots, f"shift={video_shift:g}/{audio_shift:g}", "lora=none",
                    *(f"lora={path}:{strength:g}" + (":branch" if mode == "branch" else "") for path, strength, mode in active_loras),
                    f"audio=forced:{audio_lock}" if audio_lock else f"audio={audio_mode}",
                    f"vram-budget={plan.vram_cap_mib}mb", *window_options,
                    f"guide-megapixels={sampling.GUIDE_MEGAPIXELS:g}",
                    f"preview={preview_model}" if preview_model else "preview=off", *extras,
                ]
                if sound_model is not None:
                    options.append(f"audio-vae={sound_model.resolve()}")
                if plato_path is not None:
                    options.append(f"plato-key={plato_path.resolve()}")
                if not swiglu_quant:
                    options.append("swiglu-quant=off")
                if not spark_reblock_reuse:
                    options.append("spark-reblock-reuse=off")
                if refiner_residency == "host":
                    options.append("refiner-residency=host")
                if cuda_graph != "off":
                    options.append(f"cuda-graph={cuda_graph}")
                if effective_step_cache != "off":
                    options.append(f"step-cache={effective_step_cache}")
                if prefix_noise_aug > 0:
                    options.append(f"prefix-noise-aug={prefix_noise_aug:g}")
                if guidance_opt:
                    options.append(f"guidance={guidance_opt}")
                if slg_opt:
                    options.append(f"slg={slg_opt}")
                if prompt_refs_opt and not grouped:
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
                    options.append(f"ram-budget={plan.host_cap_mib}mb")
                if keyframe_until:
                    options.append(f"keyframe-until={keyframe_until:g}")
                if attention != "auto":
                    options.append("spark=on" if attention == "spark" else "spark=off")
                job = {
                    "library": str(engine.library), "device": device, "options": options, "width": width, "height": height, "frames": frames,
                    "seed": seed, "sampler": sampler, "prompt": sampling.render_prompt(parts), "pictures": refs, "guides": guide_files,
                    "cfg": cfg, "negative_prompt": negative_prompt if cfg > 1 else "",
                    "audio_refs": audio_files, "preview_frames": preview_cfg["preview_frames"] if preview_model else 0,
                    "preview_window_frames": plan.window_frames,
                    "one_shot": supports_one_shot, "audio_mode": audio_mode,
                }
                preview_options = dict(preview_max_resolution=preview_cfg["max_resolution"],
                                       preview_jpeg_quality=preview_cfg["jpeg_quality"])
                video = None
                tela_latent_handle = None
                if not file_output and not use_latent_bundle:
                    result = backend.run_worker(directory, engine, job, plan, report, **preview_options)
                    backfill_step_timings(0, result.get("step_ms"))
                    outputs = backend.outputs(directory, result, frames, fixed, audio_mode=audio_mode)
                else:
                    job["return_latent"] = return_latent
                    job["archive_info"] = dict(
                        engine=engine.version, checkpoint=model.name, video_vae=vae.name,
                        audio_vae=sound_model.name if sound_model is not None else "",
                        audio_mode=audio_mode, audio_lock_window=audio_lock or "",
                        window_frames=plan.window_frames, overlap=plan.overlap,
                        blend=plan.blend, steps=len(sigmas) - 1 if sigmas is not None else steps,
                        fixed_soundtrack=fixed is not None,
                    )
                    if archive_dir:
                        job["archive_latents"] = True
                    target = temp / f"tela-{execution}.mp4"
                    signature = None
                    if resume_root or use_latent_bundle:
                        paths = [model, text, vae, sound_model, plato_path, engine.library,
                                 *(p for p, *_ in active_loras), *(p for p, *_ in active_dials)]
                        if controlnet is not None:
                            paths.append(Path(controlnet["path"]))
                        # Free VRAM and preview clients vary between retries. Only
                        # render inputs and the actual group grid identify a job.
                        identity = {
                            k: v for k, v in job.items()
                            if k not in ("options", "preview_frames", "preview_window_frames",
                                         "pictures", "guides", "audio_refs", "archive_info",
                                         "return_latent", "archive_latents", "one_shot")
                        }
                        identity["options"] = ["preview=off" if opt.startswith("preview=") else opt
                                               for opt in options if not opt.startswith((
                                                   "vram-budget=", "ram-budget=", "first-frame=", "last-frame=",
                                                   "control=", "one-shot=", "oneshot=", "decode=",
                                               ))]
                        signature = {
                            "version": 3 if use_latent_bundle else 2,
                            "engine": engine.version,
                            "execution_mode": execution_mode,
                            "continuation": continuation if grouped else "independent",
                            "media": media_sig_digest,
                            "models": [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths if p],
                            "render": identity, "prompts": parts,
                            "grid": [(g.offset, g.start, g.skip, g.plan.input_frames) for g in groups],
                        }
                    step_base = 0

                    def render_group(index, workdir, settings, prompts):
                        nonlocal step_base
                        group = groups[index]
                        if index:
                            current = runtime.doctor(engine, device)
                            free_ram = min(current["ram_mib"], system_memory.virtual_memory_available() // sampling.MIB)
                            if (current["vram_mib"] - vram_reserve < group.plan.gpu_mib
                                    or free_ram - ram_reserve < group.plan.ram_mib):
                                raise RuntimeError(f"Resources dropped below the preflight estimate before group {index + 1}.")
                            cap = min(group.plan.vram_cap_mib, current["vram_mib"] - vram_reserve)
                            host_cap = min(group.plan.host_cap_mib, free_ram - ram_reserve)
                            caps = {"vram-budget": f"vram-budget={cap}mb", "ram-budget": f"ram-budget={host_cap}mb"}
                            settings["options"] = [caps.get(opt.partition("=")[0], opt) for opt in settings["options"]]
                        report({"phase": "group", "group": index + 1, "groups": len(groups)})
                        if grouped:
                            local = media_groups[index]
                            group_guides, group_audio = backend.group_inputs(local, group, frames)
                            images, clips, sounds, extra = backend.write_media(
                                workdir, group.plan.input_frames, local.mode, local.pictures, group_guides,
                                group_audio, local.first, local.last, ref_image_size=ref_image_size,
                                target_megapixels=target_mp, frame_pins=local.pins, native_hybrid=native_hybrid)
                            if "overlap_file" in settings:
                                clips.append({"file": settings.pop("overlap_file"), "audio": None, "window_mask": 1})
                            if "extend_option" in settings:
                                extra.append(settings.pop("extend_option"))
                            if local.prompt_refs:
                                extra.append(f"prompt-refs={local.prompt_refs}")
                            opts = [f"audio={local.audio_mode}" if opt.startswith("audio=") else opt
                                    for opt in settings["options"]]
                            settings.update(pictures=images, guides=clips, audio_refs=sounds, options=opts + extra)
                            prompts = local.prompts
                        settings["prompt"] = sampling.render_prompt(prompts)
                        settings["preview_window_frames"] = group.plan.window_frames

                        def progress(event):
                            # Worker preview filenames use the original local step number.
                            event = dict(event)
                            if "completed" in event:
                                event["completed"] += step_base
                            if event.get("window"):
                                event["window"] += group.offset
                                event["windows"] = len(plan_view["windows"])
                            elif (len(plan_view["windows"]) > 1 and not event.get("joint")
                                  and event.get("phase") in ("step", "preview")):
                                event["window"] = group.offset + 1
                                event["windows"] = len(plan_view["windows"])
                            report(event)

                        done = backend.run_group(workdir, engine, settings, group.plan, progress,
                                                 retry=grouped and retry_group_oom, reserve=(vram_reserve, ram_reserve),
                                                 **preview_options)
                        backfill_step_timings(step_base, done.get("step_ms"))
                        step_base += done["completed"]
                        if return_latent and not settings.get("decode_off"):
                            (workdir / "latent.npy").replace(directory / "latent.npy")
                        gc.collect()
                        return done

                    track = None
                    if fixed is not None:
                        wave, rate = fixed
                        track = wave[0, :, :round(frames * rate / sampling.FPS)].detach().float().cpu().T.numpy(), rate

                    if use_latent_bundle:
                        sig_hash = video_io.signature_digest(signature)
                        bundle_dir = video_io.bundle_directory(bundle_root, sig_hash)

                        def decode_bridge(latent_file, out_clip):
                            bridge_dir = directory / f"bridge-decode-{uuid4().hex[:8]}"
                            bridge_dir.mkdir(parents=True, exist_ok=True)
                            backend.run_cli_decode(
                                bridge_dir, engine, [str(latent_file)], out_clip,
                                device=device, video_vae=vae, audio_vae=None,
                                vram_cap_mib=plan.vram_cap_mib,
                                ram_cap_mib=plan.host_cap_mib if ram_budget else 0,
                            )

                        result, bundle_source = video_io.sample_latent_bundle(
                            groups, job, parts, directory, bundle_dir, sig_hash, render_group,
                            model_management.throw_exception_if_processing_interrupted,
                            continuation=continuation if grouped else "independent",
                            fixed_audio=track, reuse_cached=bool(reuse_cached_latent),
                            extend_audio_lock=track is None and audio_mode == "generate",
                            extend_latent=use_latent_extend,
                            decode_group_fn=decode_bridge if (grouped and continuation in ("anchor", "overlap_video")) else None,
                        )
                        output_root = Path(folder_paths.get_output_directory()).resolve()
                        manifest_rel = os.path.relpath(bundle_source["manifest_path"], output_root).replace("\\", "/")
                        result["latent_archive"] = manifest_rel
                        result["stream_decode"] = use_stream_decode
                        tela_latent_handle = {
                            "_kind": "tela_latent",
                            "manifest_path": str(bundle_source["manifest_path"]),
                            "bundle_dir": str(bundle_source["directory"]),
                            "signature_hash": sig_hash,
                            "width": width,
                            "height": height,
                            "frames": frames,
                            "video_vae_path": str(vae.resolve()),
                            "audio_vae_path": str(sound_model.resolve()) if sound_model is not None else "",
                            "video_vae": vae.name,
                            "audio_vae": sound_model.name if sound_model is not None else "",
                            "audio_mode": audio_mode,
                            "fixed_soundtrack": fixed is not None,
                            "cache_hit": bool(result.get("cache_hit")),
                        }
                        latent_out = (
                            backend.load_comfy_latent(bundle_source["groups"][0]["file"])
                            if return_latent else None
                        )
                        audio_out = None
                        if file_output:
                            video, audio_out, _, decode_info = backend.decode_latent_bundle(
                                directory, engine, bundle_source, target,
                                device=device, video_vae=vae, audio_vae=sound_model,
                                vram_cap_mib=plan.vram_cap_mib,
                                ram_cap_mib=plan.host_cap_mib if ram_budget else 0,
                                return_audio="1" in slots, return_images=False,
                                save_base_video=True, report=report,
                            )
                            result.update(decode_info)
                        outputs = (latent_out, audio_out, None)
                    else:
                        result, audio_info = video_io.render_groups(
                            groups, job, parts, directory, target, render_group,
                            model_management.throw_exception_if_processing_interrupted, resume_root=resume_root,
                            signature=signature, generated_audio=track is None and audio_mode != "none",
                            fixed_audio=track, continuation=continuation if grouped else "independent",
                            archive_dir=archive_dir, extend_audio_lock=track is None and audio_mode == "generate",
                            extend_latent=use_latent_extend)
                        if archive_dir:
                            result["latent_archive"] = f"tela_latents/{execution}/manifest.json"
                            tela_latent_handle = {
                                "_kind": "tela_latent",
                                "manifest_path": str(archive_dir / "manifest.json"),
                                "bundle_dir": str(archive_dir),
                                "width": width,
                                "height": height,
                                "frames": frames,
                                "video_vae_path": str(vae.resolve()),
                                "audio_vae_path": str(sound_model.resolve()) if sound_model is not None else "",
                                "video_vae": vae.name,
                                "audio_vae": sound_model.name if sound_model is not None else "",
                                "audio_mode": audio_mode,
                                "fixed_soundtrack": fixed is not None,
                                "cache_hit": False,
                            }
                        outputs, video = backend.file_outputs(directory, target, audio_info,
                                                              return_audio="1" in slots, return_latent=return_latent)
            summary = {**result, "run": execution, "checkpoint": model.name, "gpu": resources.get("gpu"),
                       "width": width, "height": height, "frames": frames, "seed": seed, "sampler": sampler,
                       "scheduler": scheduler, "step_count": step_count, "total_steps": total_steps,
                       "spectral": spectral_wire, "step_cache": effective_step_cache,
                       "prefix_noise_aug": prefix_noise_aug,
                       "mode": mode, "capability": capability, "unpruned_adaln": bool(report_quant.get("unpruned_adaln")),
                       "controlnet": controlnet is not None, "guidance": guidance_opt, "slg": slg_opt,
                       "audio_mode": audio_mode, "reference_selection": reference_selection,
                       "dropped_references": dropped_references, "plan": plan_view,
                       "steps": history, "engine": resources["version"], "window_references": window_references,
                       "warnings": warnings}
            report({key: value for key, value in summary.items() if key not in ("steps", "plan", "warnings")})
            preview = {"mode": mode, "run": execution, "steps": history, "history": preview_history,
                       "base_windows": preview_base_windows, "plan_windows": plan_view["windows"],
                       "config": preview_cfg, "error": preview_error, "warning": preview_warning}
            return io.NodeOutput(*outputs, preview, video, summary, tela_latent_handle, ui={"tela": [summary]})
        except model_management.InterruptProcessingException:
            report({"phase": "cancelled"})
            raise
        except Exception as error:
            report({"phase": "error", "message": str(error)})
            raise


_install_task = None
_upload_active = False


def _local_engine_access(request):
    # A browser-supplied executable path is trusted only on the local desktop.
    if request.remote not in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or request.headers.get("Forwarded") or request.headers.get("X-Forwarded-For"):
        return False
    host = request.host.lower()
    if urlsplit("//" + host).hostname not in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        return False
    origin = request.headers.get("Origin")
    return not origin or origin.lower() in (f"http://{host}", f"https://{host}")


def _allow_upload(request):
    # Uploaded archives are verified against official SHA-256 digests in runtime.install_archive().
    return os.environ.get("TELA_ALLOW_ENGINE_UPLOAD") != "0"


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

    @routes.get(PREFIX + "/engine/versions")
    async def engine_versions(request):
        try:
            refresh = request.query.get("refresh") == "1"
            variant = request.query.get("variant") or None
            return web.json_response(await asyncio.to_thread(runtime.engine_versions, refresh, variant))
        except (ValueError, RuntimeError, OSError) as error:
            return web.json_response({"message": str(error)}, status=400)

    @routes.get(PREFIX + "/engine")
    async def engine_status(request):
        status = runtime.install_status()
        if status["phase"] in ("download", "extract", "verify", "upload"):
            return web.json_response(status)
        if _install_task is not None and not _install_task.done():
            return web.json_response({"phase": "prepare", "message": "Checking engine and CUDA…"})
        if request.query.get("progress") == "1" and _install_task is not None:
            if error := _install_task.result():
                return web.json_response({"phase": "error", "message": error, "paused": runtime.pending_download()}, status=400)
        try:
            cuda = await asyncio.to_thread(runtime.cuda_info)
        except (ValueError, RuntimeError, OSError) as error:
            cuda = {"variant": "cu128", "detected_variant": "cu128", "source": "error", "locked": False,
                    "driver_cuda": None, "driver_version": None, "supported": list(runtime.VALID_CUDA_VARIANTS),
                    "warning": str(error)}
        meta = {"custom_path": runtime.get_custom_executable(), "install_dir": str(runtime.INSTALL_DIR),
                "installed": runtime.installed_versions(), "installed_variants": runtime.installed_variants(),
                "locked": bool(os.environ.get("TELA_EXECUTABLE")),
                "downloads": os.environ.get("TELA_AUTO_DOWNLOAD") != "0", "target_version": runtime.VERSION,
                "cuda": cuda, "paused": runtime.pending_download(),
                "allow_upload": _allow_upload(request), "allow_local": _local_engine_access(request)}
        try:
            engine = await asyncio.to_thread(runtime.discover)
            meta.update(version=engine.version, executable=str(engine.executable))
            device = await asyncio.to_thread(backend.cuda_device)
            info = await asyncio.to_thread(runtime.doctor, engine, device)
            payload = {"phase": "ready", **meta, **info}
        except runtime.RuntimeMissing as error:
            payload = {"phase": "missing", "message": str(error), **meta}
        except (ValueError, RuntimeError, OSError) as error:
            payload = {"phase": "error", "message": str(error), **meta}
        if request.query.get("progress") == "1" and status["phase"] == "paused":
            payload["paused_state"] = True
            payload["paused"] = {
                "version": status.get("version", ""),
                "asset": status.get("asset", ""),
                "variant": status.get("variant", ""),
                "bytes": int(status.get("bytes") or 0),
                "total": int(status.get("total") or 0),
            }
            if status.get("message"):
                payload["pause_message"] = status["message"]
        return web.json_response(payload)

    @routes.post(PREFIX + "/engine/pause")
    async def engine_pause(request):
        try:
            return web.json_response(await asyncio.to_thread(runtime.pause_download))
        except RuntimeError as error:
            return web.json_response({"message": str(error)}, status=409)

    @routes.post(PREFIX + "/engine/cancel")
    async def engine_cancel(request):
        try:
            raw = await request.text()
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")
            result = await asyncio.to_thread(runtime.cancel_download, data.get("version"), data.get("asset"))
            if result.get("phase") == "cancelling":
                return web.json_response(result, status=202)
            return await engine_status(request)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            return web.json_response({"message": str(error)}, status=400)

    @routes.post(PREFIX + "/engine/browse")
    async def engine_browse(request):
        if not _local_engine_access(request) or request.content_type != "application/json":
            return web.json_response({"message": "Browse on the ComfyUI desktop only."}, status=403)
        try:
            return web.json_response({"path": await asyncio.to_thread(runtime.choose_local)})
        except (OSError, RuntimeError) as error:
            return web.json_response({"message": str(error)}, status=400)

    @routes.post(PREFIX + "/engine/upload")
    async def engine_upload(request):
        global _upload_active
        if not _allow_upload(request) or os.environ.get("TELA_EXECUTABLE"):
            return web.json_response({"message": "Engine uploads are disabled or the engine is locked."}, status=403)
        if _upload_active or (_install_task is not None and not _install_task.done()):
            return web.json_response({"message": "Another engine operation is in progress."}, status=409)
        _upload_active = True
        try:
            total = int(request.headers.get("Content-Length", "0") or 0)
            reader = await request.multipart()
            field = await reader.next()
            if field is None or not field.filename:
                raise ValueError("Select a Tela .zip or .tar.gz archive to upload.")
            name = Path(field.filename).name
            if not runtime._is_archive(Path(name)):
                raise ValueError("Only .zip, .tar.gz, or .tgz archives can be uploaded. Configure extracted engines with TELA_EXECUTABLE.")
            runtime.INSTALL_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".upload-", dir=runtime.INSTALL_DIR) as temp:
                archive = Path(temp) / ("package.zip" if name.lower().endswith(".zip") else "package.tar.gz")
                written = 0
                runtime.set_upload_status("upload", bytes=0, total=total, filename=name)
                with archive.open("wb") as output:
                    while True:
                        chunk = await field.read_chunk(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        written += len(chunk)
                        runtime.set_upload_status("upload", bytes=written, total=total, filename=name)
                runtime.set_upload_status("verify", filename=name)
                if not runtime.has_catalog():
                    await asyncio.to_thread(runtime._catalogue)
                device = await asyncio.to_thread(backend.cuda_device)
                await asyncio.to_thread(runtime.install_archive, archive, device, uploaded=True)
            runtime.set_upload_status("idle")
            return await engine_status(request)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            runtime.set_upload_status("idle")
            return web.json_response({"phase": "error", "message": str(error)}, status=400)
        finally:
            _upload_active = False
            if runtime.install_status().get("phase") in ("upload", "verify"):
                runtime.set_upload_status("idle")

    @routes.post(PREFIX + "/engine")
    async def engine_install(request):
        global _install_task
        try:
            raw = await request.text()
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")
            if "path" in data and (not _local_engine_access(request) or request.content_type != "application/json"):
                return web.json_response({"message": "Local paths require a local ComfyUI session."}, status=403)
            if "version" in data and (not isinstance(data["version"], str)
                                      or runtime.supported_version(data["version"]) is None):
                raise ValueError("Unsupported Tela version.")
            variant = runtime._normalize_variant(data.get("variant")) if "variant" in data else None
            if variant is not None:
                runtime._cuda_variant(variant)
        except (ValueError, TypeError) as error:
            return web.json_response({"phase": "error", "message": str(error)}, status=400)
        if _upload_active or (_install_task is not None and not _install_task.done()):
            return web.json_response({"message": "Another engine operation is in progress."}, status=409)

        async def install():
            try:
                device = await asyncio.to_thread(backend.cuda_device)
                if "path" in data:
                    await asyncio.to_thread(runtime.load_local, data["path"], device)
                elif "version" in data:
                    await asyncio.to_thread(runtime.select_version, data["version"], device, variant)
                else:
                    await asyncio.to_thread(runtime.ensure, device, upgrade=bool(data.get("upgrade")))
            except (runtime.DownloadPaused, runtime.DownloadCancelled):
                return None
            except Exception as error:
                return str(error) or "Engine installation failed."
            return None

        _install_task = asyncio.create_task(install())
        if "version" in data or "path" in data:
            return web.json_response({"phase": "prepare", "message": "Checking engine and CUDA…"}, status=202)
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
