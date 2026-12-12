from comfy_api.latest import ComfyExtension

from .node import (
    TelaControlNet,
    TelaDialLoader,
    TelaEngineManager,
    TelaH3Sampler,
    TelaLoraLoader,
    TelaModelInspector,
    TelaPreview,
    TelaWindow,
    register_routes,
)


WEB_DIRECTORY = "./web"


class TelaExtension(ComfyExtension):
    async def on_load(self):
        register_routes()

    async def get_node_list(self):
        return [
            TelaH3Sampler, TelaWindow, TelaLoraLoader, TelaDialLoader,
            TelaControlNet, TelaPreview, TelaEngineManager, TelaModelInspector,
        ]


async def comfy_entrypoint():
    return TelaExtension()
