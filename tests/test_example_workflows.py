import asyncio
import json
from pathlib import Path
import re
import unittest

if __package__:
    from .test_modular_nodes import _load_package, _restore_modules
else:
    from test_modular_nodes import _load_package, _restore_modules


ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = ROOT / "example_workflows"
CONTROL_VALUES = ("fixed", "increment", "decrement", "randomize")


def _schema_widgets(schema):
    """Return ordered list of (input_id, kind, kwargs) matching LiteGraph widgets_values."""
    widgets = []
    for item in schema.inputs:
        if item.kwargs.get("force_input"):
            continue
        kind = item.kind
        inner = item
        if kind == "MULTI":
            candidate = item.kwargs.get("inner")
            if getattr(candidate, "kind", None) == "COMBO":
                kind = "COMBO"
                inner = candidate
            else:
                continue
        if kind in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"):
            widgets.append((item.id, kind, inner.kwargs))
            if kind == "INT" and inner.kwargs.get("control_after_generate"):
                widgets.append((f"{item.id}__control_after_generate", "CONTROL", {}))
    return widgets


def _schema_input_names(schema):
    names = set()
    autogrow = []
    for item in getattr(schema, "inputs", ()):
        if item.kind == "AUTOGROW":
            tpl = item.kwargs.get("template")
            prefix = tpl[1].get("prefix", "") if isinstance(tpl, tuple) else getattr(tpl, "prefix", "")
            autogrow.append((item.id, prefix))
        else:
            names.add(item.id)
    return names, autogrow


class ExampleWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg, cls.node, cls.runtime, cls._saved = _load_package()
        ext = asyncio.run(cls.pkg.comfy_entrypoint())
        cls.nodes_by_id = {n.define_schema().node_id: n for n in asyncio.run(ext.get_node_list())}

    @classmethod
    def tearDownClass(cls):
        _restore_modules(cls._saved)

    def test_example_workflows_match_live_schemas_and_links(self):
        files = sorted(WORKFLOWS_DIR.glob("*.json"))
        self.assertGreaterEqual(len(files), 8, "Expected at least 8 example workflows.")

        for wf_path in files:
            with self.subTest(workflow=wf_path.name):
                data = json.loads(wf_path.read_text(encoding="utf-8"))
                self.assertEqual(data.get("version"), 0.4)
                nodes = data["nodes"]
                links = data["links"]
                by_id = {n["id"]: n for n in nodes}
                self.assertEqual(len(by_id), len(nodes), "Duplicate node IDs")
                self.assertEqual(data["last_node_id"], max(by_id))
                self.assertEqual(data["last_link_id"], max(item[0] for item in links))

                # Every workflow includes at least one bilingual (CN + EN) documentation Note node.
                notes = [n for n in nodes if n["type"] == "Note"]
                self.assertGreaterEqual(len(notes), 1, f"{wf_path.name} missing Note guide")
                for note in notes:
                    text = note.get("widgets_values", [""])[0]
                    self.assertIsInstance(text, str)
                    self.assertTrue(text.strip(), f"{wf_path.name} has empty Note")
                    self.assertRegex(text, r"[\u4e00-\u9fff]", f"{wf_path.name} Note missing Chinese documentation")
                    self.assertRegex(text, r"[A-Za-z]{4,}", f"{wf_path.name} Note missing English documentation")
                    self.assertIn("---", text, f"{wf_path.name} Note missing CN/EN separator")

                if any(n["type"] == "ComfyTelaPreview" for n in nodes):
                    guide = notes[0]["widgets_values"][0]
                    for language in guide.split("---", 1):
                        self.assertIn("0.5.22", language)
                        self.assertIn("models/vae_approx/taeh3_decoder_int8.safetensors", language)

                # Verify graph links integrity.
                seen_links = set()
                for lid, src_id, src_slot, dst_id, dst_slot, ltype in links:
                    self.assertNotIn(lid, seen_links)
                    seen_links.add(lid)
                    src = by_id[src_id]
                    dst = by_id[dst_id]
                    self.assertIn(lid, src["outputs"][src_slot]["links"])
                    self.assertEqual(dst["inputs"][dst_slot]["link"], lid)
                    src_types = set(str(src["outputs"][src_slot]["type"]).split(","))
                    dst_types = set(str(dst["inputs"][dst_slot]["type"]).split(","))
                    self.assertTrue(src_types & dst_types, f"Type mismatch on link {lid}: {src_types} vs {dst_types}")

                # Verify every ComfyTela* node against its live schema.
                for node in nodes:
                    ntype = node["type"]
                    if not ntype.startswith("ComfyTela"):
                        continue
                    self.assertIn(ntype, self.nodes_by_id, f"Unknown Tela node {ntype}")
                    cls = self.nodes_by_id[ntype]
                    schema = cls.define_schema()

                    # Check outputs count and names.
                    self.assertEqual(
                        [o["name"] for o in node.get("outputs", [])],
                        [o.id for o in getattr(schema, "outputs", ())],
                        f"{ntype} outputs mismatch in {wf_path.name}",
                    )

                    # Check linked input names exist in schema (including Autogrow prefix).
                    valid_names, autogrow = _schema_input_names(schema)
                    for inp in node.get("inputs", []):
                        iname = inp["name"]
                        matched = iname in valid_names or any(
                            iname.startswith(f"{ag_id}.{prefix}") for ag_id, prefix in autogrow
                        )
                        self.assertTrue(matched, f"Invalid input {iname!r} on {ntype} in {wf_path.name}")

                    # Check widgets_values exact count and types.
                    expected_widgets = _schema_widgets(schema)
                    values = node.get("widgets_values", [])
                    self.assertEqual(
                        len(values), len(expected_widgets),
                        f"{ntype} widgets_values length mismatch in {wf_path.name}: got {len(values)}, expected {len(expected_widgets)}",
                    )
                    kwargs = {}
                    for (wid, wkind, wmeta), val in zip(expected_widgets, values):
                        if wkind == "CONTROL":
                            self.assertIn(val, CONTROL_VALUES)
                            continue
                        if wkind == "BOOLEAN":
                            self.assertIsInstance(val, bool, f"{ntype}.{wid} must be bool")
                        elif wkind == "INT":
                            self.assertTrue(isinstance(val, int) and not isinstance(val, bool), f"{ntype}.{wid} must be int")
                        elif wkind == "FLOAT":
                            self.assertTrue(isinstance(val, (int, float)) and not isinstance(val, bool), f"{ntype}.{wid} must be float")
                        elif wkind in ("STRING", "COMBO"):
                            self.assertIsInstance(val, str, f"{ntype}.{wid} must be str")
                            options = wmeta.get("options")
                            # Model pickers dynamically list local files; only check fixed enums.
                            if options and wid not in ("checkpoint", "text_encoder", "video_vae", "audio_vae",
                                                       "plato_key", "controlnet", "model", "flash_vae", "taeh3_model"):
                                self.assertIn(val, options, f"{ntype}.{wid}={val!r} not in {options}")
                        kwargs[wid] = val

                    # Execute pure-config nodes directly to guarantee runtime validation passes!
                    if ntype in ("ComfyTelaAdvancedOptions", "ComfyTelaGuidance", "ComfyTelaSpectralTracing", "ComfyTelaLoraLoader", "ComfyTelaDialLoader"):
                        cls.execute(**kwargs)


if __name__ == "__main__":
    unittest.main()
