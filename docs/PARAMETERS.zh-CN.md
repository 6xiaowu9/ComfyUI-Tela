# Tela 节点参数说明

[English](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.md) · [中文版 README](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/README.zh-CN.md)

## Tela H3 Sampler

| 输入 | 用法 |
| --- | --- |
| Model | ComfyUI 扩散模型目录下的 H3 模型。API 字段仍为 `checkpoint`。 |
| LoRAs | 可选。连接 **Tela LoRA Loader**，按列表顺序批量挂载多个 LoRA 及其强度。 |
| Text Encoder、Video VAE、Audio VAE | 选择配套的 H3 文本编码器、视频 VAE 与音频 VAE。 |
| Width、Height | 直接设置输出视频分辨率（须为 32 的倍数，默认 960×544）。总帧数由接入的 Tela Window 数量、Length 与 Overlap 自动算出。 |
| Windows (`window_0`...) | 必接，支持动态扩展多端口。连接一个或多个 Tela Window（也可通过 Previous Windows 串联），至少一个窗口需要填写提示词。 |
| Window Count | 默认 `auto`；设为 `match_inputs` 时严格按接入的 Tela Window 条目数切窗。 |
| First Frame、Last Frame | 可选，约束视频开头和结尾的画面。混合参考模式在 Tela 0.5.12+ 且有 FFmpeg 工具时走原生首尾帧，兼容环境下用帧锚点传入。 |
| Keyframe Pins、Keyframe Until | 高级选项。Pins 按已连接的全局参考图顺序填写零基帧号或 `none`，例如 `none,24`。打锚的图即使未在提示词中引用也会提交。Until 默认 `0`，全程保留关键帧，正值在 sigma 低于阈值时释放关键帧，仅用于单窗。 |
| Reference Images、Reference Videos、Reference Audio | 可选，按端口顺序传入多模态参考。视频端口支持 VIDEO 或按 24 fps 解释的图像序列。 |
| Reference Selection | 默认 `mentioned`，只提交提示词引用的素材和必要关联素材。可切换到 `connected` 使用已接入的所有参考。 |
| Ref Image Size | 参考图像尺寸策略（默认 `auto`）：`auto` 使用 Tela 原生默认尺度；`match` 按输出视频像素规模缩放；`max` 保留各参考图原始最大分辨率。 |
| Output Soundtrack | 可选固定输出音轨，按视频时长裁切或补静音。它不参与参考模式判定。 |
| Audio Mode | 默认 `generate`。选择 `none` 跳过引擎音频及音频参考，没有 Output Soundtrack 时返回无音轨画面。选择 `forced` 时，用一条参考音频或一个启用了音轨的参考视频作为固定音频条件。 |
| Seed | 默认 `1`，自带生成后控制（`fixed` / `increment` / `decrement` / `randomize`）；接入外部 INT 后两者自动置灰禁用。 |
| Sampler | 在内置下拉框中选择十种 Tela 采样器之一，默认 `euler`。旧工作流的 Legacy Sampler 连线优先。 |
| Steps、Custom Sigmas | 默认 25 步。接入 SIGMAS 后步数自动按自定义 sigma 读取并置灰，序列须严格递减至零。 |
| Scheduler | 默认 `tela`，也可选择 ComfyUI 的 `simple`、`normal`、`sgm_uniform`、`karras` 或 `exponential`。接入 Custom Sigmas 时使用外部序列。 |
| Video Shift、Audio Shift、Attention | 双时钟 Shift 默认分别为 12 和 3。Attention 选择 `auto`、`dense` 或 `spark`。 |
| CFG、Negative Prompt | 高级选项，默认 CFG 为 1，负面提示词为空。CFG 大于 1 时启用负面提示词，且需要单窗。 |
| VRAM Budget (GB) | 默认 `0`，使用扣除内置 512 MiB 预留后的可用显存。正值为本次采样的显存上限。API 字段为 `vram_limit_gb`。 |
| RAM Budget (GB) | 默认 `0`，沿用 Tela 的预算，包括 `TELA_RAM_BUDGET`。正值传给引擎的 `ram-budget`，需 Tela 0.5.9+。用机器本地环境变量 `TELA_SPILL_DIR` 指定权重溢写目录。 |
| Use Reference Video Audio | 是否使用参考视频自带音轨，默认关闭（`false`）。 |
| SwiGLU Quant | 高级选项（需 Tela 0.5.19+）。默认开启（`true`），启用量化 DiT MLP 的融合 SwiGLU 激活量化；关闭（`false`）可在 INT8 模型上获得更细腻的皮肤与胶片颗粒纹理。 |
| Audio Lock Window | 高级选项（需 Tela 0.5.19+）。仅在 `Audio Mode = forced` 时生效，填写 `START-END` 时间区间（需带 `s` 或 `ms` 单位，如 `0.4s-2.8s` 或 `400ms-2800ms`），只锁定 `[start, end)` 片段并在区间外重新生成环境音与音效。 |
| Plato Key | 高级选项（需 Tela 0.5.19+）。可选 Plato Key 投影 `.safetensors` 文件（自动扫描 `models/plato_keys` 与 `models/text_encoders`），用于搭配更轻量的 Qwen3-VL 2B/4B/8B 文本编码器。 |
| Dials | 可选（需 Tela 0.5.20+）。连接 **Tela Dial Loader**，叠加免训练引导向量（`--dial`）。 |
| ControlNet | 可选（需 Tela 0.5.20+，仅单窗）。连接 **Tela ControlNet**，接入深度/姿态/Canny 结构控制（`--controlnet` / `--control`）。 |
| Spark Reblock Reuse | 高级选项（需 Tela 0.5.20+）。默认开启（`true`），在 Spark 稀疏注意力下复用上一步的块排序；少步蒸馏模型可关闭（`false`）以每步重算。 |
| Prompt-Only Refs | 高级选项（需 Tela 0.5.20+）。逗号分隔的图像/视频参考名称、标签或槽位（如 `全局图像 1`、`<Video 1>`、`s0,g0`），仅送入提示词编码器并跳过 Video VAE 与 DiT 参考 token 行。不可用于音频参考及首尾帧/锚定图。 |

参考模式按实际输入判断并显示在采样器上。输出依次是 Video Latent、Audio、Images 和 Live Preview。**Inspect Model** 检查 `.comfy_quant`，**Repair copy** 生成 `.tela-fixed.safetensors` 副本，**Repair in place** 会在覆盖前要求确认。

### Sampler 与 Scheduler

**Sampler** 决定每一步怎样更新 latent，**Scheduler** 决定每一步使用的噪声值。下拉框只列出 Tela 支持的选项。

| Sampler | 行为 |
| --- | --- |
| `euler` | 用 Euler 一阶方法更新 latent。可作为基础 H3 模型的起点。 |
| `lcm` | 使用 Latent Consistency 采样，适合匹配的少步蒸馏模型。 |
| `piflow` | 使用 PiFlow 更新规则，用于匹配的 pi-H3 模型。 |
| `res_2s` | 二阶段指数龙格库塔（RES4LYF）无历史采样器（需 Tela 0.5.19+），支持所有窗口融合模式。 |
| `euler_ancestral` | 随机 ancestral Euler，支持所有窗口融合模式。 |
| `res_multistep`、`dpmpp_2m`、`dpmpp_2m_sde`、`dpmpp_3m_sde`、`er_sde` | 有历史状态的多步采样器，只允许单窗或多窗 `pin`。 |

| Scheduler | 行为 |
| --- | --- |
| `tela`（默认） | 将步数和 Video Shift 交给 Tela，由引擎生成噪声序列。 |
| `simple` | 从 ComfyUI 根据 Video Shift 构建的 H3 flow sigma 表中按索引取样。 |
| `normal` | 在时间步起点与终点之间均匀取样，包含终点，再换算为 sigma。 |
| `sgm_uniform` | 在时间步之间均匀取样，末端使用半开区间，再换算为 sigma。 |
| `karras` | 在 sigma 范围内使用 Karras 曲线分配步数。 |
| `exponential` | 在对数 sigma 范围内均匀取样。 |

节点传入 `shift=视频值/音频值`，默认 `12/3`。**Scheduler = tela** 时由引擎生成视频 sigma 序列。接入 **Custom Sigmas** 时，视频按外部序列采样，Audio Shift 仍影响音频 sigma 映射。序列必须在 `[0, 1]` 内严格递减并以 `0` 结尾。实际采样步数等于序列长度减一。 [Tela CLI](https://github.com/sfumato-ai/tela/blob/v0.5.20/docs/cli.md#core-flags)

### Attention 与参考选择

| Attention | 行为 |
| --- | --- |
| `auto`（默认） | 让 Tela 按引擎默认配置选择。 |
| `dense` | 关闭 Spark，使用稠密注意力。 |
| `spark` | 请求 Spark 稀疏注意力。实际使用的内核取决于设备、引擎和输入。 |

| Reference Selection | 行为 |
| --- | --- |
| `connected` | 提交所有接入的参考，并遵循各自的窗口范围。提示词可以只描述想要的效果。 |
| `mentioned`（默认） | 只提交提示词用到的参考及其必要的关联素材。用名称或编号明确指定素材。 |

**Use Reference Video Audio** 默认关闭，只读取参考视频画面。开启后，参考视频自带音轨可作为音频条件。独立接入的参考音频可通过参考音频端口使用。

## Tela Window

将一个节点的 **Windows** 连到下一个节点的 **Previous Windows**，最后接入采样器。提示词按连线顺序使用，窗口多于提示词时复用末条。

| 输入 | 用法 |
| --- | --- |
| Previous Windows | 可选，接入前面的窗口配置和提示词。 |
| Prompt | 下一窗的提示词。留空时仅提供设置。 |
| Length | 窗口长度帧数（默认 `90`，满足 H3 `17n+5` 帧网格）。总视频长度由接入窗口数、Length 与 Overlap 自动决定。 |
| Window Overlap (frames) | 窗口重叠帧数（默认 `22`）。实际重叠受 H3 帧网格和尾窗对齐影响。 |
| Window Reference Images、Window Reference Videos | 可选，只在本窗生效。全局参考同时可用。 |
| Overlap Blend | `inherit` 沿用已有设置或使用 `auto`，也可设为 `pin`、`average` 或 `warmup`。 |

一次渲染共用同一套 Length、Overlap 和 Blend 设置。严格切窗时，首窗需要提示词，后续空白提示词沿用上一窗。

### Overlap Blend

这个参数决定相邻窗口怎样处理重叠区域。实际窗口数为 1 时没有窗间融合。

| 选项 | 行为 |
| --- | --- |
| `inherit`（默认） | 沿用已接入的其他窗口配置。全部沿用时按 `auto` 处理。 |
| `auto` | 实际提交给 Tela 的参考中有视频时选 `average`，否则选 `pin`。 |
| `pin` | 按顺序采样各窗，下一窗沿用并固定前一窗传下来的重叠 latent，逐步生成后续内容。适合希望沿用前一窗画面的接续镜头。 |
| `average` | 每个去噪步骤都采样覆盖该位置的窗口，并对重叠区域做加权融合。适合相邻窗口需要共同影响接缝的情况。 |
| `warmup` | 先按顺序在窗口间传递少量尾帧，再用联合加权融合完成剩余步骤。以 6 步为例，前 4 步顺序预热，后 2 步联合融合。 |

如果 Tela 报告采样器的历史状态与联合融合冲突，可用 `pin`，或使用 `euler` / `lcm`。 [Tela 窗口实现](https://github.com/sfumato-ai/tela/blob/v0.5.6/native/src/models/h3/pack.cpp)

### Window Count

在采样器上设置。默认 `auto` 根据接入的窗口及 Length 规划。单个 Tela Window 写入多段 `||` 提示词时，会按提示词数量与资源尝试切窗。`match_inputs` 每个接入条目对应一窗。本窗参考也会锁定窗数。

### 逐窗参考与第三方提示词

参考名称按端口自动生成。例如，采样器的第一张图是 `全局图像 1`，各窗口的第一张本窗图是 `图像 1`。在提示词框输入 `@`，从菜单选择已接入的素材。能取得预览的素材会显示缩略图。选中后插入 `@{全局图像 1}` 或 `@{图像 1}`。图像批次的后续帧用后缀区分，例如 `图像 1.2`。

接入本窗参考后，窗口数量锁定为接入的 Tela Window 条目数，最多 64 窗。参考视频自带音轨跟随视频，独立参考音频仍走采样器的全局端口。Tela 会把单独的一条参考音频绑定到唯一的视频参考，此时音轨跟随该视频。

第三方编辑器可直接写 Tela Window 的 `prompt` 字段，也可接 STRING 输出。建议生成 `@{全局图像 1}`、`@{视频 1}` 等引用，也支持原生 `<Picture N>`、`<Video N>`、`<Audio N>`。本窗第一段视频若带音轨，可用 `@{视频 1.audio}`。未连接、跨窗及重名引用在加载权重前报告。参考表会在采样器解析工作流后显示在各窗口节点上。API 客户端可读取 `comfy-tela.status` 的 `references` 事件，完成后也可读取采样器 UI 输出中的 `window_references`。外层 `window` 从 1 开始，参考条目的 `window` 从 0 开始，`null` 表示全局。

`mentioned` 会在解析所有窗口提示词后筛选实际提交的参考，并重排发给引擎的编号。工作流上的引用编号保留，窗口参考表同时显示实际提交编号。引用视频音轨会保留关联的视频。只引用视频时，`mentioned` 可省去未引用的音轨。第一帧、最后一帧和固定输出音轨依各自的端口使用。

数量和时长检查按筛选后的素材计算。Tela 在一整次渲染最多接收 16 个视频参考和 16 条独立参考音频。窗口还会检查全局加本窗的素材是否超出 MiniMax 公布的 Ref2VA 范围（9 张图、3 段视频、3 段独立音频、合计 12 件，视频和独立音频各类每段 2–15 秒、各合计最多 15 秒）。超出模型范围会显示提示，触及引擎上限会在采样前报错。原本独立的音频在筛选后如果只剩一个视频和一条独立音频，插件会提示 Tela 的自动绑定冲突。

## Tela LoRA Loader

用于批量挂载多个 LoRA 并连接到采样器的 **LoRAs** 输入（也支持通过 **Previous LoRAs** 串联多个 LoRA 节点）。支持 `Toggle All` 一键开关、单条开关、搜索选择 `models/loras` 中的 `.safetensors` 文件、点击 `branch` / `merge` 徽章切换挂载模式（默认 `branch`，推荐用于 INT8/INT4 量化模型）、通过 `◀ 数值 ▶` 或直接输入调整强度（步进 `0.05`），以及按住行首 `⋮⋮` 手柄拖动排序，按最终顺序以 `lora=<路径>:<强度>[:branch]` 传给 Tela。

## Tela Dial Loader

用于批量叠加免训练引导向量（Steering Vectors，需 Tela 0.5.20+）并连接到采样器的 **Dials** 输入（支持通过 **Previous Dials** 串联）。支持 `Toggle All` 一键开关、单条开关、搜索选择 `models/dials` 与 `models/loras/dials` 中的 `.safetensors` 文件、点击 `hold` / `free` 徽章切换正交锁定（`hold` 会将其余 dial 正交化避开该向量）、调整强度与拖动排序，按顺序以 `dial=<路径>:<强度>[:hold]` 传给 Tela。

## Tela ControlNet

用于配置 MiniMax-H3 Fun ControlNet（v1/v2，需 Tela 0.5.20+）并连接到采样器的 **ControlNet** 输入。从 `models/model_patches` 或 `models/controlnet` 选择裁剪版（`*_pruned_*`）ControlNet 模型，接入深度、姿态或 Canny 图像/视频到 **Control Media**，并设置 **Strength**、**Start** 与 **End**（满足 `0 <= start <= end <= 1`）。需要单窗采样、INT8/BF16 DiT 权重以及 `PATH` 中的 `ffmpeg`/`ffprobe`。

## Tela Live Preview

将采样器的 **Live Preview** 接到该节点。**Preview Frames** 控制每个采样步最多显示多少帧，范围为 1–120，默认 16。设为 1 时只显示首帧。TAEH3 从解码后的画面均匀取帧，Latent2RGB 从 latent 序列均匀取帧。可用帧数不足时，显示实际帧数。

采样时，每个提供预览 latent 的步骤都会捕获快照。解码忙时，只保留最新一张待解码快照。历史记录保留最近 8 次解码预览，每次最多 4 MiB 的编码画面。

**Preview FPS** 默认 8，**Loop** 默认开启。拖动画面上的进度条可定位到某帧，下方的滑块和耗时图可回看已捕获的采样步，点击 **LIVE** 回到最新一步。修改预览设置后，如果 ComfyUI 复用了采样器缓存，预览节点会对最终 latent 应用新设置。

## Tela Engine Manager

用 **Check Engine** 查看状态，用 **Auto Install** 安装官方版本，或在已安装旧版本时点击 **Update to 0.5.20** 一键升级。自动安装会在 CUDA 13.0+ 驱动上优先选择 `cu134`，否则回退 `cu128`（可通过 `TELA_CUDA=cu134|cu128` 覆盖）。服务端管理员可通过 `TELA_EXECUTABLE` 配置手动安装。已有的 `.runtime/config.json` 路径仍会读取，失效时继续查找已安装版本及系统 PATH。仅在受信部署中设置 `TELA_ALLOW_ENGINE_UPLOAD=1` 启用上传，上传包必须匹配当前平台官方 `cu128` 或 `cu134` 包的 SHA-256。

## Tela Model Inspector

独立模型检查与修复组件。选择扩散模型后点击 **Inspect Model** 检查 `.comfy_quant` 标记与模型能力（`Hybrid`/`Ref2VA`/`FL2VA`/`T2VA`），支持 **Repair Copy**（生成 `.tela-fixed.safetensors` 安全副本）与 **Repair In Place**（二次确认后原地修复）。

API 节点 ID 为 `ComfyTelaH3Sampler`、`ComfyTelaWindow`、`ComfyTelaLoraLoader`、`ComfyTelaDialLoader`、`ComfyTelaControlNet`、`ComfyTelaPreview`、`ComfyTelaEngineManager` 和 `ComfyTelaModelInspector`，可用 ComfyUI 的 **Save (API Format)** 导出接好的工作流。
