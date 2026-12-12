# ComfyUI Tela

[简体中文](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/README.zh-CN.md)

`Tela H3 Sampler` generates MiniMax H3 video and audio using the official Tela engine. The default engine is **Tela 0.5.20**. Existing installations of stable Tela versions `>=0.5.5, <0.6.0` can also be used if they pass the ABI 5 and data structure checks (both `libtela`/`tela_*` on `0.5.20+` and legacy `libh3`/`h3_*` on `0.5.5–0.5.19` are supported). The sampler requires a recent version of ComfyUI with MiniMax H3 and V3 custom node support. The engine runs on Windows x64 or Linux x86_64 with NVIDIA CUDA (including Turing `sm_75`+ on `0.5.20+`).

## Installation and wiring

1. Place this directory in `ComfyUI/custom_nodes`, restart ComfyUI, and add `Tela H3 Sampler`.
2. Add **Tela Engine Manager** and click **Check Engine** to see the engine status, **Auto Install** to install official Tela 0.5.20, or **Update to 0.5.20** to upgrade an older managed runtime. ComfyUI also installs the engine automatically on the first run if it is missing (auto-selecting `cu134` on CUDA 13.0+ drivers or `cu128` otherwise; override with `TELA_CUDA=cu134|cu128`). To use an existing installation, set `TELA_EXECUTABLE` to its CLI executable. Set `TELA_AUTO_DOWNLOAD=0` to disable automatic downloads. Tela's native FL2VA keyframe decoder and ControlNet media loader require `ffmpeg` and `ffprobe` on ComfyUI's `PATH`.
3. Put the H3 checkpoint, text encoder, video VAE, and audio VAE in the corresponding ComfyUI model directories, then select them in the node. Choose a Tela-compatible video VAE with encoder weights for reference conditioning. The official INT8 ConvRot video VAE includes these weights.
4. Set **Width** and **Height** on the sampler. Set the prompt and **Length** on **Tela Window**, connect it to **Windows**, and connect your media inputs. Connect `Images` and `Audio` to `Create Video` at 24 fps, then connect it to `Save Video`.

| Inputs | Displayed mode |
| --- | --- |
| Text prompt only | T2VA |
| First frame, last frame, or both | FL2VA |
| Reference images, videos, or audio | Ref2VA |
| First or last frame together with ordinary references | Hybrid |

The mode label describes the conditions sent to Tela. A checkpoint can declare `T2VA`, `FL2VA`, `Ref2VA`, or `Hybrid` in the `comfyui_tela.model_capability` or `reference_mode` safetensors metadata field. The node checks declared capabilities for compatibility. When the capability is undeclared, the node runs with the resolved inputs and displays that status. Regular references are ordered by input number. In Hybrid mode, keyframe anchors follow the regular reference images. Use `source_audio` for a fixed output soundtrack. The node trims it or pads it with silence to match the video length. With a single reference video and a separate reference audio clip, Tela uses the external clip as that video's reference soundtrack.

## Parameters

Set **Seed** or connect an external seed node. Choose a supported algorithm from the built-in **Sampler** menu. Enter prompts in **Tela Window** and connect its output to the required **Windows** input. For multiple windows, chain the nodes or use multiple **Windows** ports. Connect **Live Preview** to **Tela Live Preview** to watch the current sampling step and review captured steps. [Full parameter reference](https://github.com/6xiaowu9/ComfyUI-Tela/blob/main/docs/PARAMETERS.md)

## Tests

```sh
python -m unittest discover -s tests -v
node --check web/tela.js
```
