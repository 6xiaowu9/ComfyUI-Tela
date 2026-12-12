import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const nodeId = "ComfyTelaH3Sampler";
const previewId = "ComfyTelaPreview";
const windowId = "ComfyTelaWindow";
const loraLoaderId = "ComfyTelaLoraLoader";
const dialLoaderId = "ComfyTelaDialLoader";
const engineId = "ComfyTelaEngineManager";
const inspectorId = "ComfyTelaModelInspector";
const eventName = "comfy-tela.status";
const panels = new WeakMap();
const viewers = new WeakMap();
const windowPanels = new WeakMap();
const windowChoices = new WeakMap();
let memoryProbe;

const styles = document.createElement("style");
styles.textContent = `
.tela-panel { box-sizing: border-box; width: 100%; height: 100%; overflow: auto; padding: 8px 10px;
  border: 1px solid var(--border-color, #444); border-radius: 6px; background: var(--comfy-menu-bg, #252525);
  color: var(--input-text, #e8e8e8); font: 12px/1.45 sans-serif }
.tela-panel strong { margin-right: 8px; font-size: 14px }
.tela-panel p { margin: 4px 0; white-space: pre-wrap; overflow-wrap: anywhere }
.tela-panel nav { display: flex; flex-wrap: wrap; gap: 5px; margin: 8px 0 }
.tela-panel button { font: inherit; cursor: pointer; color: inherit; padding: 3px 8px;
  background: var(--comfy-input-bg, #333); border: 1px solid var(--border-color, #555); border-radius: 4px }
.tela-panel button:disabled { opacity: .55; cursor: default }
.tela-panel summary { cursor: pointer }
.tela-panel img { display: block; max-width: 100%; max-height: 200px; margin: 6px auto; object-fit: contain }
.tela-panel img[hidden] { display: none }
.tela-panel table { width: 100%; text-align: left; border-spacing: 3px; font-variant-numeric: tabular-nums }
.tela-panel .tela-details { max-height: 110px; overflow: auto }
.tela-panel .tela-error { color: #ff9e87 }
.tela-preview-box { box-sizing: border-box; width: 100%; height: 100%; display: flex; flex-direction: column; overflow: hidden; border-radius: 6px; background: transparent; color: var(--input-text, #e8e8e8); font: 12px/1.35 sans-serif; }
.tela-preview-stage { position: relative; flex: 1 1 0; min-height: 0; width: 100%; display: grid; place-items: center; background: transparent; overflow: hidden; cursor: pointer; }
.tela-preview-stage img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; margin: 0; user-select: none; }
.tela-preview-stage img[hidden] { opacity: 0; display: block; }
.tela-preview-empty { color: #a4acb6; font-size: 12px; pointer-events: none; padding: 8px; text-align: center; }
.tela-preview-hud { display: flex; flex: none; justify-content: space-between; align-items: center; gap: 8px; min-height: 24px; padding: 0 6px; font-variant-numeric: tabular-nums; border-bottom: 1px solid rgba(255,255,255,.08); }
.tela-preview-status { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tela-preview-decoder { flex: none; color: #9eb0c2; font-size: 11px; }
.tela-preview-bar { flex: 0 0 auto; display: flex; align-items: center; gap: 6px; padding: 4px 6px; }
.tela-preview-bar button { flex: none; background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.14); color: #dde6f0; border-radius: 4px; padding: 2px 7px; font: 11px/1.3 sans-serif; cursor: pointer; }
.tela-preview-bar button:hover:not(:disabled) { background: rgba(255,255,255,.14); }
.tela-preview-bar button:disabled { opacity: .35; cursor: default; }
.tela-preview-counter { flex: none; min-width: 32px; text-align: center; font-size: 11px; color: #9db0c4; font-variant-numeric: tabular-nums; }
.tela-preview-box input[type=range] { min-width: 0; accent-color: #74d4ba; cursor: pointer; }
.tela-preview-slider { flex: 1 1 0; margin: 0; height: 14px; }
.tela-preview-scrub { position: absolute; left: 8px; right: 8px; bottom: 4px; width: calc(100% - 16px); height: 12px; margin: 0; }
.tela-preview-live { font-weight: 600; letter-spacing: .3px; }
.tela-preview-live.is-live { background: rgba(38, 89, 72, .85) !important; border-color: #469b7f !important; color: #e6fff6 !important; }
.tela-timing { box-sizing: border-box; flex: 0 0 88px; width: 100%; display: flex; flex-direction: column; gap: 2px; padding: 2px 6px 4px; color: var(--input-text, #e8e8e8); font: 11px/1.3 sans-serif; }
.tela-timing-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; white-space: nowrap; font-size: 11px; }
.tela-timing-head strong { font-size: 11px; font-weight: 600; margin: 0; color: #cfd9e4; }
.tela-timing-head p { min-width: 0; overflow: hidden; text-overflow: ellipsis; margin: 0; font-size: 11px; color: #9eb3c7; font-variant-numeric: tabular-nums; }
.tela-timing canvas { flex: none; width: 100%; height: 64px; display: block; background: transparent; cursor: crosshair; }
.tela-picker { position: fixed; z-index: 10002; display: flex; flex-direction: column; gap: 3px; max-height: 240px; overflow-y: auto;
  min-width: 240px; max-width: 340px; padding: 5px; background: #232b35; color: #f3f5f7; border: 1px solid #687789; border-radius: 7px; box-shadow: 0 8px 24px rgba(0,0,0,.5); }
.tela-picker button { flex: none; display: flex; align-items: center; gap: 8px; text-align: left; color: inherit;
  background: transparent; border: 0; border-radius: 5px; padding: 4px 6px; cursor: pointer; font: 12px/1.35 sans-serif; }
.tela-picker button:hover, .tela-picker button:focus, .tela-picker button.is-active { background: #354657; }
.tela-picker img { width: 40px; height: 30px; object-fit: cover; border-radius: 4px; flex: none; background: #141920; }
.tela-prompt-editor { box-sizing: border-box; width: 100%; height: 100%; min-height: 84px; padding: 7px 9px; overflow-y: auto;
  border-radius: 6px; border: 1px solid var(--border-color, #444); background: var(--comfy-input-bg, #1c1e22);
  color: var(--input-text, #e8e8e8); font: 12.5px/1.65 sans-serif; white-space: pre-wrap; overflow-wrap: anywhere; outline: none; }
.tela-prompt-editor:focus { border-color: #74d4ba; }
.tela-prompt-editor:empty::before { content: attr(data-placeholder); color: #7e8792; pointer-events: none; }
.tela-prompt-editor.is-disabled { opacity: .5; pointer-events: none; }
.tela-ref-chip { display: inline-flex; align-items: center; gap: 5px; vertical-align: middle; margin: 0 2px;
  padding: 1px 7px 1px 3px; border-radius: 999px; background: #283645; border: 1px solid #4d6780;
  color: #e6f2ff; font-size: 11.5px; line-height: 1.4; user-select: none; }
.tela-ref-chip img { width: 20px; height: 20px; object-fit: cover; border-radius: 50%; flex: none; background: #141920; }
.tela-ref-chip-badge { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px;
  border-radius: 50%; background: #3b5166; color: #cfe6ff; font-size: 10px; font-weight: 600; flex: none; }
.tela-lora-panel { box-sizing: border-box; width: 100%; height: 100%; display: flex; flex-direction: column; gap: 4px;
  padding: 4px 6px; color: var(--input-text, #e0e0e0); font: 12px/1.35 sans-serif; overflow: auto; }
.tela-lora-head { display: flex; align-items: center; justify-content: space-between; padding: 1px 6px; color: #b7bec7; font-size: 11.5px; }
.tela-lora-head-left { display: flex; align-items: center; gap: 7px; }
.tela-lora-list { display: flex; flex-direction: column; gap: 3px; }
.tela-lora-row { box-sizing: border-box; height: 26px; display: flex; align-items: center; gap: 5px; padding: 0 7px 0 6px; border-radius: 999px;
  background: #222427; border: 1px solid #3c4046; transition: border-color .12s, opacity .12s; }
.tela-lora-row.is-off { opacity: 0.52; }
.tela-lora-row.is-dragging { opacity: 0.35; }
.tela-lora-row.is-over { border-color: #74d4ba; box-shadow: 0 0 0 1px #74d4ba; }
.tela-lora-handle { cursor: grab; color: #7e8792; user-select: none; padding: 0 1px; font-size: 12px; line-height: 1; }
.tela-lora-handle:active { cursor: grabbing; }
.tela-lora-switch { position: relative; flex: none; width: 26px; height: 14px; border-radius: 999px; border: 0;
  background: #4b5058; cursor: pointer; padding: 0; transition: background .15s; }
.tela-lora-switch::after { content: ""; position: absolute; top: 2px; left: 2px; width: 10px; height: 10px;
  border-radius: 50%; background: #d7dce2; transition: transform .15s; }
.tela-lora-switch.is-on { background: #4caf7a; }
.tela-lora-switch.is-on::after { transform: translateX(12px); background: #fff; }
.tela-lora-name { flex: 1; min-width: 0; background: transparent; border: 0; color: inherit; text-align: left;
  cursor: pointer; padding: 0 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: inherit; line-height: 24px; }
.tela-lora-name:hover { color: #fff; }
.tela-lora-strength { display: flex; align-items: center; gap: 2px; flex: none; font-variant-numeric: tabular-nums; }
.tela-lora-step { background: transparent; border: 0; color: #9ea7b2; cursor: pointer; padding: 0 3px; font-size: 10px; line-height: 1; }
.tela-lora-step:hover { color: #fff; }
.tela-lora-val { width: 44px; background: transparent; border: 1px solid transparent; border-radius: 4px;
  color: #e6ebf0; text-align: center; font: inherit; font-variant-numeric: tabular-nums; padding: 0 2px; height: 20px; }
.tela-lora-val:focus { outline: none; background: #181b1f; border-color: #687789; }
.tela-lora-mode { flex: none; padding: 1px 6px; border-radius: 999px; border: 1px solid #3f5568; background: #1d2833;
  color: #9dc5e6; font: 10.5px/1.3 sans-serif; cursor: pointer; text-transform: lowercase; }
.tela-lora-mode.is-branch { border-color: #3d7563; background: #1a332b; color: #7ee2ab; }
.tela-lora-mode:hover { filter: brightness(1.15); }
.tela-lora-del { background: transparent; border: 0; color: #7e8792; cursor: pointer; padding: 0 2px; font-size: 14px; line-height: 1; }
.tela-lora-del:hover { color: #ff8e7a; }
.tela-lora-add { box-sizing: border-box; width: 100%; height: 26px; padding: 0 10px; border-radius: 999px; border: 1px solid #444950;
  background: #26292e; color: #e8ecf0; cursor: pointer; font: inherit; font-weight: 500; text-align: center; line-height: 24px; }
.tela-lora-add:hover { background: #31363d; }
.tela-lora-menu { position: fixed; z-index: 10001; display: flex; flex-direction: column; gap: 6px;
  width: 360px; max-height: 300px; padding: 8px; background: #20262e; color: #f0f4f8;
  border: 1px solid #596878; border-radius: 8px; box-shadow: 0 8px 24px rgba(0,0,0,.55); }
.tela-lora-menu input { flex: none; width: 100%; box-sizing: border-box; padding: 6px 8px; border-radius: 5px;
  border: 1px solid #4b5968; background: #161b22; color: inherit; font: 12px sans-serif; }
.tela-lora-menu-list { flex: 1 1 auto; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 2px; }
.tela-lora-menu-list button { flex: none; width: 100%; box-sizing: border-box; min-height: 26px; text-align: left; background: transparent; border: 0; border-radius: 4px;
  padding: 4px 8px; color: inherit; cursor: pointer; font: 12px/18px sans-serif; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tela-lora-menu-list button:hover { background: #334354; }
.tela-tool { box-sizing: border-box; width: 100%; height: 100%; display: flex; flex-direction: column; gap: 8px;
  padding: 10px; border-radius: 8px; background: #1d2128; border: 1px solid #323944;
  color: #e6ebf0; font: 12px/1.45 sans-serif; overflow: auto; }
.tela-tool-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.tela-tool-title { font-size: 13px; font-weight: 600; color: #f2f6fa; }
.tela-badges { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.tela-badge { display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px; border-radius: 999px;
  font-size: 11px; font-weight: 500; background: #2c3440; color: #cdd6e0; }
.tela-badge.ok { background: rgba(76, 175, 122, .18); color: #7ee2ab; border: 1px solid rgba(76, 175, 122, .35); }
.tela-badge.warn { background: rgba(240, 173, 78, .18); color: #f7c97e; border: 1px solid rgba(240, 173, 78, .35); }
.tela-badge.err { background: rgba(239, 108, 92, .18); color: #ff9c8f; border: 1px solid rgba(239, 108, 92, .35); }
.tela-kv { display: grid; grid-template-columns: 68px 1fr; gap: 4px 8px; padding: 8px; border-radius: 6px;
  background: #15191f; border: 1px solid #28303b; font-size: 11.5px; }
.tela-kv-k { color: #8c98a8; }
.tela-kv-v { color: #dfe6ee; overflow-wrap: anywhere; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.tela-path-box { display: flex; flex-direction: column; gap: 4px; }
.tela-path-box label { font-size: 11px; color: #9aa6b5; }
.tela-path-row { display: flex; gap: 5px; }
.tela-path-row input { flex: 1; min-width: 0; padding: 5px 8px; border-radius: 5px; border: 1px solid #3c4654;
  background: #14181e; color: #eef3f8; font: 11.5px ui-monospace, SFMono-Regular, Menlo, monospace; }
.tela-path-row input:focus { outline: none; border-color: #74d4ba; }
.tela-tool-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.tela-tool button { font: inherit; cursor: pointer; padding: 5px 10px; border-radius: 6px;
  border: 1px solid #3e4754; background: #272d36; color: #e8eef4; transition: background .12s; }
.tela-tool button:hover:not(:disabled) { background: #333c48; }
.tela-tool button:disabled { opacity: .45; cursor: default; }
.tela-tool button.primary { background: #2b594b; border-color: #3f846f; color: #e9fff7; }
.tela-tool button.primary:hover:not(:disabled) { background: #346d5c; }
.tela-tool button.danger { background: #4c2727; border-color: #7d3c3c; color: #ffd4d0; }
.tela-tool button.danger:hover:not(:disabled) { background: #5e3030; }
.tela-progress { width: 100%; height: 6px; border-radius: 999px; background: #14181e; overflow: hidden; border: 1px solid #2a3340; }
.tela-progress-bar { height: 100%; width: 0%; background: #59c9a5; transition: width .2s; }
.tela-tool-msg { margin: 0; font-size: 11.5px; color: #aeb9c6; white-space: pre-wrap; overflow-wrap: anywhere; }
.tela-tool-msg.err { color: #ff9c8f; }
.tela-findings { flex: 1; min-height: 70px; max-height: 170px; overflow: auto; border-radius: 6px;
  background: #15191f; border: 1px solid #28303b; padding: 4px; }
.tela-finding { padding: 5px 7px; border-bottom: 1px solid #232a34; }
.tela-finding:last-child { border-bottom: 0; }
.tela-finding-t { font: 11px ui-monospace, SFMono-Regular, Menlo, monospace; color: #c7d4e2; overflow-wrap: anywhere; }
.tela-finding-r { font-size: 11px; color: #f3b57d; margin-top: 2px; }
`;
document.head.appendChild(styles);

function make(tag, parent, content = null) {
    const element = document.createElement(tag);
    if (content !== null) element.textContent = content;
    parent.append(element);
    return element;
}

function table(parent, labels) {
    const element = make("table", parent);
    const heading = make("tr", make("thead", element));
    for (const label of labels) make("th", heading, label);
    return make("tbody", element);
}

function row(body, values) {
    const item = make("tr", body);
    for (const value of values) make("td", item, String(value ?? "—"));
}

async function request(path, data) {
    const response = await api.fetchApi(`/comfy-tela/${path}`, data === undefined ? {} : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || `HTTP ${response.status}`);
    return result;
}

function checkpointWidget(node) {
    return node.widgets?.find(widget => widget.name === "checkpoint");
}

function inspectSelection(node, state) {
    const link = node.inputs?.find(input => input.name === "checkpoint")?.link ?? null;
    const value = link === null ? checkpointWidget(node)?.value
        : link === state.checkpointLink ? state.checkpoint : null;
    if (typeof value !== "string" || !value.toLowerCase().endsWith(".safetensors")) {
        throw new Error("Select a Model or run the workflow to resolve its Model input.");
    }
    return value;
}

function showStepStatus(viewer, event) {
    const { step, steps, ms, window, windows, joint } = event;
    const scope = joint ? `Joint (${windows} windows)` : window ? `Window ${window}/${windows}` : "Single window";
    const duration = Number.isFinite(ms) ? `${(ms / 1000).toFixed(2)} s` : "—";
    viewer.setMeta(null, `${scope} · Step ${step}/${steps} · ${duration}`);
}

function showMode(panel, mode, capability) {
    panel.mode.textContent = mode || "Waiting for inputs";
    panel.capability.textContent = capability ? `Model · ${capability}`
        : mode ? "Model capability unmarked · Using resolved inputs" : "";
}

const gb = mib => (mib / 1024).toFixed(2);

function samplerWidgetValues(data, widgets) {
    let saved = data.widgets_values_named;
    const values = data.widgets_values;
    if (!saved && Array.isArray(values)) {
        const leading = ["checkpoint", "text_encoder", "video_vae", "audio_vae", "width", "height",
            "seed", "control_after_generate", "steps"];
        const common = ["window_count", "reference_selection", "ref_image_size", "scheduler",
            "video_shift", "attention", "vram_limit_gb"];
        const selectionModes = ["mentioned", "connected"];
        // Older positional saves had numeric `seed` at slot 6 and can be identified by Reference Selection.
        let fields;
        if (typeof values[6] === "number" && selectionModes.includes(values[11])) {
            fields = [...leading, "native_sampler", ...common, "use_guide_audio", "ram_budget_gb",
                "audio_mode", "cfg", "negative_prompt", "audio_shift", "keyframe_until"];
        } else if (typeof values[6] === "number" && selectionModes.includes(values[10])) {
            fields = [...leading, ...common, "vram_reserve_gb", "ram_reserve_gb", "use_guide_audio"];
            if (values.length >= 26) {
                fields.push("ram_budget_gb", "audio_mode", "cfg", "negative_prompt", "audio_shift",
                    "keyframe_pins", "keyframe_until", "native_sampler");
            }
        }
        if (fields) saved = Object.fromEntries(fields.slice(0, values.length).map((name, index) => [name, values[index]]));
    }
    if (!saved || !widgets?.length) return values;
    return widgets.filter(widget => widget.serialize !== false && widget.options?.serialize !== false).map(widget =>
        Object.hasOwn(saved, widget.name) ? saved[widget.name] : widget.value);
}

function bindMemoryWidgets(node, panel) {
    const limit = node.widgets?.find(widget => widget.name === "vram_limit_gb");
    if (!limit) return;
    const editable = widget => !node.inputs?.some(input => input.name === widget.name && input.link != null);
    const callback = limit.callback;
    limit.callback = function (value) {
        if (typeof value === "number" && editable(limit)) {
            const min = Number(limit.options?.min ?? 0);
            const max = Number.isFinite(panel.totalVram) ? panel.totalVram : Number(limit.options?.max ?? 1024);
            limit.value = Math.min(max, Math.max(min, value));
            node.setDirtyCanvas?.(true, true);
        }
        return callback?.call(this, limit.value, ...Array.from(arguments).slice(1));
    };
    panel.setMemory = total => {
        panel.totalVram = total / 1024;
        if (limit.options) limit.options.max = panel.totalVram;
        if (editable(limit) && Number(limit.value) > panel.totalVram) {
            limit.value = panel.totalVram;
        }
        node.setDirtyCanvas?.(true, true);
    };
    memoryProbe ??= request("resources").catch(() => null);
    memoryProbe.then(data => {
        if (data?.vram_total_mib) panel.setMemory(data.vram_total_mib);
    });
}

function showPlan(panel, plan, engine) {
    panel.windows.hidden = false;
    panel.windowSummary.textContent = `Tela ${engine ?? ""} · ${plan.windows.length} window(s) · ${plan.blend} blend`;
    panel.resources.textContent = `VRAM ${gb(plan.gpu_mib)} GB estimated / ${gb(plan.vram_cap_mib)} GB cap (${gb(plan.available_vram_mib)} GB free)\nRAM ${gb(plan.ram_mib)} GB estimated / ${gb(plan.host_cap_mib)} GB available after reserve`;
    panel.windowRows.replaceChildren();
    for (const [index, item] of plan.windows.entries()) {
        row(panel.windowRows, [index + 1, `${item.start}–${item.end - 1}`, item.overlap, item.prompt]);
    }
}

function engineLabel(report) {
    switch (report.phase) {
        case "ready": return `Tela ${report.version} · ABI ${report.abi} · ${report.gpu} · ${gb(report.vram_mib)} GB VRAM free`;
        case "download": return report.total
            ? `Downloading Tela ${report.version} · ${Math.round(100 * report.bytes / report.total)}%`
            : `Downloading Tela ${report.version} · ${Math.round(report.bytes / 1048576)} MiB`;
        case "verify": return "Verifying Tela and CUDA";
        case "extract": return "Extracting verified archive";
        default: return report.message || "Checking Tela";
    }
}

function bindSeedWidgets(node) {
    const sync = () => {
        const linked = Boolean(node.inputs?.some(input => input.name === "seed" && input.link != null));
        const seedWidget = node.widgets?.find(widget => widget.name === "seed");
        const controlWidget = node.widgets?.find(widget => widget.name === "control_after_generate");
        if (seedWidget) seedWidget.disabled = linked;
        if (controlWidget) controlWidget.disabled = linked;
        node.setDirtyCanvas?.(true, true);
    };
    const previousChange = node.onConnectionsChange;
    node.onConnectionsChange = function () {
        const result = previousChange?.apply(this, arguments);
        sync();
        return result;
    };
    const previousConfigure = node.onConfigure;
    node.onConfigure = function () {
        const result = previousConfigure?.apply(this, arguments);
        sync();
        return result;
    };
    requestAnimationFrame(sync);
}

function resolveInputNode(node, inputIndex) {
    const seen = new Set();
    while (node && !seen.has(node)) {
        seen.add(node);
        const graph = node.graph ?? app.graph;
        const linkId = node.inputs?.[inputIndex]?.link;
        const link = graph?.links?.[linkId] ?? graph?.links?.get?.(linkId);
        const source = node.getInputNode?.(inputIndex) ?? (link && graph.getNodeById?.(link.origin_id));
        if (!source || (source.type !== "Reroute" && source.comfyClass !== "Reroute")) return source ?? null;
        node = source;
        inputIndex = 0;
    }
    return null;
}

function readUpstreamSigmaSteps(node, inputIndex) {
    const upstream = resolveInputNode(node, inputIndex);
    if (!upstream) return null;
    const stepsVal = upstream.widgets?.find(w => w.name === "steps" || w.name === "num_steps")?.value;
    if (Number.isFinite(Number(stepsVal)) && Number(stepsVal) >= 1) {
        return Math.round(Number(stepsVal));
    }
    const sigmasWidget = upstream.widgets?.find(w => typeof w.value === "string" && /[0-9].*[,\s;]+[0-9]/.test(w.value));
    const sigmasText = upstream.widgets?.find(w => w.name === "sigmas" && typeof w.value === "string")?.value
        ?? sigmasWidget?.value
        ?? (typeof upstream.widgets_values?.[0] === "string" ? upstream.widgets_values[0] : null);
    if (typeof sigmasText === "string") {
        const values = sigmasText.split(/[\s,;]+/).filter(Boolean).map(Number).filter(Number.isFinite);
        if (values.length >= 2) return values.length - 1;
    }
    return null;
}

const hookedSigmaUpstreams = new WeakSet();

function bindSigmaWidgets(node, state) {
    const setStepsValue = value => {
        const idx = node.widgets?.findIndex(widget => widget.name === "steps") ?? -1;
        const stepsWidget = idx >= 0 ? node.widgets[idx] : null;
        if (!stepsWidget || !Number.isFinite(Number(value)) || Number(value) < 1) return;
        const next = Math.round(Number(value));
        if (stepsWidget.value !== next) {
            stepsWidget.value = next;
            if (Array.isArray(node.widgets_values) && idx >= 0) node.widgets_values[idx] = next;
            if (stepsWidget.inputEl) stepsWidget.inputEl.value = String(next);
            stepsWidget.callback?.(next);
        }
        node.setDirtyCanvas?.(true, true);
        app.canvas?.setDirty?.(true, true);
    };
    const hookUpstream = inputIndex => {
        const upstream = resolveInputNode(node, inputIndex);
        if (!upstream || hookedSigmaUpstreams.has(upstream)) return;
        hookedSigmaUpstreams.add(upstream);
        for (const w of upstream.widgets ?? []) {
            const prev = w.callback;
            w.callback = function () {
                const res = prev?.apply(this, arguments);
                sync();
                return res;
            };
        }
    };
    const sync = () => {
        const index = (node.inputs ?? []).findIndex(input => input.name === "sigmas");
        const linked = index !== -1 && node.inputs[index].link != null;
        const stepsWidget = node.widgets?.find(widget => widget.name === "steps");
        if (stepsWidget) {
            stepsWidget.disabled = linked;
            if (stepsWidget.options) stepsWidget.options.read_only = linked;
            if (linked) {
                hookUpstream(index);
                const count = readUpstreamSigmaSteps(node, index);
                if (count !== null) setStepsValue(count);
            }
        }
        node.setDirtyCanvas?.(true, true);
        app.canvas?.setDirty?.(true, true);
    };
    state.setSteps = setStepsValue;
    state.syncSigmas = sync;
    const previousChange = node.onConnectionsChange;
    node.onConnectionsChange = function () {
        const result = previousChange?.apply(this, arguments);
        sync();
        setTimeout(sync, 50);
        return result;
    };
    const previousConfigure = node.onConfigure;
    node.onConfigure = function () {
        const result = previousConfigure?.apply(this, arguments);
        sync();
        setTimeout(sync, 120);
        setTimeout(sync, 400);
        return result;
    };
    requestAnimationFrame(sync);
    setTimeout(sync, 150);
}

function attach(node) {
    const panel = {};
    panels.set(node, panel);
    bindMemoryWidgets(node, panel);
    bindSeedWidgets(node);
    bindSigmaWidgets(node, panel);
}

function attachPreview(node) {
    const previewBox = document.createElement("section");
    previewBox.className = "tela-preview-box";

    const stage = make("div", previewBox);
    stage.className = "tela-preview-stage";
    const image = make("img", stage);
    const nextImage = make("img", stage);
    image.alt = "Tela sampling preview";
    for (const img of [image, nextImage]) {
        img.draggable = false;
        img.hidden = true;
    }
    const placeholder = make("div", stage, "Waiting for live preview...");
    placeholder.className = "tela-preview-empty";

    const scrub = make("input", stage);
    scrub.type = "range";
    scrub.min = "0";
    scrub.step = "1";
    scrub.hidden = true;
    scrub.className = "tela-preview-scrub";
    scrub.setAttribute("aria-label", "Preview frame");

    const hud = make("div", previewBox);
    hud.className = "tela-preview-hud";
    const status = make("span", hud, "Idle");
    status.className = "tela-preview-status";
    const decoderBadge = make("span", hud, "");
    decoderBadge.className = "tela-preview-decoder";
    decoderBadge.hidden = true;

    const bar = make("div", previewBox);
    bar.className = "tela-preview-bar";
    const prevBtn = make("button", bar, "◀");
    prevBtn.type = "button";
    prevBtn.title = "Previous captured step";
    const playBtn = make("button", bar, "⏸");
    playBtn.type = "button";
    playBtn.title = "Play or pause video";
    const nextBtn = make("button", bar, "▶");
    nextBtn.type = "button";
    nextBtn.title = "Next captured step";
    const frameCounter = make("span", bar, "—");
    frameCounter.className = "tela-preview-counter";
    const stepSlider = make("input", bar);
    stepSlider.type = "range";
    stepSlider.min = "0";
    stepSlider.max = "0";
    stepSlider.value = "0";
    stepSlider.className = "tela-preview-slider";
    stepSlider.setAttribute("aria-label", "Captured sampling step");
    stepSlider.disabled = true;
    stepSlider.addEventListener("mousedown", e => e.stopPropagation());
    const liveBtn = make("button", bar, "LIVE");
    liveBtn.type = "button";
    liveBtn.className = "tela-preview-live is-live";
    liveBtn.title = "Follow latest sampling step";

    const timing = make("section", previewBox);
    timing.className = "tela-timing";
    const timingHead = make("div", timing);
    timingHead.className = "tela-timing-head";
    make("strong", timingHead, "Step times");
    const average = make("p", timingHead, "Avg: —");
    const chart = make("canvas", timing);
    chart.width = 480;
    chart.height = 64;
    chart.setAttribute("aria-label", "Interactive step duration chart");

    const viewer = {
        node, status, decoderBadge, image, nextImage, placeholder, average, chart, scrub,
        prevBtn, playBtn, nextBtn, frameCounter, stepSlider, liveBtn,
        times: [], snapshots: [], selectedSnapshot: -1, selectedStep: null,
        hoverIndex: -1, live: true, paused: false, lastData: null, frameIndex: 0, playbackRevision: 0,
    };

    viewer.setMeta = (decoder, label) => {
        if (label) status.textContent = status.title = label;
        if (decoder) {
            decoderBadge.hidden = false;
            decoderBadge.textContent = decoder === "taeh3" ? "TAEH3" : "Latent2RGB";
        }
    };

    viewer.syncControls = () => {
        const count = viewer.snapshots.length;
        const idx = viewer.selectedSnapshot;
        prevBtn.disabled = count <= 1 || idx <= 0;
        nextBtn.disabled = count <= 1 || idx >= count - 1;
        stepSlider.disabled = count <= 1;
        stepSlider.max = String(Math.max(0, count - 1));
        stepSlider.value = String(Math.max(0, idx));
        liveBtn.classList.toggle("is-live", viewer.live);
        liveBtn.disabled = count === 0;
        playBtn.disabled = previewFrames(viewer.lastData).length < 2;
        playBtn.textContent = viewer.paused ? "▶" : "⏸";
    };

    viewer.showSnapshot = (index, isLive = false) => {
        if (!viewer.snapshots.length) return;
        const keepTime = viewer.live && isLive;
        const clamped = Math.max(0, Math.min(viewer.snapshots.length - 1, index));
        viewer.selectedSnapshot = clamped;
        viewer.live = isLive;
        const snap = viewer.snapshots[clamped];
        viewer.selectedStep = Number.isFinite(snap?.completed) ? snap.completed - 1 : null;
        const windowLabel = snap.joint ? " · Joint" : snap.window ? ` · Window ${snap.window}/${snap.windows}` : "";
        const stepLabel = snap.final ? "Final latent"
            : snap.step && snap.steps ? `Step ${snap.step}/${snap.steps}${windowLabel}`
                : `Preview ${clamped + 1}/${viewer.snapshots.length}`;
        viewer.setMeta(snap?.decoder, stepLabel);
        playPreview(node, viewer, snap, keepTime ? null : 0);
        viewer.syncControls();
        showTiming(viewer);
    };

    const togglePause = () => {
        viewer.paused = !viewer.paused;
        if (viewer.lastData) playPreview(node, viewer, viewer.lastData, viewer.frameIndex);
        viewer.syncControls();
    };

    stage.addEventListener("click", togglePause);
    scrub.addEventListener("pointerdown", event => event.stopPropagation());
    scrub.addEventListener("click", event => event.stopPropagation());
    scrub.addEventListener("input", () => {
        viewer.paused = true;
        playPreview(node, viewer, viewer.lastData, Number(scrub.value));
        viewer.syncControls();
    });
    playBtn.addEventListener("click", togglePause);
    prevBtn.addEventListener("click", () => viewer.showSnapshot(viewer.selectedSnapshot - 1, false));
    nextBtn.addEventListener("click", () => viewer.showSnapshot(viewer.selectedSnapshot + 1, false));
    liveBtn.addEventListener("click", () => {
        if (viewer.snapshots.length) viewer.showSnapshot(viewer.snapshots.length - 1, true);
    });
    stepSlider.addEventListener("input", () => {
        viewer.showSnapshot(Number(stepSlider.value), false);
    });

    const chartStepAt = event => {
        if (!viewer.times.length) return -1;
        const rect = chart.getBoundingClientRect();
        const relX = (event.clientX - rect.left) / Math.max(1, rect.width) * chart.width;
        const left = 44;
        const right = chart.width - 8;
        if (relX < left - 6 || relX > right + 6) return -1;
        if (viewer.times.length === 1) return 0;
        const ratio = Math.max(0, Math.min(1, (relX - left) / (right - left)));
        return Math.round(ratio * (viewer.times.length - 1));
    };

    chart.addEventListener("mousemove", event => {
        const idx = chartStepAt(event);
        if (idx !== viewer.hoverIndex) {
            viewer.hoverIndex = idx;
            showTiming(viewer);
        }
    });
    chart.addEventListener("mouseleave", () => {
        if (viewer.hoverIndex !== -1) {
            viewer.hoverIndex = -1;
            showTiming(viewer);
        }
    });
    chart.addEventListener("click", event => {
        const idx = chartStepAt(event);
        if (idx === -1 || !viewer.snapshots.length) return;
        const targetCompleted = idx + 1;
        let best = 0;
        let bestDist = Infinity;
        viewer.snapshots.forEach((snap, sIdx) => {
            const dist = Math.abs((snap.completed ?? sIdx + 1) - targetCompleted);
            if (dist < bestDist) {
                bestDist = dist;
                best = sIdx;
            }
        });
        viewer.showSnapshot(best);
    });

    viewers.set(node, viewer);
    viewer.syncControls();
    showTiming(viewer);
    for (const name of ["fps", "loop"]) {
        const widget = node.widgets?.find(item => item.name === name);
        if (!widget) continue;
        const callback = widget.callback;
        widget.callback = function () {
            const result = callback?.apply(this, arguments);
            if (viewer.lastData && !viewer.paused) playPreview(node, viewer, viewer.lastData, viewer.frameIndex);
            return result;
        };
    }

    const previewWidget = node.addDOMWidget("tela_live_preview", "div", previewBox, {
        serialize: false,
        hideOnZoom: true,
        getMinHeight: () => 240,
    });

    const updatePreviewSize = size => {
        const nodeWidth = size?.[0] ?? node.size?.[0] ?? 380;
        const nodeHeight = size?.[1] ?? node.size?.[1] ?? 560;
        const contentWidth = Math.max(240, Math.floor(nodeWidth - 28));
        let otherHeight = 0;
        for (const w of node.widgets ?? []) {
            if (w === previewWidget || w.hidden) continue;
            const h = w.computeSize ? w.computeSize(nodeWidth)[1] : 24;
            if (h > 0) otherHeight += h + 4;
        }
        const previewHeight = Math.max(240, Math.floor(nodeHeight - otherHeight - 68));
        previewBox.style.width = `${contentWidth}px`;
        previewBox.style.height = `${previewHeight}px`;
        const cw = Math.max(64, Math.floor(chart.clientWidth || contentWidth - 16));
        if (chart.width !== cw) {
            chart.width = cw;
            showTiming(viewer);
        }
    };

    const previousResize = node.onResize;
    node.onResize = function (size) {
        updatePreviewSize(size);
        return previousResize?.apply(this, arguments);
    };

    const syncLayout = () => {
        updatePreviewSize(node.size);
    };
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(syncLayout) : null;
    observer?.observe(chart);
    observer?.observe(previewBox);
    const previousRemoved = node.onRemoved;
    node.onRemoved = function () {
        clearTimeout(viewer.playback);
        viewer.playbackRevision++;
        observer?.disconnect();
        return previousRemoved?.apply(this, arguments);
    };
    const initialSize = [Math.max(node.size?.[0] ?? 0, 380), Math.max(node.size?.[1] ?? 0, 560)];
    node.setSize?.(initialSize);
    updatePreviewSize(initialSize);
    requestAnimationFrame(syncLayout);
}

function showTiming(viewer, event) {
    if (event) viewer.times.push(Number.isFinite(event.ms) ? event.ms / 1000 : null);
    const { times, chart } = viewer;
    const total = times.reduce((sum, seconds) => sum + seconds, 0);
    const measured = times.filter(Number.isFinite);
    const mean = measured.length ? total / measured.length : 0;
    const last = measured.at(-1);
    if (Number.isFinite(times[viewer.hoverIndex])) {
        viewer.average.textContent = `Step ${viewer.hoverIndex + 1}: ${times[viewer.hoverIndex].toFixed(2)}s · Avg ${mean.toFixed(2)}s`;
    } else if (measured.length) {
        viewer.average.textContent = `Last ${last.toFixed(2)}s · Avg ${mean.toFixed(2)}s · Total ${total.toFixed(1)}s`;
    } else {
        viewer.average.textContent = "Avg: —";
    }
    viewer.average.title = viewer.average.textContent;
    const ctx = chart.getContext("2d");
    if (!ctx) return;
    const { width, height } = chart;
    const left = 44;
    const right = width - 8;
    const top = 8;
    const bottom = height - 14;
    ctx.clearRect(0, 0, width, height);
    ctx.strokeStyle = "#202d3b";
    ctx.lineWidth = 1;
    for (const frac of [0, 0.5, 1]) {
        const gy = Math.round(top + frac * (bottom - top)) + 0.5;
        ctx.beginPath();
        ctx.moveTo(left, gy);
        ctx.lineTo(right, gy);
        ctx.stroke();
    }
    if (!measured.length) return;
    const max = Math.max(...measured, 0.001) * 1.12;
    const y = seconds => bottom - (seconds / max) * (bottom - top);
    const pointX = index => times.length === 1 ? left + (right - left) / 2 : left + index / (times.length - 1) * (right - left);

    // Subtle area fill under curve
    if (times.length > 1 && measured.length === times.length) {
        const grad = ctx.createLinearGradient(0, top, 0, bottom);
        grad.addColorStop(0, "rgba(116, 212, 186, 0.24)");
        grad.addColorStop(1, "rgba(116, 212, 186, 0.01)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.moveTo(pointX(0), bottom);
        times.forEach((seconds, index) => ctx.lineTo(pointX(index), y(seconds)));
        ctx.lineTo(pointX(times.length - 1), bottom);
        ctx.closePath();
        ctx.fill();
    }

    // Mean line
    const meanY = y(mean);
    ctx.strokeStyle = "#4c6b82";
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(left, meanY);
    ctx.lineTo(right, meanY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Active / hover vertical cursor
    const activeIdx = viewer.hoverIndex >= 0 ? viewer.hoverIndex : viewer.selectedStep;
    if (activeIdx !== null && activeIdx >= 0 && activeIdx < times.length) {
        const ax = pointX(activeIdx);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.35)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax, top);
        ctx.lineTo(ax, bottom);
        ctx.stroke();
    }

    // Axis labels
    ctx.fillStyle = "#a9bdcf";
    ctx.font = "10px sans-serif";
    ctx.fillText(`${max.toFixed(1)}s`, 4, top + 6);
    ctx.fillText("0s", 4, bottom + 2);
    ctx.fillText("1", left, height - 2);
    if (times.length > 1) {
        const endLabel = String(times.length);
        ctx.fillText(endLabel, right - ctx.measureText(endLabel).width, height - 2);
    }

    // Line & points
    ctx.strokeStyle = "#74d4ba";
    ctx.lineWidth = 2;
    if (times.length > 1) {
        ctx.beginPath();
        times.forEach((seconds, index) => {
            if (seconds === null) return;
            const x = pointX(index);
            if (index && times[index - 1] !== null) ctx.lineTo(x, y(seconds));
            else ctx.moveTo(x, y(seconds));
        });
        ctx.stroke();
    }
    times.forEach((seconds, index) => {
        if (seconds === null) return;
        const isHighlighted = index === activeIdx;
        ctx.fillStyle = isHighlighted ? "#ffffff" : "#74d4ba";
        ctx.beginPath();
        ctx.arc(pointX(index), y(seconds), isHighlighted ? 4 : times.length === 1 ? 3.5 : 2.2, 0, Math.PI * 2);
        ctx.fill();
    });
}

function previewFrames(data) {
    return data?.frames?.length ? data.frames : data?.image ? [data.image] : [];
}

function playPreview(node, viewer, data, startIndex = null) {
    clearTimeout(viewer.playback);
    const changed = viewer.lastData !== data;
    viewer.lastData = data;
    const frames = previewFrames(data);
    if (!frames.length) return;
    const revision = ++viewer.playbackRevision;
    const fps = Number(node.widgets?.find(widget => widget.name === "fps")?.value ?? data.fps ?? 8);
    const frameMs = 1000 / (Math.max(1, Math.min(60, fps)) || 8);
    const loop = node.widgets?.find(widget => widget.name === "loop")?.value ?? data.loop ?? true;
    const now = () => globalThis.performance?.now() ?? Date.now();
    if (startIndex !== null || viewer.playbackStart == null || (changed && viewer.playbackEnded && !loop)) {
        viewer.playbackStart = now() - (startIndex ?? 0) * frameMs;
        viewer.playbackEnded = false;
    }
    viewer.scrub.hidden = frames.length < 2;
    viewer.scrub.max = String(frames.length - 1);

    const advance = async () => {
        const elapsed = Math.max(0, now() - viewer.playbackStart);
        const current = viewer.paused ? (startIndex ?? viewer.frameIndex) : Math.floor(elapsed / frameMs);
        const index = loop && !viewer.paused ? current % frames.length : Math.min(current, frames.length - 1);
        if (viewer.image.hidden || viewer.image.src !== frames[index]) {
            const pending = viewer.nextImage;
            pending.src = frames[index];
            try {
                await pending.decode?.();
            } catch {
                return;
            }
            if (revision !== viewer.playbackRevision) return;
            viewer.image.hidden = true;
            pending.hidden = false;
            [viewer.image, viewer.nextImage] = [pending, viewer.image];
        }
        viewer.frameIndex = index;
        viewer.placeholder.hidden = true;
        viewer.scrub.value = String(index);
        viewer.frameCounter.textContent = `${index + 1}/${frames.length}`;
        if (viewer.paused || frames.length <= 1) return;
        viewer.playbackEnded = !loop && index === frames.length - 1;
        if (!viewer.playbackEnded) {
            const nextFrame = viewer.playbackStart + (current + 1) * frameMs;
            viewer.playback = setTimeout(advance, Math.max(0, nextFrame - now()));
        }
    };
    advance();
}

function updateViewers(event) {
    for (const node of app.graph?._nodes ?? []) {
        const viewer = viewers.get(node);
        if (!viewer || String(resolveInputNode(node, 0)?.id) !== String(event.node)) continue;
        if (event.phase === "start") {
            viewer.run = event.run;
            clearTimeout(viewer.playback);
            viewer.playbackRevision++;
            viewer.playbackStart = null;
            viewer.playbackEnded = false;
            for (const img of [viewer.image, viewer.nextImage]) {
                img.hidden = true;
                img.removeAttribute("src");
            }
            viewer.scrub.hidden = true;
            viewer.lastData = null;
            viewer.frameIndex = 0;
            viewer.placeholder.hidden = false;
            viewer.placeholder.textContent = "Sampling started · Waiting for first step...";
            viewer.decoderBadge.hidden = true;
            viewer.setMeta(null, "Starting…");
            viewer.frameCounter.textContent = "—";
            viewer.times = [];
            viewer.snapshots = [];
            viewer.selectedSnapshot = -1;
            viewer.selectedStep = null;
            viewer.hoverIndex = -1;
            viewer.live = true;
            viewer.paused = false;
            viewer.syncControls();
            showTiming(viewer);
        } else if (viewer.run === event.run && event.phase === "preview") {
            while (viewer.snapshots.length && viewer.snapshots[0].completed < event.history_start) {
                viewer.snapshots.shift();
                viewer.selectedSnapshot--;
            }
            viewer.snapshots.push(event);
            if (viewer.live) {
                viewer.showSnapshot(viewer.snapshots.length - 1, true);
            } else if (viewer.selectedSnapshot < 0) {
                viewer.showSnapshot(0, true);
            } else {
                viewer.syncControls();
            }
        } else if (viewer.run === event.run && event.phase === "step") {
            if (viewer.live && !viewer.snapshots.length) showStepStatus(viewer, event);
            showTiming(viewer, event);
        } else if (viewer.run === event.run && ["error", "cancelled", "preview_error"].includes(event.phase)) {
            viewer.setMeta(null, event.message || "Sampling cancelled");
        }
    }
}

const windowEditors = new WeakMap();

function makeRefChip(title, poster) {
    const chip = document.createElement("span");
    chip.className = "tela-ref-chip";
    chip.contentEditable = "false";
    chip.dataset.ref = title;
    if (poster) {
        const img = document.createElement("img");
        img.src = poster;
        img.alt = "";
        img.addEventListener("error", () => {
            img.remove();
            const badge = document.createElement("span");
            badge.className = "tela-ref-chip-badge";
            badge.textContent = title.includes("视频") ? "V" : title.includes("音频") ? "A" : "I";
            chip.prepend(badge);
        }, { once: true });
        chip.append(img);
    } else {
        const badge = document.createElement("span");
        badge.className = "tela-ref-chip-badge";
        badge.textContent = title.includes("视频") ? "V" : title.includes("音频") ? "A" : "I";
        chip.append(badge);
    }
    const label = document.createElement("span");
    label.textContent = `@${title}`;
    chip.append(label);
    return chip;
}

function serializePromptEditor(editor) {
    const walk = parent => {
        let out = "";
        const children = Array.from(parent.childNodes);
        children.forEach((child, index) => {
            if (child.nodeType === Node.TEXT_NODE) {
                out += child.nodeValue.replace(/\u00a0/g, " ");
            } else if (child.nodeType === Node.ELEMENT_NODE) {
                if (child.classList.contains("tela-ref-chip")) {
                    out += `@{${child.dataset.ref}}`;
                } else if (child.tagName === "BR") {
                    out += "\n";
                } else if (child.tagName === "DIV" || child.tagName === "P") {
                    if (index > 0 && !out.endsWith("\n")) out += "\n";
                    out += walk(child);
                } else {
                    out += walk(child);
                }
            }
        });
        return out;
    };
    return walk(editor).replace(/\n$/, "");
}

function renderPromptEditor(editor, text, refsByTitle) {
    editor.replaceChildren();
    if (!text) return;
    const parts = String(text).split(/(@\{[^{}\n]+\})/g);
    for (const part of parts) {
        if (!part) continue;
        const match = part.match(/^@\{([^{}\n]+)\}$/);
        if (match) {
            const title = match[1].trim();
            editor.append(makeRefChip(title, refsByTitle.get(title)?.poster));
        } else {
            const lines = part.split("\n");
            lines.forEach((line, idx) => {
                if (idx > 0) editor.append(document.createElement("br"));
                if (line) editor.append(document.createTextNode(line));
            });
        }
    }
}

function attachWindow(node) {
    const widget = node.widgets?.find(item => item.name === "prompt");
    if (widget) {
        widget.type = "converted-widget";
        widget.hidden = true;
        widget.computeSize = () => [0, -4];
    }
    const editor = document.createElement("div");
    editor.className = "tela-prompt-editor";
    editor.contentEditable = "true";
    editor.spellcheck = false;
    editor.dataset.placeholder = "输入提示词，输入 @ 选择参考图/视频缩略图...";

    let menu = null;
    let activeIndex = 0;
    let composing = false;
    let pendingMatch = null;

    const refsMap = () => new Map(pickerReferences(node).map(item => [item.title, item]));

    const refreshThumbnails = () => {
        const map = refsMap();
        for (const chip of editor.querySelectorAll(".tela-ref-chip")) {
            const title = chip.dataset.ref;
            const poster = map.get(title)?.poster;
            const existingImg = chip.querySelector("img");
            if (poster && (!existingImg || existingImg.src !== poster)) {
                chip.replaceWith(makeRefChip(title, poster));
            }
        }
    };

    const syncToWidget = () => {
        if (!widget) return;
        const value = serializePromptEditor(editor);
        if (widget.value !== value) {
            widget.value = value;
            widget.callback?.(value);
            node.setDirtyCanvas?.(true, true);
        }
    };

    const loadFromWidget = () => {
        const linked = Boolean(node.inputs?.some(input => input.name === "prompt" && input.link != null));
        editor.classList.toggle("is-disabled", linked);
        editor.contentEditable = linked ? "false" : "true";
        renderPromptEditor(editor, widget?.value ?? "", refsMap());
    };

    const close = () => {
        menu?.remove();
        menu = null;
        activeIndex = 0;
        pendingMatch = null;
    };

    const highlight = next => {
        const buttons = menu ? Array.from(menu.querySelectorAll("button")) : [];
        if (!buttons.length) return;
        activeIndex = (next + buttons.length) % buttons.length;
        buttons.forEach((btn, idx) => btn.classList.toggle("is-active", idx === activeIndex));
        buttons[activeIndex].scrollIntoView?.({ block: "nearest" });
    };

    const insertChoice = item => {
        if (!pendingMatch) return;
        const { textNode, startOffset, endOffset } = pendingMatch;
        if (!editor.contains(textNode)) {
            close();
            return;
        }
        const before = textNode.nodeValue.slice(0, startOffset);
        const after = textNode.nodeValue.slice(endOffset);
        const parent = textNode.parentNode;
        const chip = makeRefChip(item.title, item.poster);
        const spacer = document.createTextNode(after.startsWith(" ") ? after : " " + after);
        if (before) {
            textNode.nodeValue = before;
            parent.insertBefore(chip, textNode.nextSibling);
            parent.insertBefore(spacer, chip.nextSibling);
        } else {
            parent.insertBefore(chip, textNode);
            parent.insertBefore(spacer, textNode);
            parent.removeChild(textNode);
        }
        const sel = window.getSelection();
        const range = document.createRange();
        range.setStart(spacer, 1);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
        close();
        syncToWidget();
        editor.focus();
    };

    const updatePicker = () => {
        close();
        if (composing) return;
        const sel = window.getSelection();
        if (!sel || !sel.rangeCount || !sel.isCollapsed) return;
        const range = sel.getRangeAt(0);
        if (!editor.contains(range.startContainer)) return;
        const { startContainer, startOffset } = range;
        const textNode = startContainer.nodeType === Node.TEXT_NODE
            ? startContainer : startContainer.childNodes[startOffset - 1];
        if (textNode?.nodeType !== Node.TEXT_NODE) return;
        const offset = textNode === startContainer ? startOffset : textNode.length;
        const match = textNode.nodeValue.slice(0, offset).match(/[@＠]([^@＠{}\n]{0,32})$/);
        if (!match) return;
        const query = match[1].trim().toLowerCase();
        const choices = pickerReferences(node).filter(item => (item.title + item.source).toLowerCase().includes(query));
        if (!choices.length) return;
        pendingMatch = { textNode, startOffset: match.index, endOffset: offset };
        menu = make("div", document.body);
        menu.className = "tela-picker";
        const caretRect = range.getBoundingClientRect();
        const boxRect = editor.getBoundingClientRect();
        const anchorLeft = caretRect.left || boxRect.left;
        const anchorBottom = (caretRect.bottom || boxRect.bottom) + 4;
        menu.style.left = Math.max(8, Math.min(anchorLeft, window.innerWidth - 260)) + "px";
        menu.style.top = Math.max(8, Math.min(anchorBottom, window.innerHeight - 250)) + "px";
        menu.addEventListener("mousedown", event => {
            event.preventDefault();
            event.stopPropagation();
        });
        for (const item of choices) {
            const button = make("button", menu);
            button.type = "button";
            if (item.poster) {
                const image = make("img", button);
                image.src = item.poster;
                image.alt = "";
                image.addEventListener("error", () => image.remove(), { once: true });
            }
            make("span", button, item.source ? `${item.title} · ${item.source}` : item.title);
            button.addEventListener("mousedown", event => {
                event.preventDefault();
                event.stopPropagation();
                insertChoice(item);
            });
        }
        highlight(0);
    };

    editor.addEventListener("compositionstart", () => { composing = true; });
    editor.addEventListener("compositionend", () => {
        composing = false;
        syncToWidget();
        updatePicker();
    });
    editor.addEventListener("input", () => {
        syncToWidget();
        updatePicker();
    });
    editor.addEventListener("paste", event => {
        event.preventDefault();
        const text = event.clipboardData?.getData("text/plain") ?? "";
        if (!text) return;
        const sel = window.getSelection();
        if (!sel || !sel.rangeCount) return;
        const range = sel.getRangeAt(0);
        range.deleteContents();
        const frag = document.createDocumentFragment();
        const map = refsMap();
        const parts = text.split(/(@\{[^{}\n]+\})/g);
        let lastNode = null;
        for (const part of parts) {
            if (!part) continue;
            const m = part.match(/^@\{([^{}\n]+)\}$/);
            if (m) {
                const title = m[1].trim();
                lastNode = makeRefChip(title, map.get(title)?.poster);
                frag.append(lastNode);
            } else {
                const lines = part.split("\n");
                lines.forEach((line, idx) => {
                    if (idx > 0) {
                        lastNode = document.createElement("br");
                        frag.append(lastNode);
                    }
                    if (line) {
                        lastNode = document.createTextNode(line);
                        frag.append(lastNode);
                    }
                });
            }
        }
        range.insertNode(frag);
        if (lastNode) {
            const nextRange = document.createRange();
            nextRange.setStartAfter(lastNode);
            nextRange.collapse(true);
            sel.removeAllRanges();
            sel.addRange(nextRange);
        }
        syncToWidget();
    });
    editor.addEventListener("keydown", event => {
        if (menu) {
            if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                close();
                return;
            }
            if (event.key === "ArrowDown") {
                event.preventDefault();
                event.stopPropagation();
                highlight(activeIndex + 1);
                return;
            }
            if (event.key === "ArrowUp") {
                event.preventDefault();
                event.stopPropagation();
                highlight(activeIndex - 1);
                return;
            }
            if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.stopPropagation();
                const buttons = menu.querySelectorAll("button");
                buttons[activeIndex]?.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
                return;
            }
        }
        event.stopPropagation();
    });
    editor.addEventListener("mousedown", event => event.stopPropagation());
    editor.addEventListener("wheel", event => event.stopPropagation());
    editor.addEventListener("focus", refreshThumbnails);
    editor.addEventListener("blur", () => setTimeout(() => {
        if (document.activeElement !== editor) close();
    }, 120));

    const syncKeyframePins = () => {
        const toggle = node.widgets?.find(item => item.name === "enable_keyframe_pins");
        const pins = node.widgets?.find(item => item.name === "keyframe_pins");
        if (pins && toggle) {
            pins.disabled = !toggle.value;
            node.setDirtyCanvas?.(true, true);
        }
    };
    const toggleWidget = node.widgets?.find(item => item.name === "enable_keyframe_pins");
    if (toggleWidget) {
        const prevCb = toggleWidget.callback;
        toggleWidget.callback = function () {
            const res = prevCb?.apply(this, arguments);
            syncKeyframePins();
            return res;
        };
    }

    const previousConfigure = node.onConfigure;
    node.onConfigure = function () {
        const result = previousConfigure?.apply(this, arguments);
        loadFromWidget();
        syncKeyframePins();
        return result;
    };
    const previousConn = node.onConnectionsChange;
    node.onConnectionsChange = function () {
        const result = previousConn?.apply(this, arguments);
        const linked = Boolean(node.inputs?.some(input => input.name === "prompt" && input.link != null));
        editor.classList.toggle("is-disabled", linked);
        editor.contentEditable = linked ? "false" : "true";
        refreshThumbnails();
        return result;
    };
    const previousRemoved = node.onRemoved;
    node.onRemoved = function () {
        close();
        return previousRemoved?.apply(this, arguments);
    };

    windowEditors.set(node, refreshThumbnails);
    loadFromWidget();
    syncKeyframePins();
    node.addDOMWidget("tela_prompt_editor", "div", editor, {
        serialize: false, hideOnZoom: true, getMinHeight: () => 96,
    });
}

function includesWindow(sampler, target) {
    const seen = new Set();
    function from(node, name) {
        return (node.inputs ?? []).some((input, index) => name(input.name) && reaches(resolveInputNode(node, index)));
    }
    function reaches(node) {
        if (!node || seen.has(node)) return false;
        if (node === target) return true;
        seen.add(node);
        return from(node, input => input === "previous" || (node.comfyClass !== windowId && node.type !== windowId));
    }
    return from(sampler, input => input === "windows" || /(?:^|\.)windows?_\d+$/.test(input));
}

function pickerReferences(node) {
    const graph = node.graph ?? app.graph;
    const samplers = (graph?._nodes ?? []).filter(candidate =>
        (candidate.comfyClass === nodeId || candidate.type === nodeId) && includesWindow(candidate, node));
    const activeSamplers = samplers.filter(candidate => candidate.mode !== 2 && candidate.mode !== 4);
    const choices = [];
    const add = (owner, prefix) => {
        for (const [i, input] of (owner.inputs ?? []).entries()) {
            const match = input.name.match(/ref_(image|video|audio)_(\d+)$/);
            if (!match || input.link == null) continue;
            const source = resolveInputNode(owner, i);
            const kind = match[1];
            const title = prefix + { image: "图像", video: "视频", audio: "音频" }[kind] + " " + (Number(match[2]) + 1);
            let poster = source?.imgs?.[0]?.src;
            if (!poster && kind === "image" && (source?.comfyClass === "LoadImage" || source?.type === "LoadImage")) {
                const path = source.widgets?.find(widget => widget.name === "image")?.value;
                if (typeof path === "string" && path) {
                    const pieces = path.split(/[\\/]/);
                    const filename = pieces.pop();
                    poster = api.apiURL("/view?" + new URLSearchParams({
                        filename, subfolder: pieces.join("/"), type: "input", preview: "webp;70",
                    }));
                }
            }
            choices.push({ title, poster, source: source?.title ?? "" });
        }
    };
    if (activeSamplers.length === 1) add(activeSamplers[0], "全局");
    else if (samplers.length === 1) add(samplers[0], "全局");
    add(node, "");
    for (const reference of windowChoices.get(node) ?? []) {
        if (!reference.name || choices.some(choice => choice.title === reference.name)) continue;
        const parent = choices.find(choice =>
            reference.name.startsWith(choice.title + "."));
        if (parent) choices.push({ ...parent, title: reference.name });
    }
    return choices;
}

function showWindowReferences(windows) {
    for (const window of windows) {
        if (window.node == null) continue;
        const windowNode = app.graph?.getNodeById(window.node);
        if (windowNode) {
            windowChoices.set(windowNode, window.references);
            windowEditors.get(windowNode)?.();
        }
    }
}

api.addEventListener(eventName, ({ detail }) => {
    updateViewers(detail);
    if (detail.phase === "references") showWindowReferences(detail.windows);
    const node = app.graph?.getNodeById(detail.node);
    const panel = panels.get(node);
    if (!panel) return;
    if (detail.phase === "start") {
        panel.run = detail.run;
        return;
    }
    if (panel.run !== detail.run) return;
    if (detail.phase === "vram") {
        panel.setMemory?.(detail.total);
    } else if (detail.phase === "steps") {
        panel.setSteps?.(detail.steps);
    }
});

function openFilePickerMenu(anchor, endpoint, field, placeholder, emptyText, onSelect) {
    document.querySelectorAll(".tela-lora-menu").forEach(el => el.remove());
    const menu = make("div", document.body);
    menu.className = "tela-lora-menu";
    const rect = anchor.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - 356)) + "px";
    menu.style.top = Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - 292)) + "px";
    const search = make("input", menu);
    search.type = "text";
    search.placeholder = placeholder;
    const list = make("div", menu);
    list.className = "tela-lora-menu-list";
    make("p", list, "Loading...");
    let allItems = [];
    const close = () => {
        menu.remove();
        document.removeEventListener("mousedown", onOutside, true);
        document.removeEventListener("keydown", onKey, true);
    };
    const onOutside = event => {
        if (!menu.contains(event.target) && !anchor.contains(event.target)) close();
    };
    const onKey = event => {
        if (event.key === "Escape") close();
    };
    document.addEventListener("mousedown", onOutside, true);
    document.addEventListener("keydown", onKey, true);
    const renderOptions = query => {
        list.replaceChildren();
        const q = query.trim().toLowerCase();
        const filtered = allItems.filter(name => name.toLowerCase().includes(q));
        if (!filtered.length) {
            make("p", list, allItems.length ? "No matching files" : emptyText);
            return;
        }
        for (const name of filtered) {
            const btn = make("button", list, name);
            btn.type = "button";
            btn.title = name;
            btn.addEventListener("click", () => {
                onSelect(name);
                close();
            });
        }
    };
    search.addEventListener("input", () => renderOptions(search.value));
    request(endpoint).then(data => {
        allItems = data?.[field] ?? [];
        renderOptions(search.value);
        search.focus();
    }).catch(err => {
        list.replaceChildren();
        make("p", list, err.message || "Failed to load list");
    });
}

function openLoraMenu(anchor, onSelect) {
    return openFilePickerMenu(
        anchor, "loras", "loras", "Search LoRAs...", "No .safetensors files in models/loras", onSelect,
    );
}

function openDialMenu(anchor, onSelect) {
    return openFilePickerMenu(
        anchor, "dials", "dials", "Search Dials...", "No .safetensors files in models/dials or models/loras/dials", onSelect,
    );
}

function attachLoraLoader(node) {
    const widget = node.widgets?.find(item => item.name === "loras_json");
    if (widget) {
        widget.type = "converted-widget";
        widget.hidden = true;
        widget.computeSize = () => [0, -4];
    }
    const root = document.createElement("section");
    root.className = "tela-lora-panel";
    const head = make("div", root);
    head.className = "tela-lora-head";
    const headLeft = make("div", head);
    headLeft.className = "tela-lora-head-left";
    const toggleAllBtn = make("button", headLeft);
    toggleAllBtn.type = "button";
    toggleAllBtn.className = "tela-lora-switch";
    toggleAllBtn.setAttribute("aria-label", "Toggle All LoRAs");
    make("span", headLeft, "Toggle All");
    make("span", head, "Strength");
    const list = make("div", root);
    list.className = "tela-lora-list";
    const addBtn = make("button", root, "+ Add Lora");
    addBtn.type = "button";
    addBtn.className = "tela-lora-add";

    let items = [];
    let dragIndex = -1;

    const load = () => {
        try {
            const parsed = JSON.parse(widget?.value || "[]");
            items = Array.isArray(parsed) ? parsed.map(item => ({
                on: item?.on !== false,
                lora: String(item?.lora ?? ""),
                strength: Number.isFinite(Number(item?.strength)) ? Number(item.strength) : 1.0,
                mode: item?.mode === "merge" ? "merge" : "branch",
            })) : [];
        } catch {
            items = [];
        }
    };

    const save = () => {
        if (widget) widget.value = JSON.stringify(items);
        node.setDirtyCanvas?.(true, true);
    };

    const updateSize = () => {
        const minH = Math.max(106, 68 + items.length * 29);
        if (node.size) {
            node.setSize?.([Math.max(node.size[0], 440), Math.max(node.size[1], minH + 34)]);
        }
    };

    const render = () => {
        const allOn = items.length > 0 && items.every(item => item.on);
        toggleAllBtn.classList.toggle("is-on", allOn);
        list.replaceChildren();
        items.forEach((item, index) => {
            const rowEl = make("div", list);
            rowEl.className = "tela-lora-row" + (item.on ? "" : " is-off");
            rowEl.draggable = true;
            rowEl.addEventListener("dragstart", event => {
                dragIndex = index;
                rowEl.classList.add("is-dragging");
                event.dataTransfer.effectAllowed = "move";
                event.dataTransfer.setData("text/plain", String(index));
            });
            rowEl.addEventListener("dragend", () => {
                dragIndex = -1;
                rowEl.classList.remove("is-dragging");
                list.querySelectorAll(".is-over").forEach(el => el.classList.remove("is-over"));
            });
            rowEl.addEventListener("dragover", event => {
                if (dragIndex === -1 || dragIndex === index) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = "move";
                rowEl.classList.add("is-over");
            });
            rowEl.addEventListener("dragleave", () => rowEl.classList.remove("is-over"));
            rowEl.addEventListener("drop", event => {
                event.preventDefault();
                rowEl.classList.remove("is-over");
                if (dragIndex === -1 || dragIndex === index) return;
                const [moved] = items.splice(dragIndex, 1);
                items.splice(index, 0, moved);
                dragIndex = -1;
                save();
                render();
            });

            const handle = make("span", rowEl, "⋮⋮");
            handle.className = "tela-lora-handle";
            handle.title = "Drag to reorder";

            const sw = make("button", rowEl);
            sw.type = "button";
            sw.className = "tela-lora-switch" + (item.on ? " is-on" : "");
            sw.addEventListener("click", () => {
                item.on = !item.on;
                save();
                render();
            });

            const nameBtn = make("button", rowEl, item.lora || "(select LoRA)");
            nameBtn.type = "button";
            nameBtn.className = "tela-lora-name";
            nameBtn.title = item.lora;
            nameBtn.addEventListener("click", () => {
                openLoraMenu(nameBtn, selected => {
                    item.lora = selected;
                    save();
                    render();
                });
            });

            const modeBtn = make("button", rowEl, item.mode);
            modeBtn.type = "button";
            modeBtn.className = "tela-lora-mode" + (item.mode === "branch" ? " is-branch" : "");
            modeBtn.title = item.mode === "branch"
                ? "branch: low-rank side branch (recommended for INT8/INT4 models)"
                : "merge: fold weights into base checkpoint";
            modeBtn.addEventListener("click", () => {
                item.mode = item.mode === "branch" ? "merge" : "branch";
                save();
                render();
            });

            const strengthBox = make("div", rowEl);
            strengthBox.className = "tela-lora-strength";
            const dec = make("button", strengthBox, "◀");
            dec.type = "button";
            dec.className = "tela-lora-step";
            const val = make("input", strengthBox);
            val.type = "text";
            val.className = "tela-lora-val";
            val.value = item.strength.toFixed(2);
            const inc = make("button", strengthBox, "▶");
            inc.type = "button";
            inc.className = "tela-lora-step";

            const setStrength = next => {
                const clamped = Math.max(-10, Math.min(10, Math.round(next * 100) / 100));
                item.strength = clamped;
                val.value = clamped.toFixed(2);
                save();
            };
            dec.addEventListener("click", () => setStrength(item.strength - 0.05));
            inc.addEventListener("click", () => setStrength(item.strength + 0.05));
            val.addEventListener("change", () => {
                const parsed = Number.parseFloat(val.value);
                setStrength(Number.isFinite(parsed) ? parsed : item.strength);
            });
            val.addEventListener("mousedown", event => event.stopPropagation());

            const del = make("button", rowEl, "×");
            del.type = "button";
            del.className = "tela-lora-del";
            del.title = "Remove LoRA";
            del.addEventListener("click", () => {
                items.splice(index, 1);
                save();
                render();
            });
        });
        updateSize();
    };

    toggleAllBtn.addEventListener("click", () => {
        if (!items.length) return;
        const next = !items.every(item => item.on);
        for (const item of items) item.on = next;
        save();
        render();
    });

    addBtn.addEventListener("click", () => {
        openLoraMenu(addBtn, selected => {
            items.push({ on: true, lora: selected, strength: 1.0, mode: "branch" });
            save();
            render();
        });
    });

    const previousConfigure = node.onConfigure;
    node.onConfigure = function () {
        const result = previousConfigure?.apply(this, arguments);
        load();
        render();
        return result;
    };

    load();
    render();
    node.addDOMWidget("tela_lora_loader", "section", root, {
        serialize: false, hideOnZoom: true, getMinHeight: () => Math.max(106, 68 + items.length * 29),
    });
    node.setSize?.([Math.max(node.size?.[0] ?? 0, 440), Math.max(node.size?.[1] ?? 0, 150)]);
}

function attachDialLoader(node) {
    const widget = node.widgets?.find(item => item.name === "dials_json");
    if (widget) {
        widget.type = "converted-widget";
        widget.hidden = true;
        widget.computeSize = () => [0, -4];
    }
    const root = document.createElement("section");
    root.className = "tela-lora-panel";
    const head = make("div", root);
    head.className = "tela-lora-head";
    const headLeft = make("div", head);
    headLeft.className = "tela-lora-head-left";
    const toggleAllBtn = make("button", headLeft);
    toggleAllBtn.type = "button";
    toggleAllBtn.className = "tela-lora-switch";
    toggleAllBtn.setAttribute("aria-label", "Toggle All Dials");
    make("span", headLeft, "Toggle All");
    make("span", head, "Strength");
    const list = make("div", root);
    list.className = "tela-lora-list";
    const addBtn = make("button", root, "+ Add Dial");
    addBtn.type = "button";
    addBtn.className = "tela-lora-add";

    let items = [];
    let dragIndex = -1;

    const load = () => {
        try {
            const parsed = JSON.parse(widget?.value || "[]");
            items = Array.isArray(parsed) ? parsed.map(item => ({
                on: item?.on !== false,
                dial: String(item?.dial ?? ""),
                strength: Number.isFinite(Number(item?.strength)) ? Number(item.strength) : 1.0,
                hold: Boolean(item?.hold),
            })) : [];
        } catch {
            items = [];
        }
    };

    const save = () => {
        if (widget) widget.value = JSON.stringify(items);
        node.setDirtyCanvas?.(true, true);
    };

    const updateSize = () => {
        const minH = Math.max(106, 68 + items.length * 29);
        if (node.size) {
            node.setSize?.([Math.max(node.size[0], 440), Math.max(node.size[1], minH + 34)]);
        }
    };

    const render = () => {
        const allOn = items.length > 0 && items.every(item => item.on);
        toggleAllBtn.classList.toggle("is-on", allOn);
        list.replaceChildren();
        items.forEach((item, index) => {
            const rowEl = make("div", list);
            rowEl.className = "tela-lora-row" + (item.on ? "" : " is-off");
            rowEl.draggable = true;
            rowEl.addEventListener("dragstart", event => {
                dragIndex = index;
                rowEl.classList.add("is-dragging");
                event.dataTransfer.effectAllowed = "move";
                event.dataTransfer.setData("text/plain", String(index));
            });
            rowEl.addEventListener("dragend", () => {
                dragIndex = -1;
                rowEl.classList.remove("is-dragging");
                list.querySelectorAll(".is-over").forEach(el => el.classList.remove("is-over"));
            });
            rowEl.addEventListener("dragover", event => {
                if (dragIndex === -1 || dragIndex === index) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = "move";
                rowEl.classList.add("is-over");
            });
            rowEl.addEventListener("dragleave", () => rowEl.classList.remove("is-over"));
            rowEl.addEventListener("drop", event => {
                event.preventDefault();
                rowEl.classList.remove("is-over");
                if (dragIndex === -1 || dragIndex === index) return;
                const [moved] = items.splice(dragIndex, 1);
                items.splice(index, 0, moved);
                dragIndex = -1;
                save();
                render();
            });

            const handle = make("span", rowEl, "⋮⋮");
            handle.className = "tela-lora-handle";
            handle.title = "Drag to reorder";

            const sw = make("button", rowEl);
            sw.type = "button";
            sw.className = "tela-lora-switch" + (item.on ? " is-on" : "");
            sw.addEventListener("click", () => {
                item.on = !item.on;
                save();
                render();
            });

            const nameBtn = make("button", rowEl, item.dial || "(select Dial)");
            nameBtn.type = "button";
            nameBtn.className = "tela-lora-name";
            nameBtn.title = item.dial;
            nameBtn.addEventListener("click", () => {
                openDialMenu(nameBtn, selected => {
                    item.dial = selected;
                    save();
                    render();
                });
            });

            const holdBtn = make("button", rowEl, item.hold ? "hold" : "free");
            holdBtn.type = "button";
            holdBtn.className = "tela-lora-mode" + (item.hold ? " is-branch" : "");
            holdBtn.title = item.hold
                ? "hold: orthogonalize other dials against this steering vector"
                : "free: standard additive steering vector";
            holdBtn.addEventListener("click", () => {
                item.hold = !item.hold;
                save();
                render();
            });

            const strengthBox = make("div", rowEl);
            strengthBox.className = "tela-lora-strength";
            const dec = make("button", strengthBox, "◀");
            dec.type = "button";
            dec.className = "tela-lora-step";
            const val = make("input", strengthBox);
            val.type = "text";
            val.className = "tela-lora-val";
            val.value = item.strength.toFixed(2);
            const inc = make("button", strengthBox, "▶");
            inc.type = "button";
            inc.className = "tela-lora-step";

            const setStrength = next => {
                const clamped = Math.max(-10, Math.min(10, Math.round(next * 100) / 100));
                item.strength = clamped;
                val.value = clamped.toFixed(2);
                save();
            };
            dec.addEventListener("click", () => setStrength(item.strength - 0.1));
            inc.addEventListener("click", () => setStrength(item.strength + 0.1));
            val.addEventListener("change", () => {
                const parsed = Number.parseFloat(val.value);
                setStrength(Number.isFinite(parsed) ? parsed : item.strength);
            });
            val.addEventListener("mousedown", event => event.stopPropagation());

            const del = make("button", rowEl, "×");
            del.type = "button";
            del.className = "tela-lora-del";
            del.title = "Remove Dial";
            del.addEventListener("click", () => {
                items.splice(index, 1);
                save();
                render();
            });
        });
        updateSize();
    };

    toggleAllBtn.addEventListener("click", () => {
        if (!items.length) return;
        const next = !items.every(item => item.on);
        for (const item of items) item.on = next;
        save();
        render();
    });

    addBtn.addEventListener("click", () => {
        openDialMenu(addBtn, selected => {
            items.push({ on: true, dial: selected, strength: 1.0, hold: false });
            save();
            render();
        });
    });

    const previousConfigure = node.onConfigure;
    node.onConfigure = function () {
        const result = previousConfigure?.apply(this, arguments);
        load();
        render();
        return result;
    };

    load();
    render();
    node.addDOMWidget("tela_dial_loader", "section", root, {
        serialize: false, hideOnZoom: true, getMinHeight: () => Math.max(106, 68 + items.length * 29),
    });
    node.setSize?.([Math.max(node.size?.[0] ?? 0, 440), Math.max(node.size?.[1] ?? 0, 150)]);
}

function attachEngineManager(node) {
    const root = document.createElement("section");
    root.className = "tela-tool";
    const head = make("div", root);
    head.className = "tela-tool-head";
    const title = make("span", head, "Tela Engine");
    title.className = "tela-tool-title";
    const badge = make("span", head, "Checking...");
    badge.className = "tela-badge";

    const kv = make("div", root);
    kv.className = "tela-kv";
    const kvRow = label => {
        const k = make("span", kv, label);
        k.className = "tela-kv-k";
        const v = make("span", kv, "—");
        v.className = "tela-kv-v";
        return v;
    };
    const versionVal = kvRow("Version");
    const gpuVal = kvRow("GPU");
    const pathVal = kvRow("Path");

    const progress = make("div", root);
    progress.className = "tela-progress";
    progress.hidden = true;
    const progressBar = make("div", progress);
    progressBar.className = "tela-progress-bar";

    const msg = make("p", root, "");
    msg.className = "tela-tool-msg";

    const pathBox = make("div", root);
    pathBox.className = "tela-path-box";
    make("label", pathBox, "Server engine override");
    const pathRow = make("div", pathBox);
    pathRow.className = "tela-path-row";
    const pathInput = make("input", pathRow);
    pathInput.type = "text";
    pathInput.placeholder = "Configure TELA_EXECUTABLE on the server";
    pathInput.readOnly = true;
    pathInput.addEventListener("mousedown", event => event.stopPropagation());
    const fileInput = make("input", pathBox);
    fileInput.type = "file";
    fileInput.accept = ".zip,.tar.gz,.tgz";
    fileInput.hidden = true;
    const browseBtn = make("button", pathRow, "Upload Official Archive");
    browseBtn.type = "button";
    browseBtn.hidden = true;

    const actions = make("div", root);
    actions.className = "tela-tool-actions";
    const checkBtn = make("button", actions, "Check Engine");
    checkBtn.type = "button";
    const installBtn = make("button", actions, "Auto Install");
    installBtn.type = "button";

    const setBadge = (text, tone = "") => {
        badge.textContent = text;
        badge.className = "tela-badge" + (tone ? " " + tone : "");
    };

    let canUpgrade = false;

    const renderReport = report => {
        browseBtn.hidden = !report.allow_upload;
        msg.className = "tela-tool-msg";
        progress.hidden = true;
        if (typeof report.custom_path === "string" && document.activeElement !== pathInput) {
            pathInput.value = report.custom_path;
        }
        if (report.phase === "ready") {
            canUpgrade = Boolean(report.update_available);
            if (canUpgrade && report.target_version) {
                setBadge(`Update · v${report.version} → v${report.target_version}`, "warn");
                installBtn.textContent = `Update to ${report.target_version}`;
                installBtn.classList.add("primary");
            } else {
                setBadge(`Ready · v${report.version}`, "ok");
                installBtn.textContent = "Auto Install";
                installBtn.classList.remove("primary");
            }
            versionVal.textContent = `Tela ${report.version} (ABI v${report.abi})`;
            const totalGb = report.vram_total_mib ? ` / ${gb(report.vram_total_mib)} GB` : "";
            gpuVal.textContent = `${report.gpu} · ${gb(report.vram_mib)} GB${totalGb} free`;
            pathVal.textContent = report.executable || "—";
            msg.textContent = canUpgrade && report.target_version
                ? `Tela ${report.target_version} is available. Click Update to install it.`
                : "";
        } else if (report.phase === "missing") {
            canUpgrade = false;
            installBtn.textContent = "Auto Install";
            installBtn.classList.add("primary");
            setBadge("Not Found", "warn");
            versionVal.textContent = "—";
            gpuVal.textContent = "—";
            pathVal.textContent = report.install_dir ? `${report.install_dir}` : "—";
            msg.textContent = report.message || "Use Auto Install or configure TELA_EXECUTABLE on the server.";
        } else if (["download", "extract", "verify"].includes(report.phase)) {
            setBadge(report.phase === "download" ? "Downloading" : report.phase === "extract" ? "Extracting" : "Verifying", "warn");
            msg.textContent = engineLabel(report);
            if (report.phase === "download" && report.total) {
                progress.hidden = false;
                progressBar.style.width = `${Math.min(100, Math.round(100 * report.bytes / report.total))}%`;
            }
        } else {
            canUpgrade = false;
            installBtn.textContent = "Auto Install";
            installBtn.classList.remove("primary");
            setBadge("Error", "err");
            msg.className = "tela-tool-msg err";
            msg.textContent = report.message || "Engine check failed.";
        }
    };

    const runAction = async (buttons, fn) => {
        for (const b of buttons) b.disabled = true;
        msg.className = "tela-tool-msg";
        try {
            await fn();
        } catch (error) {
            setBadge("Error", "err");
            msg.className = "tela-tool-msg err";
            msg.textContent = error.message;
        } finally {
            for (const b of buttons) b.disabled = false;
        }
    };

    const allBtns = [browseBtn, checkBtn, installBtn];
    const check = () => runAction(allBtns, async () => {
        setBadge("Checking...", "warn");
        renderReport(await request("engine"));
    });
    checkBtn.addEventListener("click", check);
    browseBtn.addEventListener("click", () => {
        fileInput.value = "";
        fileInput.click();
    });
    fileInput.addEventListener("change", () => {
        const file = fileInput.files?.[0];
        if (!file) return;
        const lower = file.name.toLowerCase();
        const isArchive = lower.endsWith(".zip") || lower.endsWith(".tar.gz") || lower.endsWith(".tgz");
        if (isArchive) {
            runAction(allBtns, async () => {
                setBadge("Installing...", "warn");
                msg.textContent = `Extracting and verifying ${file.name}...`;
                const form = new FormData();
                form.append("file", file, file.name);
                const response = await api.fetchApi("/comfy-tela/engine/upload", { method: "POST", body: form });
                const result = await response.json();
                if (!response.ok) throw new Error(result.message || `HTTP ${response.status}`);
                renderReport(result);
            });
            return;
        }
        setBadge("Archive Needed", "warn");
        msg.textContent = "Choose the official Tela archive for this server platform.";
    });
    installBtn.addEventListener("click", () => runAction(allBtns, async () => {
        setBadge("Installing...", "warn");
        let finished = false;
        const timer = setInterval(async () => {
            try {
                const status = await request("engine?progress=1");
                if (!finished) renderReport(status);
            } catch {
                // Terminal error is returned by POST /engine.
            }
        }, 550);
        try {
            renderReport(await request("engine", canUpgrade ? { upgrade: true } : {}));
        } finally {
            finished = true;
            clearInterval(timer);
        }
    }));

    node.addDOMWidget("tela_engine_manager", "section", root, {
        serialize: false, hideOnZoom: true, getMinHeight: () => 275,
    });
    node.setSize?.([Math.max(node.size?.[0] ?? 0, 420), Math.max(node.size?.[1] ?? 0, 320)]);
    check();
}

function attachModelInspector(node) {
    const root = document.createElement("section");
    root.className = "tela-tool";
    const head = make("div", root);
    head.className = "tela-tool-head";
    const title = make("span", head, "Quant Metadata");
    title.className = "tela-tool-title";
    const badges = make("div", head);
    badges.className = "tela-badges";
    const capBadge = make("span", badges, "");
    capBadge.className = "tela-badge";
    capBadge.hidden = true;
    const statusBadge = make("span", badges, "Idle");
    statusBadge.className = "tela-badge";

    const actions = make("div", root);
    actions.className = "tela-tool-actions";
    const inspectBtn = make("button", actions, "Inspect Model");
    inspectBtn.type = "button";
    inspectBtn.className = "primary";
    const copyBtn = make("button", actions, "Repair Copy");
    copyBtn.type = "button";
    copyBtn.disabled = true;
    const overwriteBtn = make("button", actions, "Repair In Place");
    overwriteBtn.type = "button";
    overwriteBtn.className = "danger";
    overwriteBtn.disabled = true;

    const msg = make("p", root, "Select a Model above and click Inspect Model.");
    msg.className = "tela-tool-msg";

    const findings = make("div", root);
    findings.className = "tela-findings";
    findings.hidden = true;

    let reportState = null;

    const selectedModel = () => {
        const value = checkpointWidget(node)?.value;
        if (typeof value !== "string" || !value.toLowerCase().endsWith(".safetensors")) {
            throw new Error("Select a .safetensors model first.");
        }
        return value;
    };

    const renderQuant = (report, selected) => {
        reportState = { ...report, selected };
        capBadge.hidden = !report.capability;
        if (report.capability) capBadge.textContent = report.capability;
        findings.replaceChildren();
        if (!report.repairable && !report.blocked) {
            statusBadge.textContent = "Clean";
            statusBadge.className = "tela-badge ok";
            msg.className = "tela-tool-msg";
            msg.textContent = "All .comfy_quant markers are compatible with Tela.";
            findings.hidden = true;
        } else {
            const tone = report.blocked ? "err" : "warn";
            statusBadge.textContent = `${report.repairable} repairable · ${report.blocked} review`;
            statusBadge.className = `tela-badge ${tone}`;
            msg.className = "tela-tool-msg";
            msg.textContent = report.repairable
                ? "Click Repair Copy (safe copy) or Repair In Place to fix markers."
                : "Manual review required; no automatically repairable markers found.";
            findings.hidden = false;
            for (const item of report.findings ?? []) {
                const rowEl = make("div", findings);
                rowEl.className = "tela-finding";
                const t = make("div", rowEl, item.tensor);
                t.className = "tela-finding-t";
                const r = make("div", rowEl, item.reason);
                r.className = "tela-finding-r";
            }
        }
        copyBtn.disabled = overwriteBtn.disabled = !report.repairable;
    };

    const runAction = async fn => {
        inspectBtn.disabled = copyBtn.disabled = overwriteBtn.disabled = true;
        msg.className = "tela-tool-msg";
        try {
            await fn();
        } catch (error) {
            statusBadge.textContent = "Error";
            statusBadge.className = "tela-badge err";
            msg.className = "tela-tool-msg err";
            msg.textContent = error.message;
        } finally {
            inspectBtn.disabled = false;
            copyBtn.disabled = overwriteBtn.disabled = !reportState?.repairable;
        }
    };

    inspectBtn.addEventListener("click", () => runAction(async () => {
        const selected = selectedModel();
        statusBadge.textContent = "Inspecting...";
        statusBadge.className = "tela-badge warn";
        msg.textContent = "Reading safetensors header...";
        const report = await request("inspect", { checkpoint: selected });
        renderQuant(report, selected);
    }));

    for (const [button, kind] of [[copyBtn, "copy"], [overwriteBtn, "overwrite"]]) {
        button.addEventListener("click", () => runAction(async () => {
            const selected = selectedModel();
            if (selected !== reportState?.selected) throw new Error("Inspect this model before repairing it.");
            if (kind === "overwrite" && !window.confirm(`Replace ${selected} in place with a repaired safetensors file?`)) return;
            statusBadge.textContent = "Repairing...";
            statusBadge.className = "tela-badge warn";
            msg.textContent = "Writing and verifying safetensors header...";
            const result = await request("repair", {
                checkpoint: selected, action: kind, revision: reportState.revision, confirm: kind === "overwrite",
            });
            reportState = null;
            if (kind === "copy") {
                const widget = checkpointWidget(node);
                if (Array.isArray(widget?.options?.values) && !widget.options.values.includes(result.selection)) {
                    widget.options.values.push(result.selection);
                    widget.value = result.selection;
                    widget.callback?.(result.selection);
                    node.setDirtyCanvas?.(true, true);
                }
            }
            const next = await request("inspect", { checkpoint: result.selection });
            renderQuant(next, result.selection);
            msg.textContent = `Repaired ${result.repaired} markers · ${result.selection}`;
        }));
    }

    node.addDOMWidget("tela_model_inspector", "section", root, {
        serialize: false, hideOnZoom: true, getMinHeight: () => 235,
    });
    node.setSize?.([Math.max(node.size?.[0] ?? 0, 420), Math.max(node.size?.[1] ?? 0, 310)]);
}

app.registerExtension({
    name: "ComfyTela.H3Sampler",
    afterConfigureGraph() {
        for (const node of app.graph?._nodes ?? []) {
            if (node.comfyClass === nodeId || node.type === nodeId) {
                panels.get(node)?.syncSigmas?.();
            }
        }
    },
    nodeCreated(node) {
        if (node.comfyClass === nodeId || node.type === nodeId) attach(node);
        if (node.comfyClass === previewId || node.type === previewId) attachPreview(node);
        if (node.comfyClass === windowId || node.type === windowId) attachWindow(node);
        if (node.comfyClass === loraLoaderId || node.type === loraLoaderId) attachLoraLoader(node);
        if (node.comfyClass === dialLoaderId || node.type === dialLoaderId) attachDialLoader(node);
        if (node.comfyClass === engineId || node.type === engineId) attachEngineManager(node);
        if (node.comfyClass === inspectorId || node.type === inspectorId) attachModelInspector(node);
    },
    async beforeRegisterNodeDef(type, info) {
        if (info.name === previewId) {
            const previous = type.prototype.onExecuted;
            type.prototype.onExecuted = function (message) {
                const result = previous?.apply(this, arguments);
                const viewer = viewers.get(this);
                const preview = message?.tela_preview?.[0];
                if (viewer && preview) {
                    viewer.times = [];
                    const snapshots = Array.isArray(preview.history) && preview.history.length
                        ? preview.history
                        : (preview.frames?.length || preview.image ? [preview] : []);
                    for (const step of preview.steps ?? []) showTiming(viewer, step);
                    const selected = preview.run === viewer.run
                        ? snapshots.findIndex(snap => snap.completed != null && snap.completed === viewer.lastData?.completed)
                        : -1;
                    viewer.snapshots = snapshots;
                    if (snapshots.length && (selected < 0 || (viewer.live && selected !== snapshots.length - 1))) {
                        viewer.showSnapshot(snapshots.length - 1, true);
                    } else if (selected >= 0) {
                        viewer.selectedSnapshot = selected;
                        viewer.syncControls();
                    } else {
                        clearTimeout(viewer.playback);
                        viewer.playbackRevision++;
                        viewer.lastData = null;
                        viewer.selectedSnapshot = -1;
                        viewer.selectedStep = null;
                        viewer.image.hidden = true;
                        viewer.scrub.hidden = true;
                        viewer.decoderBadge.hidden = true;
                        viewer.frameCounter.textContent = "—";
                        viewer.placeholder.hidden = false;
                        viewer.placeholder.textContent = "No preview frames";
                        viewer.syncControls();
                    }
                    if (preview.error) viewer.setMeta(null, preview.error);
                    else if (!snapshots.length) viewer.setMeta(null, "No preview frames");
                    showTiming(viewer);
                }
                return result;
            };
            return;
        }
        if (info.name !== nodeId) return;
        const configure = type.prototype.configure;
        type.prototype.configure = function (data) {
            const values = samplerWidgetValues(data, this.widgets);
            if (values !== data.widgets_values) data = { ...data, widgets_values: values };
            return configure.call(this, data);
        };
        const previous = type.prototype.onExecuted;
        type.prototype.onExecuted = function (message) {
            const result = previous?.apply(this, arguments);
            const summary = message?.tela?.[0];
            if (summary?.window_references) showWindowReferences(summary.window_references);
            const panel = panels.get(this);
            if (panel && summary) {
                showMode(panel, summary.mode, summary.capability);
                if (summary.plan) showPlan(panel, summary.plan, summary.engine);
                panel.warnings.replaceChildren();
                for (const warning of summary.warnings ?? []) {
                    make("p", panel.warnings, warning).className = "tela-tool-msg";
                }
            }
            return result;
        };
    },
});
