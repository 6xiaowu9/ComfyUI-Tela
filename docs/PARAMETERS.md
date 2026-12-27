# Tela node parameters

[简体中文](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.zh-CN.md) · [README](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/README.md)

## Tela H3 Sampler

| Input | Usage |
| --- | --- |
| Model (`checkpoint`) | H3 diffusion model from ComfyUI's `diffusion_models` directory (also accepts a `STRING` link). |
| Text Encoder, Video VAE, Audio VAE | Select the matching H3 `.safetensors` model files (`text_encoder`, `video_vae`, `audio_vae`; each also accepts a `STRING` link). |
| Width, Height | Output video resolution (divisible by 32, default 960×544). Total frame count is derived automatically from the connected Tela Window entries, Length, and Overlap. |
| Windows (`window_0`...) | Required, dynamically growing socket list (1–32). Connect one or more **Tela Window** nodes (or chain via Previous Windows). At least one window must supply a prompt. |
| Attention (`attention`) | Defaults to `auto`. Select `auto`, `dense`, or `spark`. |
| Scheduler (`scheduler`) | Defaults to `tela`. ComfyUI schedules include `simple`, `normal`, `sgm_uniform`, `karras`, and `exponential`. Connected **Custom Sigmas** take precedence. |
| Ref Image Size (`ref_image_size`) | Reference image sizing. Defaults to `auto` (Tela native default); `match` targets the output video pixel budget; `max` caps the short edge at 2048 px without enlarging small images. Applies to global and window reference pictures, excluding first/last frames and videos. |
| Execution Mode (`execution_mode`) | Defaults to `native` continuous render, or experimental `grouped` sequential rendering. See [Long video](#long-video). |
| Windows Per Group (`group_size`) | Upper bound (`0–212`, default `6`) per group in `grouped` mode; `0` fits as many windows as budgets allow. |
| Group Continuation (`continuation`) | Cross-group strategy in `grouped` mode (`overlap_video`, `extend` on `0.5.21+`, `anchor`, or `independent`; defaults to `overlap_video`). |
| Return Latent (Video) (`return_latent`) | Defaults to `false`. Return `video_latent` (and allow preview regeneration) in native `video` mode. |
| Archive Latents (Video) (`archive_latents`) | Defaults to `false`. Save `base.mp4`, full H3 latent safetensors, and `manifest.json` under `output/tela_latents/`. |
| Seed (`seed`) | Defaults to `1` with built-in `control_after_generate` (`fixed` / `increment` / `decrement` / `randomize`). Both controls disable automatically when an external `INT` is linked. |
| Steps (`steps`) | Defaults to `25` (range `1–100`). When **Custom Sigmas** is linked, Steps disables automatically and displays the computed step count (inferred immediately for schedulers, bracketed/plain manual sigma lists, and common split/extend/pass-through chains, or updated on execution for opaque custom `SIGMAS` generators). |
| First Frame, Last Frame | Optional image anchors at the start or end (`first_frame`, `last_frame`). Hybrid mode uses native endpoints with Tela 0.5.12+ and FFmpeg tools, with frame pins as the compatibility fallback. |
| Reference Images, Reference Videos, Reference Audio | Optional ordered global references (`ref_image_*` up to 9, `ref_video_*` up to 3, `ref_audio_*` up to 3). Video inputs accept `VIDEO` or image sequences at 24 fps. |
| Output Soundtrack (`source_audio`) | Optional fixed `AUDIO` track trimmed or padded to match the returned video's duration. It does not determine the reference mode. |
| Legacy Sampler (`sampler`) | Optional `SAMPLER` or `STRING` link overriding **Sampler** (`native_sampler`, default `euler`). |
| Custom Sigmas (`sigmas`) | Optional `SIGMAS` schedule overriding **Steps** and **Scheduler**. Values must strictly decrease in `[0, 1]` and end at `0`. |
| LoRAs (`loras`) | Optional. Connect **Tela LoRA Loader** to apply multiple LoRAs with per-LoRA strengths in order. |
| Dials (`dials`) | Optional (Tela 0.5.20+). Connect **Tela Dial Loader** to apply training-free steering vectors (`--dial`). |
| ControlNet (`controlnet`) | Optional (Tela 0.5.20+, single window). Connect **Tela ControlNet** for depth, pose, or Canny structure control (`--controlnet` / `--control`). |
| Guidance (`guidance`) | Optional (Tela 0.5.21+, single window). Connect **Tela Guidance** for composable CFG (`--guidance`) and Skip-Layer Guidance (`--slg`). |
| Advanced Options (`advanced_options`) | Optional. Connect **Tela Advanced Options** to override `Sampler`, `Window Count`, `Reference Selection`, `Audio Mode`, `Output Mode`, VRAM/RAM budgets and reserves, CFG, socket-only Negative Prompt, shifts, quantization, Spark Reblock Reuse, Plato Key, keyframe release, Prompt-Only Refs, reference video audio tweaks, and grouped resume/OOM retry. |

Outputs in slot order: **Video Latent** (`0`), **Audio** (`1`), **Images** (`2`), **Live Preview** (`3`), **Video** (`4`), **Render Info** (`5`), and **Tela Latent** (`6`). Connect **Tela Latent** (`6`) to **Tela Latent Decode** for decoupled two-stage streaming decode with persistent on-disk latent caching. Connect **Render Info** (`5`) to **Tela Render Info** to inspect the inferred reference mode, live phase progress, resource estimates, window layout, and warnings. Checkpoint `.comfy_quant` inspection and repair live on **Tela Model Inspector**.

## Tela Latent Decode

Standalone streaming decoder node (`ComfyTelaLatentDecode`) under `Tela/H3` (requires Tela `0.6.1+` with the official `tela` CLI executable). Accepts either a wired **Tela Latent** (`TELA_LATENT`) handle from `Tela H3 Sampler` or a manual **Latent Path** pointing to any `manifest.json`, archive folder, or `tela_av_latent_v1` `.safetensors` file (absolute or relative to ComfyUI `output/`). Runs `tela decode` in a clean process with chunked `VideoWriter` streaming (~177 MiB RGB staging for 928×1664).

| Input | Default | Usage |
| --- | --- | --- |
| Tela Latent · `tela_latent` | — | Optional `TELA_LATENT` handle from `Tela H3 Sampler`. Takes precedence over Latent Path when connected. |
| Latent Path · `latent_path` | `""` | Optional path to `manifest.json`, bundle directory, or `.safetensors` (relative to `output/` or absolute) for crash recovery or re-encoding. |
| Video VAE · `video_vae` | `(auto from latent)` | Automatically uses the Video VAE recorded in the handle / `manifest.json`, or override with a specific `.safetensors` in `models/vae`. |
| Audio VAE · `audio_vae` | `(auto from latent)` | Automatically uses the Audio VAE recorded in the handle / `manifest.json` when audio latents are present (skipped when a fixed/override soundtrack is used). |
| Video VAE Precision · `vae_precision` | `auto` | Auto-detects FP16 vs INT8 Video VAE checkpoints (`auto`), or explicitly sets `--quant vae-video-dec=<value>` (`int8`, `int8:bf16`, `int4`, `fp16`). |
| Video Codec · `video_codec` | `auto` | Output H.264 encoder: `auto` (prefers `h264_nvenc` when available), `libx264`, or `h264_nvenc`. |
| CRF · `crf` | `16` | Quality level (`0–51`; `0` = lossless, `16` = default high quality). |
| Pixel Format · `pix_fmt` | `yuv420p` | `yuv420p` or `yuv444p`. |
| Video Preset · `video_preset` | `""` | Optional FFmpeg encoder preset (e.g. `medium`/`fast` for `libx264`, `p4` for `h264_nvenc`). |
| VRAM Budget (GB) / RAM Budget (GB) | `0.0` | Optional decode-process `--vram-budget` and `--ram-budget` caps (`0` = engine default). |
| Save Base Video To Archive · `save_base_video` | `true` | Updates `base.mp4` and `status: "decoded"` in the latent bundle directory when decoding a manifest archive. |
| Override Soundtrack · `source_audio` | — | Optional `AUDIO` track muxed losslessly (`-c:v copy`) instead of decoded audio. |

Outputs in slot order: **Video** (`0`), **Audio** (`1`, extracted lazily only when connected), **Images** (`2`, expanded lazily only when connected), **Manifest Path** (`3`), and **Decode Info** (`4`).

## Tela Advanced Options

Optional override node (`ComfyTelaAdvancedOptions`) under `Tela/H3` that connects to `Tela H3 Sampler` or `Tela Video Dub`'s **Advanced Options** input. When unconnected, the sampler uses the defaults listed below. All 27 inputs are optional; when connected, they override the sampler defaults (**Legacy Sampler** on `Tela H3 Sampler` still takes precedence over **Sampler** when linked). Direct Python callers and legacy API payloads passing these keys inline on `ComfyTelaH3Sampler` remain accepted.

| Input | Default | Usage |
| --- | --- | --- |
| Sampler · `native_sampler` | `euler` | Built-in socketless menu of supported Tela samplers. Overridden when **Legacy Sampler** is linked on `Tela H3 Sampler`. |
| Window Count · `window_count` | `match_inputs` | Locks one render window per connected **Tela Window** entry by default. Switch to `auto` to allow splitting a single window via `||` prompt segments. |
| Reference Selection · `reference_selection` | `mentioned` | Submits only the references named in prompts and their dependencies. Select `connected` to send all connected references. |
| Audio Mode · `audio_mode` | `generate` | `generate` synthesizes native audio; `none` skips native audio and its reference conditioning (unless Output Soundtrack is connected); `forced` conditions on one reference audio track or one enabled reference video soundtrack. |
| Output Mode · `output_mode` | `auto` | `auto` selects `latent_only` when only **Tela Latent** is wired, two-stage streaming `video` when **Video** is wired (on Tela 0.6.1+), otherwise `images`. Explicit options: `video`, `video_stream` (requires Tela 0.6.1+ CLI), `latent_only` (sample & persist Latent Bundle only), or `images`. |
| VRAM Budget (GB) · `vram_limit_gb` | `0.0` | `0` uses available VRAM after reserve. Positive values cap the render's VRAM budget (automatically clamped to detected GPU VRAM in the UI). |
| RAM Budget (GB) · `ram_budget_gb` | `0.0` | `0` uses Tela's default, including `TELA_RAM_BUDGET`. Positive values also cap the plugin RAM estimate and pass `ram-budget` on Tela 0.5.9+. Set `TELA_SPILL_DIR` locally to choose the spill directory. |
| VRAM Reserve (GB) · `video_vram_reserve_gb` | `0.0` | Safety headroom subtracted from free VRAM in all modes. |
| RAM Reserve (GB) · `video_ram_reserve_gb` | `0.0` | H3 preflight uses the larger of this setting and Tela's automatic reserve. A host reporting 32 GiB total reserves about 4 GiB by default. |
| CFG · `cfg` | `1.0` | Classifier-free guidance (`1–100`). Values above `1` require a non-empty Negative Prompt and a single sampling window. |
| Negative Prompt · `negative_prompt` | — | Optional socket-only `STRING` input (no inline text box). Required (non-empty) when `cfg > 1`. |
| Video Shift · `video_shift` | `12.0` | Video flow clock shift (`0.1–40`). |
| Audio Shift · `audio_shift` | `3.0` | Audio clock shift (`0.1–40`), still applied when Custom Sigmas are supplied. |
| SwiGLU Quant · `swiglu_quant` | `false` | Tela 0.5.19+ when disabled. Fused SwiGLU activation quantization in the quantized DiT MLP. Disabled by default (`false` → `swiglu-quant=off`) for finer skin and grain texture on INT8 checkpoints; enable (`true`) on older engines or for maximum quantized throughput. |
| Spark Reblock Reuse · `spark_reblock_reuse` | `true` | Tela 0.5.20+. Reuse the previous sparse step's block ordering under Spark attention. Disable (`false`) on few-step distilled runs (`<= 4` steps with multiple windows emits a warning). |
| Refiner Residency · `refiner_residency` | `auto` | Tela 0.5.21+. `host` keeps H3's text refiner and conditioning projection in ~1.5 GiB of system RAM to free VRAM for `:branch` LoRAs. |
| CUDA Graph · `cuda_graph` | `off` | Tela 0.5.21+. Opt-in static-shape DiT CUDA Graph capture (`off`, `auto` for `<= 16,384` tokens, or `on`). |
| Step Cache · `step_cache` | `off` | Tela 0.5.24+. Zero-knob step-level DiT cache (`off` or `liteca`, 1.7×–1.8× faster on 10+ step deterministic ODE runs with `euler`, `piflow`, `res_multistep`, or `dpmpp_2m`). Rejected with Spectral Tracing or ControlNet; auto-bypassed with a Render Info warning for `< 10` steps, stochastic/`res_2s` samplers, SLG, `keyframe_until > 0`, partial `audio_lock_window`, or multi-window/grouped runs. |
| Prefix Noise Aug · `prefix_noise_aug` | `0.0` | Tela 0.6.0+. Asymmetric flow-matching noise augmentation (`0.0–0.5`, e.g. `0.05–0.10`) applied to pinned video prefix frames (`--extend` and `--window-blend pin`/`warmup`) while keeping reference images and output pinning clean. Rejected with Tela Video Dub (`--dub`). |
| Plato Key · `plato_key` | `(none)` | Tela 0.5.19+. Optional Plato Key projection `.safetensors` from `models/plato_keys` or `models/text_encoders` for smaller Qwen3-VL 2B/4B/8B text encoders. |
| Keyframe Until · `keyframe_until` | `0.0` | `0` retains keyframes throughout. Positive values (`0–1`) release them below this sigma and require a single window. |
| Prompt-Only Refs · `prompt_only_refs` | `""` | Tela 0.5.20+. Comma-separated image/video references (e.g. `全局图像 1`, `<Video 1>`, or `s0,g0`) sent only to the prompt encoder, skipping Video VAE encoding and DiT reference tokens. Cannot be used on audio refs or pinned/first/last frames. |
| Use Reference Video Audio · `use_guide_audio` | `false` | Include the reference video's soundtrack as audio conditioning. |
| Audio Lock Window · `audio_lock_window` | `""` | Tela 0.5.19+. Partial dialogue lock interval in `forced` Audio Mode, e.g. `0.4s-2.8s` or `400ms-2800ms`. Locks only `[start, end)` while regenerating ambience/SFX outside the window. |
| Resume Groups · `resume_groups` | `false` | Retain verified groups under `__tela/jobs` for recovery after interruption. |
| Retry Group OOM · `retry_group_oom` | `true` | Retry a confirmed memory allocation failure once in `grouped` mode after tightening settings. |
| Reuse Cached Latent · `reuse_cached_latent` | `true` | Reuse a verified persistent Latent Bundle under `output/tela_latents/` when models, media, parameters, and seed match, skipping DiT sampling across reruns and restarts. |

### Long video

Disconnect **Images** and connect **Video → Save Video** (MP4, codec auto; output index `4` in API workflows). Because **Output Mode** defaults to `auto` in **Tela Advanced Options**, file output is chosen automatically (or set `video` explicitly). **Execution Mode**, **Windows Per Group**, **Group Continuation**, **Return Latent (Video)**, and **Archive Latents (Video)** live directly on `Tela H3 Sampler`; **Output Mode**, **VRAM/RAM Reserve**, **Retry Group OOM**, and **Resume Groups** live on **Tela Advanced Options**. The file stays in ComfyUI temp storage until saved. Downstream nodes that extract all frames can still require substantial RAM.

| Setting | Behavior |
|---|---|
| Output Mode · `output_mode` | Defaults to `auto`, which selects file output when a Video connection is detected. `video` sends up to eight frames at a time to FFmpeg after native rendering and produces H.264 MP4 at 24 fps (requires ffmpeg with libx264 and ffprobe on PATH, plus AAC for sound). `images` returns an image batch and allows upstream caching. Choose either Images or Video. |
| Return Latent (Video) · `return_latent` | Off by default (`Tela H3 Sampler`). Enable in native video mode to return the latent and regenerate previews. Otherwise only captured previews remain. Connecting Audio requests a full audio tensor. Video and auto modes re-execute to check downstream demand. |
| Archive Latents (Video) · `archive_latents` | Off by default (`Tela H3 Sampler`). Save the pre-upscale video and full H3 latents for each render. Available in native and grouped video modes independently of Return Latent and Resume Groups. |
| VRAM Reserve / RAM Reserve · `video_vram_reserve_gb` / `video_ram_reserve_gb` | Both default to `0.0` GiB in all modes (**Tela Advanced Options**). The planner uses the smaller of the positive budget and free memory after reserve. Connect **Tela Render Info** to view stage estimates, the window table, and minimum system-wide free memory sampled about twice per second during rendering. Short spikes may be missed. |
| Execution Mode · `execution_mode` | Default `native` (`Tela H3 Sampler`) retains the full RGB buffer in Tela and supports up to 3609 frames. Experimental `grouped` runs sequential workers with native blending inside each group. Motion and audio can change at cuts. |
| Windows Per Group · `group_size` | Upper bound of `6` by default (`Tela H3 Sampler`). Zero selects the largest group within budget. Reducing group size mainly lowers host RAM. For single-window VRAM pressure reduce window length or resolution. |
| Group Continuation · `continuation` | Defaults to `overlap_video` (`Tela H3 Sampler`; ignored in `native` mode). `extend` (Tela 0.5.21+) locks the overlap frames natively in latent space via `--extend`: on Tela `0.6.0+` it writes a lossless `tela_av_latent_v1` overlap bridge (`extend-N.safetensors`, zero VAE round-trip), while `0.5.21–0.5.26` falls back to a lossless `extend-N.mkv` clip (also locking audio when the overlap is on the `39+51k` grid such as `39` or `90`, and working across FL2VA/Ref2VA/Hybrid checkpoints without consuming a reference video slot). `overlap_video` supplies the previous group's raw overlap as a guide for the first window in the next group, requiring explicit multiple **Tela Window** entries, video-reference support, and additional storage. `anchor` uses the previous group's frame at the next group's start as a first frame with a compatible model. `independent` starts each group fresh. The seed is incremented by the zero-based global window offset. Sampling state is not restored across groups. |
| Retry Group OOM · `retry_group_oom` | Enabled for grouped mode by default. A confirmed allocation failure can trigger one retry of that group after a fresh resource check, disabling previews or tightening existing budgets. No retry on unknown errors, insufficient resources or unchanged settings. Windows, seed and resolution stay fixed. |
| Resume Groups · `resume_groups` | Off by default. Retains verified clips, PCM and continuation media under `__tela/jobs` in the ComfyUI user directory on interruption. Requeue with a fixed seed and matching models, settings and group layout. Rebuilds from the first damaged group. Success removes intermediate media. To clear one interrupted job from the plugin directory run `python video_io.py --clear-incomplete /path/to/__tela/jobs/JOB_HASH`. Active jobs are locked. |

**Example**. Chain 24 Tela Window nodes with Length 90 and Overlap 22. Set `video`, `grouped` and a group size of 6. With sufficient resources this produces 4 groups and 1654 frames after trimming three overlaps. Generated audio is trimmed on the global sample clock. Use Output Soundtrack for a continuous track.

The [three-window API example](long-video.api.json) renders 226 frames at 960×544 with two windows per group and anchor continuation. Replace the four model filenames with local choices. To try the full sequence first and allow splitting, select `grouped` and set `group_size=0`.

**Grouped mode limits**

- Chain multiple Tela Window entries or split prompts with `||` inside one window with Window Count set to auto. Use explicit windows for scoped references, match_inputs or overlap_video. Locked windows accept one prompt each. Blank locked windows repeat the previous prompt. Set CFG to 1 and Keyframe Until to 0. Use native for ControlNet or full latent output. Each render still holds the group's entire RGB buffer.
- Global and local pictures, videos, keyframe pins and Prompt-Only Refs are supported. First and last frames apply at their respective endpoints. Full-duration global video guides follow the global timeline. Short and scoped guides start at their own beginning. File-backed VideoFromFile guides decode in short batches. Upstream IMAGE tensors can still consume substantial memory.
- Generated audio is trimmed at overlaps. Forced mode requires one standalone global audio reference. Each group receives a slice padded with silence as needed. Outside Audio Lock the group generates audio and cannot reference the removed track. Standalone window audio requires one window per group because the ABI lacks an audio mask. Groups that would accidentally bind one independent track to a single guide fail preflight.
- `group_stats` records frame offsets, trims, seeds, worker and engine opening times, stage-level free-memory observations and retry reasons. Samples can miss short-lived peaks.

### Archiving latents for later edits

Enable **Archive Latents (Video)** on `Tela H3 Sampler` while routing to the **Video** output (`Output Mode` defaults to `auto` in **Tela Advanced Options**, or set `video` explicitly). Keep **Return Latent (Video)** off in grouped mode. **Tela Render Info** displays `output/tela_latents/<run ID>/manifest.json`, and the `latent_archive` field (in **Tela Render Info**'s `JSON` output and `tela[0].latent_archive`) is relative to ComfyUI's output directory. The archive persists even if downstream upscaling fails.

- `base.mp4` contains the H.264 output before RelayVSR with the selected soundtrack. For a local edit, extract the affected interval with surrounding frames and use Tela's video canvas with a mask.
- `latent-N.safetensors` follows the [Tela AV format](https://github.com/sfumato-ai/tela/blob/v0.5.20/native/apps/tela/render.cpp#L93-L116). It contains the final FP32 `video` tensor shaped `[24,T,H/16,W/16]` and `audio` when supplied by the engine. An external Output Soundtrack only replaces the video soundtrack. Native runs produce one file. Grouped runs keep each group's full overlap. Direct concatenation cannot reconstruct a single native latent.
- `manifest.json` records geometry, model names, group seeds, window offsets, frame ranges and SHA-256 hashes. Find a zero-based frame using `output_start <= frame < output_end_exclusive`. Its local frame is `frame - start_frame`. After re-rendering a group, discard its first `skip` frames before replacement. With four 90-frame windows per group and 22-frame overlap, group two starts at 272 and contributes frames 294 through 565. Frame 360 is local frame 88.

Keep the workflow, prompts and references separately. Final latents omit intermediate sampler state. Tela 0.5.20 can read a matching latent via `--canvas` with the original dimensions and length. [Masks and FaceFix require a media canvas](https://github.com/sfumato-ai/tela/blob/v0.5.20/native/src/models/h3/pipeline/inpaint.cpp#L98-L108). ComfyUI Load Latent uses a different format. Local editing and automatic replacement are outside the archive feature.

### Sampler and Scheduler

The **Sampler** (in **Tela Advanced Options**, default `euler`; overridden when **Legacy Sampler** is linked on `Tela H3 Sampler`) decides how each step updates the latent. The **Scheduler** (on `Tela H3 Sampler`) sets the noise level for each step. The built-in menu lists only the samplers supported by Tela.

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

The node sends `shift=video_value/audio_value`, which defaults to `12/3` (configure in **Tela Advanced Options**). With **Scheduler = tela**, Tela builds the video sigma schedule. **Custom Sigmas** overrides the video schedule. Audio Shift still controls the video-to-audio sigma mapping. The custom values must decrease strictly within `[0, 1]` and end at `0`. The step count is the sequence length minus one. [Tela CLI](https://github.com/sfumato-ai/tela/blob/v0.5.20/docs/cli.md#core-flags)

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

**Use Reference Video Audio** (in **Tela Advanced Options**) is off by default, so a reference video supplies only frames. Turn it on to use the video's soundtrack as audio conditioning. Separately connected reference audio remains available through the reference audio inputs.

## Tela Window

Chain the **Windows** output into the next node's **Previous Windows** input. Connect the final output to the sampler. Prompts are used in chain order. Additional windows reuse the last prompt.

| Input | Usage |
| --- | --- |
| Previous Windows | Optional earlier window settings and prompts. |
| Prompt | Prompt for the next window. Blank adds settings only. |
| Length | Window length in frames (default `90`, on the H3 `17n+5` grid). Total clip length is computed from window count, Length, and Overlap. |
| Window Overlap (frames) | Window overlap in frames (default `22`). Actual overlap follows the H3 frame grid and tail alignment. |
| Window Reference Images, Window Reference Videos, Window Reference Audio | Optional references scoped to this window (`ref_image_*` up to 9, `ref_video_*` up to 3, `ref_audio_*` up to 3). Global references remain available. |
| Overlap Blend | `inherit` uses the chain setting or `auto`. You can also set `pin`, `average`, or `warmup`. |
| Enable Keyframe Pins, Keyframe Pins | Advanced. Enable per-image frame pinning for this window's **Window Reference Images**, entering zero-based frame numbers within the window or `none` (e.g. `none,24`). Pinned images are submitted even if omitted from the prompt. |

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

Set this in **Tela Advanced Options**. By default, `match_inputs` uses one render window per connected **Tela Window** entry. Switch to `auto` to plan from connected windows and Length—for a single Tela Window with several `||` prompt segments, Tela tries to split the clip based on the segment count and available resources. Local references also lock the count.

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

Configures MiniMax-H3 Fun ControlNet (v1/v2, Tela 0.5.20+) and connects to the sampler's **ControlNet** input. Select a pruned ControlNet `.safetensors` from `models/model_patches` or `models/controlnet`, connect a **Control Media** image or video (depth, pose, or Canny), and set **Strength**, **Start**, and **End** (`0 <= start <= end <= 1`). Requires a single sampling window, a pruned INT8/BF16 H3 checkpoint (unpruned Comfy-Org checkpoints are rejected with ControlNet), and `ffmpeg`/`ffprobe` (on `PATH` or via `TELA_FFMPEG` / `TELA_FFPROBE`).

## Tela Spectral Tracing

Connect **Tela Spectral Tracing** to the matching H3 Sampler input to enable automatic coarse-to-fine diffusion (Tela 0.5.23+; `speed` / `speed_fixed` requires Tela 0.5.24+). Use one native window, optionally with Spark. For long videos disconnect it or select `off` to use engine defaults.

In `on` and `speed` modes, Delta is the noise threshold (default `0.01`, in `(0, 0.25]`) and Min Scale accepts `0` for auto or a fraction up to `1`. `speed` (Tela 0.5.24+) also shrinks dense reference images via 2D-DCT on coarse steps (`+0 B` VRAM, zero audio drift). In `fixed` / `speed_fixed` modes, set Schedule to scales such as `0.65@0,1.0@2` or latent HxW such as `30x52@0,46x80@2` (automatically encoded as `on:<schedule>` / `speed:<schedule>` on Tela 0.5.24+ and `fixed:<schedule>` on Tela 0.5.23). Start at step 0, keep sizes nondecreasing and use steps below the effective step count.

Use one prompt without `||` segments. The sampler socket flags multiple windows, grouped mode, ControlNet, or LiteCa Step Cache, and execution checks again. Disable ControlNet, LiteCa Step Cache, Guidance stages and SLG, and set Keyframe Until to 0. Supported samplers are `euler`, `lcm`, `piflow`, `res_multistep` and `dpmpp_2m`. Render Info records the option in `spectral` or null when omitted.

## Tela Guidance

Configures composable CFG guidance (`--guidance`) and Skip-Layer Guidance (`--slg`) for Tela 0.5.21+ and connects to `Tela H3 Sampler` or `Tela Video Dub`'s **Guidance** input (single window only; incompatible with `grouped` mode).

- **CFG stages (`--guidance`, requires `CFG > 1.0` in `Tela Advanced Options`)**: choose `CFG Mode` (`linear`, `zero-star` with optional `Zero-Star Init Zero`, or `apg` with `APG Eta`, `APG Norm Threshold`, and `APG Momentum`), optionally enable `TCFG`, and set `CFG Norm Strength > 0` with `CFG Norm Stage` (`post` or `pre`).
- **Skip-Layer Guidance (`--slg`)**: enter DiT block indices/ranges in `0..49` in `SLG Blocks` (e.g. `7,8,9` or `7..9`; empty disables SLG), plus `SLG Scale`, `SLG Start`/`SLG End` (`0 <= start <= end <= 1`), and `SLG Rescale`. Cannot be combined with `ControlNet`.

## Tela Video Dub

Lossless Video-to-Audio dubbing (`ComfyTelaVideoDub`, requires Tela 0.5.21+ and `ffmpeg`/`ffprobe` with AAC). Locks 100% of the source video latents via `--dub`, skips Video VAE decoding, generates synchronized stereo audio, and remuxes the original video bitstream with `-c:v copy`.

- Wire a source **Video** (at least 5 frames at 24 fps), describe the target sound/speech in **Prompt**, and optionally connect **Reference Audio** (`<Audio 1>`…), **LoRAs**, **Dials**, **Guidance**, or **Tela Advanced Options**.
- To preserve a dialogue slice while regenerating surrounding ambience/SFX, connect **Partial Lock Audio** (or omit it to lock from the source video's own track) and set **Audio Lock Window** (e.g. `0.4s-2.8s`) in **Tela Advanced Options**.
- Outputs the losslessly remuxed **Video**, generated **Audio**, and **Render Info**.

## Tuning recommendations

For routine renders, you usually only need to check **SwiGLU Quant** (based on DiT quantization and LoRA mode) and **Spark Reblock Reuse** (based on whether you use a few-step distilled schedule). Leave the other four disabled or blank until a shot calls for them.

| Scenario | SwiGLU Quant | Spark Reblock Reuse | Plato Key | Extras |
| --- | --- | --- | --- | --- |
| Multi-step INT8 (quality) | `false` | `true` | `(none)` | Leave off; add `Dials` for light styling |
| Few-step distilled (4–8 steps) | `false` (INT8) / `true` (INT4) | Start `true`; try `false` if flickering | `(none)` | A/B `Spark Reblock Reuse` with a fixed seed |
| INT4 / W4A8 (low VRAM) | `true` | `true` | Prefer 32B INT4 with `(none)` | Move secondary/mood refs to `Prompt-Only Refs` |
| Very tight VRAM / RAM | `true` (INT4) / as needed (INT8) | `true` | Pair 4B or 2B with matching key | Trim pixel refs via `Prompt-Only Refs` |
| Structure control & style steering | Match checkpoint above | Match step count above | Match memory tier above | Single-window `ControlNet`; 1–3 `Dials` last |

- **SwiGLU Quant**: Setting `false` (`swiglu-quant=off`) writes quantized DiT SwiGLU activations in BF16 before quantizing them in a separate `linear::quantize()` pass (only `dit=bf16` leaves MLP activations unquantized). Keep `false` on **INT8** with no LoRA or `merge` LoRAs for finer skin and film-grain texture. On **INT8** with the default `branch` LoRA mode, Tela already drops the fused kernel to `OFF(branch_lora)`. On **INT4 / W4A8** without LoRA branches, the fused and split paths are bit-exact, so switch back to `true` to avoid losing speed for zero quality gain. Blackwell **NVFP4** always reports `OFF(mode)`. Tela versions older than 0.5.19 require `true`.
- **Spark Reblock Reuse**: Takes effect only when Spark sparse attention is actually active (`attention` set to `spark`, or selected by `auto`, once token rows reach `min_rows = 12288`); it is a no-op under `dense`. Keep `true` for standard 20–32 step runs. For 4–8 step distilled setups (AnyFlow 2.0, pi-H3 1.5, Pika H3 Flex, Viggle Remake, LightX2V 8-step, FastH3 Omni), treat it as a fixed-seed A/B switch and try `false` if you see motion flicker, layout drift, or soft edges.
- **Plato Key**: Required whenever the Qwen3-VL text encoder's hidden size is not `5120` (2B / 4B / 8B) and must match dimensions. If ~15 GB fits for the text encoder, prefer a quantized 32B checkpoint with `(none)`—32B INT4/W4A8 is 14.73 GB and Blackwell 32B NVFP4-AWQ is 15.69 GB, smaller than or comparable to 8B (15.04 GB) without cross-model projection loss. Plato Key pays off most with 4B (8.10 GB) or 2B (3.63 GB, usable down to roughly a 3 GB VRAM budget). For multimodal Ref2VA prompts, pick a dual-modality key with vision projection (`weight_vision` or `vision_R`) and preferably `token0_sink`.
- **ControlNet**: Defaults to `strength = 1.0`, `start = 0.0`, `end = 1.0` (Tela's 20-step Euler depth example uses `1.5` / `0.0` / `0.75`). The branch runs on steps where `shift(1 - end) <= sigma_s <= shift(1 - start)` using **Video Shift**. Starting around `start = 0.0` and `end = 0.7–0.8` leaves late steps to plain DiT for cleaner texture and lighting; raise `strength` to `1.2–1.5` if depth/pose tracking feels loose, or lower it to `0.6–0.9` with an earlier `end` if Canny looks stiff. Match aspect ratio and duration to `Width` / `Height` beforehand (`fit_cover` center-crops the input, short videos hold their final frame, and a still holds throughout). Full INT8 v2 (10 blocks) is ~4.3 GB of weights plus one `rows × 5376` BF16 buffer and always runs dense attention; on Tela 0.6.0+ tight VRAM (8–24 GiB) automatically streams non-resident ControlNet blocks via a disjoint Ring buffer (~58 MiB always-resident header), or you can switch to v1 (5 blocks) / lower `end`. Still limited to single-window `native` video runs on INT8 / BF16 DiT weights.
- **Dials**: Requires Tela 0.5.20+ and a checkpoint declaring `supports_dials`. Start a single dial in `free` mode at `1.0` against a fixed-seed baseline (typical heuristic ranges: `0.3–0.8` subtle nudge, `1.0–2.0` stronger styling, `-0.5` to `-1.5` suppression). Keep stacks small (1–3 dials), mark only the primary direction you want protected as `hold` (leaving others `free`), avoid locking every row, and use per-row toggles to isolate interference.
- **Prompt-Only Refs**: Leave empty by default; use it to save VRAM/compute and reduce pixel copying. Good fits are mood, lighting, composition, style references, secondary props, or videos meant purely for semantic/motion concepts. Keep character sheets that lock face/wardrobe, exact products/logos, and frame-aligned primary driving videos out of this field (audio refs, first/last frames, and pinned keyframes are disallowed). Under the default `mentioned` mode, only list references actually cited in the prompt. If Ref2VA still copies `<Video 1>` verbatim (especially at `cfg = 1.0` with a 6-step distilled LoRA), switch from a short single-sentence prompt to the structured six-section format.

When dialing in a shot, fix the seed and change one parameter at a time in order: weights and precision (`SwiGLU Quant`, `Plato Key`), reference scope and structure (`Prompt-Only Refs`, `ControlNet`), then steering and temporal stability (`Dials`, `Spark Reblock Reuse`).

## Tela RelayVSR

Upscale decoded video or one image. Wire **Video → Tela RelayVSR → Video → Save Video** (**Output Mode** defaults to `auto` in **Tela Advanced Options**, or set `video` explicitly). Alternatively start with Load Video and replace `input.mp4` in the [×4 API example](relayvsr.api.json). For a still use **Load Image → Tela RelayVSR → Image → Save Image**. Connect only the matching output. Use Create Video to assign a frame rate to an image batch.

| Setting | Usage |
| --- | --- |
| Scale | `x2` requires Tela 0.5.19+, `x4` requires 0.5.20+. A 960×544 source becomes 1920×1088 or 3840×2176. |
| RelayVSR Model | Supply weights under `models/upscale_models` or `models/diffusion_models`. Auto looks for the selected scale, e.g. `relayvsr_x4_lightx2v_int8_convrot.safetensors`, preferring INT8 ConvRot, BF16, then FP16. |
| Flash VAE | Supply the matching decoder in `models/vae`, e.g. `relayvsr_flash_vae_x4_fp32.safetensors`. Auto prefers FP32, BF16, then FP16. For ×2 replace `x4` with `x2` in both names. Select nonstandard names manually. |
| Detail / Interval / Seed / Quant | Residual strength from 0 to 1 (default 1), keyframe stride (default 15), seed shared across chunks and `auto`, `int8` or `bf16` quantization. |
| Chunk Frames / VRAM Budget | Up to 61 frames per native call by default, reduced to fit available host RAM. Zero uses free VRAM minus 512 MiB. Set a smaller cap if needed. |

PyAV decodes file-backed video in chunks. One worker reuses the model and streams output to FFmpeg. Chunks share one frame, written once. Temporal context resets can cause visible changes at boundaries. Prefer constant frame rate input. Output is H.264 MP4 at the source average rate. The first audio stream is copied for untrimmed AAC or encoded as AAC otherwise. File inputs honor trim and crop directly. ComfyUI stages in-memory sources in a temporary file.

×4 produces 16 times the input pixel count. Chunking limits RGB buffer growth. Try 31 or 16 frames to reduce memory use. If a single frame still exceeds available resources, reduce the source resolution or use ×2. Test seams and GPU memory on a short clip first.

## Tela Live Preview

Connect the sampler’s **Live Preview** output to this node. Preview uses native TAEH3 exclusively and requires Tela 0.5.22+. Save the [9.9 MB INT8 decoder](https://huggingface.co/sfumato-ai/TAEH3/resolve/main/taeh3_decoder_int8.safetensors) as `models/vae_approx/taeh3_decoder_int8.safetensors` and refresh the model list. **TAEH3 Model** set to `auto` prefers this file in `vae_approx` or `vae`. You can also select a local TAEH3 safetensors file. The plugin does not download preview weights.

**Preview Frames** caps the number of frames per step (1–120, default 16). Set it to 1 for the first frame. The engine adjusts the decode rate to the clip length and frame limit. **Max Resolution** and **JPEG Quality** control the images sent to the UI. While JPEG encoding is busy, only the latest pending snapshot is kept. History holds the last eight previews, up to 4 MiB each.

**Preview FPS** (default 8) and **Loop** (on by default) control playback. Drag the image slider to seek, review steps with the step slider or timing chart, and click **LIVE** to follow the latest step. Run the sampler again after changing the model, frame limit or image settings. Previews cannot be regenerated from cached final latents. If the engine, model or native frames are unavailable, the node displays a message and generation continues. Disconnect the preview node to disable preview.

## Tela Render Info

The H3 peak estimate includes the full decoded RGB buffer (width × height × frames in this group × 3 bytes), even for Video output. The plugin checks free RAM against RGB plus reserve before worker launch, on the sampling start event and on the first step event of multi-step sampling. Insufficient headroom stops the job early. Transient pressure can cause a conservative stop, and later changes in memory use can still cause decode failure.

When Tela 0.5.22+ warns that a low step count without an active LoRA may leave video under-denoised and audio quiet, Render Info displays the warning and includes it in the JSON `warnings` array. Identical messages appear once per run. Sampling settings stay unchanged.

Dedicated display and status node (`ComfyTelaStatus`, output node). Connect `Tela H3 Sampler`'s **Render Info** output (slot `5`, `TELA_STATUS`) to this node's **Render Info** input.

- **Output**: **JSON** (`json`, `STRING`) emits the pretty-printed UTF-8 completion summary JSON (`ensure_ascii=False, indent=2`) for downstream logging or inspection nodes.
- **Header**: Shows the resolved reference mode and declared capability badge (when available), live phase badge (`Idle`, `Running`, `Downloading`, `Preparing`, `Group i/N`, `Encoding`, `Decoding`, `Writing`, `Sampling`, `Done`, `Cancelled`, `Error`), and a **Copy JSON** button once complete.
- **Progress & status line**: Displays download progress/speed, planned frame/window/group counts, active group, window or joint step progress with per-step duration, completion note (including `resumed` count), or cancellation/error text.
- **Metadata (`Model`, `Engine`, `Output`, `Sampler`, `Elapsed`)**: Checkpoint name, engine version and GPU name, dimensions/frame count/`images` or `video`, sampler/scheduler/seed, and worker runtime (plus startup `init` duration when reported).
- **Resources & window layout**: Estimated VRAM/RAM against caps and safety reserves, optional stage-level RAM/VRAM breakdowns, disk estimate, post-run minimum free observed RAM/VRAM, `Latent archive` path (when enabled), collapsible window table (`#`, `Frames`, `Overlap`, `Prompt`), and warnings. Additional raw fields (`run`, `steps`, `window_references`, `plan.volumes`, and extra worker fields) remain available in **Copy JSON** and the **JSON** string output.

## Tela Engine Manager

Inspects the host driver CUDA version via `nvidia-smi` and displays the active build and selection source in the **CUDA** row (auto-selecting `cu134` on CUDA 13.0+ drivers and `cu128` otherwise). Use the CUDA dropdown (`Auto`, `cu128`, `cu134`) to switch build variants manually, or set `TELA_CUDA=cu134|cu128` on the server to lock it.

Click **Refresh Versions** to check the latest stable release. Choose a compatible version and click **Install & Switch** to download it with progress bar, transferred size, and live speed (`MiB/s`), or **Switch** to use an installed version. Active downloads support **Pause** / **Resume** (partial `.part` downloads are stored under the engine install directory's `.downloads` folder and resumed via HTTP `Range` / `If-Range`) and **Cancel** / **Discard Partial**. The server saves your selection across restarts and falls back to cached releases when GitHub is unavailable. Setting `TELA_EXECUTABLE` locks the engine; `TELA_AUTO_DOWNLOAD=0` disables downloads while keeping local switching. Existing paths in `.runtime/config.json` are still read, with fallback to installed versions and `PATH` when invalid.

Click **Import Local .zip / .tar.gz** (or drag and drop an archive into the dashed box) to upload an official `.zip`, `.tar.gz`, or `.tgz` package with upload progress; the server verifies SHA-256, version, ABI, and CUDA before switching. Refresh releases first for newly published versions. Uploads are enabled by default unless `TELA_EXECUTABLE` is locked or `TELA_ALLOW_ENGINE_UPLOAD=0` is set on the server. When accessing ComfyUI on `localhost` or `127.0.0.1`, you can also click **Browse…** (requires a desktop session with Tk) or paste an absolute path to an archive, full installation directory, or `bin/tela.exe` (`bin/tela` on Linux), then click **Load**. Only load trusted executables and keep their shared libraries and `assets` in place. Remote users cannot specify server paths.

## Tela Model Inspector

Dedicated utility node for inspecting `.comfy_quant` metadata and checkpoint capability (`Hybrid`/`Ref2VA`/`FL2VA`/`T2VA`), with **Repair Copy** (`.tela-fixed.safetensors`) and **Repair In Place** actions.

API node IDs are `ComfyTelaH3Sampler`, `ComfyTelaWindow`, `ComfyTelaAdvancedOptions`, `ComfyTelaLoraLoader`, `ComfyTelaDialLoader`, `ComfyTelaControlNet`, `ComfyTelaPreview`, `ComfyTelaStatus`, `ComfyTelaEngineManager`, `ComfyTelaModelInspector`, and `ComfyTelaRelayVSR`. Use ComfyUI's **Save (API Format)** to export the connected graph.
