# Tela node parameters

[简体中文](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.zh-CN.md) · [README](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/README.md)

## Tela H3 Sampler

| Input | Usage |
| --- | --- |
| Model | H3 diffusion model from ComfyUI's diffusion models directory. Its API key is `checkpoint`. |
| LoRAs | Optional. Connect **Tela LoRA Loader** to apply multiple LoRAs with per-LoRA strengths in order. |
| Text Encoder, Video VAE, Audio VAE | Select the matching H3 model files. |
| Width, Height | Output video resolution (divisible by 32, default 960×544). Total frame count is derived automatically from the connected Tela Window entries, Length, and Overlap. |
| Windows (`window_0`...) | Required, dynamically growing socket list. Connect one or more Tela Window nodes (or chain via Previous Windows). At least one window must supply a prompt. |
| Window Count | Defaults to `auto`. Set to `match_inputs` to lock one render window per connected Tela Window entry. |
| First Frame, Last Frame | Optional image anchors at the start or end. Hybrid mode uses native endpoints with Tela 0.5.12+ and FFmpeg tools, with frame pins as the compatibility fallback. |
| Keyframe Pins, Keyframe Until | Advanced. Enter one zero-based frame number or `none` per connected global reference image, e.g. `none,24`. Pinned images are submitted even if the prompt omits them. Until defaults to `0` to retain anchors throughout. Positive values release them below the chosen sigma and require a single window. |
| Reference Images, Reference Videos, Reference Audio | Optional ordered multimedia references. Video inputs accept VIDEO or image sequences at 24 fps. |
| Reference Selection | Defaults to `mentioned`, which submits only the references named in the prompts and their dependencies. Select `connected` to send all connected references. |
| Ref Image Size | Reference image sizing mode (default `auto`): `auto` uses Tela's native default; `match` targets the output video pixel budget; `max` preserves each reference image's native resolution. |
| Output Soundtrack | Optional track trimmed or padded to match the returned video's duration. It does not determine the reference mode. |
| Audio Mode | Defaults to `generate`. `none` skips native audio and its reference conditioning, returning no audio unless Output Soundtrack is connected. `forced` conditions on one reference audio track or one enabled reference video soundtrack. |
| Seed | Defaults to `1` with built-in `control_after_generate` (`fixed` / `increment` / `decrement` / `randomize`). Both controls disable automatically when an external INT is linked. |
| Sampler | Built-in menu with the ten supported Tela samplers. Defaults to `euler`. Legacy Sampler connections in older workflows take precedence. |
| Steps, Custom Sigmas | Defaults to 25 steps. When SIGMAS is linked, Steps syncs to the custom sigma count and disables automatically. |
| Scheduler | Defaults to `tela`. ComfyUI schedules include `simple`, `normal`, `sgm_uniform`, `karras`, and `exponential`. Custom Sigmas take precedence. |
| Video Shift, Audio Shift, Attention | The two clock shifts default to 12 and 3. Select `auto`, `dense`, or `spark` for Attention. |
| CFG, Negative Prompt | Advanced. CFG defaults to 1 and the negative prompt is empty. CFG above 1 enables the negative prompt and requires a single window. |
| VRAM Budget (GB) | Defaults to `0` to use available VRAM after the built-in 512 MiB reserve. A positive value caps the budget for this render. The API key is `vram_limit_gb`. |
| RAM Budget (GB) | Defaults to `0` for Tela's default, including `TELA_RAM_BUDGET`. Positive values set native `ram-budget` on Tela 0.5.9+. Set `TELA_SPILL_DIR` locally to choose the spill directory. |
| Use Reference Video Audio | Include the reference video's soundtrack. Off (`false`) by default. |
| SwiGLU Quant | Advanced (Tela 0.5.19+). Defaults to `true` for fused SwiGLU activation quantization in the quantized DiT MLP. Disable (`false`) for finer skin and grain texture on INT8 checkpoints. |
| Audio Lock Window | Advanced (Tela 0.5.19+). Partial dialogue lock interval in `forced` Audio Mode, e.g. `0.4s-2.8s` or `400ms-2800ms`. Locks only `[start, end)` from the forced audio track while regenerating ambience/SFX outside the window. |
| Plato Key | Advanced (Tela 0.5.19+). Optional Plato Key projection `.safetensors` from `models/plato_keys` or `models/text_encoders` to pair smaller Qwen3-VL 2B/4B/8B text encoders with H3 DiT checkpoints. |
| Dials | Optional (Tela 0.5.20+). Connect **Tela Dial Loader** to apply training-free steering vectors (`--dial`). |
| ControlNet | Optional (Tela 0.5.20+, single window). Connect **Tela ControlNet** for depth, pose, or Canny structure control (`--controlnet` / `--control`). |
| Spark Reblock Reuse | Advanced (Tela 0.5.20+). Defaults to `true` to reuse the previous sparse step's block ordering under Spark attention. Disable (`false`) on few-step distilled runs to recompute each sparse step. |
| Prompt-Only Refs | Advanced (Tela 0.5.20+). Comma-separated image/video references (e.g. `全局图像 1`, `<Video 1>`, or `s0,g0`) sent only to the prompt encoder, skipping Video VAE encoding and DiT reference tokens. Cannot be used on audio refs or pinned/first/last frames. |

The reference mode is inferred from the inputs, then displayed on the sampler. The sampler outputs Video Latent, Audio, Images, and Live Preview, in that order. **Inspect Model** checks `.comfy_quant`. **Repair copy** writes a `.tela-fixed.safetensors` file. **Repair in place** asks for confirmation before overwriting.

### Sampler and Scheduler

The **Sampler** decides how each step updates the latent. The **Scheduler** sets the noise level for each step. The built-in menu lists only the samplers supported by Tela.

| Sampler | Behavior |
| --- | --- |
| `euler` | Uses first-order Euler updates. A starting point for base H3 models. |
| `lcm` | Uses Latent Consistency sampling for compatible few-step distilled models. |
| `piflow` | Uses PiFlow updates for compatible pi-H3 models. |
| `res_2s` | Two-stage exponential Runge-Kutta (RES4LYF) 0-history sampler (Tela 0.5.19+). Works with all window blend modes. |
| `euler_ancestral` | Uses stochastic ancestral Euler and works with all window blend modes. |
| `res_multistep`, `dpmpp_2m`, `dpmpp_2m_sde`, `dpmpp_3m_sde`, `er_sde` | Multistep solvers with history. Use a single window or `pin` for multiple windows. |

| Scheduler | Behavior |
| --- | --- |
| `tela` (default) | Lets Tela build the schedule from the step count and Video Shift. |
| `simple` | Samples by index from the H3 flow sigma table that ComfyUI builds with the video shift. |
| `normal` | Samples evenly between the starting and ending timesteps, including the endpoint, then converts them to sigmas. |
| `sgm_uniform` | Samples evenly in a half-open timestep interval and converts the timesteps to sigmas. |
| `karras` | Distributes steps across the sigma range using a Karras curve. |
| `exponential` | Samples the log-sigma range at evenly spaced intervals. |

The node sends `shift=video_value/audio_value`, which defaults to `12/3`. With **Scheduler = tela**, Tela builds the video sigma schedule. **Custom Sigmas** overrides the video schedule. Audio Shift still controls the video-to-audio sigma mapping. The custom values must decrease strictly within `[0, 1]` and end at `0`. The step count is the sequence length minus one. [Tela CLI](https://github.com/sfumato-ai/tela/blob/v0.5.20/docs/cli.md#core-flags)

### Attention and Reference Selection

| Attention | Behavior |
| --- | --- |
| `auto` (default) | Uses Tela's engine defaults. |
| `dense` | Turns Spark off and uses dense attention. |
| `spark` | Requests Spark sparse attention. The kernel used depends on the device, engine, and inputs. |

| Reference Selection | Behavior |
| --- | --- |
| `connected` | Sends every connected reference within its assigned window scope. Prompts can describe the intended result without naming each reference. |
| `mentioned` (default) | Sends the references named in the prompts and their dependencies. Specify the material by its name or numbered tag. |

**Use Reference Video Audio** is off by default, so a reference video supplies only frames. Turn it on to use the video's soundtrack as audio conditioning. Separately connected reference audio remains available through the reference audio inputs.

## Tela Window

Chain the **Windows** output into the next node's **Previous Windows** input. Connect the final output to the sampler. Prompts are used in chain order. Additional windows reuse the last prompt.

| Input | Usage |
| --- | --- |
| Previous Windows | Optional earlier window settings and prompts. |
| Prompt | Prompt for the next window. Blank adds settings only. |
| Length | Window length in frames (default `90`, on the H3 `17n+5` grid). Total clip length is computed from window count, Length, and Overlap. |
| Window Overlap (frames) | Window overlap in frames (default `22`). Actual overlap follows the H3 frame grid and tail alignment. |
| Window Reference Images, Window Reference Videos | Optional references for this window. Global references remain available. |
| Overlap Blend | `inherit` uses the chain setting or `auto`. You can also set `pin`, `average`, or `warmup`. |

One render uses shared Length, Overlap, and Blend settings. With strict window count, the first window needs a prompt and later blank prompts reuse the preceding one.

### Overlap Blend

This setting determines how adjacent windows handle their overlap. Blending applies when the render has multiple windows.

| Option | Behavior |
| --- | --- |
| `inherit` (default) | Uses the configuration from another connected window. If all windows inherit, it uses `auto`. |
| `auto` | Selects `average` if a reference video is submitted to Tela, otherwise selects `pin`. |
| `pin` | Samples windows in sequence. The next window keeps the overlapping latent carried from the previous one and generates the following content. Use it when a shot should continue from the previous window. |
| `average` | Samples the windows that cover a position at each denoising step and blends their overlapping regions with weights. Use it when both windows should influence the seam. |
| `warmup` | Starts by carrying a small number of tail frames from window to window, then finishes with joint weighted blending. A six-step run uses four sequential steps and two joint steps. |

If Tela reports that sampler history is incompatible with joint blending, choose `pin` or use `euler` / `lcm`. [Tela window implementation](https://github.com/sfumato-ai/tela/blob/v0.5.6/native/src/models/h3/pack.cpp)

### Window Count

Set this on the sampler. By default, `auto` plans from connected windows and Length. For a single Tela Window with several `||` prompt segments, Tela tries to split the clip based on the segment count and available resources. `match_inputs` uses one window per connected entry. Local references also lock the count.

### Window references and external prompt editors

Reference names come from their input sockets. The first global image is `全局图像 1` and the first image on each window is `图像 1`. Type `@` in the prompt and select a connected reference. Sources with a preview appear as thumbnails. The picker inserts `@{全局图像 1}` or `@{图像 1}`. Later images in a batch have an extra suffix, such as `图像 1.2`.

Adding a window reference locks the number of render windows to the number of connected Tela Window entries, up to 64. An embedded soundtrack follows its video. Separate reference audio uses the sampler's global input. When there is exactly one guide video and one separate audio reference, Tela binds that track to the guide, so it follows the guide's scope.

An external editor can write the Tela Window `prompt` field or supply a STRING link. Write `@{全局图像 1}` or `@{视频 1}`, or use native `<Picture N>`, `<Video N>`, and `<Audio N>` tags. Use `@{视频 1.audio}` for the soundtrack of the first video in a window. Missing, out-of-window and ambiguous references are reported before weights are loaded. Each window displays its reference table once the sampler resolves the workflow. API clients can read the `references` event on `comfy-tela.status` or `window_references` in the completed sampler UI output. The outer `window` is one-based. A reference's `window` is zero-based, with `null` denoting a global reference.

`mentioned` filters the references after resolving all window prompts and renumbers them for Tela. The window table retains the authoring tags and shows the submitted tags. A soundtrack mention keeps its associated video. A video-only mention can skip its soundtrack. First and last frames and the fixed output soundtrack retain the behavior of their own sockets.

Limits apply after selection. Tela accepts up to 16 reference videos and 16 independent audio clips per render. Each window is also checked against the published MiniMax Ref2VA range for visible global and window references. The range is 9 images, 3 videos, 3 independent audio clips and 12 files total. Each video and standalone audio clip should be 2–15 seconds, with at most 15 seconds in each category. Exceeding the published model range produces a notice. Exceeding the engine cap stops preflight. If filtering leaves one video and one audio clip that was independent, the sampler reports Tela's automatic binding conflict.

## Tela LoRA Loader

Stacks multiple LoRAs and connects to the sampler's **LoRAs** input (or chains via **Previous LoRAs**). Supports `Toggle All`, per-row enable switches, searchable `.safetensors` picker from `models/loras`, per-row `branch` / `merge` mode toggle (defaults to `branch`, recommended for INT8/INT4 checkpoints), strength stepping (`◀ value ▶` or direct numeric edit), and drag-and-drop reordering via the `⋮⋮` handle. Enabled LoRAs are passed in order as `lora=<path>:<strength>[:branch]`.

## Tela Dial Loader

Stacks training-free steering vectors (Tela 0.5.20+) and connects to the sampler's **Dials** input (or chains via **Previous Dials**). Supports `Toggle All`, per-row switches, searchable `.safetensors` picker scanning `models/dials` and `models/loras/dials`, per-row `hold` / `free` toggle (`hold` orthogonalizes other dials against this vector), strength stepping, and drag-and-drop reordering. Enabled dials are passed as `dial=<path>:<strength>[:hold]`.

## Tela ControlNet

Configures MiniMax-H3 Fun ControlNet (v1/v2, Tela 0.5.20+) and connects to the sampler's **ControlNet** input. Select a pruned ControlNet `.safetensors` from `models/model_patches` or `models/controlnet`, connect a **Control Media** image or video (depth, pose, or Canny), and set **Strength**, **Start**, and **End** (`0 <= start <= end <= 1`). Requires a single sampling window, INT8/BF16 DiT weights, and `ffmpeg`/`ffprobe` on `PATH`.

## Tela Live Preview

Connect the sampler's **Live Preview** output to this node. **Preview Frames** sets the maximum frames per captured step (1–120, default 16). Set it to 1 for a still of the first frame. TAEH3 takes evenly spaced frames from the decoded clip, and Latent2RGB takes them from the latent sequence. Either mode uses fewer frames when the source is shorter than the limit.

Sampling captures a snapshot at each step when preview latents are available. While the decoder is busy, only the latest pending snapshot is kept for decoding. History retains the latest eight decoded previews, with up to 4 MiB of encoded frames each.

**Preview FPS** defaults to 8 and **Loop** defaults to on. Drag the slider on the picture to seek to a frame. Use the step slider or click the timing chart to review a captured step, and click **LIVE** to follow the latest one. If you change the preview settings while ComfyUI reuses the sampler's cached result, the preview node applies them to the final latent.

## Tela Engine Manager

Use **Check Engine** to check the current engine, **Auto Install** to install the official release, or **Update to 0.5.20** to upgrade an older managed runtime. Automatic downloads select `cu134` on CUDA 13.0+ drivers and `cu128` otherwise (`TELA_CUDA=cu134|cu128` overrides this). An administrator can configure a manual installation on the server with `TELA_EXECUTABLE`. Existing paths in `.runtime/config.json` are still read, with fallback to installed versions and the system PATH when invalid. Set `TELA_ALLOW_ENGINE_UPLOAD=1` in trusted deployments to enable uploads of the SHA-256 verified official `cu128` or `cu134` package for the server platform.

## Tela Model Inspector

Dedicated utility node for inspecting `.comfy_quant` metadata and checkpoint capability (`Hybrid`/`Ref2VA`/`FL2VA`/`T2VA`), with **Repair Copy** (`.tela-fixed.safetensors`) and **Repair In Place** actions.

API node IDs are `ComfyTelaH3Sampler`, `ComfyTelaWindow`, `ComfyTelaLoraLoader`, `ComfyTelaDialLoader`, `ComfyTelaControlNet`, `ComfyTelaPreview`, `ComfyTelaEngineManager`, and `ComfyTelaModelInspector`. Use ComfyUI's **Save (API Format)** to export the connected graph.
