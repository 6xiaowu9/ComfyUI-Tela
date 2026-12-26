import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const nodeId = "ComfyTelaH3Sampler";
const previewId = "ComfyTelaPreview";
const statusId = "ComfyTelaStatus";
const advancedOptsId = "ComfyTelaAdvancedOptions";
const windowId = "ComfyTelaWindow";
const loraLoaderId = "ComfyTelaLoraLoader";
const dialLoaderId = "ComfyTelaDialLoader";
const engineId = "ComfyTelaEngineManager";
const inspectorId = "ComfyTelaModelInspector";
const videoDubId = "ComfyTelaVideoDub";
const eventName = "comfy-tela.status";
const panels = new WeakMap();
const viewers = new WeakMap();
const statusPanels = new WeakMap();
const memoryPanels = new WeakMap();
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
.tela-preview-warn { flex: none; padding: 5px 8px; font-size: 11px; line-height: 1.35;
  background: rgba(120, 74, 18, .35); border-bottom: 1px solid rgba(243, 181, 125, .45); color: #f6c997;
  white-space: normal; overflow-wrap: anywhere; }
.tela-preview-warn[hidden] { display: none; }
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
.tela-timing-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; white-space: nowrap; font-size: 11px; }
.tela-timing-head strong { font-size: 11px; font-weight: 600; margin: 0; color: #cfd9e4; }
.tela-timing-head p { min-width: 0; overflow: hidden; text-overflow: ellipsis; margin: 0; font-size: 11px; color: #9eb3c7; font-variant-numeric: tabular-nums; }
.tela-status-chart { box-sizing: border-box; width: 100%; display: flex; flex-direction: column; gap: 4px; padding: 8px; border-radius: 6px;
  background: #15191f; border: 1px solid #28303b; font: 11px/1.35 sans-serif; }
.tela-status-chart[hidden] { display: none; }
.tela-status-chart canvas { flex: none; width: 100%; height: 84px; display: block; background: transparent; cursor: crosshair; }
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
.tela-path-row { display: flex; gap: 5px; }
.tela-path-row input, .tela-path-row select { flex: 1; min-width: 0; padding: 5px 8px; border-radius: 5px; border: 1px solid #3c4654;
  background: #14181e; color: #eef3f8; font: 11.5px ui-monospace, SFMono-Regular, Menlo, monospace; }
.tela-path-row input:focus, .tela-path-row select:focus { outline: none; border-color: #74d4ba; }
.tela-tool-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.tela-tool button { font: inherit; cursor: pointer; padding: 5px 10px; border-radius: 6px;
  border: 1px solid #3e4754; background: #272d36; color: #e8eef4; transition: background .12s; }
.tela-tool button:hover:not(:disabled) { background: #333c48; }
.tela-tool button:disabled { opacity: .45; cursor: default; }
.tela-tool button.primary { background: #2b594b; border-color: #3f846f; color: #e9fff7; }
.tela-tool button.primary:hover:not(:disabled) { background: #346d5c; }
.tela-tool button.danger { background: #4c2727; border-color: #7d3c3c; color: #ffd4d0; }
.tela-tool button.danger:hover:not(:disabled) { background: #5e3030; }
.tela-progress { flex: none; width: 100%; height: 9px; accent-color: #59c9a5; border-radius: 999px; background: #14181e; overflow: hidden; border: 1px solid #2a3340; }
.tela-tool-msg { margin: 0; font-size: 11.5px; color: #aeb9c6; white-space: pre-wrap; overflow-wrap: anywhere; }
.tela-tool-msg.warn { color: #f7c97e; }
.tela-tool-msg.err { color: #ff9c8f; }
.tela-section-label { display: block; font-size: 11px; color: #9aa6b5; margin-bottom: 4px; }
.tela-variant-select { flex: 0 0 auto !important; width: auto; max-width: 126px; }
.tela-local-group { display: flex; flex-direction: column; gap: 6px; padding: 8px; border-radius: 6px;
  background: #15191f; border: 1px dashed #343e4c; transition: border-color .15s, background .15s; }
.tela-local-group.drag-over { border-color: #74d4ba; background: rgba(116, 212, 186, .08); }
.tela-status-details { border-radius: 6px; background: #15191f; border: 1px solid #28303b; padding: 6px 8px; }
.tela-status-details summary { cursor: pointer; font-size: 11.5px; color: #cfd9e4; user-select: none; }
.tela-status-table { width: 100%; margin-top: 6px; border-collapse: collapse; font: 11px/1.35 ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }
.tela-status-table th, .tela-status-table td { text-align: left; padding: 3px 6px; border-bottom: 1px solid #232a34; }
.tela-status-table th { color: #8c98a8; font-weight: 500; }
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
    if (!response.ok) {
        const error = new Error(result.message || `HTTP ${response.status}`);
        if (result.paused !== undefined) error.paused = result.paused;
        throw error;
    }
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
    const duration = Number.isFinite(ms) && ms > 0 ? `${(ms / 1000).toFixed(2)} s` : "—";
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
        const models = ["checkpoint", "text_encoder", "video_vae", "audio_vae", "width", "height"];
        const leading = [...models, "seed", "control_after_generate", "steps"];
        const common = ["window_count", "reference_selection", "ref_image_size", "scheduler",
            "video_shift", "attention", "vram_limit_gb"];
        const selectionModes = ["mentioned", "connected"];
        let fields;
        if (typeof values[6] === "string" && typeof values[12] === "number" && selectionModes.includes(values[11])) {
            // Pre-modularization layout: native_sampler at 6, attention at 7, window_count at 8, scheduler at 9, seed at 12.
            fields = [...models, "native_sampler", "attention", "window_count", "scheduler",
                "ref_image_size", "reference_selection", "seed", "control_after_generate", "steps",
                "video_shift", "audio_shift", "vram_limit_gb", "ram_budget_gb", "use_guide_audio", "audio_mode"];
        } else if (typeof values[6] === "string" && typeof values[13] === "number" && selectionModes.includes(values[10]) && values.length === 16) {
            fields = [...models, "native_sampler", "attention", "window_count", "scheduler",
                "reference_selection", "audio_mode", "output_mode", "seed", "control_after_generate", "steps"];
        } else if (typeof values[6] === "string" && typeof values[8] === "number" && values.length === 11) {
            fields = [...models, "native_sampler", "scheduler", "seed", "control_after_generate", "steps"];
        } else if (typeof values[6] === "number" && selectionModes.includes(values[11])) {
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
    if (plan.decode_rgb_mib != null) {
        panel.resources.textContent += `\nRAM reserve ${gb(plan.ram_reserve_mib)} GiB · decoded RGB ${gb(plan.decode_rgb_mib)} GiB (included)`;
    }
    if (plan.stages_mib) {
        const stages = Object.entries(plan.stages_mib).map(([name, size]) => `${name} ${gb(size)}`);
        panel.resources.textContent += `\nPeak group RAM (GiB) · ${stages.join(" / ")}\nDisk estimate · ${gb(plan.disk_mib)} GiB`;
    }
    if (plan.gpu_stages_mib) {
        const estimates = Object.entries(plan.gpu_stages_mib).map(([name, size]) => `${name} ${gb(size)}`);
        panel.resources.textContent += `\nVRAM estimates (GiB) · ${estimates.join(" / ")}`;
    }
    panel.windowRows.replaceChildren();
    for (const [index, item] of plan.windows.entries()) {
        row(panel.windowRows, [index + 1, `${item.start}–${item.end - 1}`, item.overlap, item.prompt]);
    }
}

const mb = bytes => (bytes / 1048576).toFixed(1);

function formatCudaLabel(cuda) {
    if (!cuda) return "—";
    const variant = cuda.variant || "cu128";
    const driver = cuda.driver_cuda
        ? `Driver CUDA ${cuda.driver_cuda}${cuda.driver_version ? ` (${cuda.driver_version})` : ""}`
        : "Driver not detected";
    if (cuda.source === "env") return `${variant} · locked by TELA_CUDA (${driver})`;
    if (cuda.source === "override") return `${variant} · manual (${driver})`;
    if (cuda.source === "nvidia-smi") return `${variant} · auto (${driver})`;
    if (cuda.source === "cuda-driver") return `${variant} · auto via driver (${driver})`;
    if (cuda.source === "error") return `${variant} · check failed`;
    const detail = cuda.detail || "nvidia-smi & CUDA driver unavailable";
    return `${variant} · fallback (${detail})`;
}

function engineLabel(report) {
    const tag = report.variant ? ` (${report.variant})` : "";
    switch (report.phase) {
        case "ready": {
            const support = report.gpu_support === "untested" ? " · untested GPU" : "";
            return `Tela ${report.version} · ABI ${report.abi} · ${report.gpu}${support} · ${gb(report.vram_mib)} GB VRAM free`;
        }
        case "download": {
            const speed = report.speed_bps ? ` · ${mb(report.speed_bps)} MiB/s` : "";
            return report.total
                ? `Downloading Tela v${report.version}${tag} · ${Math.round(100 * report.bytes / report.total)}%${speed}`
                : `Downloading Tela v${report.version}${tag} · ${mb(report.bytes || 0)} MiB${speed}`;
        }
        case "paused": {
            const pct = report.total ? ` · ${Math.round(100 * (report.bytes || 0) / report.total)}%` : "";
            const range = report.total ? ` (${mb(report.bytes || 0)} / ${mb(report.total)} MiB)` : ` (${mb(report.bytes || 0)} MiB)`;
            return `Paused Tela v${report.version}${tag}${pct}${range}`;
        }
        case "upload": return report.total
            ? `Uploading ${report.filename || "archive"} · ${Math.round(100 * (report.bytes || 0) / report.total)}%`
            : `Uploading ${report.filename || "archive"} · ${mb(report.bytes || 0)} MiB`;
        case "verify": return "Verifying SHA-256, ABI and CUDA…";
        case "extract": return "Extracting verified archive…";
        default: return report.message || "Checking Tela…";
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

const graphKeys = new WeakMap();
let nextGraphKey = 1;

function getGraphKey(graph) {
    if (!graph || typeof graph !== "object") return "none";
    let key = graphKeys.get(graph);
    if (!key) {
        key = graph.id != null ? String(graph.id) : `g${nextGraphKey++}`;
        graphKeys.set(graph, key);
    }
    return key;
}

function allGraphs(root = app.graph) {
    const graphs = [];
    const seen = new Set();
    const visit = graph => {
        if (!graph || seen.has(graph)) return;
        seen.add(graph);
        graphs.push(graph);
        const subgraphs = graph.subgraphs instanceof Map
            ? graph.subgraphs.values()
            : Array.isArray(graph.subgraphs)
                ? graph.subgraphs
                : Object.values(graph.subgraphs ?? {});
        for (const sub of subgraphs) visit(sub);
        for (const candidate of graph._nodes ?? []) {
            if (candidate?.subgraph) visit(candidate.subgraph);
        }
    };
    visit(root);
    return graphs;
}

function getGraphLink(graph, linkId) {
    if (!graph?.links || linkId == null) return null;
    if (typeof graph.links.get === "function") {
        return graph.links.get(linkId)
            ?? graph.links.get(Number(linkId))
            ?? graph.links.get(String(linkId))
            ?? null;
    }
    return graph.links[linkId] ?? graph.links[String(linkId)] ?? null;
}

function findLocalNode(id, graph) {
    if (id == null || !graph) return null;
    const direct = graph.getNodeById?.(id);
    if (direct) return direct;
    if (typeof id === "string" && /^-?\d+$/.test(id)) {
        const numeric = graph.getNodeById?.(Number(id));
        if (numeric) return numeric;
    }
    return graph._nodes?.find(candidate => String(candidate.id) === String(id)) ?? null;
}

function findParentSubgraphNode(subgraph) {
    if (!subgraph) return null;
    for (const graph of allGraphs()) {
        for (const candidate of graph._nodes ?? []) {
            if (candidate?.subgraph === subgraph) return candidate;
        }
    }
    return null;
}

function findGraphNode(id, graph = app.graph) {
    if (id == null || !graph) return null;
    if (typeof id === "string" && id.includes(":")) {
        let currentGraph = graph;
        let found = null;
        for (const part of id.split(":")) {
            found = findLocalNode(part, currentGraph);
            if (!found) break;
            currentGraph = found.subgraph ?? null;
        }
        if (found) return found;
    }
    const local = findLocalNode(id, graph);
    if (local) return local;
    for (const candidateGraph of allGraphs(graph)) {
        if (candidateGraph === graph) continue;
        const match = findLocalNode(id, candidateGraph);
        if (match) return match;
    }
    return null;
}

function findWirelessSetter(node, graph) {
    const kind = String(node.comfyClass || node.type || "");
    if (kind !== "GetNode") return null;
    if (typeof node.findSetter === "function") {
        try {
            const found = node.findSetter(graph);
            if (found) return found;
        } catch {}
    }
    const key = node.widgets?.[0]?.value ?? node.widgets_values?.[0];
    if (!key) return null;
    return (graph?._nodes ?? []).find(candidate => {
        const cKind = String(candidate.comfyClass || candidate.type || "");
        const cKey = candidate.widgets?.[0]?.value ?? candidate.widgets_values?.[0];
        return cKind === "SetNode" && cKey === key;
    }) ?? null;
}

function resolveInputLink(node, inputIndex, onHop = null) {
    const seen = new Set();
    let current = node;
    let idx = inputIndex;
    while (current) {
        const graph = current.graph ?? app.graph;
        const linkId = current.inputs?.[idx]?.link;
        if (linkId == null) return null;
        const visitKey = `${getGraphKey(graph)}:${current.id}:${idx}:${linkId}`;
        if (seen.has(visitKey)) return null;
        seen.add(visitKey);
        const link = getGraphLink(graph, linkId);
        if (link && graph?.inputNode && String(link.origin_id) === String(graph.inputNode.id)) {
            const parent = findParentSubgraphNode(graph);
            if (!parent) return null;
            onHop?.(parent);
            current = parent;
            idx = link.origin_slot ?? 0;
            continue;
        }
        const source = current.getInputNode?.(idx) ?? (link ? findLocalNode(link.origin_id, graph) : null);
        if (!source) return null;
        onHop?.(source);
        const slot = link?.origin_slot ?? 0;
        const kind = String(source.comfyClass || source.type || "");
        if (/reroute/i.test(kind)) {
            current = source;
            idx = 0;
            continue;
        }
        const setter = findWirelessSetter(source, source.graph ?? graph);
        if (setter) {
            onHop?.(setter);
            current = setter;
            idx = 0;
            continue;
        }
        if (source.mode === 4) {
            const outType = source.outputs?.[slot]?.type ?? current.inputs?.[idx]?.type;
            const matchIdx = (source.inputs ?? []).findIndex(inp =>
                inp.link != null && (!outType || outType === "*" || inp.type === outType || inp.type === "*"));
            if (matchIdx >= 0) {
                current = source;
                idx = matchIdx;
                continue;
            }
        }
        if (source.subgraph?.outputNode) {
            current = source.subgraph.outputNode;
            idx = slot;
            continue;
        }
        return { node: source, slot, linkId };
    }
    return null;
}

function resolveInputNode(node, inputIndex) {
    return resolveInputLink(node, inputIndex)?.node ?? null;
}

const STEP_WIDGET_NAMES = [
    "steps", "num_steps", "sampling_steps", "num_inference_steps",
    "inference_steps", "total_steps", "n_steps", "sigma_steps", "step_count",
];
const SIGMA_TEXT_NAMES = [
    "sigmas", "custom_sigmas", "sigma_string", "sigmas_string", "sigmas_str", "sigma_str",
    "sigma_text", "sigmas_text", "sigma_list", "sigmas_list", "manual_sigmas",
    "knots", "schedule", "values", "floats", "float_list", "numbers",
];

function sigmaArrayCount(values, requireDescending = true) {
    if (!Array.isArray(values) || values.length < 2) return null;
    if (!values.every(v => typeof v === "number" && Number.isFinite(v))) return null;
    if (requireDescending) {
        if (values[values.length - 1] < 0) return null;
        for (let i = 1; i < values.length; i++) {
            if (values[i - 1] <= values[i]) return null;
        }
    }
    return values.length - 1;
}

function parseSigmaCount(text, strict = false, requireDescending = false) {
    if (typeof text !== "string") return null;
    let cleaned = text
        .replace(/\/\/[^\n]*/g, " ")
        .replace(/#[^\n]*/g, " ")
        .replace(/\/\*[\s\S]*?\*\//g, " ")
        .replace(/[，、]/g, ",")
        .replace(/；/g, ";")
        .replace(/（/g, "(")
        .replace(/）/g, ")")
        .replace(/【/g, "[")
        .replace(/】/g, "]")
        .replace(/->|=>|→/g, ",")
        .trim();
    if (!cleaned) return null;
    const linspace = cleaned.match(/\blinspace\s*\([^,]+,[^,]+,\s*(?:steps\s*=\s*|num\s*=\s*)?(\d+)\s*(?:,|\))/i);
    if (linspace) {
        const n = Number(linspace[1]);
        return Number.isFinite(n) && n >= 2 ? n - 1 : null;
    }
    cleaned = cleaned.replace(/^(?:sigmas?|knots|schedule|values)\s*[:=]\s*/i, "").trim();
    if (strict) {
        if (/\d+\.\d+\.\d+/.test(cleaned) || /^\d{4}[-/]\d{1,2}[-/]\d{1,2}$/.test(cleaned)) return null;
        if (!/^[\s,\[\](){};:'"|0-9eE.+\-]+$/.test(cleaned)) return null;
        if (!/[\s,;|]/.test(cleaned)) return null;
    }
    const matches = cleaned.match(/[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?/g);
    if (!matches) return null;
    const values = matches.map(Number).filter(Number.isFinite);
    return sigmaArrayCount(values, requireDescending);
}

function readNumericInput(node, names, seen = new Set()) {
    const linkedIdx = (node.inputs ?? []).findIndex(input => names.includes(input.name) && input.link != null);
    if (linkedIdx >= 0) {
        const upstream = resolveInputNode(node, linkedIdx);
        if (upstream && !seen.has(upstream)) {
            const nextSeen = new Set(seen);
            nextSeen.add(upstream);
            const nested = readNumericInput(upstream, [...names, "value", "int", "number", "float"], nextSeen);
            if (nested !== null) return nested;
            const firstNum = upstream.widgets?.find(w => typeof w.value === "number" && Number.isFinite(w.value));
            if (firstNum) return firstNum.value;
        }
        return null;
    }
    const widget = node.widgets?.find(w => names.includes(w.name));
    if (!widget || widget.value === "" || widget.value == null || typeof widget.value === "boolean") return null;
    const parsed = Number(widget.value);
    return Number.isFinite(parsed) ? parsed : null;
}

function readStringInput(node, names, seen = new Set()) {
    const linkedIdx = (node.inputs ?? []).findIndex(input => names.includes(input.name) && input.link != null);
    if (linkedIdx >= 0) {
        const upstream = resolveInputNode(node, linkedIdx);
        if (upstream && !seen.has(upstream)) {
            const nextSeen = new Set(seen);
            nextSeen.add(upstream);
            const nested = readStringInput(upstream, [...names, "value", "string", "text", "sigmas"], nextSeen);
            if (nested !== null) return nested;
            const firstStr = upstream.widgets?.find(w => typeof w.value === "string");
            if (firstStr) return firstStr.value;
        }
        return null;
    }
    const widget = node.widgets?.find(w => names.includes(w.name) && typeof w.value === "string");
    return widget ? widget.value : null;
}

function pickSwitchInput(upstream, candidates) {
    if (candidates.length <= 1) return candidates[0]?.index ?? -1;
    const boolWidget = upstream.widgets?.find(w =>
        ["switch", "boolean", "condition", "enabled", "select"].includes(w.name) && typeof w.value === "boolean");
    if (boolWidget) {
        const targetName = boolWidget.value ? /true|on|yes|1/i : /false|off|no|2|0/i;
        const match = candidates.find(c => targetName.test(c.input.name));
        if (match) return match.index;
    }
    const indexWidget = upstream.widgets?.find(w =>
        ["select", "index", "input"].includes(w.name) && typeof w.value === "number" && Number.isFinite(w.value));
    if (indexWidget) {
        const byName = candidates.find(c => c.input.name.endsWith(String(Math.round(indexWidget.value))));
        if (byName) return byName.index;
    }
    return candidates[0].index;
}

function readUpstreamSigmaSteps(node, inputIndex, seen = new Set()) {
    const resolved = resolveInputLink(node, inputIndex);
    if (!resolved) return null;
    const { node: upstream, slot } = resolved;
    if (seen.has(upstream)) return null;
    const nextSeen = new Set(seen);
    nextSeen.add(upstream);
    const kind = String(upstream.comfyClass || upstream.type || "");
    const sigmaInputs = (upstream.inputs ?? [])
        .map((input, index) => ({ input, index }))
        .filter(({ input }) => input.link != null && (input.type === "SIGMAS" || /^sigmas?(?:_\d+)?$/i.test(input.name)));
    if (sigmaInputs.length > 0) {
        const chosenIdx = /switch/i.test(kind) ? pickSwitchInput(upstream, sigmaInputs) : sigmaInputs[0].index;
        if (/resample|interpolate/i.test(kind)) {
            const resampled = readNumericInput(upstream, STEP_WIDGET_NAMES, nextSeen);
            if (resampled !== null && resampled >= 1) return Math.round(resampled);
        }
        const base = chosenIdx >= 0 ? readUpstreamSigmaSteps(upstream, chosenIdx, nextSeen) : null;
        if (kind === "SplitSigmas") {
            const step = readNumericInput(upstream, ["step"], nextSeen);
            if (base === null || step === null) return null;
            const clamped = Math.max(0, Math.min(base, Math.round(step)));
            const out = slot === 0 ? clamped : base - clamped;
            return out >= 1 ? out : null;
        }
        if (kind === "SplitSigmasDenoise") {
            const denoise = readNumericInput(upstream, ["denoise"], nextSeen);
            if (base === null || denoise === null) return null;
            const low = Math.max(0, Math.min(base, Math.trunc(base * denoise)));
            const out = slot === 0 ? base - low : low;
            return out >= 1 ? out : null;
        }
        if (kind === "ExtendIntermediateSigmas") {
            const ext = readNumericInput(upstream, ["steps"], nextSeen);
            const startAt = readNumericInput(upstream, ["start_at_sigma"], nextSeen) ?? -1;
            const endAt = readNumericInput(upstream, ["end_at_sigma"], nextSeen) ?? -1;
            if (base !== null && ext !== null && ext >= 0 && startAt < 0 && endAt <= 0) {
                return base * (Math.round(ext) + 1);
            }
            return null;
        }
        if (/switch/i.test(kind) || !/split|slice|trim|drop|filter|concat|join|merge|extend|resample|interpolate/i.test(kind)) {
            return base;
        }
        return null;
    }
    const stepsVal = readNumericInput(upstream, STEP_WIDGET_NAMES, nextSeen);
    if (stepsVal !== null && stepsVal >= 1) {
        const rounded = Math.round(stepsVal);
        if (kind === "SDTurboScheduler") {
            const denoise = readNumericInput(upstream, ["denoise"], nextSeen);
            if (denoise !== null && denoise < 1) return Math.max(1, Math.min(rounded, Math.trunc(10 * denoise)));
        }
        return rounded;
    }
    const explicitText = readStringInput(upstream, SIGMA_TEXT_NAMES, nextSeen);
    const explicitCount = parseSigmaCount(explicitText, false, false);
    if (explicitCount !== null) return explicitCount;
    const singularStep = readNumericInput(upstream, ["step"], nextSeen);
    if (singularStep !== null && singularStep >= 1) {
        return Math.round(singularStep);
    }
    const genericText = readStringInput(upstream, ["text", "string", "value", "input", "data"], nextSeen);
    const genericCount = parseSigmaCount(genericText, true, false);
    if (genericCount !== null) return genericCount;
    for (const widget of upstream.widgets ?? []) {
        const arrCount = sigmaArrayCount(widget.value, true);
        if (arrCount !== null) return arrCount;
        if (typeof widget.value !== "string") continue;
        const count = parseSigmaCount(widget.value, true, true);
        if (count !== null) return count;
    }
    for (const raw of upstream.widgets_values ?? []) {
        const arrCount = sigmaArrayCount(raw, true);
        if (arrCount !== null) return arrCount;
        if (typeof raw !== "string") continue;
        const count = parseSigmaCount(raw, true, true);
        if (count !== null) return count;
    }
    const passthrough = (upstream.inputs ?? [])
        .map((input, index) => ({ input, index }))
        .filter(({ input }) => input.link != null && (
            ["STRING", "FLOAT", "LIST", "*", "ANY"].includes(String(input.type))
            || /sigma|knot|schedule|float|list|text|str|value|input|switch/i.test(String(input.name))
        ));
    for (const { index } of passthrough) {
        const count = readUpstreamSigmaSteps(upstream, index, nextSeen);
        if (count !== null) return count;
    }
    return null;
}

const hookedSigmaUpstreams = new WeakMap();
const hookedSigmaWidgets = new WeakSet();
const hookedSigmaInputEls = new WeakSet();

function bindSigmaInputElement(el, notify) {
    if (!el || hookedSigmaInputEls.has(el)) return;
    hookedSigmaInputEls.add(el);
    el.addEventListener("input", notify);
    el.addEventListener("change", notify);
}

function ensureSigmaUpstreamHooks(upstream, listener, registry) {
    if (!upstream) return;
    let listeners = hookedSigmaUpstreams.get(upstream);
    const notify = () => {
        const active = hookedSigmaUpstreams.get(upstream);
        if (!active) return;
        for (const fn of Array.from(active)) fn();
    };
    if (!listeners) {
        listeners = new Set();
        hookedSigmaUpstreams.set(upstream, listeners);
        const prevConn = upstream.onConnectionsChange;
        upstream.onConnectionsChange = function () {
            const res = prevConn?.apply(this, arguments);
            notify();
            setTimeout(notify, 50);
            return res;
        };
        const prevWidgetChanged = upstream.onWidgetChanged;
        upstream.onWidgetChanged = function () {
            const res = prevWidgetChanged?.apply(this, arguments);
            notify();
            return res;
        };
        const prevPropChanged = upstream.onPropertyChanged;
        upstream.onPropertyChanged = function () {
            const res = prevPropChanged?.apply(this, arguments);
            notify();
            return res;
        };
    }
    listeners.add(listener);
    registry.add(listeners);
    for (const widget of upstream.widgets ?? []) {
        if (!hookedSigmaWidgets.has(widget)) {
            hookedSigmaWidgets.add(widget);
            const prev = widget.callback;
            widget.callback = function () {
                const res = prev?.apply(this, arguments);
                notify();
                return res;
            };
        }
        bindSigmaInputElement(widget.inputEl, notify);
        if (widget.element) {
            if (["INPUT", "TEXTAREA", "SELECT"].includes(widget.element.tagName)) {
                bindSigmaInputElement(widget.element, notify);
            } else {
                for (const child of widget.element.querySelectorAll?.("input, textarea, select") ?? []) {
                    bindSigmaInputElement(child, notify);
                }
            }
        }
    }
}

function hookSigmaChain(node, inputIndex, listener, registry, visited = new Set()) {
    const resolved = resolveInputLink(node, inputIndex, hop => ensureSigmaUpstreamHooks(hop, listener, registry));
    const source = resolved?.node;
    if (!source || visited.has(source)) return;
    visited.add(source);
    ensureSigmaUpstreamHooks(source, listener, registry);
    for (const [i, input] of (source.inputs ?? []).entries()) {
        if (input.link != null) hookSigmaChain(source, i, listener, registry, visited);
    }
}

function syncSpectralLabel(node, sync, registry) {
    const index = node.inputs?.findIndex(input => input.name === "spectral") ?? -1;
    if (index < 0) return;
    const socket = node.inputs[index];
    const watch = hop => ensureSigmaUpstreamHooks(hop, sync, registry);
    const source = resolveInputLink(node, index, watch)?.node;
    const value = (owner, name) => owner?.widgets?.find(widget => widget.name === name)?.value;
    socket.label = "Spectral Tracing";
    if (!source || value(source, "mode") === "off") return;
    const windows = node.inputs.flatMap((input, i) =>
        input.link != null && /^(?:windows|(?:windows\.)?windows?_\d+)$/.test(input.name) ? [i] : []);
    const first = windows.length ? resolveInputLink(node, windows[0], watch)?.node : null;
    const chained = first?.inputs?.some(input => input.name === "previous" && input.link != null);
    const parts = String(value(first, "prompt") ?? "").split("||").filter(part => part.trim());
    const advIndex = node.inputs.findIndex(input => input.name === "advanced_options" && input.link != null);
    const advSource = advIndex >= 0 ? resolveInputLink(node, advIndex, watch)?.node : null;
    if (windows.length > 1 || chained || parts.length > 1 || value(node, "execution_mode") === "grouped") {
        socket.label = "⚠ Spectral · 仅限单窗口 / Single window only";
    } else if (node.inputs.some(input => input.name === "controlnet" && input.link != null)) {
        socket.label = "⚠ Spectral · 不兼容 / No ControlNet";
    } else if (advSource && value(advSource, "step_cache") === "liteca") {
        socket.label = "⚠ Spectral · 不兼容 / No LiteCa";
    }
}

function bindSigmaWidgets(node, state) {
    const listenerSets = new Set();
    let baseLabelCaptured = false;
    let baseLabel;
    let runtimeLinkKey = null;
    let runtimeSteps = null;
    const clearHooks = () => {
        for (const set of listenerSets) set.delete(sync);
        listenerSets.clear();
    };
    const captureBaseLabel = stepsWidget => {
        if (!baseLabelCaptured) {
            baseLabelCaptured = true;
            baseLabel = stepsWidget.label;
        }
        return baseLabel || "Steps";
    };
    const setWidgetLabel = (stepsWidget, text) => {
        captureBaseLabel(stepsWidget);
        const nextLabel = text === null ? baseLabel : text;
        if (stepsWidget.label !== nextLabel) stepsWidget.label = nextLabel;
    };
    const findSigmaLink = () => {
        const direct = (node.inputs ?? []).findIndex(input => input.name === "sigmas" || input.type === "SIGMAS");
        return direct !== -1 && node.inputs[direct].link != null ? { owner: node, index: direct } : null;
    };
    const currentLinkKey = target => {
        if (!target) return null;
        const resolved = resolveInputLink(target.owner, target.index);
        return resolved
            ? `${getGraphKey(resolved.node.graph)}:${resolved.node.id}:${resolved.slot}`
            : `raw:${target.owner.inputs?.[target.index]?.link}`;
    };
    const setStepsValue = (value, source = "static") => {
        const stepsWidget = node.widgets?.find(widget => widget.name === "steps");
        if (!stepsWidget || !Number.isFinite(Number(value)) || Number(value) < 1) return;
        const target = findSigmaLink();
        if (source === "runtime" && !target) return;
        const next = Math.round(Number(value));
        const prev = stepsWidget.value;
        const serializable = (node.widgets ?? []).filter(
            widget => widget.serialize !== false && widget.options?.serialize !== false,
        );
        const serializedIdx = serializable.indexOf(stepsWidget);
        if (prev !== next || (stepsWidget.inputEl && stepsWidget.inputEl.value !== String(next))) {
            const wasDisabled = stepsWidget.disabled;
            stepsWidget.disabled = false;
            stepsWidget.value = next;
            if (stepsWidget.inputEl) stepsWidget.inputEl.value = String(next);
            stepsWidget.callback?.(next, app.canvas, node, [0, 0], undefined);
            if (prev !== next) node.onWidgetChanged?.(stepsWidget.name, next, prev, stepsWidget);
            stepsWidget.disabled = wasDisabled;
        }
        if (Array.isArray(node.widgets_values) && serializedIdx >= 0 && serializedIdx < node.widgets_values.length) {
            node.widgets_values[serializedIdx] = next;
        }
        if (source === "runtime" || source === "runtime-custom") {
            runtimeLinkKey = currentLinkKey(target);
            runtimeSteps = next;
            setWidgetLabel(stepsWidget, `${captureBaseLabel(stepsWidget)} (sigmas)`);
        }
        node.setDirtyCanvas?.(true, true);
        node.graph?.setDirtyCanvas?.(true, true);
        app.canvas?.setDirty?.(true, true);
    };
    const sync = () => {
        clearHooks();
        syncSpectralLabel(node, sync, listenerSets);
        const target = findSigmaLink();
        const linked = target !== null;
        const stepsWidget = node.widgets?.find(widget => widget.name === "steps");
        if (stepsWidget) {
            if (linked) {
                const key = currentLinkKey(target);
                if (key !== runtimeLinkKey) {
                    runtimeLinkKey = null;
                    runtimeSteps = null;
                }
                hookSigmaChain(target.owner, target.index, sync, listenerSets);
                const count = readUpstreamSigmaSteps(target.owner, target.index);
                if (count !== null) {
                    setStepsValue(count, "static");
                    setWidgetLabel(stepsWidget, `${captureBaseLabel(stepsWidget)} (sigmas)`);
                } else if (runtimeSteps !== null) {
                    setStepsValue(runtimeSteps, "static");
                    setWidgetLabel(stepsWidget, `${captureBaseLabel(stepsWidget)} (sigmas)`);
                } else {
                    setWidgetLabel(stepsWidget, `${captureBaseLabel(stepsWidget)} (auto)`);
                }
            } else {
                runtimeLinkKey = null;
                runtimeSteps = null;
                setWidgetLabel(stepsWidget, null);
            }
            stepsWidget.disabled = linked;
            if (stepsWidget.options) stepsWidget.options.read_only = linked;
        }
        node.setDirtyCanvas?.(true, true);
        node.graph?.setDirtyCanvas?.(true, true);
        app.canvas?.setDirty?.(true, true);
    };
    state.setSteps = setStepsValue;
    state.syncSigmas = sync;
    const executionMode = node.widgets?.find(widget => widget.name === "execution_mode");
    if (executionMode) {
        const previous = executionMode.callback;
        executionMode.callback = function () {
            const result = previous?.apply(this, arguments);
            sync();
            return result;
        };
    }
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
    const previousRemoved = node.onRemoved;
    node.onRemoved = function () {
        clearHooks();
        return previousRemoved?.apply(this, arguments);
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

function formatDurationMs(ms) {
    if (!Number.isFinite(Number(ms)) || ms <= 0) return "—";
    const seconds = Number(ms) / 1000;
    if (seconds < 60) return `${seconds.toFixed(1)}s`;
    const mins = Math.floor(seconds / 60);
    const rem = seconds - mins * 60;
    return `${mins}m ${rem.toFixed(1)}s`;
}

function stepStats(times, totalSteps = 0) {
    const measured = (times ?? []).filter(v => Number.isFinite(v) && v > 0);
    const total = measured.reduce((sum, v) => sum + v, 0);
    const mean = measured.length ? total / measured.length : 0;
    const last = measured.length ? measured[measured.length - 1] : null;
    const completed = (times ?? []).length;
    const span = Math.max(Number(totalSteps) || 0, completed);
    const remaining = Math.max(0, span - completed);
    const eta = measured.length && remaining > 0 ? remaining * mean : null;
    return { measured, total, mean, last, completed, span, remaining, eta };
}

function syncChartCanvas(state) {
    const chart = state?.chart;
    if (!chart) return false;
    const cssW = Math.max(160, Math.round(chart.clientWidth || (state.timingCard?.clientWidth ? state.timingCard.clientWidth - 16 : 380)));
    const cssH = Math.max(48, Math.round(chart.clientHeight || 84));
    const zoom = Math.max(1, Number(app.canvas?.ds?.scale) || 1);
    const dpr = Math.min(4, Math.max(2, (window.devicePixelRatio || 1) * zoom));
    const backingW = Math.max(1, Math.round(cssW * dpr));
    const backingH = Math.max(1, Math.round(cssH * dpr));
    const changed = chart.width !== backingW || chart.height !== backingH
        || chart._logicalWidth !== cssW || chart._logicalHeight !== cssH || chart._dpr !== dpr;
    if (changed) {
        chart.width = backingW;
        chart.height = backingH;
        chart._logicalWidth = cssW;
        chart._logicalHeight = cssH;
        chart._dpr = dpr;
    }
    return changed;
}

function drawStepTimingChart(state) {
    const { times = [], chart, average } = state;
    if (!chart) return;
    syncChartCanvas(state);
    const stats = stepStats(times, state.totalSteps);
    const { measured, total, mean, last, span } = stats;
    const hoverIdx = Number.isInteger(state.hoverIndex) ? state.hoverIndex : -1;
    if (average) {
        if (hoverIdx >= 0 && hoverIdx < span) {
            const hovered = times[hoverIdx];
            if (Number.isFinite(hovered) && hovered > 0) {
                average.textContent = `Step ${hoverIdx + 1}/${span}: ${hovered.toFixed(2)}s · Avg ${mean.toFixed(2)}s`;
            } else if (measured.length) {
                average.textContent = `Step ${hoverIdx + 1}/${span}: pending · Avg ${mean.toFixed(2)}s`;
            } else {
                average.textContent = `Step ${hoverIdx + 1}/${span}: pending`;
            }
        } else if (measured.length) {
            average.textContent = `Last ${last.toFixed(2)}s · Avg ${mean.toFixed(2)}s · Total ${formatDurationMs(total * 1000)}`;
        } else if (span > 0) {
            average.textContent = `0/${span} steps · Avg —`;
        } else {
            average.textContent = "Avg: —";
        }
        average.title = average.textContent;
    }
    const ctx = chart.getContext("2d");
    if (!ctx) return;
    const width = chart._logicalWidth || chart.clientWidth || 400;
    const height = chart._logicalHeight || chart.clientHeight || 84;
    const dpr = chart._dpr || 1;
    const left = 44;
    const right = width - 10;
    const top = 10;
    const bottom = height - 16;
    const plotW = Math.max(1, right - left);
    const plotH = Math.max(1, bottom - top);
    const axisSpan = Math.max(1, span);
    const pointX = index => axisSpan === 1 ? left + plotW / 2 : left + (index / (axisSpan - 1)) * plotW;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    // Horizontal gridlines
    ctx.strokeStyle = "#202d3b";
    ctx.lineWidth = 1;
    for (const frac of [0, 0.5, 1]) {
        const gy = Math.round(top + frac * plotH) + 0.5;
        ctx.beginPath();
        ctx.moveTo(left, gy);
        ctx.lineTo(right, gy);
        ctx.stroke();
    }

    // Fixed X-axis step ticks (1 .. totalSteps)
    ctx.fillStyle = "#8ea3b8";
    ctx.font = "10px ui-monospace, SFMono-Regular, Menlo, monospace";
    if (axisSpan >= 1) {
        const tickSet = new Set([0, axisSpan - 1]);
        if (axisSpan >= 4) {
            const tickCount = Math.min(5, axisSpan);
            for (let t = 1; t < tickCount - 1; t++) {
                tickSet.add(Math.round((t * (axisSpan - 1)) / (tickCount - 1)));
            }
        }
        const ticks = [...tickSet].sort((a, b) => a - b);
        for (const idx of ticks) {
            const x = pointX(idx);
            ctx.strokeStyle = "rgba(142, 163, 184, 0.22)";
            ctx.beginPath();
            ctx.moveTo(Math.round(x) + 0.5, bottom);
            ctx.lineTo(Math.round(x) + 0.5, bottom + 3);
            ctx.stroke();
            const label = String(idx + 1);
            const tw = ctx.measureText(label).width;
            const lx = idx === 0 ? left : idx === axisSpan - 1 ? right - tw : Math.max(left, Math.min(right - tw, x - tw / 2));
            ctx.fillText(label, lx, height - 3);
        }
        // Subtle baseline slot markers for all steps when span is reasonable
        if (axisSpan <= 60) {
            ctx.fillStyle = "rgba(142, 163, 184, 0.28)";
            for (let i = 0; i < axisSpan; i++) {
                if (Number.isFinite(times[i]) && times[i] > 0) continue;
                ctx.beginPath();
                ctx.arc(pointX(i), bottom, 1.3, 0, Math.PI * 2);
                ctx.fill();
            }
        }
    }

    if (!measured.length) {
        ctx.fillStyle = "#7c91a6";
        ctx.fillText("—", 4, top + 6);
        ctx.fillText("0s", 4, bottom + 2);
        if (span > 0) {
            const hint = "Waiting for step 1…";
            const hw = ctx.measureText(hint).width;
            ctx.fillText(hint, left + Math.max(0, (plotW - hw) / 2), top + plotH / 2 + 3);
        }
        return;
    }

    const max = Math.max(...measured, 0.01) * 1.15;
    const y = seconds => bottom - (seconds / max) * plotH;

    // Y-axis labels (max, mid, 0s)
    ctx.fillStyle = "#a9bdcf";
    const fmtY = v => v >= 10 ? `${v.toFixed(0)}s` : v >= 1 ? `${v.toFixed(1)}s` : `${v.toFixed(2)}s`;
    ctx.fillText(fmtY(max), 4, top + 6);
    if (plotH >= 48) ctx.fillText(fmtY(max / 2), 4, top + plotH / 2 + 3);
    ctx.fillText("0s", 4, bottom + 2);

    // Subtle area fill under measured segments
    const validIndices = [];
    for (let i = 0; i < times.length; i++) {
        if (Number.isFinite(times[i]) && times[i] > 0) validIndices.push(i);
    }
    if (validIndices.length > 1) {
        const grad = ctx.createLinearGradient(0, top, 0, bottom);
        grad.addColorStop(0, "rgba(116, 212, 186, 0.26)");
        grad.addColorStop(1, "rgba(116, 212, 186, 0.02)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.moveTo(pointX(validIndices[0]), bottom);
        for (const i of validIndices) ctx.lineTo(pointX(i), y(times[i]));
        ctx.lineTo(pointX(validIndices[validIndices.length - 1]), bottom);
        ctx.closePath();
        ctx.fill();
    }

    // Dashed mean line
    const meanY = y(mean);
    ctx.strokeStyle = "#4c6b82";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(left, meanY);
    ctx.lineTo(right, meanY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Active / hover vertical cursor
    const activeIdx = hoverIdx >= 0 ? hoverIdx : (state.selectedStep ?? -1);
    if (activeIdx >= 0 && activeIdx < axisSpan) {
        const ax = pointX(activeIdx);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.35)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax, top);
        ctx.lineTo(ax, bottom);
        ctx.stroke();
    }

    // Polyline connecting measured steps
    ctx.strokeStyle = "#74d4ba";
    ctx.lineWidth = 2;
    if (validIndices.length > 1) {
        ctx.beginPath();
        validIndices.forEach((idx, pos) => {
            const px = pointX(idx), py = y(times[idx]);
            if (pos > 0 && idx === validIndices[pos - 1] + 1) ctx.lineTo(px, py);
            else ctx.moveTo(px, py);
        });
        ctx.stroke();
    }

    // Data point dots
    for (const idx of validIndices) {
        const isHighlighted = idx === activeIdx;
        ctx.fillStyle = isHighlighted ? "#ffffff" : "#74d4ba";
        ctx.beginPath();
        ctx.arc(pointX(idx), y(times[idx]), isHighlighted ? 4 : validIndices.length === 1 ? 3.5 : 2.5, 0, Math.PI * 2);
        ctx.fill();
    }
}

function chartStepIndexAt(chart, clientX, span) {
    const rect = chart.getBoundingClientRect();
    if (!rect.width || span < 1) return -1;
    const logicalW = chart._logicalWidth || chart.clientWidth || chart.width;
    const x = (clientX - rect.left) * (logicalW / rect.width);
    const left = 44;
    const right = logicalW - 10;
    if (span === 1) return 0;
    const ratio = Math.max(0, Math.min(1, (x - left) / Math.max(1, right - left)));
    return Math.round(ratio * (span - 1));
}

function stopStatusTimer(panel) {
    if (panel?.elapsedTimer != null) {
        clearInterval(panel.elapsedTimer);
        panel.elapsedTimer = null;
    }
}

function updateStatusElapsed(panel) {
    if (!panel || panel.startedAt == null) return;
    const elapsedMs = Math.max(1, (globalThis.performance?.now() ?? Date.now()) - panel.startedAt);
    const stats = stepStats(panel.times, panel.totalSteps);
    const parts = [formatDurationMs(elapsedMs)];
    if (stats.measured.length) parts.push(`avg ${stats.mean.toFixed(2)}s/step`);
    if (stats.eta != null) parts.push(`ETA ~${formatDurationMs(stats.eta * 1000)}`);
    panel.timeVal.textContent = parts.join(" · ");
}

function startStatusTimer(panel) {
    stopStatusTimer(panel);
    panel.startedAt = globalThis.performance?.now() ?? Date.now();
    updateStatusElapsed(panel);
    panel.elapsedTimer = setInterval(() => updateStatusElapsed(panel), 500);
}

function attachStatusDisplay(node) {
    const root = document.createElement("section");
    root.className = "tela-tool";
    const head = make("div", root);
    head.className = "tela-tool-head";
    const title = make("span", head, "Render Info");
    title.className = "tela-tool-title";
    const badges = make("div", head);
    badges.className = "tela-badges";
    const modeBadge = make("span", badges, "");
    modeBadge.className = "tela-badge";
    modeBadge.hidden = true;
    const stateBadge = make("span", badges, "Idle");
    stateBadge.className = "tela-badge";
    const copyBtn = make("button", badges, "Copy JSON");
    copyBtn.style.padding = "2px 7px";
    copyBtn.style.fontSize = "11px";
    copyBtn.disabled = true;

    const progress = make("progress", root);
    progress.className = "tela-progress";
    progress.hidden = true;

    const msg = make("p", root, "Connect Render Info from Tela H3 Sampler to inspect status, plan, and warnings.");
    msg.className = "tela-tool-msg";

    const kv = make("div", root);
    kv.className = "tela-kv";
    const kvRow = label => {
        const k = make("span", kv, label);
        k.className = "tela-kv-k";
        const v = make("span", kv, "—");
        v.className = "tela-kv-v";
        return v;
    };
    const modelVal = kvRow("Model");
    const engineVal = kvRow("Engine");
    const clipVal = kvRow("Output");
    const sampleVal = kvRow("Sampler");
    const timeVal = kvRow("Elapsed");

    const timingCard = make("section", root);
    timingCard.className = "tela-status-chart";
    timingCard.hidden = true;
    const timingHead = make("div", timingCard);
    timingHead.className = "tela-timing-head";
    make("strong", timingHead, "Step Times");
    const average = make("p", timingHead, "Avg: —");
    const chart = make("canvas", timingCard);
    chart.width = 400;
    chart.height = 84;
    chart.setAttribute("aria-label", "Step duration line chart");

    const windows = make("details", root);
    windows.className = "tela-status-details";
    windows.hidden = true;
    windows.open = true;
    const windowSummary = make("summary", windows, "Windows");
    const windowRows = table(windows, ["#", "Frames", "Overlap", "Prompt"]);
    windowRows.parentElement.className = "tela-status-table";

    const warnings = make("div", root);
    warnings.style.display = "flex";
    warnings.style.flexDirection = "column";
    warnings.style.gap = "3px";

    const setState = (text, tone = "") => {
        stateBadge.textContent = text;
        stateBadge.className = "tela-badge" + (tone ? " " + tone : "");
    };
    const panel = {
        run: null,
        lastSummary: null,
        times: [],
        totalSteps: 0,
        hoverIndex: -1,
        startedAt: null,
        elapsedTimer: null,
        modeBadge,
        setState,
        progress,
        msg,
        modelVal,
        engineVal,
        clipVal,
        sampleVal,
        timeVal,
        timingCard,
        average,
        chart,
        windows,
        windowSummary,
        windowRows,
        warnings,
        copyBtn,
    };
    const resizeChart = () => {
        if (syncChartCanvas(panel) && !timingCard.hidden) drawStepTimingChart(panel);
    };
    chart.addEventListener("mousemove", e => {
        const span = Math.max(panel.totalSteps || 0, panel.times.length);
        const idx = chartStepIndexAt(chart, e.clientX, span);
        if (idx !== panel.hoverIndex) {
            panel.hoverIndex = idx;
            drawStepTimingChart(panel);
        }
    });
    chart.addEventListener("mouseleave", () => {
        if (panel.hoverIndex !== -1) {
            panel.hoverIndex = -1;
            drawStepTimingChart(panel);
        }
    });
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(resizeChart) : null;
    observer?.observe(timingCard);
    window.addEventListener("resize", resizeChart);
    const previousRemoved = node.onRemoved;
    node.onRemoved = function () {
        stopStatusTimer(panel);
        observer?.disconnect();
        window.removeEventListener("resize", resizeChart);
        return previousRemoved?.apply(this, arguments);
    };
    copyBtn.addEventListener("click", async () => {
        if (!panel.lastSummary) return;
        try {
            await navigator.clipboard.writeText(JSON.stringify(panel.lastSummary, null, 2));
            copyBtn.textContent = "Copied";
            setTimeout(() => { copyBtn.textContent = "Copy JSON"; }, 1200);
        } catch {
            copyBtn.textContent = "Copy failed";
            setTimeout(() => { copyBtn.textContent = "Copy JSON"; }, 1200);
        }
    });
    statusPanels.set(node, panel);
    node.addDOMWidget("tela_render_info", "section", root, {
        serialize: false, hideOnZoom: true, getMinHeight: () => 340,
    });
    node.setSize?.([Math.max(node.size?.[0] ?? 0, 440), Math.max(node.size?.[1] ?? 0, 420)]);
}

function renderStatusPlan(panel, plan, engine, gpu) {
    if (!plan) return;
    if (engine) panel.engineVal.textContent = `v${engine}${gpu ? ` · ${gpu}` : ""}`;
    const list = plan.windows ?? [];
    panel.windowSummary.textContent = `${list.length} window(s) · ${plan.blend} blend · ${plan.groups ?? 1} group(s) · ${plan.output ?? "images"}`;
    panel.windowRows.replaceChildren();
    for (const [index, item] of list.entries()) {
        row(panel.windowRows, [index + 1, `${item.start}–${item.end - 1}`, item.overlap, item.prompt]);
    }
    panel.windows.hidden = !list.length;
}

function formatModeBadge(info) {
    if (!info?.mode) return "";
    const extras = [];
    if (info.controlnet) extras.push("ControlNet");
    if (info.spectral) extras.push(String(info.spectral).startsWith("speed") ? "Spectral (speed)" : "Spectral");
    if (info.step_cache && info.step_cache !== "off") extras.push(info.step_cache === "liteca" ? "LiteCa" : info.step_cache);
    if (info.prefix_noise_aug > 0) extras.push(`Prefix Aug ${info.prefix_noise_aug}`);
    if (info.guidance) extras.push("Guidance");
    if (info.slg) extras.push("SLG");
    const parts = [info.mode + (extras.length ? ` + ${extras.join(" + ")}` : "")];
    if (info.audio_mode === "none") parts.push("no audio");
    if (info.unpruned_adaln) parts.push("Unpruned AdaLN");
    const skipped = Object.values(info.dropped_references ?? {}).reduce((sum, n) => sum + (Number(n) || 0), 0);
    if (skipped > 0) parts.push(`${skipped} ref skipped`);
    if (info.capability) parts.push(info.capability);
    return parts.join(" · ");
}

function renderStatusSummary(panel, summary) {
    if (!summary || typeof summary !== "object") return;
    stopStatusTimer(panel);
    panel.startedAt = null;
    panel.lastSummary = summary;
    panel.copyBtn.disabled = false;
    panel.progress.hidden = true;
    panel.setState("Done", "ok");
    const modeText = formatModeBadge(summary);
    panel.modeBadge.hidden = !modeText;
    panel.modeBadge.textContent = modeText;
    if (summary.checkpoint) panel.modelVal.textContent = summary.checkpoint;
    if (summary.engine) panel.engineVal.textContent = `v${summary.engine}${summary.gpu ? ` · ${summary.gpu}` : ""}`;
    const dims = summary.width && summary.height ? `${summary.width}×${summary.height}` : "";
    const frames = summary.frames ?? summary.plan?.input_frames;
    const outKind = summary.plan?.output ? ` · ${summary.plan.output}` : "";
    panel.clipVal.textContent = [dims, frames ? `${frames}f` : ""].filter(Boolean).join(" · ") + outKind || "—";
    const samplerParts = [summary.sampler, summary.scheduler, summary.step_count != null ? `${summary.step_count} steps` : "", summary.seed != null ? `seed ${summary.seed}` : ""].filter(Boolean);
    panel.sampleVal.textContent = samplerParts.join(" · ") || "—";
    const summaryTimes = Array.isArray(summary.steps) && summary.steps.length
        ? summary.steps.map(s => Number.isFinite(s?.ms) && s.ms > 0 ? s.ms / 1000 : null)
        : Array.isArray(summary.step_ms)
            ? summary.step_ms.map(ms => Number.isFinite(ms) && ms > 0 ? ms / 1000 : null)
            : [];
    panel.times = summaryTimes;
    panel.totalSteps = Math.max(Number(summary.total_steps) || 0, summaryTimes.length, Number(summary.step_count) || 0);
    panel.hoverIndex = -1;
    const stats = stepStats(panel.times, panel.totalSteps);
    if (panel.totalSteps > 0 || stats.measured.length > 0) {
        panel.timingCard.hidden = false;
        drawStepTimingChart(panel);
    } else {
        panel.timingCard.hidden = true;
    }
    const elapsedParts = [formatDurationMs(summary.worker_ms)];
    if (stats.measured.length) elapsedParts.push(`avg ${stats.mean.toFixed(2)}s/step`);
    if (summary.startup_ms) elapsedParts.push(`init ${formatDurationMs(summary.startup_ms)}`);
    panel.timeVal.textContent = elapsedParts.join(" · ");
    if (summary.plan) {
        renderStatusPlan(panel, summary.plan, summary.engine, summary.gpu);
        const resumed = summary.resumed ? ` · ${summary.resumed} resumed` : "";
        panel.msg.className = "tela-tool-msg";
        panel.msg.textContent = `Completed ${summary.plan.input_frames} frames across ${summary.plan.groups ?? 1} group(s)${resumed}.`;
    } else {
        panel.windows.hidden = true;
        panel.msg.className = "tela-tool-msg";
        const detail = [frames ? `${frames} frames` : "", summary.audio_rate ? `${summary.audio_rate} Hz audio` : ""].filter(Boolean).join(" · ");
        panel.msg.textContent = `Completed ${summary.mode || "render"}${detail ? ` (${detail})` : ""}.`;
    }
    panel.warnings.replaceChildren();
    for (const warning of summary.warnings ?? []) {
        const item = make("p", panel.warnings, `⚠ ${warning}`);
        item.className = "tela-tool-msg warn";
    }
}

function updateStatusPanels(event) {
    const eventNode = findGraphNode(event.node);
    for (const graph of allGraphs()) {
        for (const node of graph._nodes ?? []) {
            const panel = statusPanels.get(node);
            const sourceNode = panel ? resolveInputNode(node, 0) : null;
            if (!panel || !sourceNode) continue;
            if (eventNode ? sourceNode !== eventNode : String(sourceNode.id) !== String(event.node)) continue;
            if (event.phase === "start") {
                panel.run = event.run;
                panel.times = [];
                panel.totalSteps = Number(event.steps) || 0;
                panel.hoverIndex = -1;
                panel.warnings.replaceChildren();
                panel.windows.hidden = true;
                panel.modeBadge.hidden = true;
                panel.modelVal.textContent = event.checkpoint || "—";
                panel.engineVal.textContent = "—";
                panel.clipVal.textContent = event.width && event.height ? `${event.width}×${event.height}` : "—";
                const initSampler = [event.scheduler, event.steps != null ? `${event.steps} steps` : "", event.seed != null ? `seed ${event.seed}` : ""].filter(Boolean);
                panel.sampleVal.textContent = initSampler.join(" · ") || "—";
                startStatusTimer(panel);
                panel.progress.hidden = false;
                panel.progress.removeAttribute("value");
                panel.setState("Running", "warn");
                panel.msg.className = "tela-tool-msg";
                panel.msg.textContent = "Planning render…";
                panel.timingCard.hidden = panel.totalSteps <= 0;
                if (!panel.timingCard.hidden) drawStepTimingChart(panel);
                continue;
            }
            if (panel.run != null && event.run != null && panel.run !== event.run) continue;
            if (event.mode) {
                const modeText = formatModeBadge(event);
                panel.modeBadge.hidden = !modeText;
                panel.modeBadge.textContent = modeText;
            }
            if (event.phase === "resources") {
                panel.msg.textContent = "Checking engine and available VRAM/RAM…";
            } else if (["download", "extract", "verify"].includes(event.phase)) {
                panel.setState(event.phase === "download" ? "Downloading" : "Preparing", "warn");
                panel.msg.textContent = engineLabel(event);
                panel.progress.hidden = false;
                if (event.phase === "download" && event.total) panel.progress.value = Math.min(1, event.bytes / event.total);
                else panel.progress.removeAttribute("value");
            } else if (event.phase === "mode") {
                continue;
            } else if (event.phase === "plan") {
                renderStatusPlan(panel, event.plan, event.engine, event.gpu);
                const dims = event.width && event.height ? `${event.width}×${event.height}` : "";
                const frames = event.frames ?? event.plan?.input_frames;
                panel.clipVal.textContent = [dims, frames ? `${frames}f` : "", event.plan?.output].filter(Boolean).join(" · ") || "—";
                const samplerParts = [event.sampler, event.scheduler, event.step_count != null ? `${event.step_count} steps` : "", event.seed != null ? `seed ${event.seed}` : ""].filter(Boolean);
                if (samplerParts.length) panel.sampleVal.textContent = samplerParts.join(" · ");
                const plannedSteps = Number(event.total_steps) || Number(event.step_count) || 0;
                if (plannedSteps > 0) {
                    panel.totalSteps = plannedSteps;
                    panel.timingCard.hidden = false;
                    const w = Math.round(panel.chart.getBoundingClientRect().width || panel.timingCard.clientWidth || 380);
                    if (w >= 160) panel.chart.width = w;
                    drawStepTimingChart(panel);
                }
                panel.msg.textContent = `Planned ${event.plan.input_frames} frames · ${event.plan.windows?.length ?? 1} window(s) · ${event.plan.groups ?? 1} group(s)`;
            } else if (event.phase === "group") {
                panel.setState(`Group ${event.group}/${event.groups}`, "warn");
                panel.msg.textContent = `Rendering group ${event.group} of ${event.groups}…`;
            } else if (event.phase === "encode" || event.phase === "decode" || event.phase === "output" || event.phase === "sample" || event.phase === "calibrate") {
                const labels = { encode: "Encoding", sample: "Sampling", decode: "Decoding", output: "Writing", calibrate: "Calibrating" };
                panel.setState(labels[event.phase], "warn");
                if (event.phase === "sample" && Number(event.total) > 0 && !panel.totalSteps) {
                    panel.totalSteps = Number(event.total);
                    panel.timingCard.hidden = false;
                    drawStepTimingChart(panel);
                }
                panel.msg.textContent = `${labels[event.phase]}…`;
            } else if (event.phase === "step") {
                panel.setState("Sampling", "warn");
                panel.progress.hidden = false;
                const seconds = Number.isFinite(event.ms) && event.ms > 0 ? event.ms / 1000 : null;
                const slot = Number.isInteger(event.completed) && event.completed > 0 ? event.completed - 1 : panel.times.length;
                while (panel.times.length < slot) panel.times.push(null);
                panel.times[slot] = seconds;
                if (Number(event.total) > 0 && panel.totalSteps < Number(event.total)) {
                    panel.totalSteps = Math.max(panel.totalSteps, Number(event.total));
                }
                if (panel.totalSteps < panel.times.length) panel.totalSteps = panel.times.length;
                const progressDenom = panel.totalSteps || Number(event.total) || 1;
                panel.progress.value = Math.min(1, panel.times.length / progressDenom);
                panel.timingCard.hidden = false;
                drawStepTimingChart(panel);
                updateStatusElapsed(panel);
                const stats = stepStats(panel.times, panel.totalSteps);
                const win = event.joint ? `Joint (${event.windows} windows) · ` : event.windows > 1 ? `Window ${event.window}/${event.windows} · ` : "";
                const stepText = event.step != null && event.steps ? `Step ${event.step}/${event.steps}` : `Step ${panel.times.length}/${progressDenom}`;
                const parts = [`${win}${stepText}`];
                if (seconds !== null) parts.push(`Last ${seconds.toFixed(2)}s`);
                if (stats.measured.length) parts.push(`Avg ${stats.mean.toFixed(2)}s`);
                if (stats.eta != null) parts.push(`ETA ~${formatDurationMs(stats.eta * 1000)}`);
                panel.msg.textContent = parts.join(" · ");
            } else if (event.phase === "step_timings") {
                const offset = Number(event.offset) || 0;
                const list = Array.isArray(event.step_ms) ? event.step_ms : [];
                for (let i = 0; i < list.length; i++) {
                    const ms = list[i];
                    const idx = offset + i;
                    while (panel.times.length <= idx) panel.times.push(null);
                    panel.times[idx] = Number.isFinite(ms) && ms > 0 ? ms / 1000 : null;
                }
                if (Number(event.total_steps) > 0) panel.totalSteps = Math.max(panel.totalSteps, Number(event.total_steps));
                panel.timingCard.hidden = false;
                drawStepTimingChart(panel);
                updateStatusElapsed(panel);
            } else if (event.phase === "warning") {
                const item = make("p", panel.warnings, `⚠ ${event.message}`);
                item.className = "tela-tool-msg warn";
            } else if (event.phase === "cancelled") {
                stopStatusTimer(panel);
                panel.progress.hidden = true;
                panel.setState("Cancelled", "warn");
                panel.msg.className = "tela-tool-msg warn";
                panel.msg.textContent = "Render cancelled.";
            } else if (event.phase === "error") {
                stopStatusTimer(panel);
                panel.progress.hidden = true;
                panel.setState("Error", "err");
                panel.msg.className = "tela-tool-msg err";
                panel.msg.textContent = event.message || "Render failed.";
            }
        }
    }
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

    const warnBanner = make("div", previewBox, "");
    warnBanner.className = "tela-preview-warn";
    warnBanner.hidden = true;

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

    const viewer = {
        node, status, decoderBadge, warnBanner, image, nextImage, placeholder, scrub,
        prevBtn, playBtn, nextBtn, frameCounter, stepSlider, liveBtn,
        snapshots: [], baseWindows: new Map(), planWindows: [], selectedSnapshot: -1,
        live: true, paused: false, lastData: null, frameIndex: 0, playbackRevision: 0,
    };

    viewer.setWarning = text => {
        const message = typeof text === "string" ? text.trim() : "";
        warnBanner.textContent = message;
        warnBanner.title = message;
        warnBanner.hidden = !message;
    };

    viewer.setMeta = (decoder, label) => {
        if (label) status.textContent = status.title = label;
        if (decoder) {
            decoderBadge.hidden = false;
            decoderBadge.textContent = "Native TAEH3";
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
        const snap = composePreviewSnapshot(viewer, clamped);
        const windowLabel = snap.joint
            ? " · Joint"
            : snap.window && snap.totalWindows > 1
                ? ` · Window ${snap.window}/${snap.totalWindows} (${snap.readyWindows}/${snap.totalWindows} ready)`
                : snap.window
                    ? ` · Window ${snap.window}/${snap.windows}`
                    : "";
        const stepLabel = snap.step && snap.steps ? `Step ${snap.step}/${snap.steps}${windowLabel}`
            : `Preview ${clamped + 1}/${viewer.snapshots.length}`;
        viewer.setMeta(snap?.decoder, stepLabel);
        playPreview(node, viewer, snap, keepTime ? null : 0);
        viewer.syncControls();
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

    viewers.set(node, viewer);
    viewer.syncControls();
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

function previewFrames(data) {
    return data?.frames?.length ? data.frames : data?.image ? [data.image] : [];
}

function composePreviewSnapshot(viewer, index) {
    const active = viewer.snapshots[index];
    if (!active) return null;
    if (active.joint || !active.window) {
        const total = active.windows || viewer.planWindows?.length || 1;
        return {
            ...active,
            frames: previewFrames(active),
            readyWindows: active.joint ? total : 1,
            totalWindows: total,
        };
    }
    const byWindow = new Map();
    if (viewer.baseWindows) {
        for (const [win, snap] of viewer.baseWindows.entries()) {
            if (snap?.completed == null || active.completed == null || snap.completed <= active.completed) {
                byWindow.set(win, snap);
            }
        }
    }
    for (let i = 0; i <= index; i++) {
        const snap = viewer.snapshots[i];
        if (snap?.joint) byWindow.clear();
        else if (snap?.window) byWindow.set(snap.window, snap);
    }
    const ordered = [...byWindow.keys()].sort((a, b) => a - b);
    const stitched = [];
    let prevWin = null;
    for (const w of ordered) {
        const wFrames = previewFrames(byWindow.get(w));
        if (!wFrames.length) continue;
        let start = 0;
        if (stitched.length > 0 && prevWin !== null && w === prevWin + 1) {
            const spec = viewer.planWindows?.[w - 1];
            const span = spec ? (Number(spec.end) - Number(spec.start)) : 0;
            const overlap = spec ? Number(spec.overlap) : 0;
            if (span > 0 && overlap > 0 && wFrames.length > 1) {
                start = Math.min(wFrames.length - 1, Math.max(0, Math.round(wFrames.length * (overlap / span))));
            }
        }
        for (let j = start; j < wFrames.length; j++) stitched.push(wFrames[j]);
        prevWin = w;
    }
    const total = active.windows || viewer.planWindows?.length || ordered.length;
    return {
        ...active,
        frames: stitched.length ? stitched : previewFrames(active),
        readyWindows: ordered.length,
        totalWindows: total,
    };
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
    const eventNode = findGraphNode(event.node);
    for (const graph of allGraphs()) {
        for (const node of graph._nodes ?? []) {
            const viewer = viewers.get(node);
            const sourceNode = viewer ? resolveInputNode(node, 0) : null;
            if (!viewer || !sourceNode) continue;
            if (eventNode ? sourceNode !== eventNode : String(sourceNode.id) !== String(event.node)) continue;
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
                viewer.setWarning("");
                viewer.setMeta(null, "Starting…");
                viewer.frameCounter.textContent = "—";
                viewer.snapshots = [];
                viewer.baseWindows = new Map();
                viewer.planWindows = [];
                viewer.selectedSnapshot = -1;
                viewer.live = true;
                viewer.paused = false;
                viewer.syncControls();
                continue;
            }
            if (viewer.run == null && event.run != null) viewer.run = event.run;
            if (viewer.run != null && event.run != null && viewer.run !== event.run) continue;
            if (event.phase === "plan") {
                if (Array.isArray(event.plan?.windows)) viewer.planWindows = event.plan.windows;
            } else if (event.phase === "preview") {
                viewer.setWarning("");
                if (event.history_start != null) {
                    while (viewer.snapshots.length && viewer.snapshots[0].completed < event.history_start) {
                        const dropped = viewer.snapshots.shift();
                        if (dropped?.window && !dropped.joint) viewer.baseWindows.set(dropped.window, dropped);
                        viewer.selectedSnapshot = Math.max(-1, viewer.selectedSnapshot - 1);
                    }
                }
                viewer.snapshots.push(event);
                if (viewer.live) {
                    viewer.showSnapshot(viewer.snapshots.length - 1, true);
                } else if (viewer.selectedSnapshot < 0) {
                    viewer.showSnapshot(0, true);
                } else {
                    viewer.syncControls();
                }
            } else if (event.phase === "step") {
                if (viewer.live && !viewer.snapshots.length) showStepStatus(viewer, event);
            } else if (event.phase === "preview_warning") {
                viewer.setWarning(event.message || "Live preview skipped due to insufficient VRAM headroom.");
                if (!viewer.snapshots.length && event.message) {
                    viewer.placeholder.textContent = event.message;
                    viewer.setMeta(null, event.message);
                }
            } else if (["error", "cancelled", "preview_error"].includes(event.phase)) {
                viewer.setMeta(null, event.message || "Sampling cancelled");
                if (!viewer.snapshots.length && event.message) viewer.placeholder.textContent = event.message;
            }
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
    updateStatusPanels(detail);
    if (detail.phase === "references") showWindowReferences(detail.windows);
    if (detail.phase === "vram" && detail.total) {
        for (const candidate of app.graph?._nodes ?? []) {
            memoryPanels.get(candidate)?.setMemory?.(detail.total);
        }
    }
    const node = findGraphNode(detail.node);
    const panel = panels.get(node);
    if (!panel) return;
    if (detail.phase === "start") {
        panel.run = detail.run;
        return;
    }
    if (panel.run != null && detail.run != null && panel.run !== detail.run) return;
    if (detail.phase === "vram") {
        panel.setMemory?.(detail.total);
    } else if (detail.phase === "steps") {
        panel.setSteps?.(detail.steps, "runtime-custom");
    } else if (detail.phase === "step" && detail.steps != null) {
        panel.setSteps?.(detail.steps, "runtime");
    } else if (detail.step_count != null) {
        panel.setSteps?.(detail.step_count, "runtime");
    }
});

api.addEventListener("executed", ({ detail }) => {
    const target = findGraphNode(detail?.display_node ?? detail?.node);
    const summary = detail?.output?.tela?.[0];
    if (summary?.step_count != null) {
        panels.get(target)?.setSteps?.(summary.step_count, "runtime");
    }
    const statusSummary = detail?.output?.tela_status?.[0];
    if (statusSummary) {
        const panel = statusPanels.get(target);
        if (panel) renderStatusSummary(panel, statusSummary);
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
    const versionVal = kvRow("Current");
    const latestVal = kvRow("Latest");
    const cudaVal = kvRow("CUDA");
    const gpuVal = kvRow("GPU");
    const pathVal = kvRow("Path");

    const progress = make("progress", root);
    progress.className = "tela-progress";
    progress.setAttribute("aria-label", "Tela download");
    progress.hidden = true;

    const msg = make("p", root, "");
    msg.className = "tela-tool-msg";

    const transferRow = make("div", root);
    transferRow.className = "tela-tool-actions";
    transferRow.hidden = true;
    const pauseBtn = make("button", transferRow, "Pause");
    const resumeBtn = make("button", transferRow, "Resume");
    resumeBtn.className = "primary";
    const cancelBtn = make("button", transferRow, "Cancel Download");
    cancelBtn.className = "danger";

    const picker = make("div", root);
    picker.className = "tela-path-row";
    const select = make("select", picker);
    select.setAttribute("aria-label", "Tela engine version");
    select.addEventListener("pointerdown", event => event.stopPropagation());
    const variantSelect = make("select", picker);
    variantSelect.className = "tela-variant-select";
    variantSelect.setAttribute("aria-label", "CUDA build variant");
    variantSelect.addEventListener("pointerdown", event => event.stopPropagation());
    make("option", variantSelect, "CUDA: Auto").value = "auto";
    make("option", variantSelect, "cu128").value = "cu128";
    make("option", variantSelect, "cu134").value = "cu134";
    const installBtn = make("button", picker, "Install & Switch");
    installBtn.className = "primary";

    const cudaWarn = make("p", root, "");
    cudaWarn.className = "tela-tool-msg warn";
    cudaWarn.hidden = true;
    const notice = make("p", root);
    notice.className = "tela-tool-msg";

    const localGroup = make("div", root);
    localGroup.className = "tela-local-group";
    const localLabel = make("label", localGroup, "Local archive (.zip / .tar.gz) or server engine path");
    localLabel.className = "tela-section-label";
    const uploadRow = make("div", localGroup);
    uploadRow.className = "tela-tool-actions";
    const browseBtn = make("button", uploadRow, "Import Local .zip / .tar.gz");
    const checkBtn = make("button", uploadRow, "Refresh Versions");
    const uploadHint = make("p", localGroup, "");
    uploadHint.className = "tela-tool-msg";
    uploadHint.hidden = true;
    const localRow = make("div", localGroup);
    localRow.className = "tela-path-row";
    const localPath = make("input", localRow);
    localPath.placeholder = "Paste absolute path (.zip, folder, or tela executable)";
    localPath.setAttribute("aria-label", "Local Tela engine path");
    localPath.addEventListener("pointerdown", event => event.stopPropagation());
    localPath.addEventListener("keydown", event => event.stopPropagation());
    const chooseBtn = make("button", localRow, "Browse…");
    const loadBtn = make("button", localRow, "Load");
    const fileInput = make("input", root);
    fileInput.type = "file";
    fileInput.accept = ".zip,.tar.gz,.tgz";
    fileInput.hidden = true;

    const setBadge = (text, tone = "") => {
        badge.textContent = text;
        badge.className = "tela-badge" + (tone ? " " + tone : "");
    };

    let current = {};
    let catalog = { available: [] };
    let checkingVersions = false;
    let busy = false;
    let activePhase = "idle";
    let actionIntent = null;
    const activeCuda = () => catalog.cuda || current.cuda || null;
    const selectedVariantParam = () => (variantSelect.value && variantSelect.value !== "auto") ? variantSelect.value : undefined;
    const renderPausedBar = () => {
        const paused = current.paused;
        const downloading = activePhase === "download";
        transferRow.hidden = !downloading && !paused;
        pauseBtn.hidden = !downloading;
        pauseBtn.disabled = !downloading || actionIntent !== null;
        resumeBtn.hidden = downloading || !paused;
        resumeBtn.disabled = busy || !paused || current.locked || current.downloads === false;
        cancelBtn.hidden = !downloading && !paused;
        cancelBtn.disabled = (!downloading && busy) || (downloading && actionIntent === "cancel");
        cancelBtn.textContent = downloading ? "Cancel" : "Discard Partial";
        if (!busy && paused) {
            progress.hidden = false;
            if (paused.total) progress.value = Math.min(1, paused.bytes / paused.total);
            else progress.removeAttribute("value");
            if (resumeBtn.textContent !== `Resume v${paused.version}`) {
                resumeBtn.textContent = `Resume v${paused.version}`;
            }
        } else if (!busy) {
            progress.hidden = true;
        }
    };
    const syncCudaDisplay = () => {
        const cuda = activeCuda();
        if (!cuda) return;
        const autoOpt = variantSelect.options[0];
        if (autoOpt) autoOpt.textContent = `Auto (${cuda.detected_variant || cuda.variant})`;
        if (cuda.locked) variantSelect.value = cuda.variant;
        cudaVal.textContent = formatCudaLabel(cuda);
        cudaWarn.textContent = cuda.warning || "";
        cudaWarn.hidden = !cuda.warning;
    };
    const syncControls = () => {
        const cuda = activeCuda();
        const installed = current.installed?.includes(select.value);
        const recordedVariant = current.installed_variants?.[select.value];
        const requestedVariant = selectedVariantParam();
        const variantDiffers = Boolean(installed && requestedVariant && recordedVariant && requestedVariant !== recordedVariant);
        const pausedMatch = current.paused && current.paused.version === select.value && (!requestedVariant || current.paused.variant === requestedVariant);
        const active = current.version === select.value && !variantDiffers;
        installBtn.textContent = active ? "Active" : pausedMatch ? "Resume" : variantDiffers ? `Install ${requestedVariant}` : installed ? "Switch" : "Install & Switch";
        installBtn.disabled = busy || !select.value || active || current.locked || ((!installed || variantDiffers) && current.downloads === false);
        select.disabled = busy || !select.value;
        variantSelect.disabled = busy || checkingVersions || current.locked || Boolean(cuda?.locked);
        variantSelect.title = cuda?.locked ? "Locked by TELA_CUDA environment variable on the server." : "Choose host CUDA build (auto detects host NVIDIA driver CUDA version).";
        const canUpload = Boolean(current.allow_upload);
        const canLocal = Boolean(current.allow_local);
        browseBtn.disabled = busy || current.locked || !canUpload;
        browseBtn.title = current.locked
            ? "Disabled because TELA_EXECUTABLE locks the engine on the server."
            : canUpload
                ? "Upload an official Tela .zip or .tar.gz archive from your computer."
                : "Uploads are disabled on the server (TELA_ALLOW_ENGINE_UPLOAD=0). Restart ComfyUI if you just updated the node.";
        localRow.hidden = !canLocal;
        localPath.disabled = chooseBtn.disabled = busy || current.locked || !canLocal;
        loadBtn.disabled = busy || current.locked || !canLocal || !localPath.value.trim();
        const hints = [];
        if (current.phase && !canUpload && !current.locked) hints.push("Uploads disabled on the server (TELA_ALLOW_ENGINE_UPLOAD=0). If you just updated the node, restart ComfyUI.");
        else if (canUpload) hints.push("Click Import or drag & drop an official Tela .zip / .tar.gz / .tgz file here.");
        if (current.phase && !canLocal && canUpload) hints.push("Server-side path browsing is only enabled on localhost.");
        uploadHint.textContent = hints.join(" ");
        uploadHint.hidden = !uploadHint.textContent;
        checkBtn.disabled = busy || checkingVersions;
        notice.textContent = [current.locked ? "Switching locked by TELA_EXECUTABLE."
            : current.downloads === false ? "Downloads disabled by TELA_AUTO_DOWNLOAD." : "",
            catalog.warning, catalog.asset ? `Package: ${catalog.asset}` : ""].filter(Boolean).join("\n");
        notice.hidden = !notice.textContent;
        syncCudaDisplay();
        renderPausedBar();
    };
    select.addEventListener("change", syncControls);
    localPath.addEventListener("input", syncControls);

    const updateVersions = (preferred = "") => {
        const installed = current.installed || [];
        const variants = current.installed_variants || {};
        const versions = [...new Set([...(catalog.available || []), ...installed, current.version].filter(Boolean))];
        versions.sort((a, b) => b.localeCompare(a, "en", { numeric: true }));
        select.replaceChildren();
        for (const version of versions) {
            const vTag = variants[version] ? ` · ${variants[version]}` : "";
            const paused = current.paused?.version === version;
            const pausedPct = paused && current.paused.total ? ` ${Math.round(100 * current.paused.bytes / current.paused.total)}%` : "";
            const state = version === current.version ? `Active${vTag}`
                : paused ? `Paused${pausedPct}`
                    : installed.includes(version) ? `Installed${vTag}` : "Download";
            make("option", select, `v${version} · ${state}`).value = version;
        }
        if (versions.includes(preferred)) select.value = preferred;
        latestVal.textContent = checkingVersions ? "Checking…" : catalog.latest ? `v${catalog.latest}${catalog.warning ? " (cached)" : ""}` : "Unavailable";
        if (!checkingVersions && catalog.available?.length && catalog.latest !== catalog.available[0]) {
            latestVal.textContent += ` · Installable v${catalog.available[0]}`;
        }
        syncControls();
    };

    const fetchCatalog = (refresh = false) => {
        latestVal.textContent = "Checking…";
        checkingVersions = true;
        syncControls();
        const params = new URLSearchParams();
        if (refresh) params.set("refresh", "1");
        const variant = selectedVariantParam();
        if (variant) params.set("variant", variant);
        const query = params.toString();
        return request("engine/versions" + (query ? `?${query}` : ""))
            .catch(error => ({ ...catalog, warning: error.message }))
            .then(result => {
                checkingVersions = false;
                catalog = result;
                updateVersions(select.value === current.version ? "" : select.value);
            });
    };
    variantSelect.addEventListener("change", () => fetchCatalog(false));

    const monitor = async report => {
        while (["prepare", "download", "extract", "verify", "upload"].includes(report.phase)) {
            activePhase = report.phase;
            setBadge({ prepare: "Checking", download: actionIntent === "pause" ? "Pausing…" : actionIntent === "cancel" ? "Cancelling…" : "Downloading", extract: "Extracting", verify: "Verifying", upload: "Uploading" }[report.phase], "warn");
            msg.className = "tela-tool-msg";
            msg.textContent = engineLabel(report);
            progress.hidden = !["download", "upload"].includes(report.phase);
            if (!progress.hidden) {
                if (report.total) {
                    progress.value = Math.min(1, report.bytes / report.total);
                    msg.textContent += ` · ${mb(report.bytes)} / ${mb(report.total)} MiB`;
                } else {
                    progress.removeAttribute("value");
                }
            }
            renderPausedBar();
            await new Promise(resolve => setTimeout(resolve, 450));
            report = await request("engine?progress=1");
        }
        activePhase = "idle";
        const preferred = current.version !== report.version && current.phase && report.version ? report.version : select.value;
        current = report;
        const activeVar = report.version && report.installed_variants?.[report.version] ? ` · ${report.installed_variants[report.version]}` : "";
        versionVal.textContent = report.version ? `v${report.version}${activeVar}${report.abi ? " · ABI " + report.abi : ""}` : "—";
        gpuVal.textContent = report.gpu ? `${report.gpu} · ${gb(report.vram_mib)} / ${gb(report.vram_total_mib)} GB free` : "—";
        pathVal.textContent = report.executable || report.custom_path || report.install_dir || "—";
        if (report.paused_state || (report.paused && report.phase === "missing")) {
            setBadge("Paused", "warn");
            msg.className = "tela-tool-msg warn";
            msg.textContent = engineLabel({ phase: "paused", ...report.paused });
        } else if (report.phase === "ready") {
            setBadge("Ready", "ok");
            msg.className = report.paused ? "tela-tool-msg warn" : "tela-tool-msg";
            msg.textContent = report.paused ? engineLabel({ phase: "paused", ...report.paused }) : (report.message || "");
        } else if (report.phase === "missing") {
            setBadge("Not Found", "warn");
            msg.className = "tela-tool-msg";
            msg.textContent = report.message || "";
        } else {
            setBadge("Error", "err");
            msg.className = "tela-tool-msg err";
            msg.textContent = report.message || "";
        }
        updateVersions(preferred);
    };

    const runAction = async fn => {
        busy = true;
        actionIntent = null;
        syncControls();
        msg.className = "tela-tool-msg";
        msg.textContent = "";
        try {
            await fn();
        } catch (error) {
            if (error.paused !== undefined) current = { ...current, paused: error.paused };
            setBadge("Error", "err");
            msg.className = "tela-tool-msg err";
            msg.textContent = error.message;
        } finally {
            activePhase = "idle";
            busy = false;
            syncControls();
        }
    };
    const startInstall = (version, variant) => runAction(async () => {
        const body = { version };
        if (variant && variant !== "auto") body.variant = variant;
        await monitor(await request("engine", body));
        if (actionIntent || current.paused_state) return;
        if (current.version !== version) throw new Error(current.message || "The selected version did not activate.");
    });
    const check = (refresh = false) => runAction(async () => {
        setBadge("Checking…", "warn");
        fetchCatalog(refresh);
        await monitor(await request("engine"));
    });
    checkBtn.addEventListener("click", () => check(true));
    installBtn.addEventListener("click", () => startInstall(select.value, selectedVariantParam()));
    resumeBtn.addEventListener("click", () => {
        const paused = current.paused;
        if (!paused) return;
        startInstall(paused.version, paused.variant || selectedVariantParam());
    });
    pauseBtn.addEventListener("click", async () => {
        if (activePhase !== "download" || actionIntent) return;
        actionIntent = "pause";
        pauseBtn.disabled = true;
        setBadge("Pausing…", "warn");
        try {
            await request("engine/pause", {});
        } catch (error) {
            actionIntent = null;
            msg.className = "tela-tool-msg err";
            msg.textContent = error.message;
            renderPausedBar();
        }
    });
    cancelBtn.addEventListener("click", async () => {
        if (activePhase === "download") {
            actionIntent = "cancel";
            cancelBtn.disabled = pauseBtn.disabled = true;
            setBadge("Cancelling…", "warn");
            try {
                await request("engine/cancel", {});
            } catch (error) {
                actionIntent = null;
                msg.className = "tela-tool-msg err";
                msg.textContent = error.message;
                renderPausedBar();
            }
            return;
        }
        const paused = current.paused;
        if (!paused) return;
        await runAction(async () => {
            await monitor(await request("engine/cancel", { version: paused.version, asset: paused.asset }));
        });
    });
    chooseBtn.addEventListener("click", () => runAction(async () => {
        const result = await request("engine/browse", {});
        if (result.path) {
            localPath.value = result.path;
            msg.textContent = "Click Load to verify and activate this engine.";
        }
    }));
    loadBtn.addEventListener("click", () => runAction(async () => {
        setBadge("Loading…", "warn");
        await monitor(await request("engine", { path: localPath.value.trim() }));
    }));
    const uploadArchiveFile = file => {
        if (!file || busy || current.locked || !current.allow_upload) return;
        runAction(async () => {
            activePhase = "upload";
            setBadge("Uploading", "warn");
            progress.hidden = false;
            progress.value = 0;
            msg.textContent = `Uploading ${file.name}…`;
            const form = new FormData();
            form.append("file", file, file.name);
            const result = await new Promise((resolve, reject) => {
                const xhr = new XMLHttpRequest();
                xhr.open("POST", api.apiURL("/comfy-tela/engine/upload"));
                xhr.upload.onprogress = event => {
                    if (event.lengthComputable && event.total > 0) {
                        const ratio = Math.min(1, event.loaded / event.total);
                        progress.value = ratio;
                        msg.textContent = `Uploading ${file.name} · ${Math.round(ratio * 100)}% · ${mb(event.loaded)} / ${mb(event.total)} MiB`;
                        if (event.loaded >= event.total) {
                            setBadge("Verifying", "warn");
                            progress.removeAttribute("value");
                            msg.textContent = `Verifying and extracting ${file.name}…`;
                        }
                    }
                };
                xhr.onload = () => {
                    let parsed = {};
                    try { parsed = JSON.parse(xhr.responseText || "{}"); } catch {}
                    if (xhr.status >= 200 && xhr.status < 300) resolve(parsed);
                    else reject(new Error(parsed.message || `HTTP ${xhr.status}`));
                };
                xhr.onerror = () => reject(new Error("Network error while uploading archive."));
                xhr.send(form);
            });
            activePhase = "idle";
            await monitor(result);
        });
    };
    browseBtn.addEventListener("click", () => {
        fileInput.value = "";
        fileInput.click();
    });
    fileInput.addEventListener("change", () => {
        uploadArchiveFile(fileInput.files?.[0]);
    });
    for (const evt of ["dragenter", "dragover"]) {
        localGroup.addEventListener(evt, event => {
            if (!current.allow_upload || busy || current.locked) return;
            event.preventDefault();
            event.stopPropagation();
            localGroup.classList.add("drag-over");
        });
    }
    for (const evt of ["dragleave", "drop"]) {
        localGroup.addEventListener(evt, event => {
            event.preventDefault();
            event.stopPropagation();
            localGroup.classList.remove("drag-over");
        });
    }
    localGroup.addEventListener("drop", event => {
        const file = event.dataTransfer?.files?.[0];
        if (file) uploadArchiveFile(file);
    });

    node.addDOMWidget("tela_engine_manager", "section", root, {
        serialize: false, hideOnZoom: true, getMinHeight: () => 440,
    });
    node.setSize?.([Math.max(node.size?.[0] ?? 0, 500), Math.max(node.size?.[1] ?? 0, 490)]);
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
        const badges = [];
        if (report.capability) badges.push(report.capability);
        if (report.unpruned_adaln) badges.push("Unpruned AdaLN (0.5.21+)");
        if (report.uses_quantization_metadata) badges.push("_quantization_metadata (0.6.0+)");
        capBadge.hidden = !badges.length;
        if (badges.length) capBadge.textContent = badges.join(" · ");
        findings.replaceChildren();
        if (!report.repairable && !report.blocked) {
            statusBadge.textContent = "Clean";
            statusBadge.className = "tela-badge ok";
            msg.className = "tela-tool-msg";
            const notes = ["All quantization markers are compatible with Tela."];
            if (report.unpruned_adaln) {
                notes.push("Unpruned Comfy-Org AdaLN weights load on Tela 0.5.21+ (ControlNet still requires a pruned checkpoint).");
            }
            if (report.uses_quantization_metadata) {
                notes.push("_quantization_metadata fallback requires Tela 0.6.0+.");
            }
            msg.textContent = notes.join(" ");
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
        for (const graph of allGraphs()) {
            for (const node of graph._nodes ?? []) {
                if (node.comfyClass === nodeId || node.type === nodeId) {
                    panels.get(node)?.syncSigmas?.();
                }
            }
        }
    },
    nodeCreated(node) {
        const kind = node.comfyClass || node.type;
        if (kind === nodeId) attach(node);
        if (kind === previewId) attachPreview(node);
        if (kind === statusId) attachStatusDisplay(node);
        if (kind === advancedOptsId) {
            const memPanel = {};
            memoryPanels.set(node, memPanel);
            bindMemoryWidgets(node, memPanel);
        }
        if (kind === windowId) attachWindow(node);
        if (kind === loraLoaderId) attachLoraLoader(node);
        if (kind === dialLoaderId) attachDialLoader(node);
        if (kind === engineId) attachEngineManager(node);
        if (kind === inspectorId) attachModelInspector(node);
        if (kind === videoDubId) bindSeedWidgets(node);
    },
    async beforeRegisterNodeDef(type, info) {
        if (info.name === statusId) {
            const previous = type.prototype.onExecuted;
            type.prototype.onExecuted = function (message) {
                const result = previous?.apply(this, arguments);
                const panel = statusPanels.get(this);
                const summary = message?.tela_status?.[0];
                if (panel && summary) renderStatusSummary(panel, summary);
                return result;
            };
            return;
        }
        if (info.name === previewId) {
            const configure = type.prototype.configure;
            type.prototype.configure = function (data) {
                // Older workflows stored a decoder selector before the TAEH3 model.
                const values = data.widgets_values;
                if (Array.isArray(values) && typeof values[1] === "string" && values.length >= 7) {
                    data = { ...data, widgets_values: values.slice(1) };
                }
                return configure.call(this, data);
            };
            const previous = type.prototype.onExecuted;
            type.prototype.onExecuted = function (message) {
                const result = previous?.apply(this, arguments);
                const viewer = viewers.get(this);
                const preview = message?.tela_preview?.[0];
                if (viewer && preview) {
                    const snapshots = Array.isArray(preview.history) && preview.history.length
                        ? preview.history
                        : (preview.frames?.length || preview.image ? [preview] : []);
                    const selected = preview.run === viewer.run
                        ? snapshots.findIndex(snap => snap.completed != null && snap.completed === viewer.lastData?.completed)
                        : -1;
                    viewer.planWindows = Array.isArray(preview.plan_windows) ? preview.plan_windows : [];
                    viewer.baseWindows = new Map();
                    if (preview.base_windows && typeof preview.base_windows === "object") {
                        for (const [k, snap] of Object.entries(preview.base_windows)) {
                            const win = Number(k);
                            if (Number.isFinite(win) && snap) viewer.baseWindows.set(win, snap);
                        }
                    }
                    viewer.setWarning(preview.warning || "");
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
                        viewer.image.hidden = true;
                        viewer.scrub.hidden = true;
                        viewer.decoderBadge.hidden = true;
                        viewer.frameCounter.textContent = "—";
                        viewer.placeholder.hidden = false;
                        viewer.placeholder.textContent = preview.error || preview.warning || "No preview frames";
                        viewer.syncControls();
                    }
                    if (preview.error) viewer.setMeta(null, preview.error);
                    else if (!snapshots.length) viewer.setMeta(null, preview.warning || "No preview frames");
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
            if (summary?.step_count != null) panels.get(this)?.setSteps?.(summary.step_count, "runtime");
            return result;
        };
    },
});
