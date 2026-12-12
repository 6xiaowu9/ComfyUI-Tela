# ComfyUI Tela

[English](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/README.md)

`Tela H3 Sampler` 使用官方 Tela 引擎生成 MiniMax H3 视频与音频，默认引擎为 **Tela 0.5.20**。已安装的 Tela 稳定版本如果在 `>=0.5.5, <0.6.0` 范围内，并通过 ABI 5 和数据结构校验，也可使用（同时兼容 `0.5.20+` 的 `libtela`/`tela_*` 与 `0.5.5–0.5.19` 的 `libh3`/`h3_*`）。采样器依赖近期支持 MiniMax H3 和 V3 自定义节点的 ComfyUI，运行平台为带 NVIDIA CUDA 的 Windows x64 或 Linux x86_64（`0.5.20+` 起支持 Turing `sm_75` 及以上架构）。

## 安装与接线

1. 将本目录放入 `ComfyUI/custom_nodes`，重启 ComfyUI，添加 `Tela H3 Sampler`。
2. 添加 **Tela Engine Manager**，点击 **Check Engine** 查看状态，点击 **Auto Install** 安装官方 Tela 0.5.20，或在已安装旧版本时点击 **Update to 0.5.20** 一键升级。首次采样时也会自动安装缺失的引擎（驱动支持 CUDA 13.0+ 时自动选择 `cu134`，否则选择 `cu128`，也可用 `TELA_CUDA=cu134|cu128` 指定）。若已有兼容引擎，可设置 `TELA_EXECUTABLE` 指向其 CLI 文件；`TELA_AUTO_DOWNLOAD=0` 可关闭自动下载。原生 FL2VA 首尾帧解码与 ControlNet 控制媒体读取需要 `ffmpeg` 和 `ffprobe` 在 ComfyUI 的 `PATH` 中。
3. 将 H3 checkpoint、文本编码器、视频 VAE 和音频 VAE 放到 ComfyUI 对应的模型目录并在节点上选中。视频 VAE 需要为 Tela 支持的视频生成 VAE；参考条件需要编码器权重，官方 INT8 ConvRot Video VAE 自带。
4. 在采样器设置 **Width** 和 **Height**。在 **Tela Window** 填写提示词和 **Length**，接到采样器的 **Windows**，再按需要接入媒体。将 `Images` 和 `Audio` 接到 `Create Video`，帧率设为 24 fps，再接 `Save Video`。

| 接线 | 显示的模式 |
| --- | --- |
| 仅提示词 | T2VA |
| 首帧、尾帧或两者 | FL2VA |
| 参考图、参考视频、参考音频 | Ref2VA |
| 任一首尾帧加普通参考 | Hybrid |

模式是对实际送入 Tela 的条件的说明。模型的 safetensors 文件头可在 `comfyui_tela.model_capability` 或 `reference_mode` 声明 `T2VA`、`FL2VA`、`Ref2VA`、`Hybrid`。有明确声明时做兼容检查。未声明时按实际输入执行并显示状态。普通参考接线按端口编号顺序分配，Hybrid 的首尾锚点追加在普通参考图之后。固定输出音轨使用 `source_audio`，按目标视频长度裁切或补静音。单参考视频加单独参考音频时，Tela 会把外接音频作为该视频的参考音轨。

## 参数

填写 **Seed** 或接入外部种子，在内置 **Sampler** 下拉框选择采样器。提示词统一在 **Tela Window** 填写，采样器的 **Windows** 必接。多段窗口可以串接，也可以分别接到多个 **Windows** 端口。将采样器的 **Live Preview** 接到 **Tela Live Preview**，可边采样边看画面，也可回看已捕获的采样步。[完整参数说明](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.zh-CN.md)

## 测试

```sh
python -m unittest discover -s tests -v
node --check web/tela.js
```
