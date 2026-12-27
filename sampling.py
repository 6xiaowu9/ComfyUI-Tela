"""Input routing and the preflight plan shared by canvas and API requests."""

from dataclasses import asdict, dataclass, replace
import json
import math
import re


MIB = 1024 * 1024
FPS = 24
GUIDE_MEGAPIXELS = 0.23  # Official H3 Ref2VA guide default
REFERENCE_TAG = re.compile(r"<(Picture|Video|Audio) ([0-9]+)>")
REFERENCE_ALIAS = re.compile(r"@\{([^{}\n]+)\}|\{\{([^{}\n]+)\}\}")
MAX_WINDOW_FRAMES = 3600
MAX_INPUT_FRAMES = MAX_WINDOW_FRAMES + (5 - MAX_WINDOW_FRAMES) % 17
MIN_WINDOW_FRAMES = 39
HISTORY_SAMPLERS = ("res_multistep", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "er_sde")
TWO_STAGE_SAMPLERS = ("res_2s",)
SAMPLERS = ("euler", "lcm", "piflow", "res_2s", "euler_ancestral") + HISTORY_SAMPLERS
H3_BLOCK_COUNT = 50
GUIDANCE_MODES = ("linear", "zero-star", "apg")
GUIDANCE_NORM_STAGES = ("post", "pre")
REFINER_RESIDENCIES = ("auto", "host")
CUDA_GRAPH_MODES = ("off", "auto", "on")
STEP_CACHE_MODES = ("off", "liteca")
LITECA_MIN_STEPS = 10
LITECA_SAMPLERS = ("euler", "piflow", "res_multistep", "dpmpp_2m")
SPECTRAL_MODES = ("off", "on", "speed", "fixed", "speed_fixed")
SPECTRAL_MAX_DELTA = 0.25
SPECTRAL_SAMPLERS = ("euler", "lcm", "piflow", "res_multistep", "dpmpp_2m")
SPECTRAL_WINDOW_ERROR = ("Spectral Tracing requires one native window. Use native mode with one Tela Window "
                         "and one prompt, or turn Spectral off for long videos. 仅支持单窗口，长视频请关闭 Spectral。")


def spectral_option(mode, delta, min_scale, schedule):
    if mode == "off":
        return None
    if mode in ("on", "speed"):
        if not (isinstance(delta, (int, float)) and not isinstance(delta, bool) and math.isfinite(delta)
                and 0 < delta <= SPECTRAL_MAX_DELTA):
            raise ValueError(f"Spectral Tracing requires 0 < Delta ≤ {SPECTRAL_MAX_DELTA:g}.")
        if not (isinstance(min_scale, (int, float)) and not isinstance(min_scale, bool) and math.isfinite(min_scale)
                and 0 <= min_scale <= 1):
            raise ValueError("Spectral Tracing requires 0 ≤ Min Scale ≤ 1.")
        return f"{mode}:{delta:g}:{min_scale:g}"
    if mode not in ("fixed", "speed_fixed"):
        raise ValueError("Choose off, on, speed, fixed or speed_fixed for Spectral Tracing.")
    stages = [item.strip() for item in schedule.split(",")]
    sizes = {}
    for stage in stages:
        size, _, step = stage.partition("@")
        if not re.fullmatch(r"[0-9]+", step) or int(step) in sizes:
            raise ValueError("Spectral stages need unique steps, e.g. 0.65@0,1.0@2.")
        if re.fullmatch(r"[0-9]+x[0-9]+", size):
            sizes[int(step)] = tuple(map(int, size.split("x")))
            if any(side <= 0 or side % 2 for side in sizes[int(step)]):
                raise ValueError("Spectral latent HxW must use positive even sizes.")
        elif not re.fullmatch(r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)", size) or not 0 < float(size) <= 1:
            raise ValueError("Spectral stages require scale in (0, 1] or latent HxW, e.g. 30x52@0.")
        else:
            sizes[int(step)] = (float(size),)
    if 0 not in sizes:
        raise ValueError("Spectral schedule must start at step 0.")
    ordered_sizes = [sizes[step] for step in sorted(sizes)]
    for before, after in zip(ordered_sizes, ordered_sizes[1:]):
        # Mixed scale / HxW stages need the engine's target latent dimensions.
        if len(before) == len(after) and any(a > b for a, b in zip(before, after)):
            raise ValueError("Spectral schedule sizes must not shrink.")
    prefix = "speed" if mode == "speed_fixed" else "on"
    return f"{prefix}:" + ",".join(stages)


def _normalize_engine_version(engine_version):
    if isinstance(engine_version, int) and not isinstance(engine_version, bool):
        return (0, 5, engine_version)
    if isinstance(engine_version, tuple) and len(engine_version) == 3:
        return engine_version
    return None


def spectral_option_for_engine(option, engine_version):
    """Adapt canonical Tela 0.5.24+ spectral syntax for the active engine version."""
    if not option:
        return None
    ver = _normalize_engine_version(engine_version)
    if ver is None or ver < (0, 5, 23):
        raise ValueError("Spectral Tracing requires Tela 0.5.23 or later. Update in Tela Engine Manager or turn Spectral off.")
    head, sep, rest = option.partition(":")
    if head == "speed":
        if ver < (0, 5, 24):
            raise ValueError("Spectral Tracing speed mode requires Tela 0.5.24 or later. Update in Tela Engine Manager or choose on / fixed.")
        return option
    if head == "fixed":
        return option if ver == (0, 5, 23) else (f"on:{rest}" if sep else "on")
    if head == "on" and "@" in rest and ver == (0, 5, 23):
        return f"fixed:{rest}"
    return option


def validate_prefix_noise_aug(value):
    """Validate Tela 0.6.0+ --prefix-noise-aug in [0, 0.5]."""
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0.0 <= float(value) <= 0.5:
        raise ValueError("Prefix Noise Aug must be a finite number in [0, 0.5].")
    return float(value)


def liteca_bypass_reasons(*, step_count, sampler, has_slg=False, keyframe_until=0.0,
                          has_audio_lock=False, multi_window=False):
    """Return human-readable reasons why Tela 0.5.24+ LiteCa step cache would be bypassed."""
    reasons = []
    if step_count < LITECA_MIN_STEPS:
        reasons.append(f"requires at least {LITECA_MIN_STEPS} steps (got {step_count})")
    if sampler not in LITECA_SAMPLERS:
        reasons.append(f"requires a deterministic 1-stage sampler ({', '.join(LITECA_SAMPLERS)}; got {sampler})")
    if has_slg:
        reasons.append("incompatible with SLG")
    if keyframe_until:
        reasons.append("incompatible with Keyframe Until > 0")
    if has_audio_lock:
        reasons.append("incompatible with partial Audio Lock Window")
    if multi_window:
        reasons.append("disabled on multi-window / grouped renders")
    return reasons


def render_window_options(plan, spectral):
    if spectral:
        if len(plan.windows) != 1:
            raise ValueError(SPECTRAL_WINDOW_ERROR)
        # Tela rejects even a single explicit window when spectral tracing is active.
        return [f"spectral={spectral}"]
    return [f"window-frames={plan.window_frames}", f"window-overlap={plan.overlap}", f"window-blend={plan.blend}"]


def reference_megapixels(mode, height, width, target_mp):
    """Per-picture ABI budget, including Tela 0.5.20's --ref :max short-edge cap."""
    if mode == "max":
        scale = min(1.0, 2048 / min(width, height))
        return width * scale * height * scale / MIB
    if mode == "match":
        return float(target_mp)
    if mode == "auto":
        return 0.0
    raise ValueError("Unknown reference image sizing mode.")


def ordered(inputs):
    return [value for name, value in sorted(
        (inputs or {}).items(), key=lambda item: int(item[0].rsplit("_", 1)[-1])
    ) if value is not None]


def parse_loras(raw):
    if not raw:
        return []
    data = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, list):
        raise ValueError("LoRA configuration must be a JSON list.")
    entries = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Each LoRA entry must be an object.")
        name = item.get("lora")
        if not isinstance(name, str) or not name.strip():
            continue
        strength = float(item.get("strength", 1.0))
        if not math.isfinite(strength):
            raise ValueError(f"Invalid LoRA strength for {name}.")
        mode = item.get("mode", "branch")
        if mode not in ("branch", "merge"):
            raise ValueError(f"Invalid LoRA mode {mode!r} for {name}. Choose branch or merge.")
        entries.append({"on": bool(item.get("on", True)), "lora": name.strip(), "strength": strength, "mode": mode})
    return entries


def parse_dials(raw):
    if not raw:
        return []
    data = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, list):
        raise ValueError("Dial configuration must be a JSON list.")
    entries = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Each Dial entry must be an object.")
        name = item.get("dial")
        if not isinstance(name, str) or not name.strip():
            continue
        strength = float(item.get("strength", 1.0))
        if not math.isfinite(strength):
            raise ValueError(f"Invalid Dial strength for {name}.")
        entries.append({
            "on": bool(item.get("on", True)),
            "dial": name.strip(),
            "strength": strength,
            "hold": bool(item.get("hold", False)),
        })
    return entries


def validate_controlnet(strength, start, end):
    if not (isinstance(strength, (int, float)) and math.isfinite(strength) and strength >= 0):
        raise ValueError("ControlNet strength must be finite and nonnegative.")
    if not (isinstance(start, (int, float)) and isinstance(end, (int, float))
            and math.isfinite(start) and math.isfinite(end) and 0 <= start <= end <= 1):
        raise ValueError("ControlNet start and end must satisfy 0 <= start <= end <= 1.")


def parse_slg_blocks(value):
    """Validate and normalize Skip-Layer Guidance block indices/ranges in [0, 49]."""
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("SLG Blocks must be a string without NUL bytes.")
    trimmed = value.strip().lower()
    if not trimmed or trimmed in ("off", "none"):
        return None
    tokens = []
    for raw_tok in trimmed.split(","):
        tok = raw_tok.strip()
        if not tok:
            raise ValueError("SLG Blocks contains an empty entry. Use e.g. '7,8,9' or '7..9'.")
        if ".." in tok:
            parts = tok.split("..")
            if len(parts) != 2 or not all(re.fullmatch(r"[0-9]+", p.strip()) for p in parts):
                raise ValueError(f"Invalid SLG block range {tok!r}. Use '<start>..<end>' in 0..{H3_BLOCK_COUNT - 1}.")
            lo, hi = int(parts[0].strip()), int(parts[1].strip())
            if lo > hi:
                raise ValueError(f"SLG block range {tok!r} must satisfy start <= end.")
            if lo < 0 or hi >= H3_BLOCK_COUNT:
                raise ValueError(f"SLG block index in {tok!r} must be in [0, {H3_BLOCK_COUNT - 1}].")
            tokens.append(f"{lo}" if lo == hi else f"{lo}..{hi}")
        else:
            if not re.fullmatch(r"[0-9]+", tok):
                raise ValueError(f"Invalid SLG block index {tok!r}. Use integers or ranges in 0..{H3_BLOCK_COUNT - 1}.")
            idx = int(tok)
            if not 0 <= idx < H3_BLOCK_COUNT:
                raise ValueError(f"SLG block index {idx} must be in [0, {H3_BLOCK_COUNT - 1}].")
            tokens.append(str(idx))
    return ",".join(tokens)


def build_guidance_options(*, cfg_mode="linear", zero_star_init_zero=False,
                           apg_eta=1.0, apg_norm_threshold=5.0, apg_momentum=0.0,
                           tcfg=False, cfg_norm_strength=0.0, cfg_norm_stage="post",
                           slg_blocks="", slg_scale=3.0, slg_start=0.01, slg_end=0.15, slg_rescale=0.0):
    """Validate and format Tela 0.5.21+ --guidance and --slg options."""
    if cfg_mode not in GUIDANCE_MODES:
        raise ValueError(f"Choose a supported CFG guidance mode: {', '.join(GUIDANCE_MODES)}.")
    if cfg_norm_stage not in GUIDANCE_NORM_STAGES:
        raise ValueError(f"Choose a supported CFG norm stage: {', '.join(GUIDANCE_NORM_STAGES)}.")
    for label, val in (("APG Eta", apg_eta), ("APG Norm Threshold", apg_norm_threshold),
                       ("APG Momentum", apg_momentum), ("CFG Norm Strength", cfg_norm_strength),
                       ("SLG Scale", slg_scale), ("SLG Start", slg_start),
                       ("SLG End", slg_end), ("SLG Rescale", slg_rescale)):
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
            raise ValueError(f"{label} must be a finite number.")
    if apg_norm_threshold < 0:
        raise ValueError("APG Norm Threshold must be >= 0.")
    if cfg_norm_strength < 0:
        raise ValueError("CFG Norm Strength must be >= 0.")
    if slg_scale < 0:
        raise ValueError("SLG Scale must be >= 0.")
    if not (0 <= slg_start <= slg_end <= 1):
        raise ValueError("SLG Start and End must satisfy 0 <= start <= end <= 1.")
    if not (0 <= slg_rescale <= 1):
        raise ValueError("SLG Rescale must be in [0, 1].")

    stages = []
    if cfg_mode == "zero-star":
        stages.append("zero-star:zero-init" if zero_star_init_zero else "zero-star")
    elif cfg_mode == "apg":
        stages.append(f"apg:{float(apg_eta):g}:{float(apg_norm_threshold):g}:{float(apg_momentum):g}")
    if tcfg:
        stages.append("tcfg")
    if cfg_norm_strength > 0:
        stages.append(f"norm={float(cfg_norm_strength):g}:{cfg_norm_stage}")
    guidance_opt = ",".join(stages) if stages else None

    blocks = parse_slg_blocks(slg_blocks)
    slg_opt = None
    if blocks is not None:
        slg_opt = f"{blocks}:scale={float(slg_scale):g}:range={float(slg_start):g}..{float(slg_end):g}"
        if slg_rescale > 0:
            slg_opt += f":rescale={float(slg_rescale):g}"

    return {
        "guidance": guidance_opt,
        "slg": slg_opt,
        "needs_cfg": guidance_opt is not None,
        "has_slg": slg_opt is not None,
    }


def extend_audio_aligned(frames):
    """Tela 0.5.21+ locked audio+video --extend requires 39 + 51k frames (39, 90, 141, ...)."""
    return frames >= 39 and (frames - 39) % 51 == 0


def resolve_prompt_only_refs(value, manifest, picture_count, guide_count, *, mapping=None, pinned_tags=()):
    if value is None:
        return None, set(), set()
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Prompt-Only Refs must be a string without NUL bytes.")
    trimmed = value.strip()
    if not trimmed:
        return None, set(), set()
    by_tag = {item["tag"]: item for item in manifest}
    by_name = {}
    for item in manifest:
        if item.get("name"):
            by_name.setdefault(item["name"], []).append(item)
    pinned = set(pinned_tags or ())
    sheets, guides = set(), set()
    for raw_token in trimmed.split(","):
        token = raw_token.strip()
        if not token:
            continue
        alias_match = REFERENCE_ALIAS.fullmatch(token)
        if alias_match:
            token = (alias_match[1] or alias_match[2]).strip()
        slot_match = re.fullmatch(r"([sSgG])([0-9]+)", token)
        if slot_match:
            kind, idx = slot_match[1].lower(), int(slot_match[2])
            if kind == "s":
                if idx >= picture_count:
                    raise ValueError(f"Prompt-Only Refs entry {token!r} is out of range for {picture_count} submitted image(s).")
                if f"<Picture {idx + 1}>" in pinned:
                    raise ValueError(f"Prompt-Only Refs cannot include pinned image slot {token!r}.")
                sheets.add(idx)
            else:
                if idx >= guide_count:
                    raise ValueError(f"Prompt-Only Refs entry {token!r} is out of range for {guide_count} submitted video(s).")
                guides.add(idx)
            continue
        item = by_tag.get(token)
        if item is None:
            matches = by_name.get(token, [])
            if len(matches) > 1:
                raise ValueError(f"Prompt-Only Refs name {token!r} is ambiguous. Use its <Picture N>/<Video N> tag or sN/gN slot.")
            item = matches[0] if matches else None
        if item is None:
            raise ValueError(f"Prompt-Only Refs entry {token!r} does not match a connected reference.")
        tag = item["tag"]
        if tag.startswith("<Audio "):
            raise ValueError(f"Prompt-Only Refs does not apply to audio reference {token!r}.")
        if item.get("anchor") or item.get("required") or tag in pinned:
            raise ValueError(f"Prompt-Only Refs cannot include first/last frame or pinned image {token!r}.")
        submitted = mapping.get(tag) if mapping is not None else tag
        if submitted is None:
            continue
        sub_match = REFERENCE_TAG.fullmatch(submitted)
        if not sub_match:
            continue
        idx = int(sub_match[2]) - 1
        if sub_match[1] == "Picture":
            if submitted in pinned:
                raise ValueError(f"Prompt-Only Refs cannot include pinned image {token!r}.")
            if 0 <= idx < picture_count:
                sheets.add(idx)
        elif sub_match[1] == "Video":
            if 0 <= idx < guide_count:
                guides.add(idx)
    parts = [*(f"s{i}" for i in sorted(sheets)), *(f"g{i}" for i in sorted(guides))]
    return (",".join(parts) if parts else None), sheets, guides


def gb_to_mib(value):
    if not math.isfinite(value) or not 0 <= value <= 1024:
        raise ValueError("Memory settings must be between 0 and 1024 GB.")
    return math.ceil(value * 1024)


def host_reserve_mib(total_mib):
    # Tela core/os.h host_reserve_bytes, rounded up to the planner's MiB.
    return math.ceil(min(total_mib / 4, max(512, min(4096, total_mib / 8))))


def clamp_vram(total, limit, reserve):
    reserve = min(total, reserve)
    return min(limit, max(0, total - reserve)), reserve


def _parse_time_ms(token):
    text = token.strip().lower()
    if text.endswith("ms"):
        digits = text[:-2]
        if not digits or not re.fullmatch(r"[0-9]+", digits):
            raise ValueError("Audio Lock Window must use START-END with explicit 's' or 'ms' units (e.g. 0.4s-2.8s or 400ms-2800ms).")
        ms = int(digits)
    elif text.endswith("s"):
        num = text[:-1]
        if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", num):
            raise ValueError("Audio Lock Window must use START-END with explicit 's' or 'ms' units (e.g. 0.4s-2.8s or 400ms-2800ms).")
        sec = float(num)
        if not math.isfinite(sec) or sec < 0:
            raise ValueError("Audio Lock Window times must be finite and nonnegative.")
        ms = math.floor(sec * 1000.0 + 0.5)
    else:
        raise ValueError("Audio Lock Window must use START-END with explicit 's' or 'ms' units (e.g. 0.4s-2.8s or 400ms-2800ms).")
    if ms < 0 or ms > 0x7FFFFFFF:
        raise ValueError("Audio Lock Window timestamp is out of range.")
    return ms


def parse_audio_lock_window(value, *, duration_ms=None):
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Audio Lock Window must be a string without NUL bytes.")
    trimmed = value.strip()
    if not trimmed:
        return None
    parts = trimmed.split("-")
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        raise ValueError("Audio Lock Window must use START-END with explicit 's' or 'ms' units (e.g. 0.4s-2.8s or 400ms-2800ms).")
    start_ms = _parse_time_ms(parts[0])
    end_ms = _parse_time_ms(parts[1])
    if end_ms <= start_ms:
        raise ValueError("Audio Lock Window requires 0 <= START < END.")
    if duration_ms is not None and start_ms >= duration_ms:
        raise ValueError(f"Audio Lock Window start ({start_ms} ms) is at or past output duration ({math.floor(duration_ms)} ms).")
    return f"{parts[0].strip().lower()}-{parts[1].strip().lower()}"


def sampler_name(value):
    if isinstance(value, str):
        name = value.strip().lower()
    else:
        function = getattr(value, "sampler_function", None)
        name = getattr(function, "__name__", "").removeprefix("sample_")
    if name not in SAMPLERS:
        raise ValueError(f"Choose a supported Tela sampler: {', '.join(SAMPLERS)}.")
    return name


def frame_pins(value, pictures, frames, *, first=False, last=False, offset=0, window_frames=None, used=None):
    if not value or not value.strip():
        return {}
    entries = [part.strip().lower() for part in value.split(",")]
    if len(entries) != len(pictures):
        raise ValueError("Keyframe Pins needs one entry per connected reference image in this window. Use none for an unpinned image.")
    if used is None:
        used = ({0} if first else set()) | ({frames - 1} if last else set())
    limit = window_frames if window_frames is not None else frames
    pins = {}
    for entry, (_, name, scope) in zip(entries, pictures):
        if entry == "none":
            continue
        if not re.fullmatch(r"[0-9]+", entry) or len(entry) > len(str(frames)):
            raise ValueError("Keyframe Pins entries must be zero-based frame numbers or none.")
        local_frame = int(entry)
        if local_frame >= limit or offset + local_frame >= frames:
            raise ValueError(f"Keyframe pin {local_frame} is outside the window. Choose a frame from 0 to {limit - 1}.")
        global_frame = offset + local_frame
        if global_frame in used:
            raise ValueError(f"Keyframe pin {local_frame} (global frame {global_frame}) duplicates another pin or a connected First/Last Frame.")
        used.add(global_frame)
        pins[(scope, name)] = global_frame
    return pins


def window_settings(windows):
    prompts, lengths, overlaps, blends, counts = [], set(), set(), set(), set()
    for entry in windows or ():
        prompt, frames, overlap, blend, count_mode = entry[:5]
        if frames and not 5 <= frames <= MAX_INPUT_FRAMES:
            raise ValueError("Window Length must be zero (automatic) or at least 5 frames.")
        if not 0 <= overlap <= MAX_WINDOW_FRAMES:
            raise ValueError("Window Overlap must be nonnegative.")
        prompts.append(prompt)
        if frames:
            lengths.add(frames)
        if overlap:
            overlaps.add(overlap)
        if blend != "inherit":
            blends.add(blend)
        if count_mode not in ("inherit", "auto", "match_inputs"):
            raise ValueError("Invalid Window Count setting.")
        if count_mode != "inherit":
            counts.add(count_mode)
    if any(len(values) > 1 for values in (lengths, overlaps, blends, counts)):
        raise ValueError("Tela uses one window length, overlap, blend and count rule per render. Use matching values or inherit on other Tela Window nodes.")
    exact_count = len(prompts) if "match_inputs" in counts else None
    return prompts, next(iter(lengths), 0), next(iter(overlaps), 22), next(iter(blends), "auto"), exact_count


def reference_mode(first=False, last=False, pictures=False, videos=False, audios=False, capability=None):
    keyframes = bool(first or last)
    references = bool(pictures or videos or audios)
    if keyframes and capability == "Ref2VA":
        sockets = ", ".join(name for name, connected in (("first_frame", first), ("last_frame", last)) if connected)
        raise ValueError(f"Checkpoint metadata declares Ref2VA. {sockets} require a FL2VA or Hybrid checkpoint; use reference_images for ordinary pictures.")
    if references and capability == "FL2VA":
        sockets = ", ".join(name for name, connected in (
            ("reference_images", pictures), ("reference_videos", videos), ("reference_audios", audios)
        ) if connected)
        raise ValueError(f"Checkpoint metadata declares FL2VA. {sockets} require a Ref2VA or Hybrid checkpoint; use first_frame or last_frame for frame anchors.")
    if (keyframes or references) and capability == "T2VA":
        raise ValueError("Checkpoint metadata declares T2VA. Disconnect the reference inputs or select a checkpoint that supports them.")
    if keyframes and references:
        return "Hybrid"
    if keyframes:
        return "FL2VA"
    return "Ref2VA" if references else "T2VA"


def _split_prompt(value):
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Each prompt must be a string without NUL bytes.")
    return [piece.strip() for piece in re.split(r"\s*\|\|\s*", value) if piece.strip()]


def prompt_parts(prompts, *, strict=False):
    if strict:
        previous = None
        parts = []
        for index, value in enumerate(prompts, 1):
            segment = _split_prompt(value)
            if len(segment) > 1:
                raise ValueError(f"Tela Window {index} must contain at most one prompt in match_inputs mode.")
            if segment:
                previous = segment[0]
            if previous is None:
                raise ValueError(f"Enter a prompt for Tela Window {index}. A blank prompt needs an earlier window prompt.")
            parts.append(previous)
    else:
        parts = [piece for value in prompts for piece in _split_prompt(value)]
    if not parts:
        raise ValueError("Enter a prompt on a connected Tela Window.")
    return parts


def render_prompt(parts):
    # Tela also treats ' | ' as a delimiter for single-line text. Keep a
    # single H3 prompt with literal pipes together when windows are enabled.
    return parts[0] + "\n" if len(parts) == 1 and " | " in parts[0] else " || ".join(parts)


def connected_references(inputs, prefix, *, expand=None):
    refs = []
    for key, value in sorted((inputs or {}).items(), key=lambda item: int(item[0].rsplit("_", 1)[-1])):
        if value is None:
            continue
        index = int(key.rsplit("_", 1)[-1]) + 1
        for item, part in enumerate(expand(value) if expand else (value,), 1):
            label = f"{prefix} {index}" + (f".{item}" if item > 1 else "")
            refs.append((part, label, None))
    return refs


def reference_manifest(pictures, videos):
    return [
        {"tag": f"<{kind} {i}>", "name": name, "window": window}
        for kind, values in (("Picture", pictures), ("Video", videos))
        for i, (_, name, window) in enumerate(values, 1)
    ]


def visible_references(manifest, window):
    return [ref for ref in manifest if ref["window"] in (None, window)]


def resolve_reference_prompts(parts, manifest):
    tags = {reference["tag"]: reference for reference in manifest}
    resolved = []
    for index, prompt in enumerate(parts):
        visible = visible_references(manifest, index)
        aliases = {}
        for ref in visible:
            name = ref["name"]
            if name:
                if name in aliases:
                    raise ValueError(f"Window {index + 1}: reference name {name!r} is ambiguous.")
                aliases[name] = ref["tag"]

        def substitute(match):
            name = (match[1] or match[2]).strip()
            if name not in aliases:
                raise ValueError(f"Window {index + 1}: reference name {name!r} is unavailable.")
            return aliases[name]

        result = REFERENCE_ALIAS.sub(substitute, prompt)
        for match in REFERENCE_TAG.finditer(result):
            tag = match[0]
            if tag not in tags:
                raise ValueError(f"Window {index + 1}: {tag} has no connected reference.")
            owner = tags[tag]["window"]
            if owner is not None and owner != index:
                raise ValueError(f"Window {index + 1}: {tag} is only available in window {owner + 1}.")
        resolved.append(result)
    return resolved


def audio_manifest(guides, videos, audios):
    tracks = []
    for index, ((_, _, _, sound), scope) in enumerate(guides):
        if sound is not None:
            name = videos[index][1]
            tracks.append((f"{name}.audio" if name else None, scope, index, None))
    tracks.extend((name, scope, None, index) for index, (_, name, scope) in enumerate(audios))
    return [{"tag": f"<Audio {i}>", "name": name, "window": scope, "video": video, "standalone": standalone}
            for i, (name, scope, video, standalone) in enumerate(tracks, 1)]


def select_references(parts, manifest, pictures, guides, audios, *, forced_audio=False, native_anchors=False):
    """Keep prompt references and their dependencies, then reindex the native request."""
    used = {match[0] for part in parts for match in REFERENCE_TAG.finditer(part)}
    used.update(item["tag"] for item in manifest if item.get("required"))
    tracks = [item for item in manifest if item["tag"].startswith("<Audio ") and item["tag"] in used]
    if forced_audio and not tracks:
        candidates = [item for item in manifest if item["tag"].startswith("<Audio ")]
        if len(candidates) == 1:
            tracks = candidates
            used.add(tracks[0]["tag"])
    guide_audio = {item["video"] for item in tracks if item["video"] is not None}
    standalone = {item["standalone"] for item in tracks if item["standalone"] is not None}
    retained_pictures = [pic for index, pic in enumerate(pictures, 1) if f"<Picture {index}>" in used]
    retained_guides, retained_video_tags = [], set()
    for index, (guide, scope) in enumerate(guides):
        tag = f"<Video {index + 1}>"
        if tag in used or index in guide_audio:
            retained_guides.append((guide if index in guide_audio else (*guide[:3], None), scope))
            retained_video_tags.add(tag)
    retained_audios = [audio for index, audio in enumerate(audios) if index in standalone]
    if len(retained_guides) == len(retained_audios) == 1 and not forced_audio:
        raise ValueError("The selected references leave one video and one independent audio. Tela would attach that audio to the video. Select both as a guide soundtrack in Connected mode, or include another needed reference video or audio.")
    kept = used | retained_video_tags
    anchors = {item["tag"] for item in manifest if item.get("anchor")}
    if not native_anchors and not (retained_pictures or retained_guides or retained_audios) and kept & anchors:
        raise ValueError("A first/last frame is a frame anchor when no ordinary reference is selected. Remove its Picture tag or mention an ordinary reference as well.")
    if native_anchors or retained_pictures or retained_guides or retained_audios:
        kept |= anchors
    counters = {"Picture": 0, "Video": 0, "Audio": 0}
    mapping = {}
    for item in manifest:
        tag = item["tag"]
        if tag in kept:
            kind = REFERENCE_TAG.fullmatch(tag)[1]
            counters[kind] += 1
            mapping[tag] = f"<{kind} {counters[kind]}>"
    return (retained_pictures, retained_guides, retained_audios,
            [REFERENCE_TAG.sub(lambda match: mapping[match[0]], part) for part in parts], mapping)


def reference_limit_notes(pictures, guides, audios, duration, anchors):
    """MiniMax's published Ref2VA limits, separate from Tela's ABI caps."""
    scopes = {scope for _, _, scope in pictures if scope is not None}
    scopes.update(scope for _, scope in guides if scope is not None)
    # Include an unscoped window's load when there are local references.
    notes = []
    audio_durations = [min(duration, wave.shape[-1] / rate) for wave, rate in audios]
    for scope in [None, *sorted(scopes)]:
        images = anchors + sum(window in (None, scope) for _, _, window in pictures)
        videos = [count / FPS for (_, count, _, _), window in guides if window in (None, scope)]
        issues = []
        if images > 9 or len(videos) > 3 or len(audio_durations) > 3 or images + len(videos) + len(audio_durations) > 12:
            issues.append(f"{images} images, {len(videos)} videos and {len(audio_durations)} independent audio clips")
        for label, lengths in (("video", videos), ("independent audio", audio_durations)):
            if any(not 2 <= seconds <= 15 for seconds in lengths) or sum(lengths) > 15:
                issues.append(f"{label} durations outside 2–15 s per clip or 15 s total")
        if issues:
            label = f"window {scope + 1}" if scope is not None else "global references"
            notes.append(f"{label}: " + ", ".join(issues))
    return notes


def schedule(steps, sigmas):
    if sigmas is None:
        if not 1 <= steps <= 100:
            raise ValueError("Steps must be between 1 and 100.")
        return f"steps={steps}"
    values = sigmas.detach().to(device="cpu").tolist()
    if (not isinstance(values, list) or not 2 <= len(values) <= 101
            or any(not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in values)
            or values[-1] != 0 or any(a <= b for a, b in zip(values, values[1:]))):
        raise ValueError("SIGMAS must be a strictly descending 1-D sequence in [0, 1], ending at zero.")
    return "knots=" + ",".join(format(value, ".9g") for value in values)


def latent_length(frames):
    return (frames - 5) // 17 * 5 + 2


def frame_length(tokens):
    return (tokens - 2) // 5 * 17 + 5


def layout(frames, window_frames, overlap):
    """Translate H3's fixed-stride window grid (Tela 0.5.5–0.5.6)."""
    window_tokens = max(2, (window_frames - 5 + 8) // 17) * 5 + 2
    length = min(frames, frame_length(window_tokens))
    if length == frames:
        return ((0, frames),)
    wanted = min(window_tokens - 5, max(5, round(overlap * 5 / 17)))
    stride_tokens = min(window_tokens - 5, max(5, (window_tokens - wanted + 2) // 5 * 5))
    stride = stride_tokens // 5 * 17
    tail = frames - length
    return tuple((start, start + length) for start in (*range(0, tail, stride), tail))


def total_frames_for_windows(count, window_frames, overlap, *, grouped=False):
    """Compute total clip frames on the H3 17n+5 grid from connected window entries."""
    if count < 1:
        raise ValueError("Connect at least one Tela Window.")
    if not 5 <= window_frames <= MAX_INPUT_FRAMES or (window_frames - 5) % 17 != 0:
        raise ValueError("Window Length must be on the H3 17n+5 frame grid (e.g. 5, 22, 39, 56, 73, 90, 107).")
    if count == 1:
        return window_frames
    if window_frames < MIN_WINDOW_FRAMES or overlap >= window_frames:
        raise ValueError(f"Multi-window Length must be at least {MIN_WINDOW_FRAMES} and greater than Window Overlap.")
    window_tokens = max(2, (window_frames - 5 + 8) // 17) * 5 + 2
    wanted = min(window_tokens - 5, max(5, round(overlap * 5 / 17)))
    stride_tokens = min(window_tokens - 5, max(5, (window_tokens - wanted + 2) // 5 * 5))
    stride = stride_tokens // 5 * 17
    total = window_frames + (count - 1) * stride
    if total > MAX_INPUT_FRAMES and not grouped:
        raise ValueError(f"Total frames ({total}) across {count} windows exceeds the maximum ({MAX_INPUT_FRAMES}).")
    return total


DECODE_MODES = ("memory", "stream", "off")
STREAM_DECODE_CHUNK_FRAMES = 20  # Tela v0.6.1 ViT3DDecoder k_tokens_chunk_size (5) * k_vae_ratio_t (4)


def stream_decode_rgb_bytes(width, height, frames):
    """Host RGB staging estimate matching Tela v0.6.1 decode_host_need_bytes() for streamed VideoWriter output."""
    chunk_frames = 1 if frames <= 1 else min(frames, STREAM_DECODE_CHUNK_FRAMES)
    return 2 * chunk_frames * width * height * 3


@dataclass(frozen=True)
class Workload:
    width: int
    height: int
    frames: int
    pictures: int = 0
    guides: tuple = ()  # (width, height, frames at 24 fps)
    audio_seconds: tuple = ()
    media_bytes: int = 0
    model_buffer_bytes: int = 0
    with_audio: bool = True
    picture_megapixels: float = 0.0
    reference_loads: tuple = ()  # (picture megapixels, guide dimensions, audio durations) per window

    guide_rgb_sizes: tuple = ()  # (bytes per frame, count, window scope) for grouped disk-backed guides
    file_output: bool = False
    return_latent: bool = False
    decode_mode: str = "memory"

    def reference_tokens(self, length, patches, pictures, guides, audio):
        ref_video = 0
        for width, height, frames in guides:
            # We ask Tela to cap the guide area at 0.23 megapixels. Include
            # rounding overhead on both axes and the full reference duration
            # up to the current window length.
            scale = math.sqrt(GUIDE_MEGAPIXELS * MIB / (width * height))
            cells = max(1, math.ceil(width * scale / 32)) * max(1, math.ceil(height * scale / 32))
            ref_video += cells * latent_length(min(length, frames))
        ref_audio = sum(round(min(seconds, length / FPS) * 40) for seconds in audio)
        audio_tokens = 2 * (round(length * 40 / FPS) + ref_audio) if self.with_audio else 0
        picture_tokens = sum(max(1, math.ceil(size * MIB / (32 * 32))) if size else patches
                             for size in pictures) or patches
        return picture_tokens + ref_video + audio_tokens

    def vram_stages(self, length):
        patches = self.width // 32 * (self.height // 32)
        loads = self.reference_loads or (((self.picture_megapixels,) * self.pictures, self.guides, self.audio_seconds),)
        references = max(self.reference_tokens(length, patches, *load) for load in loads)
        tokens = patches * latent_length(length) + references + 256
        # The native estimator reserves 400 MiB + 2560 MiB and 78 KiB/row.
        # The cap also includes the 450 MiB the engine reserves for context.
        base = (400 + 2560 + 450) * MIB
        if self.decode_mode == "off":
            return {"sampling": base + tokens * 78 * 1024}
        # Tela 0.5.20 video_vae.cpp: FP16 canvas (17+5), previous
        # overlap (5), RGB8 output (17). The tile workspace is adaptive.
        decode_rgb = self.width * self.height * 3 * ((17 + 5 + 5) * 2 + 17)
        return {"sampling": base + tokens * 78 * 1024, "decode": base + decode_rgb}

    def stage_estimates(self, length, windowed):
        if self.decode_mode not in DECODE_MODES:
            raise ValueError(f"Unknown decode_mode: {self.decode_mode!r}")
        gpu = max(self.vram_stages(length).values())
        pixels = self.width * self.height
        latent_frame = self.width // 16 * (self.height // 16) * 24 * 4
        window_latent = latent_frame * latent_length(length)
        full_latent = latent_frame * latent_length(self.frames)
        base = self.media_bytes + self.model_buffer_bytes
        for frame_bytes, count, _ in self.guide_rgb_sizes:
            base += frame_bytes * (min(count, self.frames) + 8 * 12)
        sampling = base + full_latent * (4 if windowed else 2) + window_latent * (12 if windowed else 4)
        audio_latent = math.ceil(self.frames / FPS * 40) * 32 * 2 * 4 if self.with_audio else 0
        if self.decode_mode == "off":
            return gpu, {
                "sampling": sampling + audio_latent,
                "output": full_latent + audio_latent,
            }
        if self.decode_mode == "stream":
            # Stage 1 runs with decode=off and exits before Stage 2 (tela decode)
            # starts in a fresh process with chunked VideoWriter streaming.
            stream_rgb = stream_decode_rgb_bytes(self.width, self.height, self.frames)
            audio = math.ceil(self.frames / FPS * 48000) * 2 * 4 if self.with_audio else 0
            decode_process_base = 1024 * MIB
            return gpu, {
                "sampling": sampling + audio_latent,
                "decode": decode_process_base + stream_rgb + full_latent + audio,
                "output": (full_latent if self.return_latent else 0) + (3 * audio if self.with_audio else 0),
            }
        if not self.file_output:
            # Preserve the existing conservative full-tensor estimate.
            return gpu, {"images": sampling + pixels * self.frames * 18}

        # render() owns the entire RGB buffer and latent until the encoder
        # exits. The parent reads optional outputs only after the worker exits.
        rgb = pixels * self.frames * 3
        audio = math.ceil(self.frames / FPS * 48000) * 2 * 4 if self.with_audio else 0
        return gpu, {
            "sampling": sampling + audio,
            "decode": base + rgb + 2 * full_latent + window_latent * 4 + audio,
            "encode": base + rgb + full_latent + pixels * 48 + 256 * MIB + audio,
            "output": self.media_bytes + (full_latent if self.return_latent else 0) + 3 * audio,
        }

    def estimate(self, length, windowed):
        gpu, stages = self.stage_estimates(length, windowed)
        return gpu, max(stages.values())


@dataclass(frozen=True)
class WindowPlan:
    input_frames: int
    window_frames: int
    overlap: int
    blend: str
    windows: tuple
    gpu_mib: int
    ram_mib: int
    vram_cap_mib: int
    available_vram_mib: int
    available_ram_mib: int
    host_cap_mib: int
    stages_mib: dict
    gpu_stages_mib: dict
    ram_reserve_mib: int
    decode_rgb_mib: int

    def check_decode_ram(self, free_mib, phase):
        # After model loading, resident weights and input buffers have already
        # reduced free RAM. Only check the still outstanding RGB allocation.
        required = self.ram_reserve_mib + self.decode_rgb_mib
        if free_mib < required:
            raise RuntimeError(
                f"H3 decode RAM preflight ({phase}): {free_mib} MiB free, "
                f"need at least {required} MiB ({self.ram_reserve_mib} reserved + "
                f"{self.decode_rgb_mib} decoded RGB). Short by {required - free_mib} MiB. "
                "Free system RAM, lower resolution or shorten the clip."
            )

    def display(self, prompts):
        result = asdict(self)
        result["windows"] = [
            {"start": start, "end": end, "overlap": max(0, self.windows[i - 1][1] - start) if i else 0,
             "prompt": min(i + 1, prompts)}
            for i, (start, end) in enumerate(self.windows)
        ]
        return result


def plan_windows(work, prompt_count, resources, *, policy="auto", manual_frames=90, overlap=22,
                 blend="auto", vram_limit=0, vram_reserve=512, ram_reserve=2048, exact_count=None, ram_limit=0, fit_one_window=False):
    if not (5 <= work.frames <= MAX_INPUT_FRAMES and (work.frames - 5) % 17 == 0
            and work.width > 0 and work.height > 0 and work.width % 32 == work.height % 32 == 0):
        raise ValueError("Use H3 geometry with width and height divisible by 32 and length on the 17n+5 frame grid.")
    if not 1 <= overlap <= MAX_WINDOW_FRAMES:
        raise ValueError("Window overlap must be positive.")
    if policy not in ("auto", "manual", "single") or blend not in ("auto", "pin", "average", "warmup"):
        raise ValueError("Invalid window policy or overlap blend.")
    if min(vram_reserve, ram_reserve, vram_limit, ram_limit) < 0:
        raise ValueError("Resource limits and reserves must be nonnegative.")
    if exact_count is not None and exact_count < prompt_count:
        raise ValueError(f"Strict window count is {exact_count}, but there are {prompt_count} prompts.")
    visible_gpu, visible_ram = resources
    vram = max(0, visible_gpu - vram_reserve)
    if vram_limit:
        vram = min(vram, vram_limit)
    ram = max(0, visible_ram - ram_reserve)
    if ram_limit:
        ram = min(ram, ram_limit)
    if policy == "manual":
        if not MIN_WINDOW_FRAMES <= manual_frames < work.frames or overlap >= manual_frames:
            raise ValueError(f"Manual window length must be at least {MIN_WINDOW_FRAMES}, less than the clip length, and greater than its overlap.")
        candidates = [manual_frames]
    elif policy == "single":
        candidates = [work.frames]
    else:
        candidates = [work.frames, *range(MIN_WINDOW_FRAMES, work.frames, 17)]
    best = None
    sizes = []
    max_windows = 0
    for length in candidates:
        if length < work.frames and length <= overlap:
            continue
        windows = layout(work.frames, length, overlap)
        max_windows = max(max_windows, len(windows))
        if policy == "manual" and len(windows) == 1:
            raise ValueError("Manual window size rounds to the full clip on the H3 grid. Choose a shorter window.")
        if exact_count is not None and len(windows) != exact_count:
            continue
        if len(windows) < prompt_count:
            continue
        actual = windows[0][1]
        # For a single multi-prompt input first find a feasible grid.
        # plan_groups subsequently budgets each complete worker, including its tail.
        probe = replace(work, frames=actual) if fit_one_window else work
        gpu_bytes, stages = probe.stage_estimates(actual, not fit_one_window and len(windows) > 1)
        stages_mib = {name: math.ceil(value / MIB) for name, value in stages.items()}
        gpu, cpu = math.ceil(gpu_bytes / MIB), max(stages_mib.values())
        sizes.append((gpu, cpu, max(stages, key=stages.get)))
        if gpu > vram or cpu > ram:
            continue
        tail_delta = abs(windows[-2][1] - windows[-1][0] - overlap) if len(windows) > 1 else 0
        score = (len(windows), tail_delta, gpu)
        if best is None or score < best[0]:
            decode_rgb_mib = (
                math.ceil(probe.width * probe.height * probe.frames * 3 / MIB)
                if probe.decode_mode == "memory" else 0
            )
            best = (score, WindowPlan(
                work.frames, actual, overlap, ("average" if work.guides or any(load[1] for load in work.reference_loads)
                                              else "pin") if blend == "auto" else blend,
                windows, gpu, cpu, vram, visible_gpu, visible_ram, ram, stages_mib,
                {k: math.ceil(v / MIB) for k, v in work.vram_stages(actual).items()},
                ram_reserve, decode_rgb_mib,
            ))
            if len(windows) == 1:
                break
    if best is not None:
        return best[1]
    if not sizes:
        if exact_count is not None:
            raise ValueError(f"Tela cannot fit exactly {exact_count} windows with these frame and overlap settings. Change the clip length, Window Length or Window Overlap.")
        raise ValueError(f"{prompt_count} prompts need at least {prompt_count} windows. This configuration yields at most {max_windows}.")
    gpu, cpu, stage = min(sizes, key=lambda cost: max(cost[0] - vram, cost[1] - ram))
    context = f" for exactly {exact_count} windows" if exact_count is not None else ""
    if cpu > ram:
        hint = "Reduce group size or resolution." if work.file_output else "Try Video output without Images."
        raise ValueError(f"Insufficient estimated system RAM{context}: {stage} needs {cpu} MiB, "
                         f"but the cap is {ram} MiB ({visible_ram} MiB available, {ram_reserve} MiB reserved). {hint}")
    raise ValueError(f"Insufficient estimated CUDA VRAM{context}: {gpu} MiB needed and {vram} MiB available under the cap. Lower the resolution or adjust the window or cap.")


@dataclass(frozen=True)
class RenderGroup:
    offset: int  # first global window index
    start: int
    skip: int  # frames already emitted by the preceding group
    plan: WindowPlan


def plan_groups(work, windows, resources, *, group_size, **settings):
    """Keep the global H3 grid intact, including the overlap at group boundaries."""
    if not work.file_output or work.return_latent or group_size < 0 or not windows:
        raise ValueError("Grouped rendering requires Video without Return Latent and a nonnegative group size.")
    if settings.get("blend", "auto") == "auto":
        settings["blend"] = "average" if work.guides or any(load[1] for load in work.reference_loads) else "pin"
    groups = []
    offset = 0
    while offset < len(windows):
        start = windows[offset][0]
        skip = windows[offset - 1][1] - start if offset else 0
        limit = min(group_size or len(windows), len(windows) - offset, MAX_INPUT_FRAMES // 17 + 1)
        for count in range(limit, 0, -1):
            local = tuple((a - start, b - start) for a, b in windows[offset:offset + count])
            frames = local[-1][1]
            if frames > MAX_INPUT_FRAMES:
                continue
            try:
                loads = work.reference_loads
                if len(loads) == len(windows):
                    loads = loads[offset:offset + count]
                files = tuple(item for item in work.guide_rgb_sizes
                              if item[2] is None or offset <= item[2] < offset + count)
                local_work = replace(work, frames=frames, reference_loads=loads, guide_rgb_sizes=files)
                plan = plan_windows(local_work, count, resources,
                                    policy="single" if count == 1 else "manual", exact_count=count, **settings)
            except ValueError:
                if count == 1:
                    raise
                continue
            if plan.windows != local:
                raise ValueError("Group layout differs from the global H3 grid.")
            groups.append(RenderGroup(offset, start, skip, plan))
            offset += count
            break
        else:
            raise ValueError("A single window exceeds the native frame limit.")
    return groups


def step_location(unit, total, plan, *, sampler="euler"):
    """The callback's units flatten window/step; joint calls cover all windows."""
    count = len(plan.windows)
    two_stage = sampler in TWO_STAGE_SAMPLERS
    if count == 1 or total % count:
        if two_stage:
            return {"step": unit // 2 + 1, "steps": (total + 1) // 2}
        return {"step": unit + 1, "steps": total}
    base = total // count
    if two_stage:
        steps = (base + 1) // 2
        if plan.blend == "pin":
            seq_steps, seq_evals = steps, base
        elif plan.blend == "warmup":
            seq_steps = steps if steps <= 1 else steps - max(1, steps // 3)
            seq_evals = 1 if steps <= 1 else 2 * seq_steps
        else:
            seq_steps, seq_evals = 0, 0
        if unit < seq_evals * count:
            return {"step": (unit % seq_evals) // 2 + 1, "steps": steps,
                    "window": unit // seq_evals + 1, "windows": count}
        joint_eval = (unit - seq_evals * count) // count
        return {"step": seq_steps + joint_eval // 2 + 1, "steps": steps, "joint": True, "windows": count}
    warmup = base if plan.blend == "pin" else 0
    if plan.blend == "warmup":
        warmup = base if base <= 1 else base - max(1, base // 3)
    if unit < warmup * count:
        return {"step": unit % warmup + 1, "steps": base, "window": unit // warmup + 1, "windows": count}
    return {"step": warmup + (unit - warmup * count) // count + 1, "steps": base, "joint": True, "windows": count}


def group_audio_mode(mode, lock, start, frames):
    """Translate a global half-open interval to the worker's millisecond clock."""
    if not lock:
        return mode
    lo, hi = map(_parse_time_ms, lock.split("-"))
    origin = round(start * 1000 / FPS)
    left = max(lo, origin)
    right = min(hi, round((start + frames) * 1000 / FPS))
    if right <= left:
        return "generate"
    return f"forced:{left - origin}ms-{right - origin}ms"


@dataclass(frozen=True)
class GroupMedia:
    prompts: tuple
    pictures: tuple
    guides: tuple
    audios: tuple
    first: object
    last: object
    pins: dict
    prompt_refs: str
    audio_mode: str
    mode: str


def group_media(group, total, parts, pictures, guides, audios, audio_scopes, first, last, pins,
                prompt_sheets, prompt_guides, audio_mode, audio_lock, capability, continuation):
    """Rebase selected reference tags and masks without copying media."""
    offset = group.offset
    end = offset + len(group.plan.windows)
    length = group.plan.input_frames
    is_first = group.start == 0
    is_last = group.start + length == total
    anchor = not is_first and continuation == "anchor"
    extend = not is_first and continuation == "extend"
    mode = group_audio_mode(audio_mode, audio_lock, group.start, length)
    mapping, local_pins, slots = {}, {}, []
    images, videos, tracks = [], [], []

    def visible(scope):
        return scope is None or offset <= scope < end

    def local(scope):
        return scope - offset if scope is not None else None

    for i, (image, name, scope) in enumerate(pictures):
        if not visible(scope):
            continue
        mapping[f"<Picture {i + 1}>"] = f"<Picture {len(images) + 1}>"
        if i in prompt_sheets:
            slots.append(f"s{len(images)}")
        pin = pins.get((scope, name))
        if pin is not None:
            pos = pin - group.start
            if not 0 <= pos < length or (anchor and pos == 0) or (extend and pos < group.skip):
                raise ValueError(f"Keyframe {pin} conflicts with the group boundary or continuation anchor.")
            local_pins[(local(scope), name)] = pos
        images.append((image, name, local(scope)))
    local_first = first if is_first else None
    local_last = last if is_last else None
    if local_first is not None:
        mapping[f"<Picture {len(pictures) + 1}>"] = f"<Picture {len(images) + 1}>"
    if local_last is not None:
        source = len(pictures) + 1 + int(first is not None)
        dest = len(images) + 1 + int(local_first is not None or anchor)
        mapping[f"<Picture {source}>"] = f"<Picture {dest}>"

    audio_id = kept_audio = 0
    for i, (guide, scope) in enumerate(guides):
        sound = guide[3] is not None
        audio_id += int(sound)
        if not visible(scope):
            continue
        mapping[f"<Video {i + 1}>"] = f"<Video {len(videos) + 1}>"
        if i in prompt_guides:
            slots.append(f"g{len(videos)}")
        videos.append((guide, local(scope)))
        if sound:
            kept_audio += 1
            mapping[f"<Audio {audio_id}>"] = f"<Audio {kept_audio}>"
    for sound, scope in zip(audios, audio_scopes, strict=True):
        audio_id += 1
        if not visible(scope) or (audio_lock and mode == "generate"):
            continue
        if scope is not None and len(group.plan.windows) > 1:
            raise ValueError("Tela has no window mask for standalone audio. Use one window per group or a global track.")
        kept_audio += 1
        mapping[f"<Audio {audio_id}>"] = f"<Audio {kept_audio}>"
        tracks.append(sound)
    video_count = len(videos) + int(not is_first and continuation == "overlap_video")
    if video_count > 16:
        raise ValueError("The overlap guide would exceed Tela's 16-video limit.")
    if len(tracks) == video_count == 1:
        raise ValueError("One group would automatically bind an independent audio reference to a video.")
    if mode.startswith("forced") and not tracks:
        raise ValueError("Each forced audio group needs a global independent track.")

    def rewrite(match):
        if match[0] not in mapping:
            raise ValueError(f"{match[0]} falls outside its group or audio lock interval. Check prompt references.")
        return mapping[match[0]]

    prompts = tuple(REFERENCE_TAG.sub(rewrite, part) for part in parts[offset:end])
    route = reference_mode(local_first is not None or anchor or bool(local_pins), local_last is not None,
                           bool(images), bool(video_count), bool(tracks), capability)
    return GroupMedia(prompts, tuple(images), tuple(videos), tuple(tracks), local_first, local_last,
                      local_pins, ",".join(slots), mode, route)


def relay_chunk_frames(media, scale, maximum, interval, ram_mib):
    """Bound host-side RGB storage. Tela retains the last result until the next render returns."""
    pixels = media["height"] * media["width"]
    output = pixels * scale * scale
    if "video" not in media:
        if (ram_mib - 2048) * MIB < output * 15:
            raise RuntimeError("Insufficient RAM for the RelayVSR IMAGE output.")
        return 1
    # Leave 2 GiB for the host, plus encoder lookahead and color conversion.
    available = (ram_mib - 2048) * MIB - output * 48
    bound = min(maximum, available // (6 * (pixels + output)))
    if bound < min(2, media["frames"]):
        raise RuntimeError("Insufficient RAM for RelayVSR. Reduce scale or input resolution.")
    if bound >= media["frames"]:
        return media["frames"]
    # Align the shared boundary frame to the native keyframe stride where possible.
    return 1 + ((bound - 1) // interval) * interval if bound > interval else bound
