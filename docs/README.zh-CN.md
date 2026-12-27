# ComfyUI Tela

[English](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/README.md)

`Tela H3 Sampler` 使用官方 Tela 引擎生成 MiniMax H3 视频与音频，默认引擎为 **Tela 0.6.1**。已安装的 Tela 稳定版本如果在 `>=0.5.5, <0.7.0` 范围内，并通过 ABI 5 和数据结构校验，也可使用（同时兼容 `0.5.20+` 的 `libtela`/`tela_*` 与 `0.5.5–0.5.19` 的 `libh3`/`h3_*`）。`0.5.21+` 支持直接加载未裁剪的 Comfy-Org H3 权重（加载期自动投影 AdaLN，ControlNet 仍需裁剪版权重）；`0.6.0+` 还支持 `_quantization_metadata` 量化元数据兜底以及低显存下的 ControlNet Ring 自动流式加载。采样器依赖近期支持 MiniMax H3 和 V3 自定义节点的 ComfyUI，运行平台为带 NVIDIA CUDA 的 Windows x64 或 Linux x86_64（`0.5.20+` 起支持 Turing `sm_75` 及以上架构）。

将 **Tela Spectral Tracing** 接到 H3 Sampler 的同名输入即可开启自动频域加速（Tela 0.5.23+；`speed` / `speed_fixed` 参考图同步压缩需 Tela 0.5.24+）。仅支持 `native` 单窗口，可叠加 Spark。多窗口长视频请断开该节点或设为 `off`，采样器将使用引擎默认值。

## 安装与接线

1. 将本目录放入 `ComfyUI/custom_nodes`，重启 ComfyUI，添加 `Tela H3 Sampler`。
2. 添加 **Tela Engine Manager**。节点会通过 `nvidia-smi` 检测宿主机驱动 CUDA 版本并显示选包依据（驱动 CUDA 13.0+ 默认选择 `cu134`，否则选择 `cu128`；可在节点下拉框手动切换，或通过 `TELA_CUDA=cu134|cu128` 锁定）。点击 **Refresh Versions** 查询官方最新稳定版，选择兼容版本后点击 **Install & Switch** 开始下载，支持进度、速率显示以及 **Pause / Resume**（基于 HTTP Range 断点续传）和 **Cancel / Discard Partial**。如需加载本地官方压缩包（`.zip`、`.tar.gz`、`.tgz`），可直接点击 **Import Local .zip / .tar.gz** 或拖拽文件导入（如需禁用可在服务端设置 `TELA_ALLOW_ENGINE_UPLOAD=0`）。在本机 `localhost` / `127.0.0.1` 访问时，也可点击 **Browse…** 或粘贴绝对路径加载压缩包、安装目录或 `bin/tela.exe`（Linux 为 `bin/tela`）。
3. 将 H3 checkpoint、文本编码器、视频 VAE 和音频 VAE 放到 ComfyUI 对应的模型目录并在节点上选中。视频 VAE 需要为 Tela 支持的视频生成 VAE；参考条件需要编码器权重，官方 INT8 ConvRot Video VAE 自带。
4. 在采样器设置 **Width** 和 **Height**。在 **Tela Window** 填写提示词和 **Length**，接到采样器的 **Windows**，再按需要接入媒体。将 `Images` 和 `Audio` 接到 `Create Video`，帧率设为 24 fps，再接 `Save Video`。将采样器的 **Render Info** 输出接到 **Tela Render Info**（`ComfyTelaStatus`）可独立查看实时状态、显存/内存/磁盘估算、窗口切分表与警告信息，节点同时支持一键复制并向下游输出 `JSON` 字符串。

**原生实时预览**　使用 Tela 0.5.22 或更高版本，将 [TAEH3 INT8 解码器](https://huggingface.co/sfumato-ai/TAEH3/resolve/main/taeh3_decoder_int8.safetensors)（约 9.9 MB）保存到 `models/vae_approx/taeh3_decoder_int8.safetensors`，刷新模型列表并连接 **Tela Live Preview**。缺少兼容引擎或模型时仍可生成视频，预览节点会提示原因。

**低步数警告**　用基础模型跑 10 步及以下时，Tela 0.5.22+ 可能提示去噪不足或音量偏低。**Tela Render Info** 和 JSON 的 `warnings` 会保留引擎提示，同一任务内去重。

**高级覆盖节点（`Tela Advanced Options`）**　主节点 `Tela H3 Sampler` 保留模型、分辨率、窗口、`attention`、`scheduler`、`ref_image_size`、`execution_mode`、`group_size`、`continuation`（支持 `overlap_video`、`0.5.21+` 原生硬锁 `extend` 且 `0.6.0+` 自动走无损潜空间串联、`anchor`、`independent`）、`return_latent`、`archive_latents`、种子/步数、固定音轨、`Legacy Sampler`、自定义 `sigmas` 及媒体/效果接线（含 `0.5.21+` **Tela Guidance** 可组合引导与跳层引导）；仅需覆盖默认值时挂载 **Tela Advanced Options**（`ComfyTelaAdvancedOptions`）到 `Advanced Options`：`native_sampler`（默认 `euler`）、`window_count`（默认 `match_inputs`）、`reference_selection`（默认 `mentioned`）、`audio_mode`（默认 `generate`）、`output_mode`（`auto` / `video` / `video_stream` / `latent_only` / `images`）、显存/内存预算与预留（预留默认 `0`）、`cfg`、仅连线输入 `negative_prompt`（`cfg > 1` 时必填非空负向提示词）、`video_shift`、`audio_shift`、`swiglu_quant`（默认 `false`）、`spark_reblock_reuse`、`refiner_residency`（`auto` / `host`，`0.5.21+`）、`cuda_graph`（`off` / `auto` / `on`，`0.5.21+`）、`step_cache`（`off` / `liteca`，`0.5.24+` 零调参步间缓存，适用于 10 步以上确定性 ODE 采样）、`prefix_noise_aug`（`0.0–0.5`，`0.6.0+` 非对称前缀加噪，配合 `--extend` 与 `pin`/`warmup` 使用）、`reuse_cached_latent`（默认 `true`，参数与种子未变时直接复用磁盘缓存跳过采样）、`plato_key`、`keyframe_until`、`prompt_only_refs`、`use_guide_audio`、`audio_lock_window`、`resume_groups`、`retry_group_oom`。

**两段式流式解码与 `Tela Latent Decode`（`0.6.1+`）**　在 Tela 0.6.1+ 上，视频渲染自动走“分离 + 流式”链路：`Tela H3 Sampler` 采样阶段开启 `decode=off` 与 `one-shot=on`，采完先将统一 **Latent Bundle**（`manifest.json` + `latent-*.safetensors`）持久化到 `output/tela_latents/<哈希>/` 并退出采样进程（彻底释放 100% 的 DiT 与文本编码器内存/显存），再由独立进程调用官方 `tela decode` CLI 做分块流式解码（928×1664、583 帧 RGB 缓存由 ~2.52 GiB 降至 ~177 MiB）。推荐将 **Tela Latent → Tela Latent Decode → Save Video** 连线，在不改随机数与采样参数的前提下，调整 CRF、编码器（`auto` / `libx264` / `h264_nvenc`）、Video VAE 精度（`int8` / `int8:bf16` / `int4` / `fp16`）或重启 ComfyUI 后均可直接命中磁盘缓存、无需重新采样；旧工作流直连 **Video → Save Video** 也会自动走同一套流式解码。

**长视频**　由于 **Output Mode** 默认 `auto`，断开 Images 并连接 **Tela Latent → Tela Latent Decode → Save Video**（推荐）或直接连接 **Video → Save Video** 即可流式输出 H.264 MP4（需要 FFmpeg 的 libx264 编码器、ffprobe，有声视频还需 AAC；支持通过 `TELA_FFMPEG` / `TELA_FFPROBE` 指定路径）。默认 `native` 一次完成原生多窗口采样，也可直接在主节点切换为 `grouped`（`0.5.21+` 可选 `continuation = extend` 实现原生多帧潜空间硬锁续写，续跑与 OOM 重试开关在 **Tela Advanced Options** 中）。详见[实验性分组执行](PARAMETERS.zh-CN.md#长视频)与[三窗 API 示例](long-video.api.json)。

| 接线 | 显示的模式 |
| --- | --- |
| 仅提示词 | T2VA |
| 首帧、尾帧或两者 | FL2VA |
| 参考图、参考视频、参考音频 | Ref2VA |
| 任一首尾帧加普通参考 | Hybrid |

模式是对实际送入 Tela 的条件的说明。模型的 safetensors 文件头可在 `comfyui_tela.model_capability` 或 `reference_mode` 声明 `T2VA`、`FL2VA`、`Ref2VA`、`Hybrid`。有明确声明时做兼容检查。未声明时按实际输入执行并显示状态。普通参考接线按端口编号顺序分配，Hybrid 的首尾锚点追加在普通参考图之后。固定输出音轨使用 `source_audio`，按目标视频长度裁切或补静音。单参考视频加单独参考音频时，Tela 会把外接音频作为该视频的参考音轨。

**无损视频配音**　将 **Load Video** 或 H3 Sampler 的 **Video** 接到 [Tela Video Dub](PARAMETERS.zh-CN.md#tela-video-dub)（需 `0.5.21+`），跳过 Video VAE 解码仅生成同步音轨，并以 `-c:v copy` 无损重封装原视频流。

**视频超分**　将 H3 Sampler 的 **Video** 或 **Load Video** 接到 [Tela RelayVSR](PARAMETERS.zh-CN.md#tela-relayvsr)，再接 **Save Video**。可选 ×2 或 ×4，需对应倍率的模型及 Flash VAE。也可输入单张图片。

## 示例工作流

可直接拖拽导入 ComfyUI 画布（并自动出现在 ComfyUI **模板浏览 → ComfyUI-Tela**）的完整工作流位于 [example_workflows/](../example_workflows/README.md)，每份工作流内均附带中英文双语使用说明 Note 卡片：

- [01_t2va_basic.json](../example_workflows/01_t2va_basic.json) — 基础文生音视频（T2VA）+ 引擎管理 + 实时预览 + Render Info
- [02_t2va_guidance_slg.json](../example_workflows/02_t2va_guidance_slg.json) — 基础模型 CFG + **Tela Guidance**（`zero-star`、`tcfg`、`norm`、`SLG`）
- [03_fl2va_first_last_frame.json](../example_workflows/03_fl2va_first_last_frame.json) — 首尾帧生视频 / 首尾闭环（FL2VA）+ 可选 Turbo LoRA
- [04_ref2va_multimodal_lora_dial.json](../example_workflows/04_ref2va_multimodal_lora_dial.json) — 多模态参考（Ref2VA `@{...}` 引用）+ LoRA + Dial + `Refiner Residency=host`
- [05_controlnet_structure.json](../example_workflows/05_controlnet_structure.json) — **Tela ControlNet** 结构控制（深度 / 姿态 / Canny）
- [06_long_video_grouped_extend.json](../example_workflows/06_long_video_grouped_extend.json) — 长视频分组渲染 + 0.5.21 原生 `extend` 音视频双向硬锁（`Overlap=39`）
- [07_video_dub_lossless.json](../example_workflows/07_video_dub_lossless.json) — **Tela Video Dub** 无损视频配音（`-c:v copy`）
- [08_t2va_and_relayvsr_upscale.json](../example_workflows/08_t2va_and_relayvsr_upscale.json) — 视频生成 + **Tela RelayVSR** ×2/×4 超分一条龙
- [09_spectral_spark.json](../example_workflows/09_spectral_spark.json) — **Tela Spectral Tracing** + Spark (0.5.23+)

## 参数

填写 **Seed** 或接入外部种子，在内置 **Sampler** 下拉框选择采样器。提示词统一在 **Tela Window** 填写，采样器的 **Windows** 必接。多段窗口可以串接，也可以分别接到多个 **Windows** 端口。将采样器的 **Live Preview** 接到 **Tela Live Preview**，可边采样边看画面，也可回看已捕获的采样步。[完整参数说明](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.zh-CN.md)

## 测试

```sh
python -m unittest discover -s tests -v
node --input-type=module --check < web/tela.js
```
