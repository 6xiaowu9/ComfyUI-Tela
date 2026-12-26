# ComfyUI Tela Example Workflows / 示例工作流

Drag and drop any `.json` file below onto the ComfyUI canvas, or open **Browse Templates → ComfyUI-Tela** directly inside ComfyUI. Every workflow contains an embedded **bilingual (CN / EN) Note** card explaining required models, key settings, and tuning tips.

直接将下方任意 `.json` 文件拖入 ComfyUI 画布，或在 ComfyUI 内打开 **模板浏览 → ComfyUI-Tela** 即可一键加载。每份工作流均内置 **中英文双语 Note 说明卡片**，标明了所需模型、关键参数与调优建议。

Workflows 01–05 and 09 use native TAEH3 preview with Tela 0.5.22+ and `models/vae_approx/taeh3_decoder_int8.safetensors`. The minimum versions below apply to generation.

工作流 01–05 和 09 的原生 TAEH3 预览需要 Tela 0.5.22+ 和 `models/vae_approx/taeh3_decoder_int8.safetensors`。下表标注的是生成所需的最低版本。

| Workflow | Scenario / 场景 | Min Tela | Highlights / 亮点 |
| --- | --- | --- | --- |
| [01_t2va_basic.json](01_t2va_basic.json) | Basic T2VA / 基础文生音视频 | `0.5.20+` | `Tela Engine Manager`, streaming `SaveVideo`, `Tela Live Preview`, `Tela Render Info` / 含引擎管理、流式直出、实时预览与状态监控 |
| [02_t2va_guidance_slg.json](02_t2va_guidance_slg.json) | Base H3 Quality Guidance / 基础模型高质量引导 | `0.5.21+` | `CFG=4.5` + `Negative Prompt` + `Tela Guidance` (`zero-star + TCFG + norm=1.0` + `SLG 7..9`) + `CUDA Graph=auto` |
| [03_fl2va_first_last_frame.json](03_fl2va_first_last_frame.json) | First/Last-Frame FL2VA / 首尾帧与闭环 | `0.5.20+` | `First Frame` + optional `Last Frame` + optional 8-step Turbo `Tela LoRA Loader` / 支持纯 I2V、首尾过渡与 8 步加速 |
| [04_ref2va_multimodal_lora_dial.json](04_ref2va_multimodal_lora_dial.json) | Multimodal Ref2VA + LoRA + Dial / 多模态参考 | `0.5.21+` | `@{全局图像 1}` / `@{全局视频 1}` / `@{全局音频 1}` refs + LoRA/Dial stacking + `Refiner Residency=host` |
| [05_controlnet_structure.json](05_controlnet_structure.json) | ControlNet Structure Control / 结构控制 | `0.5.20+` | `Tela ControlNet` (`Strength=1.2`, `0.0–0.75`) for Depth / Pose / Canny on pruned H3 checkpoints / 深度、姿态与 Canny 结构控制 |
| [06_long_video_grouped_extend.json](06_long_video_grouped_extend.json) | Long Video Grouped `extend` / 长视频原生双锁续写 | `0.5.21+` (`0.6.0+` lossless latent) | 4 chained windows + `Overlap=39` (`39+51k` video+audio lock) + `grouped` + `continuation=extend` (lossless latent on `0.6.0+`) + optional `Prefix Noise Aug` + `Resume Groups` |
| [07_video_dub_lossless.json](07_video_dub_lossless.json) | Lossless Video Dub / 无损视频配音 | `0.5.21+` | `Tela Video Dub` (`--dub`), skips Video VAE decode, `-c:v copy` remux, optional voice ref & `Audio Lock Window` |
| [08_t2va_and_relayvsr_upscale.json](08_t2va_and_relayvsr_upscale.json) | H3 + RelayVSR Upscale / 生成与超分一条龙 | `0.5.20+` | `Tela H3 Sampler` -> `Tela RelayVSR` (`960×544 → 1920×1088` ×2/×4) preserving audio / 生成直连超分并保留音轨 |
| [09_spectral_spark.json](09_spectral_spark.json) | Spectral Tracing + Spark / 频域加速 | `0.5.23+` (`speed`: `0.5.24+`) | Single native window; `on` / `speed` / `fixed` / `speed_fixed` / 仅限原生单窗口 |

> **API prompt examples / API 示例**：Minimal headless API payloads are in [docs/long-video.api.json](../docs/long-video.api.json) and [docs/relayvsr.api.json](../docs/relayvsr.api.json).
