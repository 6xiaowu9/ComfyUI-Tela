"""Inspect and repair the small metadata tensors without loading the weights."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from threading import Lock


_HEADER_LIMIT = 100_000_000  # safetensors format limit
_MARKER = ".comfy_quant"
CANONICAL_QUANT = b'{"format": "int8_tensorwise", "convrot": true, "convrot_groupsize": 256}'
_LINEAR = re.compile(
    r"(?:^|\.)(?:(?:token_refiner\.)?blocks\.\d+\.)(?:attn\.(?:qkv_proj|out_proj)|"
    r"mlp\.(?:fc1|fc2))$"
)
_REPAIR_LOCK = Lock()


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate safetensors/JSON key: {key}")
        result[key] = value
    return result


def _stat_key(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _revision(stat):
    return hashlib.sha256(repr(_stat_key(stat)).encode("ascii")).hexdigest()


@dataclass
class Header:
    metadata: dict
    tensors: dict
    payload_start: int
    revision: str


def read_header(stream):
    stat = os.fstat(stream.fileno())
    prefix = stream.read(8)
    if len(prefix) != 8:
        raise ValueError("Checkpoint is missing the safetensors header length.")
    size, = struct.unpack("<Q", prefix)
    if not 2 <= size <= min(_HEADER_LIMIT, stat.st_size - 8):
        raise ValueError("Checkpoint has an invalid safetensors header length.")
    raw = stream.read(size)
    if not raw.startswith(b"{"):
        raise ValueError("Checkpoint has an invalid safetensors header.")
    header = json.loads(raw, object_pairs_hook=_unique_keys)
    metadata = header.pop("__metadata__", {})
    if not isinstance(metadata, dict) or any(not isinstance(value, str) for value in metadata.values()):
        raise ValueError("Safetensors file metadata must contain string values.")
    ranges = []
    for name, tensor in header.items():
        if not isinstance(tensor, dict):
            raise ValueError(f"Invalid tensor entry: {name}")
        offsets = tensor.get("data_offsets")
        shape = tensor.get("shape")
        if (not isinstance(offsets, list) or len(offsets) != 2 or any(type(v) is not int for v in offsets)
                or not isinstance(shape, list) or any(type(v) is not int or v < 0 for v in shape)
                or not isinstance(tensor.get("dtype"), str)):
            raise ValueError(f"Invalid tensor offsets, shape or dtype: {name}")
        ranges.append((offsets[0], offsets[1], name))
    end = 0
    for start, stop, name in sorted(ranges):
        if start != end or stop < start:
            raise ValueError(f"Noncontiguous or invalid safetensors offsets: {name}")
        end = stop
    if end != stat.st_size - 8 - size:
        raise ValueError("Safetensors data length does not match its header.")
    return Header(metadata, header, 8 + size, _revision(stat))


def is_unpruned_adaln(tensors):
    """Detect unpruned Comfy-Org H3 checkpoints that rely on Tela 0.5.21+ load-time AdaLN projection."""
    root = "" if ("adaln_t_table" in tensors or "time_embedder.proj_in.weight" in tensors) else "model.diffusion_model."
    return (root + "adaln_t_table") not in tensors and (root + "time_embedder.proj_in.weight") in tensors


def capability(metadata):
    names = {"t2va": "T2VA", "fl2va": "FL2VA", "ref2va": "Ref2VA", "hybrid": "Hybrid"}
    values = {
        names[value.strip().lower()] for key, value in metadata.items()
        if key in ("comfyui_tela.model_capability", "reference_mode") and value.strip().lower() in names
    }
    if len(values) > 1:
        raise ValueError("Checkpoint has conflicting reference capability metadata.")
    return next(iter(values), None)


def _convrot(value):
    if not isinstance(value, dict) or value.keys() - {
        "format", "convrot", "convrot_groupsize", "params", "full_precision_matrix_mult",
    } or value.get("format") != "int8_tensorwise" or value.get("full_precision_matrix_mult", False) is not False:
        return False
    params = value.get("params", {})
    if not isinstance(params, dict) or params.keys() - {"convrot", "convrot_groupsize"}:
        return False
    if any(key in value and key in params and (
        type(value[key]) is not type(params[key]) or value[key] != params[key]
    ) for key in params):
        return False
    group = value.get("convrot_groupsize", params.get("convrot_groupsize", 256))
    return value.get("convrot", params.get("convrot")) is True and type(group) is int and group == 256


_QUANT_METADATA_KEY = "_quantization_metadata"
_MODEL_PREFIXES = ("model.diffusion_model.", "diffusion_model.")


def _parse_quant_metadata(metadata):
    raw = metadata.get(_QUANT_METADATA_KEY)
    if raw is None:
        return None, None
    try:
        parsed = json.loads(raw, object_pairs_hook=_unique_keys)
    except (ValueError, TypeError):
        return None, "Malformed _quantization_metadata JSON."
    if not isinstance(parsed, dict) or not isinstance(parsed.get("layers"), dict):
        return None, "Malformed _quantization_metadata: expected a JSON object with a 'layers' map."
    return parsed["layers"], None


def _lookup_quant_metadata(layers, stem):
    if stem in layers:
        return layers[stem], True
    bare = stem
    for prefix in _MODEL_PREFIXES:
        if stem.startswith(prefix):
            bare = stem[len(prefix):]
            if bare in layers:
                return layers[bare], True
            break
    for prefix in _MODEL_PREFIXES:
        candidate = prefix + bare
        if candidate != stem and candidate in layers:
            return layers[candidate], True
    return None, False


def _scan(stream, header):
    tensors = header.tensors
    meta_layers, meta_error = _parse_quant_metadata(header.metadata)
    uses_quant_metadata = False
    names = {name for name in tensors if name.endswith(_MARKER)}
    for name, tensor in tensors.items():
        if name.endswith(".weight") and tensor["dtype"] == "I8" and _LINEAR.search(name[:-7]):
            names.add(name[:-7] + _MARKER)
    findings = []
    replacements = {}
    for name in sorted(names):
        stem = name[:-len(_MARKER)]
        marker = tensors.get(name)
        weight = tensors.get(stem + ".weight", {})
        if weight.get("dtype") != "I8" or len(weight.get("shape", [])) != 2:
            if marker is not None and _LINEAR.search(stem):
                findings.append({"tensor": name, "status": "out_of_scope", "reason": "Not an INT8 tensorwise linear weight."})
            continue
        scale = tensors.get(stem + ".weight_scale", {})
        applicable = bool(_LINEAR.search(stem)) or scale.get("shape") == [weight["shape"][0], 1]
        if not applicable:
            continue
        reason = ""
        if marker is None:
            if meta_error is not None:
                reason = meta_error
            elif meta_layers is not None:
                entry, found = _lookup_quant_metadata(meta_layers, stem)
                if not found:
                    reason = "Missing quantization marker; ConvRot cannot be inferred from the weight shape."
                elif scale.get("dtype") != "F32" or scale.get("shape") != [weight["shape"][0], 1]:
                    reason = "Expected an F32 [rows, 1] weight scale for Tela INT8 ConvRot."
                elif not isinstance(entry, dict):
                    reason = "Malformed _quantization_metadata layer entry."
                elif _convrot(entry):
                    uses_quant_metadata = True
                    continue
                else:
                    reason = "Quantization semantics are not ConvRot-256 INT8 tensorwise."
            else:
                reason = "Missing quantization marker; ConvRot cannot be inferred from the weight shape."
        elif scale.get("dtype") != "F32" or scale.get("shape") != [weight["shape"][0], 1]:
            reason = "Expected an F32 [rows, 1] weight scale for Tela INT8 ConvRot."
        else:
            start, end = marker["data_offsets"]
            if not 1 <= end - start <= 4096 or marker["dtype"] != "U8" or marker["shape"] != [end - start]:
                reason = "Expected a one-dimensional U8 JSON tensor."
            else:
                stream.seek(header.payload_start + start)
                raw = stream.read(end - start)
                if raw == CANONICAL_QUANT:
                    continue
                try:
                    config = json.loads(raw, object_pairs_hook=_unique_keys)
                except (ValueError, UnicodeError, RecursionError):
                    reason = "Malformed quantization JSON."
                else:
                    if _convrot(config):
                        replacements[name] = CANONICAL_QUANT
                    else:
                        reason = "Quantization semantics are not ConvRot-256 INT8 tensorwise."
        findings.append({
            "tensor": name,
            "status": "blocked" if reason else "repairable",
            "reason": reason or "Equivalent ConvRot-256 metadata needs canonical encoding.",
        })
    return findings, replacements, uses_quant_metadata


def _read_header_if_safetensors(path):
    try:
        with Path(path).open("rb") as stream:
            return read_header(stream)
    except (OSError, ValueError):
        return None


def probe_video_vae_precision(path):
    """Return 'fp16' or 'int8' from a Video VAE safetensors header, or None if unknown."""
    header = _read_header_if_safetensors(path)
    if header is None:
        return None
    probe = header.tensors.get("decoder.transformer_blocks.0.attn.to_qkv.weight")
    if not probe:
        return None
    dtype = probe.get("dtype")
    if dtype in ("F16", "BF16", "F32"):
        return "fp16"
    if dtype == "I8":
        return "int8"
    return None


def is_video_vae_file(path):
    """Return True/False for valid safetensors files, or None if not a valid safetensors file."""
    header = _read_header_if_safetensors(path)
    if header is None:
        return None
    return "decoder.transformer_blocks.0.attn.to_qkv.weight" in header.tensors


def is_audio_vae_file(path):
    """Return True/False for valid safetensors files, or None if not a valid safetensors file."""
    header = _read_header_if_safetensors(path)
    if header is None:
        return None
    return any(name == "dec_in_proj.weight" or name.endswith(".dec_in_proj.weight") for name in header.tensors)


def inspect(path):
    with path.open("rb") as stream:
        header = read_header(stream)
        findings, replacements, uses_quant_metadata = _scan(stream, header)
        if _revision(os.fstat(stream.fileno())) != header.revision:
            raise ValueError("Checkpoint changed during inspection. Retry the check.")
    return {
        "capability": capability(header.metadata),
        "unpruned_adaln": is_unpruned_adaln(header.tensors),
        "uses_quantization_metadata": uses_quant_metadata,
        "revision": header.revision,
        "findings": findings,
        "repairable": len(replacements),
        "blocked": sum(item["status"] == "blocked" for item in findings),
    }


def _copy_exact(source, target, size):
    remaining = size
    while remaining:
        block = source.read(min(8 * 1024 * 1024, remaining))
        if not block:
            raise ValueError("Checkpoint changed or was truncated while copying.")
        target.write(block)
        remaining -= len(block)


def _write(source, target, header, replacements):
    offset = 0
    entries = sorted(header.tensors.items(), key=lambda item: tuple(item[1]["data_offsets"]))
    output = {"__metadata__": header.metadata} if header.metadata else {}
    for name, tensor in entries:
        start, end = tensor["data_offsets"]
        replacement = replacements.get(name)
        size = len(replacement) if replacement is not None else end - start
        output[name] = {**tensor, "data_offsets": [offset, offset + size]}
        if replacement is not None:
            output[name]["shape"] = [size]
        offset += size
    payload = json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 8)
    if len(payload) > _HEADER_LIMIT:
        raise ValueError("Repaired safetensors header exceeds the format limit.")
    target.write(struct.pack("<Q", len(payload)))
    target.write(payload)
    # Merge adjacent untouched tensors into one stream copy.
    source.seek(header.payload_start)
    copied_until = 0
    for name, tensor in entries:
        if name not in replacements:
            continue
        start, end = tensor["data_offsets"]
        _copy_exact(source, target, start - copied_until)
        target.write(replacements[name])
        source.seek(header.payload_start + end)
        copied_until = end
    _copy_exact(source, target, os.fstat(source.fileno()).st_size - header.payload_start - copied_until)


def repair(path, expected_revision, *, overwrite=False):
    if not _REPAIR_LOCK.acquire(blocking=False):
        raise ValueError("Another checkpoint repair is running. Retry when it finishes.")
    try:
        return _repair(Path(path), expected_revision, overwrite)
    finally:
        _REPAIR_LOCK.release()


def _repair(selection, expected_revision, overwrite):
    original = selection.resolve()
    destination = original if overwrite else selection.with_name(selection.stem + ".tela-fixed.safetensors")
    if not overwrite and os.path.lexists(destination):
        raise ValueError("A repaired copy already exists. Select it or move it before making another copy.")
    temporary = None
    try:
        with original.open("rb") as source:
            header = read_header(source)
            if header.revision != expected_revision:
                raise ValueError("Checkpoint changed. Inspect it again before repairing.")
            findings, replacements, _uses_quant_metadata = _scan(source, header)
            if not replacements:
                raise ValueError("No automatically repairable quantization markers were found.")
            if shutil.disk_usage(destination.parent).free < os.fstat(source.fileno()).st_size:
                raise ValueError("Insufficient disk space for an atomic checkpoint repair.")
            with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, prefix=".tela-quant-", delete=False) as target:
                temporary = Path(target.name)
                _write(source, target, header, replacements)
                target.flush()
                os.fsync(target.fileno())
            if _revision(os.fstat(source.fileno())) != header.revision:
                raise ValueError("Checkpoint changed while repairing. The repair was discarded.")
        shutil.copymode(original, temporary)
        from safetensors import SafetensorError, safe_open

        try:
            with safe_open(str(temporary), framework="np") as checked:
                if ((checked.metadata() or {}) != header.metadata
                        or set(checked.keys()) != set(header.tensors)):
                    raise ValueError("Repaired checkpoint failed safetensors validation.")
                for name in replacements:
                    if checked.get_tensor(name).tobytes() != CANONICAL_QUANT:
                        raise ValueError(f"Repaired marker failed validation: {name}")
        except SafetensorError as error:
            raise ValueError(f"Repaired checkpoint failed safetensors validation: {error}") from error
        if _revision(original.stat()) != expected_revision or selection.resolve() != original:
            raise ValueError("Checkpoint changed while repairing. Inspect it again.")
        if overwrite:
            os.replace(temporary, destination)
        elif os.name == "nt":
            os.rename(temporary, destination)
        else:
            os.link(temporary, destination)
        return {"file": destination.name, "repaired": len(replacements),
                "blocked": sum(item["status"] == "blocked" for item in findings)}
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
