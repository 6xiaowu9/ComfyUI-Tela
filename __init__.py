from comfy_api.latest import ComfyExtension

from .node import (
    TelaAdvancedOptions,
    TelaControlNet,
    TelaDialLoader,
    TelaEngineManager,
    TelaGuidance,
    TelaLatentDecode,
    TelaSpectralTracing,
    TelaH3Sampler,
    TelaLoraLoader,
    TelaModelInspector,
    TelaPreview,
    TelaRelayVSR,
    TelaStatusDisplay,
    TelaVideoDub,
    TelaWindow,
    register_routes,
)


WEB_DIRECTORY = "./web"


class TelaExtension(ComfyExtension):
    async def on_load(self):
        register_routes()

    async def get_node_list(self):
        return [
            TelaH3Sampler, TelaLatentDecode, TelaWindow, TelaAdvancedOptions,
            TelaLoraLoader, TelaDialLoader, TelaControlNet, TelaGuidance, TelaSpectralTracing,
            TelaPreview, TelaStatusDisplay,
            TelaEngineManager, TelaModelInspector, TelaRelayVSR, TelaVideoDub,
        ]


async def comfy_entrypoint():
    return TelaExtension()
