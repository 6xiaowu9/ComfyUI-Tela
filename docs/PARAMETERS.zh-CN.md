# Tela 节点参数说明

[English](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.md) · [中文版 README](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/README.zh-CN.md)

## Tela H3 Sampler

| 输入 | 用法 |
| --- | --- |
| Model (`checkpoint`) | ComfyUI `diffusion_models` 目录下的 H3 扩散模型（支持接 `STRING`）。 |
| Text Encoder、Video VAE、Audio VAE | 选择配套的 H3 `.safetensors` 文件（`text_encoder`、`video_vae`、`audio_vae`，均支持接 `STRING`）。 |
| Width、Height | 输出视频分辨率（须为 32 的倍数，默认 960×544）。总帧数由接入的 Tela Window 数量、Length 与 Overlap 自动算出。 |
| Windows (`window_0`...) | 必接，支持动态扩展多端口（1–32）。连接一个或多个 **Tela Window**（也可通过 Previous Windows 串联），至少一个窗口需要填写提示词。 |
| Attention (`attention`) | 默认 `auto`，可选 `auto`、`dense` 或 `spark`。 |
| Scheduler (`scheduler`) | 默认 `tela`，也可选择 ComfyUI 的 `simple`、`normal`、`sgm_uniform`、`karras` 或 `exponential`。接入 **Custom Sigmas** 时后者优先。 |
| Ref Image Size (`ref_image_size`) | 参考图像尺寸策略，默认 `auto`（Tela 原生默认尺度）；`match` 按输出视频像素规模缩放；`max` 将短边限制在 2048 像素以内且小图不放大。适用于全局和窗口参考图，不影响首尾帧和参考视频。 |
| Execution Mode (`execution_mode`) | 默认 `native` 原生连续渲染，或实验性 `grouped` 分组串行渲染，详见[长视频](#长视频)。 |
| Windows Per Group (`group_size`) | `grouped` 模式下每组窗口上限（`0–212`，默认 `6`），`0` 取预算内最大组。 |
| Group Continuation (`continuation`) | `grouped` 模式的组间接续策略（`overlap_video`、`0.5.21+` 原生硬锁 `extend`、`anchor` 或 `independent`，默认 `overlap_video`）。 |
| Return Latent (Video) (`return_latent`) | 默认 `false`。在原生 `video` 模式下同时输出 `video_latent`（支持重做预览）。 |
| Archive Latents (Video) (`archive_latents`) | 默认 `false`。将超分前 `base.mp4`、完整 H3 latent 与 `manifest.json` 归档到 `output/tela_latents/`。 |
| Seed (`seed`) | 默认 `1`，自带生成后控制（`fixed` / `increment` / `decrement` / `randomize`）；接入外部 `INT` 后两者自动置灰禁用。 |
| Steps (`steps`) | 默认 `25`（范围 `1–100`）。接入 **Custom Sigmas** 后自动置灰禁用并显示计算出的步数（调度器节点、带/不带括号的手动 sigmas 文本及常见拆分/扩展/透传链可即时推算；不透明自定义 `SIGMAS` 生成节点会在运行时/完成后自动回填）。 |
| First Frame、Last Frame | 可选首尾帧约束（`first_frame`、`last_frame`）。混合参考模式在 Tela 0.5.12+ 且有 FFmpeg 工具时走原生首尾帧，兼容环境下用帧锚点传入。 |
| Reference Images、Reference Videos、Reference Audio | 可选全局多模态参考（`ref_image_*` 最多 9、`ref_video_*` 最多 3、`ref_audio_*` 最多 3）。视频端口支持 `VIDEO` 或按 24 fps 解释的图像序列。 |
| Output Soundtrack (`source_audio`) | 可选固定输出 `AUDIO` 音轨，按视频时长裁切或补静音，不参与参考模式判定。 |
| Legacy Sampler (`sampler`) | 可选 `SAMPLER` 或 `STRING` 连线，接入时优先覆盖 **Sampler**（`native_sampler`，默认 `euler`）。 |
| Custom Sigmas (`sigmas`) | 可选外部 `SIGMAS` 序列，覆盖 **Steps** 与 **Scheduler**，序列须在 `[0, 1]` 内严格递减并以 `0` 结尾。 |
| LoRAs (`loras`) | 可选。连接 **Tela LoRA Loader**，按列表顺序批量挂载多个 LoRA 及其强度。 |
| Dials (`dials`) | 可选（需 Tela 0.5.20+）。连接 **Tela Dial Loader**，叠加免训练引导向量（`--dial`）。 |
| ControlNet (`controlnet`) | 可选（需 Tela 0.5.20+，仅单窗）。连接 **Tela ControlNet**，接入深度/姿态/Canny 结构控制（`--controlnet` / `--control`）。 |
| Guidance (`guidance`) | 可选（需 Tela 0.5.21+，仅单窗）。连接 **Tela Guidance**，启用可组合 CFG 引导（`--guidance`）与跳层引导（`--slg`）。 |
| Advanced Options (`advanced_options`) | 可选。连接 **Tela Advanced Options**，覆盖 `Sampler`、`Window Count`、`Reference Selection`、`Audio Mode`、`Output Mode`、显存/内存预算与预留、CFG、仅连线口 Negative Prompt、Shift、量化开关、Spark Reblock Reuse、Plato Key、关键帧释放、Prompt-Only Refs、参考视频音频项及分组断点续跑/OOM 重试。 |

输出槽位依次为：**Video Latent**（`0`）、**Audio**（`1`）、**Images**（`2`）、**Live Preview**（`3`）、**Video**（`4`）、**Render Info**（`5`）和 **Tela Latent**（`6`）。将 **Tela Latent**（`6`）接到 **Tela Latent Decode** 即可实现分离式流式解码与同参持久化潜变量缓存；将 **Render Info**（`5`）接到 **Tela Render Info** 可查看推断的参考模式、实时阶段进度、资源估算、窗口切分表与警告信息；模型 `.comfy_quant` 检查与修复位于独立节点 **Tela Model Inspector**。

## Tela Latent Decode

位于 `Tela/H3` 分类下的独立流式解码节点（`ComfyTelaLatentDecode`，需 Tela `0.6.1+` 与官方 `tela` CLI 可执行文件）。支持直接连接 `Tela H3 Sampler` 的 **Tela Latent**（`TELA_LATENT`）输出口，或手动填写 **Latent Path** 指向任意 `manifest.json`、归档目录或 `tela_av_latent_v1` `.safetensors` 文件（支持绝对路径或相对 ComfyUI `output/` 路径）。在干净子进程中调用官方 `tela decode` 分块流式编码（928×1664 RGB 缓存仅约 177 MiB）。

| 输入 | 默认值 | 用法 |
| --- | --- | --- |
| Tela Latent · `tela_latent` | — | 可选，接入 `Tela H3 Sampler` 的 `Tela Latent` 句柄；连线时优先于 Latent Path。 |
| Latent Path · `latent_path` | `""` | 可选，填写历史 `manifest.json`、归档目录或 `.safetensors` 路径（相对 `output/` 或绝对路径），用于崩溃恢复或换参数重解。 |
| Video VAE · `video_vae` | `(auto from latent)` | 默认自动沿用句柄 / `manifest.json` 记录的 Video VAE，也可在 `models/vae` 中手动覆盖。 |
| Audio VAE · `audio_vae` | `(auto from latent)` | 默认在存在音频潜变量时自动沿用记录的 Audio VAE（存在外挂/覆盖音轨时自动跳过）。 |
| Video VAE Precision · `vae_precision` | `auto` | 自动识别 FP16 与 INT8 视频 VAE（`auto`），或显式指定 `--quant vae-video-dec=<精度>`（`int8`、`int8:bf16`、`int4`、`fp16`）。 |
| Video Codec · `video_codec` | `auto` | 输出 H.264 编码器：`auto`（可用时优先 `h264_nvenc`）、`libx264` 或 `h264_nvenc`。 |
| CRF · `crf` | `16` | 质量参数（`0–51`；`0` 为无损，`16` 为默认高质量）。 |
| Pixel Format · `pix_fmt` | `yuv420p` | `yuv420p` 或 `yuv444p`。 |
| Video Preset · `video_preset` | `""` | 可选 FFmpeg 编码预设（如 `libx264` 用 `medium`/`fast`，`h264_nvenc` 用 `p4`）。 |
| VRAM Budget (GB) / RAM Budget (GB) | `0.0` | 可选解码进程独立 `--vram-budget` 与 `--ram-budget` 上限（`0` 用引擎默认）。 |
| Save Base Video To Archive · `save_base_video` | `true` | 解码 manifest 归档时同步更新 `base.mp4` 并将状态标记为 `decoded`。 |
| Override Soundtrack · `source_audio` | — | 可选外接 `AUDIO` 音轨，以 `-c:v copy` 无损替换视频音轨。 |

输出槽位依次为：**Video**（`0`）、**Audio**（`1`，仅连线时按需提取）、**Images**（`2`，仅连线时按需展开）、**Manifest Path**（`3`）和 **Decode Info**（`4`）。

## Tela Advanced Options

位于 `Tela/H3` 分类下的可选高级覆盖节点（`ComfyTelaAdvancedOptions`），连到 `Tela H3 Sampler` 或 `Tela Video Dub` 的 **Advanced Options** 输入口即可覆盖下表中的默认值；不连接时使用默认配置（主节点若接入 **Legacy Sampler**，仍优先于此处的 **Sampler**）。全部 27 个输入均为可选，旧版 Python 调用或 API 载荷中直接平铺在 `ComfyTelaH3Sampler` 上的同名字段仍保持兼容。

| 输入 | 默认值 | 用法 |
| --- | --- | --- |
| Sampler · `native_sampler` | `euler` | 内置无连线口下拉框，选择支持的 Tela 采样器。主节点接入 **Legacy Sampler** 时后者优先。 |
| Window Count · `window_count` | `match_inputs` | 默认严格按接入的 **Tela Window** 条目数切窗；改为 `auto` 后才允许单窗内用 `||` 自动切分多窗。 |
| Reference Selection · `reference_selection` | `mentioned` | 默认只提交提示词引用的素材和必要关联素材；切换到 `connected` 会使用已接入的所有参考。 |
| Audio Mode · `audio_mode` | `generate` | `generate` 生成原生音频；`none` 跳过引擎音频及音频参考（未接 Output Soundtrack 时返回无音轨画面）；`forced` 使用一条参考音频或一个启用了音轨的参考视频作为固定音频条件。 |
| Output Mode · `output_mode` | `auto` | `auto` 在仅连 **Tela Latent** 时走 `latent_only`，连 **Video** 时在 Tela 0.6.1+ 自动走两段式流式解码，否则走 `images`。可显式指定 `video`、`video_stream`（强制 Tela 0.6.1+ CLI 流式解码）、`latent_only`（仅采样落盘 Latent Bundle）或 `images`。 |
| VRAM Budget (GB) · `vram_limit_gb` | `0.0` | `0` 表示使用扣除预留后的可用显存；正值为本次渲染的显存上限（界面会自动按探测到的 GPU 总显存限制最大值）。 |
| RAM Budget (GB) · `ram_budget_gb` | `0.0` | `0` 沿用 Tela 默认预算（含 `TELA_RAM_BUDGET`）；正值同时限制插件的 RAM 预估并传给引擎的 `ram-budget`（需 Tela 0.5.9+）。可通过本地环境变量 `TELA_SPILL_DIR` 指定权重溢写目录。 |
| VRAM Reserve (GB) · `video_vram_reserve_gb` | `0.0` | 所有模式下从可用显存中扣除的安全预留。 |
| RAM Reserve (GB) · `video_ram_reserve_gb` | `0.0` | H3 预检取用户设置与 Tela 自动预留中的较大值。引擎报告总内存时，32 GiB 机器默认预留约 4 GiB。 |
| CFG · `cfg` | `1.0` | 引导强度（`1–100`）；大于 `1` 时必须连接非空 Negative Prompt，且仅支持单窗。 |
| Negative Prompt · `negative_prompt` | — | 仅连线口的可选 `STRING` 输入（不显示文本框），`cfg > 1` 时必填非空文本。 |
| Video Shift · `video_shift` | `12.0` | 视频流时间偏移（`0.1–40`）。 |
| Audio Shift · `audio_shift` | `3.0` | 音频时钟偏移（`0.1–40`），接入 Custom Sigmas 时仍生效。 |
| SwiGLU Quant · `swiglu_quant` | `false` | 关闭需 Tela 0.5.19+。控制量化 DiT MLP 的融合 SwiGLU 激活量化；默认关闭（`false` → `swiglu-quant=off`）以在 INT8 模型上保留更细腻的皮肤与胶片颗粒纹理，旧版引擎或追求极限量化吞吐时可开启（`true`）。 |
| Spark Reblock Reuse · `spark_reblock_reuse` | `true` | 需 Tela 0.5.20+。在 Spark 稀疏注意力下复用上一步的块排序；少步蒸馏模型可关闭（`false`）以每步重算（`<= 4` 步多窗开启时会输出警告）。 |
| Refiner Residency · `refiner_residency` | `auto` | 需 Tela 0.5.21+。设为 `host` 将 H3 文本 refiner 与条件投影保留在约 1.5 GiB 系统内存中，为 `:branch` LoRA 腾出显存。 |
| CUDA Graph · `cuda_graph` | `off` | 需 Tela 0.5.21+。可选静态形状 DiT CUDA Graph 捕获（`off`、`auto`（`<= 16,384` tokens）或 `on`）。 |
| Step Cache · `step_cache` | `off` | 需 Tela 0.5.24+。零调参步间 DiT 缓存（`off` 或 `liteca`，在 10 步以上的确定性 ODE 采样 `euler`/`piflow`/`res_multistep`/`dpmpp_2m` 上可提速 1.7×–1.8×）。不可与 Spectral Tracing 或 ControlNet 共用；步数 `< 10`、随机/`res_2s` 采样器、SLG、`keyframe_until > 0`、局部 `audio_lock_window` 或多窗/分组模式下会自动旁路并在 Render Info 提示。 |
| Prefix Noise Aug · `prefix_noise_aug` | `0.0` | 需 Tela 0.6.0+。对锁定的视频前缀帧（`--extend` 与 `--window-blend pin`/`warmup`）施加非对称流匹配加噪（`0.0–0.5`，常用 `0.05–0.10`），同时保持参考图与输出干净锁定；不可与 Tela Video Dub（`--dub`）共用。 |
| Plato Key · `plato_key` | `(none)` | 需 Tela 0.5.19+。可选 Plato Key 投影 `.safetensors`（扫描 `models/plato_keys` 与 `models/text_encoders`），用于搭配更轻量的 Qwen3-VL 2B/4B/8B 文本编码器。 |
| Keyframe Until · `keyframe_until` | `0.0` | `0` 全程保留关键帧；正值（`0–1`）在 sigma 低于阈值时释放关键帧，仅用于单窗。 |
| Prompt-Only Refs · `prompt_only_refs` | `""` | 需 Tela 0.5.20+。逗号分隔的图像/视频参考名称、标签或槽位（如 `全局图像 1`、`<Video 1>`、`s0,g0`），仅送入提示词编码器并跳过 Video VAE 与 DiT 参考 token 行。不可用于音频参考及首尾帧/锚定图。 |
| Use Reference Video Audio · `use_guide_audio` | `false` | 是否使用参考视频自带音轨作为音频条件。 |
| Audio Lock Window · `audio_lock_window` | `""` | 需 Tela 0.5.19+。仅在 `Audio Mode = forced` 时生效，填写 `START-END` 时间区间（如 `0.4s-2.8s` 或 `400ms-2800ms`），只锁定 `[start, end)` 片段并在区间外重新生成环境音与音效。 |
| Resume Groups · `resume_groups` | `false` | 中断时保留已验证分组到 `__tela/jobs`，便于续跑。 |
| Retry Group OOM · `retry_group_oom` | `true` | `grouped` 模式下遇到明确的内存分配失败时收紧配置重试一次。 |
| Reuse Cached Latent · `reuse_cached_latent` | `true` | 参数、模型、参考素材与种子未变时，自动复用 `output/tela_latents/` 下校验通过的 Latent Bundle，跳过 DiT 采样（跨重启有效）。 |

### 长视频

断开 **Images** 并连接 **Video → Save Video**（MP4、编码选 auto；API 使用输出索引 `4`）。因 **Tela Advanced Options** 中的 **Output Mode** 默认为 `auto`，系统会自动走 MP4 文件输出（也可显式设为 `video`）。**Execution Mode**、**Windows Per Group**、**Group Continuation**、**Return Latent (Video)** 与 **Archive Latents (Video)** 位于 `Tela H3 Sampler` 主节点；**Output Mode**、**VRAM/RAM Reserve**、**Retry Group OOM** 与 **Resume Groups** 位于 **Tela Advanced Options**。视频在 ComfyUI 临时目录中，需用 Save Video 持久保存。下游若拆成图像序列，仍会产生整段内存开销。

| 设置 | 行为 |
|---|---|
| Output Mode · `output_mode` | 默认 `auto`，检测到 Video 接线时自动选文件路径。`video` 在原生渲染完成后每次向 FFmpeg 发送最多 8 帧，生成 24 fps H.264 MP4（需要 PATH 中的 ffmpeg、libx264 和 ffprobe，有音频时还需 AAC）。`images` 返回图像批次并允许上游缓存。不能同时请求 Images 与 Video。 |
| Return Latent (Video) · `return_latent` | 默认关闭（位于 `Tela H3 Sampler`）。原生视频模式可开启以输出 Latent 和重做预览。关闭时预览只用已捕获的缩略图。Audio 接线会额外返回全长音频。文件与自动模式会重新执行以检查下游需求。 |
| Archive Latents (Video) · `archive_latents` | 默认关闭（位于 `Tela H3 Sampler`）。启用后在输出目录保存超分前视频及每次渲染的完整 H3 latent。原生和分组均可用，与 Return Latent、Resume Groups 分开设置。 |
| VRAM Reserve / RAM Reserve · `video_vram_reserve_gb` / `video_ram_reserve_gb` | 均默认 `0.0` GiB，所有模式生效（位于 **Tela Advanced Options**）。可用量扣除预留后，再取用户正预算与剩余可用量的较小值。连接 **Tela Render Info** 查看分阶段估算、窗口表及渲染期间约每 0.5 秒采样的整机最低可用量。采样可能遗漏瞬时峰值。 |
| Execution Mode · `execution_mode` | 默认 `native`（位于 `Tela H3 Sampler`），仍在引擎内保留整段 RGB，单次上限 3609 帧。`grouped` 按组串行启动独立 Worker。每组内部沿用原生窗口融合，组间可能出现画面和声音跳变。 |
| Windows Per Group · `group_size` | 默认上限 `6`（位于 `Tela H3 Sampler`），填 0 取预算内最大组。若单窗显存不足，降低分辨率或窗口长度。缩小组主要降低 RAM。 |
| Group Continuation · `continuation` | 默认 `overlap_video`（位于 `Tela H3 Sampler`，`native` 模式下忽略）。`extend`（需 Tela 0.5.21+）通过原生 `--extend` 在潜空间硬锁重叠区：在 Tela `0.6.0+` 上自动写入无损 `tela_av_latent_v1` 重叠潜空间（`extend-N.safetensors`，零 VAE 往返损耗），`0.5.21–0.5.26` 自动回退为无损 `extend-N.mkv` 过渡片段（重叠帧数为 `39+51k` 如 `39`/`90` 时同时锁定生成音频，且兼容 FL2VA/Ref2VA/Hybrid、不占参考视频配额）。`overlap_video` 将上一组重叠区的原始 RGB 作为下一组第一窗的视频参考，在 `grouped` 模式下需要显式连接多个 **Tela Window**、支持视频参考的模型及额外磁盘空间。`anchor` 从上一组截取下一组起点对应的 RGB 帧作为首帧，需要兼容首帧的模型。`independent` 每组独立生成。每组种子为输入种子加该组首窗的零基编号。接续不恢复原生采样状态。 |
| Retry Group OOM · `retry_group_oom` | 默认开启，仅分组模式有效。识别到明确的 GPU 或主机内存分配失败后重新检查资源，允许关闭预览并收紧已有预算，只重试失败组一次。没有可调整的余量、资源不足或错误不明时停止。不会改动窗口、种子和分辨率。 |
| Resume Groups · `resume_groups` | 默认关闭。开启后，中断时保留已验证的片段、原始音频和接续素材到 ComfyUI 用户目录的 `__tela/jobs`。使用固定种子、相同模型、参数和分组布局重新排队。损坏片段从该组重算，合并成功后删除中间媒体。放弃任务时可在插件目录运行 `python video_io.py --clear-incomplete /完整路径/__tela/jobs/任务哈希` 清理指定未完成任务，运行中的任务受锁保护。 |

**分组示例**　串联 24 个 Tela Window，每窗 Length 90、Overlap 22，首窗写提示词，后续空白窗沿用前文。设 `video`、`grouped`、每组 6 窗。预算充足时分 4 组，裁掉 3 处重复帧后输出 1654 帧。组间音频按全局样本边界裁切。希望音轨贯穿全片可连接 Output Soundtrack。

[三窗 API 示例](long-video.api.json)使用 960×544、首帧接续、每组 2 窗，输出 226 帧。使用前将四个模型名替换为本机文件名。若想先尝试整段，在明确接受分组接续差异的前提下选择 `grouped` 和 `group_size=0`。

**分组限制**

- 可串联多个 Tela Window，也可在一个窗口用 `||` 分隔多段提示词并选择 Window Count = auto。使用本窗参考、match_inputs 或重叠视频接续时请显式连接多个窗口。每个锁定窗口最多一段提示词。CFG 为 1，Keyframe Until 为 0。ControlNet 及全长 Latent 请用原生模式。分组仍按每组完整 RGB 估算内存。
- 支持全局与本窗图像、视频、关键帧和 Prompt-Only Refs。首尾帧仅作用于相应边界组。覆盖完整时长的全局视频跟随全局时间轴，短参考和本窗视频从自身起点使用。文件型 VideoFromFile 按小段解码，已展开的上游 IMAGE 仍会占用内存。
- 生成音频按重叠区裁切。强制音频只支持单独一条全局音频参考，按组截取，不足补静音。Audio Lock 与组区间无交集时改为生成音频，该组提示词不能引用被移除的轨道。独立的本窗音频缺少原生掩码，需将该组限制为一窗。若组内恰有一条独立音轨和一个视频而会被引擎自动绑定，预检会拒绝该组合。
- 节点的 `group_stats` 包含各组首帧、裁切帧数、种子、Worker 时间、引擎打开耗时、分阶段最低可用内存及重试原因。采样值只覆盖实际运行的进程时间，不能用作分配峰值保证。

### 为返修保存 latent

在 `Tela H3 Sampler` 上启用 **Archive Latents (Video)**，并连接 **Video** 输出口（**Tela Advanced Options** 中的 **Output Mode** 默认为 `auto`，也可显式设为 `video`）。分组模式保持 **Return Latent (Video)** 关闭。每次完成后，**Tela Render Info** 会显示 `output/tela_latents/<任务 ID>/manifest.json`，**Tela Render Info** 的 `JSON` 输出及 API 结果 `tela[0].latent_archive` 中的路径均相对输出目录。归档在超分前完成，后续 RelayVSR 失败也会保留。

- `base.mp4` 是 H3 输出的 H.264 视频，包含所选音轨。局部穿帮可从这里截取带前后余量的片段，另用 Tela 的视频画布和蒙版修复。
- `latent-N.safetensors` 按 [Tela 原生格式](https://github.com/sfumato-ai/tela/blob/v0.5.20/native/apps/tela/render.cpp#L93-L116)保存最终 FP32 `video`，形状为 `[24,T,H/16,W/16]`。引擎返回音频 latent 时一并保留 `audio`。外接的 Output Soundtrack 只替换视频音轨。原生模式一个文件，分组模式每组一个，保留重叠区，不能直接拼接成单个原生 latent。
- `manifest.json` 记录帧率、尺寸、模型名、分组种子、窗口位置、有效帧区间及 SHA-256。帧号从 0 开始。用 `output_start <= 帧号 < output_end_exclusive` 定位组，用 `帧号 - start_frame` 定位组内帧。重绘整组再拼回时跳过开头 `skip` 帧。以每组 4 窗、90 帧、重叠 22 帧为例，第二组从第 272 帧开始，实际贡献第 294 至 565 帧。第 360 帧对应第二组的第 88 帧。

请另存工作流、提示词和参考素材。归档保留最终 latent，不含中间采样器状态。Tela 0.5.20 支持将该文件用作同尺寸、同帧数的 `--canvas`，但[不能和蒙版或 FaceFix 同用](https://github.com/sfumato-ai/tela/blob/v0.5.20/native/src/models/h3/pipeline/inpaint.cpp#L98-L108)。ComfyUI 的 Load Latent 采用另一种格式。当前节点负责归档，未接入局部修复和自动替换。

### Sampler 与 Scheduler

**Sampler**（位于 **Tela Advanced Options**，默认 `euler`；主节点接入 **Legacy Sampler** 时后者优先）决定每一步怎样更新 latent，**Scheduler**（位于 `Tela H3 Sampler`）决定每一步使用的噪声值。下拉框只列出 Tela 支持的选项。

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

节点传入 `shift=视频值/音频值`，默认 `12/3`（在 **Tela Advanced Options** 中调整）。**Scheduler = tela** 时由引擎生成视频 sigma 序列。接入 **Custom Sigmas** 时，视频按外部序列采样，Audio Shift 仍影响音频 sigma 映射。序列必须在 `[0, 1]` 内严格递减并以 `0` 结尾。实际采样步数等于序列长度减一。[Tela CLI](https://github.com/sfumato-ai/tela/blob/v0.5.20/docs/cli.md#core-flags)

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

**Use Reference Video Audio**（位于 **Tela Advanced Options**）默认关闭，只读取参考视频画面。开启后，参考视频自带音轨可作为音频条件。独立接入的参考音频可通过参考音频端口使用。

## Tela Window

将一个节点的 **Windows** 连到下一个节点的 **Previous Windows**，最后接入采样器。提示词按连线顺序使用，窗口多于提示词时复用末条。

| 输入 | 用法 |
| --- | --- |
| Previous Windows | 可选，接入前面的窗口配置和提示词。 |
| Prompt | 下一窗的提示词。留空时仅提供设置。 |
| Length | 窗口长度帧数（默认 `90`，满足 H3 `17n+5` 帧网格）。总视频长度由接入窗口数、Length 与 Overlap 自动决定。 |
| Window Overlap (frames) | 窗口重叠帧数（默认 `22`）。实际重叠受 H3 帧网格和尾窗对齐影响。 |
| Window Reference Images、Window Reference Videos、Window Reference Audio | 可选，只在本窗生效（`ref_image_*` 最多 9、`ref_video_*` 最多 3、`ref_audio_*` 最多 3）。全局参考同时可用。 |
| Overlap Blend | `inherit` 沿用已有设置或使用 `auto`，也可设为 `pin`、`average` 或 `warmup`。 |
| Enable Keyframe Pins、Keyframe Pins | 高级选项。启用本窗 **Window Reference Images** 的逐图帧锚定，按顺序填写本窗内零基帧号或 `none`（例如 `none,24`）。打锚的图即使未在提示词中引用也会提交。 |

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

在 **Tela Advanced Options** 中设置。默认 `match_inputs`，每个接入的 **Tela Window** 条目严格对应一窗。改为 `auto` 后会根据接入的窗口及 Length 规划；单个 Tela Window 写入多段 `||` 提示词时，会按提示词数量与资源尝试切窗。本窗参考也会锁定窗数。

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

用于配置 MiniMax-H3 Fun ControlNet（v1/v2，需 Tela 0.5.20+）并连接到采样器的 **ControlNet** 输入。从 `models/model_patches` 或 `models/controlnet` 选择裁剪版（`*_pruned_*`）ControlNet 模型，接入深度、姿态或 Canny 图像/视频到 **Control Media**，并设置 **Strength**、**Start** 与 **End**（满足 `0 <= start <= end <= 1`）。需要单窗采样、裁剪版 INT8/BF16 DiT 权重（未裁剪 Comfy-Org 权重不可配 ControlNet）以及 `ffmpeg`/`ffprobe`（支持 `TELA_FFMPEG` / `TELA_FFPROBE`）。

## Tela Spectral Tracing

将 **Tela Spectral Tracing** 接到 H3 Sampler 的同名输入即可开启自动频域加速（Tela 0.5.23+；`speed` / `speed_fixed` 需 Tela 0.5.24+）。仅支持 `native` 单窗口，可叠加 Spark。多窗口长视频请断开该节点或设为 `off`，采样器将使用引擎默认值。

`on` 与 `speed` 根据噪声阈值 Delta（默认 `0.01`，范围 `(0, 0.25]`）自动调整分辨率；Min Scale 为 `0` 时自动选择，手动值为 `(0, 1]`。`speed`（Tela 0.5.24+）会在粗步阶段同步用 2D-DCT 压缩密集参考图（`+0 B` 显存、无音频漂移）。`fixed` / `speed_fixed` 使用 Schedule，例如 `0.65@0,1.0@2` 或潜空间高×宽 `30x52@0,46x80@2`（在 Tela 0.5.24+ 自动编码为 `on:<schedule>` / `speed:<schedule>`，在 Tela 0.5.23 保留 `fixed:<schedule>`）。步号从 0 开始，必须小于实际步数，尺寸只能增大或保持不变。

只用一个提示词，避免 `||` 分段。多窗口、grouped 模式、ControlNet 或 LiteCa Step Cache 会在采样器插口提示，执行前再次检查。关闭 ControlNet、LiteCa Step Cache、Guidance 引导阶段和 SLG，并将 Keyframe Until 设为 0。支持 `euler`、`lcm`、`piflow`、`res_multistep` 和 `dpmpp_2m`。Render Info 的 `spectral` 记录实际传参，未传时为 null。

## Tela Guidance

用于配置可组合 CFG 引导（`--guidance`）与跳层引导（`--slg`，需 Tela 0.5.21+），连接至 `Tela H3 Sampler` 或 `Tela Video Dub` 的 **Guidance** 输入（仅支持单窗，不可与 `grouped` 模式同用）。

- **CFG 引导阶段（`--guidance`，需在 `Tela Advanced Options` 中将 `CFG > 1.0`）**：可选择 `CFG Mode`（`linear`、`zero-star` 可选 `Zero-Star Init Zero`、或 `apg` 并配置 `APG Eta`/`APG Norm Threshold`/`APG Momentum`），可叠加 `TCFG` 与 `CFG Norm Strength > 0`（可选 `post`/`pre`）。
- **跳层引导（`--slg`）**：在 `SLG Blocks` 填写 `0..49` 的 DiT 层索引或区间（如 `7,8,9` 或 `7..9`，留空关闭），并设置 `SLG Scale`、`SLG Start`/`SLG End`（`0 <= start <= end <= 1`）与 `SLG Rescale`。不可与 `ControlNet` 共用。

## Tela Video Dub

无损视频配音节点（`ComfyTelaVideoDub`，需 Tela 0.5.21+ 及带 AAC 的 `ffmpeg`/`ffprobe`）。通过 `--dub` 锁死 100% 原视频潜变量、跳过 Video VAE 解码，仅生成同步立体声音轨，并以 `-c:v copy` 无损重封装原视频流。

- 接入目标 **Video**（24 fps 下至少 5 帧）并在 **Prompt** 描述目标对白、音效或环境声，可选连接 **Reference Audio**（`<Audio 1>`…）、**LoRAs**、**Dials**、**Guidance** 与 **Tela Advanced Options**。
- 如需锁定局部人声并重生成周围环境音，可连接 **Partial Lock Audio**（或留空以锁定源视频自带音轨），并在 **Tela Advanced Options** 填写 **Audio Lock Window**（如 `0.4s-2.8s`）。
- 输出无损重封装的 **Video**、生成的 **Audio** 以及 **Render Info**。

## 调参速选与建议

日常渲染通常只需关注 **SwiGLU Quant**（看 DiT 量化精度与 LoRA 模式）和 **Spark Reblock Reuse**（看是否为少步蒸馏模型），其余四项按需启用即可。

| 场景 | SwiGLU Quant | Spark Reblock Reuse | Plato Key | 其他项建议 |
| --- | --- | --- | --- | --- |
| 常规多步 + INT8 追画质 | `false` | `true` | `(none)` | 无需外挂；微调风格再接 `Dials` |
| 少步蒸馏（4–8 步） | INT8 用 `false`；INT4 用 `true` | 先 `true`，有抖动改 `false` | `(none)` | 固定 seed 做 `Spark Reblock Reuse` A/B |
| INT4 / W4A8 省显存 | `true` | `true` | 优先 32B INT4 且保持 `(none)` | 次要背景/氛围图写入 `Prompt-Only Refs` |
| 极低显存 / 内存 | INT4 用 `true`；INT8 按需 | `true` | 搭 4B 或 2B 并选对应 key | 精简像素级参考，优先 `Prompt-Only Refs` |
| 强结构控制与风格微调 | 按权重精度同上 | 按步数同上 | 按显存同上 | 单窗接 `ControlNet`；最后叠 1–3 个 `Dials` |

- **SwiGLU Quant**：`false`（`swiglu-quant=off`）会将量化 DiT 的 SwiGLU 激活先写为 BF16 再经独立 `linear::quantize()` 量化（仅 `dit=bf16` 完全不量化激活）。在 **INT8** 未挂 LoRA 或使用 `merge` 模式时保持 `false` 可改善皮肤与胶片颗粒细节；INT8 搭配默认 `branch` LoRA 时，引擎本身已自动降级为 `OFF(branch_lora)`；在无 LoRA 分支的 **INT4 / W4A8** 上融合与拆分路径按位一致，建议改回 `true` 以避免无收益降速；Blackwell **NVFP4** 恒走 `OFF(mode)`；Tela 0.5.19 以下必须开启 `true`。
- **Spark Reblock Reuse**：仅在 Spark 稀疏注意力实际激活时生效（`attention` 为 `spark` 或 `auto` 选中 Spark，且达到 `min_rows = 12288`），`dense` 模式下无作用。20–32 步常规采样保持 `true`；4–8 步蒸馏模型（如 AnyFlow 2.0、pi-H3 1.5、Pika H3 Flex、Viggle Remake、LightX2V 8-step、FastH3 Omni）若出现运动闪烁、构图漂移或边缘偶发糊块，固定 seed 改 `false` 做 A/B 对比。
- **Plato Key**：当 Qwen3-VL 文本编码器隐藏维度不等于 `5120`（2B / 4B / 8B）时必须提供维度匹配的投影文件。若显存/内存可容纳约 15 GB 文本编码器，优先使用量化版 32B 并保持 `(none)`（32B INT4/W4A8 为 14.73 GB，Blackwell 32B NVFP4-AWQ 为 15.69 GB，小于或接近 8B 的 15.04 GB 且无跨模型投影损失）；预算更紧时优先 4B（8.10 GB）或 2B（3.63 GB，最低可压至约 3 GB 显存预算）。Ref2VA 多模态场景建议选择含视觉投影（`weight_vision` 或 `vision_R`）及 `token0_sink` 的双模态 key。
- **ControlNet**：默认 `strength = 1.0`、`start = 0.0`、`end = 1.0`（Tela 官方 20 步 Euler 深度图示例为 `1.5` / `0.0` / `0.75`）。分支按 `Video Shift` 在 `shift(1 - end) <= sigma_s <= shift(1 - start)` 的步数执行，建议先用 `start = 0.0`、`end = 0.7–0.8` 留出尾段给纯 DiT 精修纹理与光影；Depth / Pose 跟随偏弱可提到 `1.2–1.5`，Canny 边缘过硬可降至 `0.6–0.9` 并提前结束。接入前尽量将画幅与帧数对齐 `Width` / `Height`（引擎按 `fit_cover` 居中裁切，短视频定格末帧，单图贯穿全程）。INT8 v2（10 块）全量约占 4.3 GB 权重显存及一个 `rows × 5376` BF16 缓冲，且控制块始终走 dense 注意力；Tela 0.6.0+ 在显存紧张（8–24 GiB）时会自动通过独立 Ring 缓冲流式换入非常驻控制块（仅常驻约 58 MiB 头部），也可按需改用 v1（5 块）或调小 `end`。目前仍仅支持单窗 `native` 模式及 INT8 / BF16 视频 DiT。
- **Dials**：需模型声明 `supports_dials` 且为 Tela 0.5.20+。单条建议用 `free` 模式从 `1.0` 起步同 seed 对比（经验上微调约 `0.3–0.8`、强风格约 `1.0–2.0`、反向抑制约 `-0.5` 到 `-1.5`）；多条叠加建议控制在 1–3 条，仅将最需稳住的主方向标为 `hold`（其余保持 `free`），避免全锁并用单行开关逐条排查串扰。
- **Prompt-Only Refs**：默认留空，用于节省显存/算力并减轻像素照抄。适合填入色调氛围、布光/构图灵感、风格参考、次要道具或仅提供动作/概念语义的参考视频；不要填入需严格锁脸/服装的角色设定图、要求像素还原的产品/Logo 或需逐帧对齐的主驱动视频（音频参考、首尾帧及锚定关键帧均不可填入）。默认 `mentioned` 模式下仅需填写提示词已引用的条目；若 Ref2VA 仍容易整段复读 `<Video 1>`（常见于 `cfg = 1.0` 搭 6 步蒸馏 LoRA），建议同时改用六段式结构化提示词，避免过短单句。

调试时建议固定 seed，按「权重与精度（`SwiGLU Quant`、`Plato Key`）→ 参考边界与结构（`Prompt-Only Refs`、`ControlNet`）→ 风格与抖动（`Dials`、`Spark Reblock Reuse`）」的顺序逐项调整。

## Tela RelayVSR

用已解码的视频或单张图片做超分。连接 **Video → Tela RelayVSR → Video → Save Video**（**Tela Advanced Options** 中的 **Output Mode** 默认为 `auto`，也可显式设为 `video`）。也可以从 Load Video 开始，见 [×4 API 示例](relayvsr.api.json)，将 `input.mp4` 换成输入目录中的视频。图片用 **Load Image → Tela RelayVSR → Image → Save Image**。只连接与输入类型相同的输出。图片批次请先用 Create Video 指定帧率。

| 设置 | 用法 |
| --- | --- |
| Scale | `x2` 需 Tela 0.5.19+，`x4` 需 0.5.20+。每个方向放大相应倍数，960×544 输入分别输出 1920×1088 和 3840×2176。 |
| RelayVSR Model | 放在 `models/upscale_models` 或 `models/diffusion_models`。`auto` 按倍率匹配，例如 `relayvsr_x4_lightx2v_int8_convrot.safetensors`，依次查找 INT8 ConvRot、BF16、FP16。 |
| Flash VAE | 放在 `models/vae`。例如 `relayvsr_flash_vae_x4_fp32.safetensors`，自动依次查找 FP32、BF16、FP16。×2 时两个文件名中的 `x4` 都改为 `x2`。非标准文件名需手选，模型由用户提供。 |
| Detail / Interval / Seed / Quant | 细节残差强度 0–1，默认 1。视频关键帧间隔默认 15 帧。各段使用相同种子。量化支持 `auto`、`int8`、`bf16`。 |
| Chunk Frames / VRAM Budget | 每次原生调用默认最多 61 帧，按可用 RAM 下调。显存预算为 0 时使用可用显存减 512 MiB，也可指定更低上限。 |

文件型视频通过 PyAV 分段解码，在同一个独立进程内复用模型，交给 FFmpeg 连续编码。相邻段共享一帧，输出只写一次。段间模型上下文会重建，可能存在细节变化。优先使用固定帧率视频，输出按源平均帧率编码为 H.264 MP4，保留第一条音轨。未截取的 AAC 直接复制，截取音频或其他格式转 AAC。文件型输入按截取范围和裁剪区域读取，内存中的视频先由 ComfyUI 保存临时文件。

×4 的输出像素量为输入的 16 倍。分段限制帧缓冲占用，无法保证任意分辨率都能运行。内存紧张时可将 Chunk Frames 降至 31 或 16，单帧仍超预算时降低输入分辨率或改用 ×2。建议先用短片检查接缝和显存峰值。

## Tela Live Preview

将采样器的 **Live Preview** 接到该节点。预览只使用 Tela 0.5.22+ 的原生 TAEH3。将 [约 9.9 MB 的 INT8 解码器](https://huggingface.co/sfumato-ai/TAEH3/resolve/main/taeh3_decoder_int8.safetensors) 保存到 `models/vae_approx/taeh3_decoder_int8.safetensors`，刷新模型列表。**TAEH3 Model** 设为 `auto` 时在 `vae_approx` 和 `vae` 目录优先查找这个文件，也可手动选择本地 TAEH3 safetensors。插件不会自动下载预览模型。

**Preview Frames** 控制每步最多显示的帧数（1–120，默认 16），设为 1 只显示首帧。引擎按片段长度和帧数上限调整解码帧率。**Max Resolution** 与 **JPEG Quality** 控制传给前端的图像。编码繁忙时只保留最新的待处理快照，历史记录保留最近 8 次预览，每次上限 4 MiB。

**Preview FPS**（默认 8）和 **Loop**（默认开启）控制播放。拖动画面滑块定位帧，通过采样步滑块或耗时图回看历史，点击 **LIVE** 返回最新一步。修改模型、帧数或图像设置后需重新执行采样器。缓存的最终 latent 不用于预览。没有兼容引擎、模型或原生帧时，节点提示原因，生成继续。断开预览节点即可关闭预览。

## Tela Render Info

H3 的预估峰值已包含整段 RGB 解码缓冲区（宽 × 高 × 本组帧数 × 3 字节），即使只输出 Video 也需要这块内存。插件在启动工作进程前、收到采样开始事件以及多步采样的首步事件时，复查可用 RAM 能否容纳 RGB 和预留。检查失败会提前中止。瞬时内存压力可能触发保守中止，后续进程占用变化仍可能导致解码失败。

当 Tela 0.5.22+ 检测到基础模型在低步数下未使用有效 LoRA，可能出现去噪不足或音量偏低时，Render Info 会显示引擎警告并写入 JSON 的 `warnings`。同一任务内相同提示只显示一次，采样参数保持不变。

独立的状态与计划展示节点（`ComfyTelaStatus`，输出节点）。将 `Tela H3 Sampler` 的 **Render Info** 输出（槽位 `5`，`TELA_STATUS`）接到该节点的 **Render Info** 输入口即可。

- **输出**：**JSON**（`json`，`STRING`），输出格式化后的 UTF-8 汇总 JSON 字符串（`ensure_ascii=False, indent=2`），便于下游日志或文本节点直接使用。
- **顶栏**：显示推断的参考模式与模型声明能力徽章（如有）、实时状态徽章（`Idle`、`Running`、`Downloading`、`Preparing`、`Group i/N`、`Encoding`、`Decoding`、`Writing`、`Sampling`、`Done`、`Cancelled`、`Error`），以及完成后可用的 **Copy JSON** 按钮。
- **进度条与状态文本**：显示下载进度/速率、计划帧数/窗口数/分组数、当前分组、窗口或联合采样步数与单步耗时、完成摘要（含 `resumed` 计数）以及取消或错误信息。
- **键值元数据（`Model`、`Engine`、`Output`、`Sampler`、`Elapsed`）**：模型名、引擎版本与 GPU 名称、分辨率/帧数/`images` 或 `video`、采样器/调度器/种子，以及 worker 总耗时（有数据时附带启动 `init` 耗时）。
- **资源估算与窗口表**：VRAM/RAM 预估与上限/预留、按阶段列出的 RAM/VRAM 估算（如有）、磁盘预估、完成后观测到的最低剩余 RAM/VRAM、启用归档时的 `Latent archive` 路径、默认展开的窗口切分表（`#`、`Frames`、`Overlap`、`Prompt`）及警告列表。其余原始字段（`run`、`steps`、`window_references`、`plan.volumes` 及 worker 附加字段）保留在 **Copy JSON** 与 **JSON** 输出口中。

## Tela Engine Manager

自动通过 `nvidia-smi` 检测宿主机驱动 CUDA 版本，并在 **CUDA** 行展示当前选包与判定来源（驱动 CUDA 13.0+ 默认选 `cu134`，否则选 `cu128`）。可在节点的 CUDA 下拉框（`Auto`、`cu128`、`cu134`）手动切换构建变体，或在服务端设置 `TELA_CUDA=cu134|cu128` 锁定。

点击 **Refresh Versions** 查询官方最新稳定版。选择目标版本后点击 **Install & Switch** 下载并启用（显示进度条、已下载/总大小与实时速率 `MiB/s`），或点击 **Switch** 切换到已安装版本。下载过程中支持 **Pause** / **Resume**（未完成的 `.part` 文件保存在引擎安装目录的 `.downloads` 下，通过 HTTP `Range` / `If-Range` 断点续传）以及 **Cancel** / **Discard Partial**。选择会保存在服务器上并在重启后保留，GitHub 不可用时回退已缓存列表。设置 `TELA_EXECUTABLE` 会锁定引擎，`TELA_AUTO_DOWNLOAD=0` 会禁止下载但保留本地版本切换。已有的 `.runtime/config.json` 路径仍会读取，失效时继续查找已安装版本及 `PATH`。

点击 **Import Local .zip / .tar.gz**（或将压缩包直接拖拽到虚线框内）即可上传官方 `.zip`、`.tar.gz` 或 `.tgz` 包并显示上传进度，服务端会在切换前校验 SHA-256、版本、ABI 与 CUDA（新发布版本请先刷新清单）。上传功能默认开启（含远程访问），仅在设置 `TELA_EXECUTABLE` 锁定引擎或 `TELA_ALLOW_ENGINE_UPLOAD=0` 时禁用。在 ComfyUI 本机通过 `localhost` 或 `127.0.0.1` 访问时，也可点击 **Browse…**（需桌面环境与 Tk）或粘贴绝对路径加载压缩包、完整安装目录或 `bin/tela.exe`（Linux 为 `bin/tela`），再点击 **Load**。只加载可信程序并保留配套动态库和 `assets`。远程访问无法指定服务端路径。

## Tela Model Inspector

独立模型检查与修复组件。选择扩散模型后点击 **Inspect Model** 检查 `.comfy_quant` 标记与模型能力（`Hybrid`/`Ref2VA`/`FL2VA`/`T2VA`），支持 **Repair Copy**（生成 `.tela-fixed.safetensors` 安全副本）与 **Repair In Place**（二次确认后原地修复）。

API 节点 ID 为 `ComfyTelaH3Sampler`、`ComfyTelaWindow`、`ComfyTelaAdvancedOptions`、`ComfyTelaLoraLoader`、`ComfyTelaDialLoader`、`ComfyTelaControlNet`、`ComfyTelaPreview`、`ComfyTelaStatus`、`ComfyTelaEngineManager`、`ComfyTelaModelInspector` 和 `ComfyTelaRelayVSR`，可用 ComfyUI 的 **Save (API Format)** 导出接好的工作流。
