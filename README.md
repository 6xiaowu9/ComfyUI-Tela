# ComfyUI Tela

[简体中文](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/README.zh-CN.md)

`Tela H3 Sampler` generates MiniMax H3 video and audio using the official Tela engine. The default engine is **Tela 0.6.1**. Existing installations of stable Tela versions `>=0.5.5, <0.7.0` can also be used if they pass the ABI 5 and data structure checks (both `libtela`/`tela_*` on `0.5.20+` and legacy `libh3`/`h3_*` on `0.5.5–0.5.19` are supported). Unpruned Comfy-Org H3 checkpoints also load directly on `0.5.21+` via load-time AdaLN projection (ControlNet still requires pruned checkpoints; `0.6.0+` also supports `_quantization_metadata` fallback checkpoints and automatic ControlNet Ring streaming under tight VRAM). The sampler requires a recent version of ComfyUI with MiniMax H3 and V3 custom node support. The engine runs on Windows x64 or Linux x86_64 with NVIDIA CUDA (including Turing `sm_75`+ on `0.5.20+`).

Connect **Tela Spectral Tracing** to the matching H3 Sampler input to enable automatic coarse-to-fine diffusion (Tela 0.5.23+; `speed` / `speed_fixed` reference shrinking requires Tela 0.5.24+). Use one native window, optionally with Spark. For long videos disconnect it or select `off` to use engine defaults.

## Installation and wiring

1. Place this directory in `ComfyUI/custom_nodes`, restart ComfyUI, and add `Tela H3 Sampler`.
2. Add **Tela Engine Manager**. It inspects the host driver CUDA version via `nvidia-smi` (auto-selecting `cu134` on CUDA 13.0+ drivers or `cu128` otherwise; override from the node's CUDA dropdown or lock with `TELA_CUDA=cu134|cu128`). Click **Refresh Versions** to check the latest stable release, choose a compatible version, and click **Install & Switch** to download with progress, speed, **Pause / Resume** (HTTP Range continuation), and **Cancel / Discard Partial**. To load a locally downloaded official archive (`.zip`, `.tar.gz`, `.tgz`), click **Import Local .zip / .tar.gz** (or drag and drop it onto the box; set `TELA_ALLOW_ENGINE_UPLOAD=0` on the server to disable uploads). On `localhost` / `127.0.0.1`, you can also click **Browse…** or paste an absolute path to an archive, installation folder, or `bin/tela.exe` (`bin/tela` on Linux) and click **Load**.
3. Put the H3 checkpoint, text encoder, video VAE, and audio VAE in the corresponding ComfyUI model directories, then select them in the node. Choose a Tela-compatible video VAE with encoder weights for reference conditioning. The official INT8 ConvRot video VAE includes these weights.
4. Set **Width** and **Height** on the sampler. Set the prompt and **Length** on **Tela Window**, connect it to **Windows**, and connect your media inputs. Connect `Images` and `Audio` to `Create Video` at 24 fps, then connect it to `Save Video`. Connect the sampler's **Render Info** output to **Tela Render Info** (`ComfyTelaStatus`) to view live phase progress, VRAM/RAM/disk estimates, window tables, warnings, and emit/copy the full summary as a `JSON` string output.

**Native live preview**. Use Tela 0.5.22+ and save the [TAEH3 INT8 decoder](https://huggingface.co/sfumato-ai/TAEH3/resolve/main/taeh3_decoder_int8.safetensors) (9.9 MB) as `models/vae_approx/taeh3_decoder_int8.safetensors`. Refresh the model list and connect **Tela Live Preview**. If the engine or model is unavailable, the preview node explains why and video generation continues.

**Low-step warning**. At 10 steps or fewer on a base model, Tela 0.5.22+ may warn about under-denoised video and quiet audio. **Tela Render Info** and the JSON `warnings` array show each such warning once per run.

**Advanced overrides (`Tela Advanced Options`)**. `Tela H3 Sampler` keeps model, size, window, attention, scheduler, `ref_image_size`, `execution_mode`, `group_size`, `continuation` (`overlap_video`, `extend` on `0.5.21+` with lossless latent chaining on `0.6.0+`, `anchor`, `independent`), `return_latent`, `archive_latents`, seed/steps, soundtrack, `Legacy Sampler`, custom `sigmas`, and media/effect inputs (including **Tela Guidance** for `--guidance` / `--slg` on `0.5.21+`). Connect optional **Tela Advanced Options** (`ComfyTelaAdvancedOptions`) to `Advanced Options` only when overriding defaults: `native_sampler` (`euler`), `window_count` (`match_inputs`), `reference_selection` (`mentioned`), `audio_mode` (`generate`), `output_mode` (`auto` / `video` / `video_stream` / `latent_only` / `images`), VRAM/RAM budgets & reserves (reserves default to `0`), `cfg`, socket-only `negative_prompt` (required non-empty when `cfg > 1`), `video_shift`, `audio_shift`, `swiglu_quant` (default `false`), `spark_reblock_reuse`, `refiner_residency` (`auto` / `host`, `0.5.21+`), `cuda_graph` (`off` / `auto` / `on`, `0.5.21+`), `step_cache` (`off` / `liteca`, `0.5.24+` zero-knob step cache for 10+ step deterministic ODE runs), `prefix_noise_aug` (`0.0–0.5`, `0.6.0+` asymmetric prefix noise augmentation for pinned `--extend` / `pin` / `warmup` frames), `reuse_cached_latent` (default `true`, skips DiT re-sampling on matching seed & params), `plato_key`, `keyframe_until`, `prompt_only_refs`, `use_guide_audio`, `audio_lock_window`, `resume_groups`, and `retry_group_oom`.

**Two-stage streaming decode & `Tela Latent Decode` (`0.6.1+`)**. On Tela 0.6.1+, video renders automatically use a two-stage pipeline: `Tela H3 Sampler` runs with `decode=off` and `one-shot=on`, saves a persistent unified **Latent Bundle** (`manifest.json` + `latent-*.safetensors`) under `output/tela_latents/<hash>/`, and exits to return 100% of DiT/Text Encoder RAM & VRAM before spawning the official `tela decode` CLI for chunked `VideoWriter` streaming decode (~177 MiB RGB staging instead of ~2.52 GiB for 928×1664×583f). Wire **Tela Latent → Tela Latent Decode → Save Video** to decouple sampling and decoding: changing CRF, codec (`auto` / `libx264` / `h264_nvenc`), or Video VAE precision (`int8` / `int8:bf16` / `int4` / `fp16`) — or restarting ComfyUI with unchanged seed & parameters — reuses the verified on-disk latent bundle without re-sampling. Existing workflows wiring **Video → Save Video** directly also get two-stage streaming decode automatically.

**Long videos**. Because **Output Mode** defaults to `auto`, disconnect Images and wire **Tela Latent → Tela Latent Decode → Save Video** (recommended) or **Video → Save Video** directly to stream H.264 MP4 output (requires FFmpeg with libx264, ffprobe, and AAC for sound; honors `TELA_FFMPEG` / `TELA_FFPROBE`). Keep **Execution Mode → native** for a continuous render, or switch to **grouped** right on `Tela H3 Sampler` (use `continuation = extend` on `0.5.21+` for native latent-locked overlap continuation, and configure `resume_groups` / `retry_group_oom` in **Tela Advanced Options** if needed). See [experimental grouped rendering](docs/PARAMETERS.md#long-video) and the [three-window API example](docs/long-video.api.json).

| Inputs | Displayed mode |
| --- | --- |
| Text prompt only | T2VA |
| First frame, last frame, or both | FL2VA |
| Reference images, videos, or audio | Ref2VA |
| First or last frame together with ordinary references | Hybrid |

The mode label describes the conditions sent to Tela. A checkpoint can declare `T2VA`, `FL2VA`, `Ref2VA`, or `Hybrid` in the `comfyui_tela.model_capability` or `reference_mode` safetensors metadata field. The node checks declared capabilities for compatibility. When the capability is undeclared, the node runs with the resolved inputs and displays that status. Regular references are ordered by input number. In Hybrid mode, keyframe anchors follow the regular reference images. Use `source_audio` for a fixed output soundtrack. The node trims it or pads it with silence to match the video length. With a single reference video and a separate reference audio clip, Tela uses the external clip as that video's reference soundtrack.

**Lossless video dubbing**. Connect **Load Video** or H3 Sampler **Video** to [Tela Video Dub](docs/PARAMETERS.md#tela-video-dub) (`0.5.21+`) to generate synchronized audio while skipping Video VAE decode and remuxing the source video stream losslessly (`-c:v copy`).

**Upscaling**. Connect H3 Sampler **Video** or **Load Video** to [Tela RelayVSR](docs/PARAMETERS.md#tela-relayvsr), then **Save Video**. Use a matching model and Flash VAE for ×2 or ×4. Single images are also supported.

## Example workflows

Ready-to-import ComfyUI workflows (each with an embedded bilingual CN/EN guide Note node) live in [example_workflows/](example_workflows/README.md) and are auto-discovered under ComfyUI's **Browse Templates → ComfyUI-Tela**:

- [01_t2va_basic.json](example_workflows/01_t2va_basic.json) — Basic T2VA + Engine Manager + Live Preview + Render Info
- [02_t2va_guidance_slg.json](example_workflows/02_t2va_guidance_slg.json) — Base H3 CFG + **Tela Guidance** (`zero-star`, `tcfg`, `norm`, `SLG`)
- [03_fl2va_first_last_frame.json](example_workflows/03_fl2va_first_last_frame.json) — First/Last-Frame FL2VA + optional Turbo LoRA
- [04_ref2va_multimodal_lora_dial.json](example_workflows/04_ref2va_multimodal_lora_dial.json) — Multimodal Ref2VA (`@{...}` refs) + LoRA + Dials + `Refiner Residency=host`
- [05_controlnet_structure.json](example_workflows/05_controlnet_structure.json) — **Tela ControlNet** (depth / pose / Canny)
- [06_long_video_grouped_extend.json](example_workflows/06_long_video_grouped_extend.json) — Grouped long video with native `extend` video+audio lock (`Overlap=39`)
- [07_video_dub_lossless.json](example_workflows/07_video_dub_lossless.json) — **Tela Video Dub** lossless `-c:v copy` video-to-audio dubbing
- [08_t2va_and_relayvsr_upscale.json](example_workflows/08_t2va_and_relayvsr_upscale.json) — H3 generation + **Tela RelayVSR** ×2/×4 upscaling
- [09_spectral_spark.json](example_workflows/09_spectral_spark.json) — **Tela Spectral Tracing** + Spark (0.5.23+)

## Parameters

Set **Seed** or connect an external seed node. Choose a supported algorithm from the built-in **Sampler** menu. Enter prompts in **Tela Window** and connect its output to the required **Windows** input. For multiple windows, chain the nodes or use multiple **Windows** ports. Connect **Live Preview** to **Tela Live Preview** to watch the current sampling step and review captured steps. [Full parameter reference](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.md)

## Tests

```sh
python -m unittest discover -s tests -v
node --input-type=module --check < web/tela.js
```
