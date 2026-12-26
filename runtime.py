"""Locate, verify and install the unmodified official Tela runtime."""

import ctypes
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import http.client
import time
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from threading import Event, Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile


VERSION = "0.6.1"
ABI = 5
MIN_VERSION = (0, 5, 5)
MAX_VERSION_EXCLUSIVE = (0, 7, 0)
MIN_PATCH = 5
ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "native_worker.py"
INSTALL_DIR = ROOT / ".runtime"
CONFIG_PATH = INSTALL_DIR / "config.json"
RELEASES = {
    "linux": ("tela-linux-x86_64-cu128.tar.gz", "265fb60569fff1948731a032e005fd6744498f740cf517f0d237d2cab4b0be03"),
    "win32": ("tela-windows-x86_64-cu128.zip", "03174e30bbf4fbf157ab88ae984ef118a860dedfffa8f027107a8287f8ef5776"),
}
RELEASES_CU134 = {
    "linux": ("tela-linux-x86_64-cu134.tar.gz", "f98abb5fc3c8865473b71198e2b5e3337b21c600a2b50ee260498bc363d81b42"),
    "win32": ("tela-windows-x86_64-cu134.zip", "eaf963b01386ad2d49f3e07035a7bedd369d617e4195a7fb362415fee385b076"),
}
VALID_CUDA_VARIANTS = ("cu128", "cu134")
_DOWNLOAD_LOCK = Lock()
_DOWNLOAD_CONTROL_LOCK = Lock()
_pause_event = Event()
_cancel_event = Event()
_active_response = None
_status = {"phase": "idle"}


class RuntimeMissing(RuntimeError):
    pass


class DownloadPaused(RuntimeError):
    pass


class DownloadCancelled(RuntimeError):
    pass


@dataclass(frozen=True)
class Runtime:
    executable: Path
    library: Path
    root: Path
    version: str

    def env(self):
        env = {**os.environ, "NO_COLOR": "1", "PYTHONUTF8": "1"}
        name = "PATH" if sys.platform == "win32" else "LD_LIBRARY_PATH"
        env[name] = os.pathsep.join(part for part in (str(self.library.parent), env.get(name)) if part)
        return env


def _exe_name():
    return "tela.exe" if sys.platform == "win32" else "tela"


def _platform():
    if sys.platform not in RELEASES or platform.machine().lower() not in ("amd64", "x86_64", "x64"):
        raise RuntimeError("Official Tela auto-install requires Windows or Linux x86_64 with an NVIDIA CUDA GPU.")


def _normalize_variant(variant, *, label="CUDA variant"):
    if variant is None:
        return None
    cleaned = str(variant).strip().lower()
    if not cleaned or cleaned == "auto":
        return None
    if cleaned not in VALID_CUDA_VARIANTS:
        raise ValueError(f"Invalid {label} value. Choose cu128 or cu134.")
    return cleaned


def _nvidia_smi_candidates():
    candidates = ["nvidia-smi"]
    seen = set()
    resolved = shutil.which("nvidia-smi")
    if resolved:
        seen.add(os.path.normcase(os.path.abspath(resolved)))
    if sys.platform == "win32":
        system_root = os.environ.get("SystemRoot") or r"C:\Windows"
        program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
        extras = (
            os.path.join(system_root, "System32", "nvidia-smi.exe"),
            os.path.join(program_files, "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe"),
        )
    else:
        extras = (
            "/usr/bin/nvidia-smi",
            "/usr/local/bin/nvidia-smi",
            "/usr/lib/wsl/lib/nvidia-smi",
            "/run/opengl-driver/bin/nvidia-smi",
        )
    for path in extras:
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen and os.path.isfile(path):
            seen.add(key)
            candidates.append(path)
    return candidates


def _decode_cuda_version(raw):
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1000:
        return raw // 1000, (raw % 1000) // 10
    return None


def _probe_nvidia_smi():
    info = {"driver_version": None, "driver_cuda": None, "driver_cuda_major": None, "driver_cuda_minor": None, "detail": ""}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    last_error = ""
    for binary in _nvidia_smi_candidates():
        try:
            result = subprocess.run(
                [binary], capture_output=True, encoding="utf-8", errors="replace",
                stdin=subprocess.DEVNULL, timeout=8, creationflags=flags,
            )
        except FileNotFoundError:
            last_error = last_error or "nvidia-smi not found"
            continue
        except PermissionError:
            last_error = "nvidia-smi permission denied"
            continue
        except subprocess.TimeoutExpired:
            last_error = "nvidia-smi timed out"
            continue
        except OSError as error:
            last_error = f"nvidia-smi error ({error.strerror or error})"
            continue
        if result.returncode != 0:
            last_error = f"nvidia-smi exited {result.returncode}"
            continue
        drv = re.search(r"Driver Version:\s*([0-9.]+)", result.stdout)
        if drv:
            info["driver_version"] = drv[1]
        match = re.search(r"CUDA (?:UMD )?Version:\s*(\d+)\.(\d+)", result.stdout)
        if match:
            major, minor = int(match[1]), int(match[2])
            info["driver_cuda"] = f"{major}.{minor}"
            info["driver_cuda_major"] = major
            info["driver_cuda_minor"] = minor
            info["detail"] = ""
            return info
        last_error = "driver CUDA version not reported"
    info["detail"] = last_error or "nvidia-smi unavailable"
    return info


def _probe_cuda_driver():
    libraries = ()
    loader = ctypes.CDLL
    if sys.platform == "win32":
        loader = getattr(ctypes, "WinDLL", ctypes.CDLL) if os.name == "nt" else ctypes.CDLL
        system_root = os.environ.get("SystemRoot") or r"C:\Windows"
        sys_dll = os.path.join(system_root, "System32", "nvcuda.dll")
        libraries = ("nvcuda.dll", sys_dll) if os.path.isfile(sys_dll) else ("nvcuda.dll",)
    elif sys.platform == "linux":
        libraries = (
            "libcuda.so.1",
            "libcuda.so",
            "/usr/lib/x86_64-linux-gnu/libcuda.so.1",
            "/usr/lib64/libcuda.so.1",
            "/usr/lib/wsl/lib/libcuda.so.1",
            "/usr/local/nvidia/lib64/libcuda.so.1",
            "/run/opengl-driver/lib/libcuda.so.1",
        )
    for name in libraries:
        try:
            lib = loader(name)
            cu_driver_get_version = lib.cuDriverGetVersion
            cu_driver_get_version.argtypes = [ctypes.POINTER(ctypes.c_int)]
            cu_driver_get_version.restype = ctypes.c_int
            version = ctypes.c_int(0)
            if cu_driver_get_version(ctypes.byref(version)) == 0:
                decoded = _decode_cuda_version(version.value)
                if decoded is not None:
                    return decoded
        except (OSError, AttributeError, TypeError, ValueError):
            continue
    torch_mod = sys.modules.get("torch")
    getter = getattr(getattr(torch_mod, "_C", None), "_cuda_getDriverVersion", None)
    if callable(getter):
        try:
            decoded = _decode_cuda_version(getter())
            if decoded is not None:
                return decoded
        except (RuntimeError, OSError, AttributeError, TypeError, ValueError):
            pass
    return None


def _probe_linux_driver_version():
    if sys.platform != "linux":
        return None
    try:
        text = Path("/proc/driver/nvidia/version").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"Kernel Module\s+([0-9.]+)", text)
    return match[1] if match else None


def _probe_host_cuda():
    info = _probe_nvidia_smi()
    if info["driver_cuda_major"] is not None:
        info["source"] = "nvidia-smi"
        info["detail"] = ""
        return info
    driver_pair = _probe_cuda_driver()
    if driver_pair is not None:
        major, minor = driver_pair
        info["driver_cuda"] = f"{major}.{minor}"
        info["driver_cuda_major"] = major
        info["driver_cuda_minor"] = minor
        if not info["driver_version"]:
            info["driver_version"] = _probe_linux_driver_version()
        info["source"] = "cuda-driver"
        info["detail"] = ""
        return info
    reason = info.get("detail") or "nvidia-smi unavailable"
    info["source"] = "fallback"
    info["detail"] = reason if "CUDA" in reason else f"{reason}; no CUDA driver"
    return info


def _cuda_variant(variant=None):
    env_raw = os.environ.get("TELA_CUDA", "").strip().lower()
    override = _normalize_variant(env_raw, label="TELA_CUDA") if env_raw else None
    requested = _normalize_variant(variant)
    if override:
        if requested and requested != override:
            raise ValueError(f"CUDA variant is locked to {override} by TELA_CUDA.")
        return override
    if requested:
        return requested
    probe = _probe_host_cuda()
    if probe["driver_cuda_major"] is not None and probe["driver_cuda_major"] >= 13:
        return "cu134"
    return "cu128"


def cuda_info(variant=None):
    env_raw = os.environ.get("TELA_CUDA", "").strip().lower()
    override = _normalize_variant(env_raw, label="TELA_CUDA") if env_raw else None
    requested = _normalize_variant(variant)
    if override and requested and requested != override:
        raise ValueError(f"CUDA variant is locked to {override} by TELA_CUDA.")
    probe = _probe_host_cuda()
    major, minor = probe["driver_cuda_major"], probe["driver_cuda_minor"]
    detected = "cu134" if major is not None and major >= 13 else "cu128"
    if override:
        selected, source = override, "env"
    elif requested:
        selected, source = requested, "override"
    elif major is not None:
        selected, source = detected, probe["source"]
    else:
        selected, source = "cu128", "fallback"
    warning = ""
    if major is not None:
        pair = (major, minor or 0)
        if selected == "cu134" and pair < (13, 4):
            warning = f"Host driver reports CUDA {probe['driver_cuda']} (< 13.4). Switch to cu128 if CUDA fails to initialize."
        elif selected == "cu128" and pair < (12, 8):
            warning = f"Host driver reports CUDA {probe['driver_cuda']} (< 12.8). Update your NVIDIA driver if initialization fails."
    return {
        "variant": selected,
        "detected_variant": detected,
        "source": source,
        "locked": bool(override),
        "driver_cuda": probe["driver_cuda"],
        "driver_version": probe["driver_version"],
        "supported": list(VALID_CUDA_VARIANTS),
        "warning": warning,
        "detail": probe["detail"] if source == "fallback" else "",
    }


def _release_asset(platform_name=None, variant=None):
    plat = sys.platform if platform_name is None else platform_name
    selected = _cuda_variant(variant)
    table = RELEASES_CU134 if selected == "cu134" else RELEASES
    return table[plat]


def _accepted_checksums(platform_name=None):
    plat = sys.platform if platform_name is None else platform_name
    checksums = {RELEASES[plat][1]}
    if plat in RELEASES_CU134:
        checksums.add(RELEASES_CU134[plat][1])
    return checksums


# Pinned GitHub asset digests keep historical releases available during API outages.
_PINNED = json.loads((ROOT / "engine_checksums.json").read_text(encoding="utf-8"))
_PINNED[VERSION] = dict([*RELEASES.values(), *RELEASES_CU134.values()])
_catalog_lock = Lock()
_catalog = (0, None, {}, "")


def _catalogue(refresh=False):
    global _catalog
    with _catalog_lock:
        expires, latest, assets, warning = _catalog
        if refresh or time.monotonic() >= expires:
            try:
                url = "https://api.github.com/repos/sfumato-ai/tela/releases?per_page=100"
                with urlopen(Request(url, headers={"User-Agent": "ComfyUI-Tela"}), timeout=8) as response:
                    releases = json.load(response)
                stable = {}
                for release in releases:
                    tag = release["tag_name"]
                    if (release.get("draft") or release.get("prerelease")
                            or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)):
                        continue
                    stable[tag[1:]] = {
                        item["name"]: item["digest"][7:] for item in release["assets"]
                        if re.fullmatch(r"sha256:[0-9a-f]{64}", item.get("digest") or "")
                    }
                if not stable:
                    raise ValueError("No stable releases returned")
                latest = max(stable, key=lambda v: tuple(map(int, v.split("."))))
                assets, warning = stable, ""
            except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException) as error:
                warning = f"GitHub check failed ({error}). Showing saved releases."
            _catalog = (time.monotonic() + (60 if warning else 600), latest, assets, warning)
        return latest, {**assets, **_PINNED}, warning


def has_catalog():
    return _catalog[0] > 0


def installed_versions():
    return [folder.name[1:] for folder in INSTALL_DIR.glob("v*")
            if supported_version(folder.name[1:]) is not None and (folder / "bin" / _exe_name()).is_file()]


def installed_variants():
    try:
        if CONFIG_PATH.is_file():
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            raw = data.get("variants") if isinstance(data, dict) else None
            if isinstance(raw, dict):
                return {str(k): str(v) for k, v in raw.items() if v in VALID_CUDA_VARIANTS}
    except (OSError, ValueError):
        pass
    return {}


def engine_versions(refresh=False, variant=None):
    latest, releases, warning = _catalogue(refresh)
    _platform()
    cuda = cuda_info(variant)
    asset, _ = _release_asset(variant=cuda["variant"])
    available = [v for v, files in releases.items() if supported_version(v) is not None and asset in files]
    return {"latest": latest, "warning": warning, "available": sorted(available, key=supported_version, reverse=True),
            "asset": asset, "cuda": cuda}


def _variant_from_asset(name):
    for variant in VALID_CUDA_VARIANTS:
        if f"-{variant}." in name:
            return variant
    return None


def select_version(version, device, variant=None):
    _platform()
    if not isinstance(version, str) or supported_version(version) is None:
        raise ValueError("Unsupported Tela version.")
    if os.environ.get("TELA_EXECUTABLE"):
        raise RuntimeError("Unset TELA_EXECUTABLE on the server to switch versions.")
    requested = _normalize_variant(variant)
    resolved_variant = _cuda_variant(requested)
    with _DOWNLOAD_LOCK:
        executable = INSTALL_DIR / f"v{version}" / "bin" / _exe_name()
        recorded = installed_variants().get(version)
        needs_variant_switch = bool(requested and recorded and recorded != requested)
        if executable.is_file() and not needs_variant_switch:
            engine = _check(executable)
            if engine.version != version:
                raise RuntimeError("Installed executable reports the wrong version.")
            doctor(engine, device)
            _save_selection(engine, variant=recorded)
        else:
            if os.environ.get("TELA_AUTO_DOWNLOAD") == "0":
                raise RuntimeError("Downloads disabled by TELA_AUTO_DOWNLOAD=0.")
            asset, _ = _release_asset(variant=resolved_variant)
            releases = _PINNED if version in _PINNED else _catalogue()[1]
            checksum = releases.get(version, {}).get(asset)
            if not checksum:
                raise ValueError("No verified release for this platform. Refresh versions.")
            engine, _ = _install(device, lambda event: None, version, (asset, checksum), variant=resolved_variant)
            _save_selection(engine, variant=resolved_variant)


def _save_selection(engine, *, variant=None):
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("Invalid Tela config.json")
    config["executable"] = str(engine.executable)
    if variant in VALID_CUDA_VARIANTS:
        variants = config.get("variants")
        if not isinstance(variants, dict):
            variants = {}
        variants[engine.version] = variant
        config["variants"] = variants
    with tempfile.TemporaryDirectory(dir=INSTALL_DIR) as temp:
        pending = Path(temp) / "config.json"
        pending.write_text(json.dumps(config, indent=2), encoding="utf-8")
        pending.replace(CONFIG_PATH)


def update_available(version):
    current = supported_version(version)
    target = supported_version(VERSION)
    if current is None or target is None or current >= target:
        return False
    return not os.environ.get("TELA_EXECUTABLE") and not get_custom_executable()


def _run(runtime, command, timeout=30):
    try:
        return subprocess.run(
            [str(arg) for arg in command], cwd=runtime.root, env=runtime.env(), capture_output=True,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"Tela probe failed: {error}") from error


def _root(executable):
    adjacent = executable.parent
    return adjacent if (adjacent / "assets").is_dir() or adjacent.name.lower() != "bin" else adjacent.parent


def _signature(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


def parse_version(version):
    if not isinstance(version, str):
        return None
    match = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def supported_version(version):
    parsed = parse_version(version)
    if parsed is not None and MIN_VERSION <= parsed < MAX_VERSION_EXCLUSIVE:
        return parsed
    return None


def version_at_least(version, minimum):
    parsed = supported_version(version) if isinstance(version, str) else version
    return parsed is not None and parsed >= minimum


@lru_cache(maxsize=12)
def _validate(executable, library, _executable_sig, _library_sig, _search_path):
    candidate = Runtime(executable, library, _root(executable), "")
    result = _run(candidate, (executable, "--version"))
    identity = re.fullmatch(r"sfumato tela ([\w.\-]+) \(abi v(\d+)\)", result.stdout.strip())
    if result.returncode or not identity:
        raise RuntimeError("The executable did not report a valid Tela version.")
    version, abi = identity.groups()
    if supported_version(version) is None or int(abi) != ABI:
        min_ver = ".".join(map(str, MIN_VERSION))
        max_ver = ".".join(map(str, MAX_VERSION_EXCLUSIVE))
        raise RuntimeError(
            f"Found Tela {version} (ABI {abi}); use a stable Tela version >={min_ver}, <{max_ver} with ABI {ABI}."
        )
    token_dir = candidate.root / "assets" / "qwen2-tokenizer"
    if not all((token_dir / name).is_file() for name in ("vocab.json", "merges.txt")):
        raise RuntimeError("Tela's bundled Qwen tokenizer is missing.")
    native = _run(candidate, (sys.executable, WORKER, "--verify", library))
    if native.returncode or native.stdout.strip() != str(ABI):
        detail = native.stderr.strip().splitlines()
        raise RuntimeError("Tela native ABI probe failed" + (f": {detail[-1]}" if detail else "."))
    return Runtime(executable, library, candidate.root, version)


def _check(executable):
    executable = Path(executable).expanduser().resolve()
    if not executable.is_file():
        raise RuntimeMissing(f"Tela executable not found: {executable}")
    root = _root(executable)
    libraries = (executable.with_name("tela.dll"), executable.with_name("h3.dll")) if sys.platform == "win32" else (
        root / "lib" / "libtela.so", executable.with_name("libtela.so"),
        root / "lib" / "libh3.so", executable.with_name("libh3.so"),
    )
    library = next((path for path in libraries if path.is_file()), None)
    if library is None:
        raise RuntimeMissing(f"Tela shared library not found next to {executable}.")
    return _validate(executable, library, _signature(executable), _signature(library),
                     os.environ.get("LD_LIBRARY_PATH", "") + os.environ.get("PATH", ""))


def _is_archive(path):
    name = path.name.lower()
    return name.endswith(".zip") or name.endswith(".tar.gz") or name.endswith(".tgz")


def _resolve_executable(raw_path):
    cleaned = str(raw_path).strip().strip('"').strip("'")
    path = Path(cleaned).expanduser()
    if path.is_dir():
        for candidate in (path / "bin" / _exe_name(), path / _exe_name()):
            if candidate.is_file():
                return candidate.resolve()
        raise RuntimeMissing(f"No {_exe_name()} found inside directory: {path}")
    return path.resolve()


def get_custom_executable():
    if override := os.environ.get("TELA_EXECUTABLE"):
        return override
    try:
        if CONFIG_PATH.is_file():
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            value = data.get("executable") if isinstance(data, dict) else None
            return str(value) if isinstance(value, str) else ""
    except (OSError, ValueError):
        pass
    return ""


def _archive_identity(archive):
    with archive.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    for variant, table in (("cu128", RELEASES), ("cu134", RELEASES_CU134)):
        if sys.platform in table and table[sys.platform][1] == checksum:
            return VERSION, variant
    if checksum in _accepted_checksums():
        return VERSION, None
    names = {table[sys.platform][0] for table in (RELEASES, RELEASES_CU134) if sys.platform in table}
    # Use the same verified release metadata as the version picker, even offline.
    for version, files in {**_catalog[2], **_PINNED}.items():
        if supported_version(version) is None:
            continue
        for name in names:
            if files.get(name) == checksum:
                return version, _variant_from_asset(name)
    raise ValueError("Select an unmodified official Tela archive for this platform. Refresh Versions for new releases.")


def _archive_version(archive):
    return _archive_identity(archive)[0]


def install_archive(archive_path, device=None, *, uploaded=False):
    archive = Path(archive_path).expanduser().resolve()
    if not archive.is_file():
        raise RuntimeMissing(f"Tela archive not found: {archive}")
    _platform()
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    with _DOWNLOAD_LOCK, tempfile.TemporaryDirectory(prefix=".install-", dir=INSTALL_DIR) as temp:
        staging = Path(temp)
        # Verify and extract the same private copy if the original can change.
        if device is not None and not uploaded:
            archive = shutil.copyfile(archive, staging / archive.name)
        version, variant = _archive_identity(archive)
        checked = _check(_unpack_archive(archive, staging))
        if device is not None:
            doctor(checked, device)
        engine = _activate(checked, staging, version)
        if device is not None:
            _save_selection(engine, variant=variant)
        return engine


def load_local(raw_path, device):
    _platform()
    if os.environ.get("TELA_EXECUTABLE"):
        raise RuntimeError("Unset TELA_EXECUTABLE on the server to switch versions.")
    if not isinstance(raw_path, str):
        raise ValueError("Enter a local Tela path.")
    path = Path(raw_path.strip().strip('"').strip("'")).expanduser()
    if not path.is_absolute() or path.as_posix().startswith("//"):
        raise ValueError("Enter an absolute local path on the ComfyUI server.")
    if _is_archive(path):
        return install_archive(path, device)
    executable = _resolve_executable(path)
    if executable.name.lower() != _exe_name():
        raise ValueError(f"Select {_exe_name()}, its installation folder or an official archive.")
    with _DOWNLOAD_LOCK:
        engine = _check(executable)
        doctor(engine, device)
        _save_selection(engine)
        return engine


def choose_local():
    _platform()
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as error:
        raise RuntimeError("File dialog unavailable. Paste the local engine path instead.") from error
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
            return filedialog.askopenfilename(
                parent=root, title="Select a trusted Tela engine or official archive",
                filetypes=[("Tela", ("*.exe" if sys.platform == "win32" else "tela", "*.zip", "*.tar.gz", "*.tgz")),
                           ("All files", "*")],
            )
        finally:
            root.destroy()
    except tk.TclError as error:
        raise RuntimeError("File dialog unavailable. Paste the local engine path instead.") from error


def _unpack_archive(archive, staging):
    unpacked = staging / "unpacked"
    unpacked.mkdir()
    _extract(archive, unpacked)
    exe = _exe_name()
    apps = [file for file in unpacked.rglob(exe) if file.is_file() and file.parent.name == "bin"]
    if len(apps) != 1:
        raise RuntimeError(f"The official Tela archive must contain a unique bin/{exe}.")
    return apps[0]


def _activate(checked, staging, version=VERSION):
    if checked.version != version:
        raise RuntimeError("The verified archive reports the wrong version.")
    destination = INSTALL_DIR / f"v{version}"
    relative = checked.executable.relative_to(checked.root)
    old = staging / "previous"
    if destination.exists():
        destination.rename(old)
    moved = False
    try:
        checked.root.rename(destination)
        moved = True
        return _check(destination / relative)
    except (OSError, RuntimeError):
        if moved:
            destination.rename(checked.root)
        if old.exists():
            old.rename(destination)
        raise


def discover():
    _platform()
    explicit = os.environ.get("TELA_EXECUTABLE")
    if explicit:
        try:
            return _check(_resolve_executable(explicit))
        except (OSError, RuntimeError) as error:
            raise RuntimeError(f"TELA_EXECUTABLE is set: {error}") from error
    failures = []
    custom = get_custom_executable()
    if custom:
        try:
            return _check(_resolve_executable(custom))
        except (OSError, RuntimeError) as error:
            failures.append(f"Custom engine path is invalid ({custom}): {error}")
    candidates = [INSTALL_DIR / f"v{version}" / "bin" / _exe_name()
                  for version in sorted(installed_versions(), key=supported_version, reverse=True)]
    on_path = shutil.which(_exe_name())
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if candidate.is_file():
            try:
                return _check(candidate)
            except (OSError, RuntimeError) as error:
                failures.append(str(error))
    raise RuntimeMissing(failures[0] if failures else "No compatible Tela engine was found.")


def doctor(runtime, device):
    report = _run(runtime, (runtime.executable, "doctor", "--json", "--device", device))
    try:
        # doctor may exit nonzero for unrelated optional CLI tools or models.
        data = json.loads(report.stdout)
        gpu, host = data["gpu"], data["host"]
        build = data.get("build") if isinstance(data.get("build"), dict) else {}
        if data["abi_version"] != ABI or not gpu["ok"]:
            detail = gpu.get("kernel_image_error") or ""
            suffix = f" ({detail})" if detail else ""
            raise RuntimeError(f"Tela could not initialize CUDA device {device}{suffix}. Check the NVIDIA driver and device visibility.")
        kernel_ok = gpu.get("kernel_image_ok", True)
        kernel_error = str(gpu.get("kernel_image_error") or "")
        archs = str(build.get("cuda_architectures") or "")
        if kernel_ok is False:
            cc = gpu.get("cc")
            arch_hint = f" (built for [{archs}])" if archs else ""
            cc_hint = f" on sm_{cc}" if cc else ""
            err_hint = f": {kernel_error}" if kernel_error else ""
            raise RuntimeError(
                f"Tela CUDA kernel image is incompatible with device {device}{cc_hint}{arch_hint}{err_hint}. "
                "Switch CUDA variant (cu128/cu134) or use a matching build."
            )
        vram, ram = int(gpu["vram_free_mb"]), int(host["ram_avail_mb"])
        ram_total = int(host.get("ram_total_mb") or 0)
        total = int(gpu.get("vram_total_mb", vram))
        if vram <= 0 or ram <= 0:
            raise RuntimeError("Tela did not report available CUDA VRAM and system RAM.")
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Tela did not return a valid JSON CUDA/RAM diagnostic.") from error
    return {"version": runtime.version, "abi": ABI, "gpu": gpu.get("name", "NVIDIA CUDA"),
            "device": device, "vram_mib": vram, "vram_total_mib": total, "ram_mib": ram,
            "ram_total_mib": ram_total,
            "executable": str(runtime.executable), "custom_path": get_custom_executable(),
            "install_dir": str(INSTALL_DIR), "target_version": VERSION,
            "update_available": update_available(runtime.version),
            "kernel_image_ok": bool(kernel_ok), "kernel_image_error": kernel_error,
            "cuda_architectures": archs, "gpu_support": str(gpu.get("support") or ""),
            "has_image_tools": all(data.get("media", {}).get(tool) for tool in ("ffmpeg", "ffprobe"))}


def _downloads_dir():
    return INSTALL_DIR / ".downloads"


def _partial_paths(version, asset):
    directory = _downloads_dir()
    stem = f"{version}-{asset}"
    return directory / f"{stem}.part", directory / f"{stem}.json"


def _read_part_meta(meta_path):
    if not meta_path or not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_part_meta(meta_path, payload):
    if not meta_path:
        return
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = meta_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(meta_path)


def _clear_partial(part_path, meta_path):
    if part_path:
        part_path.unlink(missing_ok=True)
    if meta_path:
        meta_path.unlink(missing_ok=True)
        meta_path.with_suffix(".json.tmp").unlink(missing_ok=True)
    directory = _downloads_dir()
    if directory.is_dir():
        try:
            directory.rmdir()
        except OSError:
            pass


def pending_download(version=None, asset=None):
    directory = _downloads_dir()
    if not directory.is_dir():
        return None
    candidates = []
    for part in directory.glob("*.part"):
        if not part.is_file():
            continue
        try:
            stat = part.stat()
        except OSError:
            continue
        if stat.st_size <= 0:
            continue
        meta = _read_part_meta(part.with_suffix(".json"))
        if not meta:
            continue
        item_version = meta.get("version")
        item_asset = meta.get("asset")
        if not isinstance(item_version, str) or not isinstance(item_asset, str):
            continue
        if version and item_version != version:
            continue
        if asset and item_asset != asset:
            continue
        candidates.append((stat.st_mtime_ns, {
            "version": item_version,
            "asset": item_asset,
            "variant": meta.get("variant") or _variant_from_asset(item_asset) or "",
            "bytes": stat.st_size,
            "total": int(meta.get("total") or 0),
        }))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def install_status():
    return _status.copy()


def set_upload_status(phase, **data):
    global _status
    _status = {"phase": phase, **data}


def _publish(report, phase, **data):
    global _status
    _status = {"phase": phase, **data}
    report(_status.copy())


def _close_active_response():
    response = _active_response
    if response is not None:
        try:
            response.close()
        except Exception:
            pass


def pause_download():
    with _DOWNLOAD_CONTROL_LOCK:
        phase = _status.get("phase")
        if phase == "paused":
            return _status.copy()
        if phase != "download":
            raise RuntimeError("No active engine download to pause.")
        _pause_event.set()
        snapshot = {**_status, "pausing": True}
        _close_active_response()
        return snapshot


def cancel_download(version=None, asset=None):
    global _status
    with _DOWNLOAD_CONTROL_LOCK:
        if _status.get("phase") == "download":
            _cancel_event.set()
            _close_active_response()
            return {"phase": "cancelling"}
        cleared = 0
        directory = _downloads_dir()
        if directory.is_dir():
            for part in list(directory.glob("*.part")):
                meta_path = part.with_suffix(".json")
                meta = _read_part_meta(meta_path) or {}
                if version and meta.get("version") != version:
                    continue
                if asset and meta.get("asset") != asset:
                    continue
                _clear_partial(part, meta_path)
                cleared += 1
        if _status.get("phase") == "paused" and pending_download() is None:
            _status = {"phase": "idle"}
        return {"phase": "idle", "cleared": cleared}


def _check_download_control(archive, meta_path):
    if _cancel_event.is_set():
        _clear_partial(archive, meta_path)
        raise DownloadCancelled("Tela download cancelled.")
    if _pause_event.is_set():
        raise DownloadPaused("Tela download paused.")


def _response_status(response):
    status = getattr(response, "status", None)
    if status is not None:
        return int(status)
    getcode = getattr(response, "getcode", None)
    if callable(getcode):
        code = getcode()
        if code is not None:
            return int(code)
    return 200


def _parse_content_range(header):
    if not header:
        return None
    match = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", header.strip(), re.I)
    if not match:
        return None
    start, end = int(match[1]), int(match[2])
    total = None if match[3] == "*" else int(match[3])
    return start, end, total


def _download(archive, asset, checksum, report, version=VERSION, *, meta_path=None, variant=None, reset_controls=True):
    global _active_response
    if reset_controls:
        with _DOWNLOAD_CONTROL_LOCK:
            _pause_event.clear()
            _cancel_event.clear()
    url = f"https://github.com/sfumato-ai/tela/releases/download/v{version}/{asset}"
    offset = archive.stat().st_size if archive.is_file() else 0
    meta = _read_part_meta(meta_path)
    if offset > 0 and meta:
        expected_total = int(meta.get("total") or 0)
        if (meta.get("checksum") and meta["checksum"] != checksum) or (expected_total > 0 and offset > expected_total):
            _clear_partial(archive, meta_path)
            offset, meta = 0, None
        elif expected_total > 0 and offset == expected_total:
            with archive.open("rb") as existing:
                if hashlib.file_digest(existing, "sha256").hexdigest() == checksum:
                    return
            _clear_partial(archive, meta_path)
            offset, meta = 0, None
    extra = {"asset": asset, "variant": variant or _variant_from_asset(asset) or ""}

    digest = None
    for attempt in range(2):
        _check_download_control(archive, meta_path)
        headers = {"User-Agent": "ComfyUI-Tela"}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
            validator = (meta or {}).get("etag") or (meta or {}).get("last_modified")
            if validator:
                headers["If-Range"] = validator
        try:
            source = urlopen(Request(url, headers=headers), timeout=35)
        except HTTPError as error:
            if error.code == 416 and offset > 0 and attempt == 0:
                _clear_partial(archive, meta_path)
                offset, meta = 0, None
                continue
            raise
        except (OSError, ValueError, http.client.HTTPException):
            _check_download_control(archive, meta_path)
            raise

        restart = False
        with _DOWNLOAD_CONTROL_LOCK:
            _active_response = source
        try:
            with source:
                status = _response_status(source)
                content_length = int(source.headers.get("Content-Length", "0") or 0)
                if offset > 0 and status == 206:
                    parsed = _parse_content_range(source.headers.get("Content-Range"))
                    if parsed is not None:
                        start, _end, range_total = parsed
                        if start != offset:
                            if attempt == 0:
                                _clear_partial(archive, meta_path)
                                offset, meta = 0, None
                                restart = True
                            else:
                                raise RuntimeError("Server returned an unexpected byte range. Retry the download.")
                        total = range_total if range_total is not None else (offset + content_length if content_length else int((meta or {}).get("total") or 0))
                    else:
                        total = offset + content_length if content_length else int((meta or {}).get("total") or 0)
                    mode = "ab"
                    digest = None
                else:
                    offset = 0
                    total = content_length
                    mode = "wb"
                    digest = hashlib.sha256()
                if not restart:
                    if meta_path:
                        _write_part_meta(meta_path, {
                            "version": version,
                            "asset": asset,
                            "variant": extra["variant"],
                            "total": total,
                            "checksum": checksum,
                            "etag": source.headers.get("ETag") or (meta or {}).get("etag") or "",
                            "last_modified": source.headers.get("Last-Modified") or (meta or {}).get("last_modified") or "",
                        })
                    current = offset
                    session_bytes = 0
                    started = time.monotonic()
                    with archive.open(mode) as output:
                        while True:
                            _check_download_control(archive, meta_path)
                            try:
                                block = source.read(1024 * 1024)
                            except (OSError, ValueError, http.client.HTTPException):
                                _check_download_control(archive, meta_path)
                                raise
                            if not block:
                                _check_download_control(archive, meta_path)
                                break
                            output.write(block)
                            if digest is not None:
                                digest.update(block)
                            current += len(block)
                            session_bytes += len(block)
                            elapsed = time.monotonic() - started
                            speed_bps = int(session_bytes / elapsed) if elapsed > 0.05 else 0
                            _publish(report, "download", bytes=current, total=total, version=version, speed_bps=speed_bps, **extra)
                    if total > 0 and current < total:
                        _check_download_control(archive, meta_path)
                        raise RuntimeError("Download interrupted before completion. Click Resume to continue.")
        finally:
            with _DOWNLOAD_CONTROL_LOCK:
                if _active_response is source:
                    _active_response = None
        if not restart:
            break

    if digest is not None:
        actual = digest.hexdigest()
    else:
        with archive.open("rb") as completed:
            actual = hashlib.file_digest(completed, "sha256").hexdigest()
    if actual != checksum:
        _clear_partial(archive, meta_path)
        raise RuntimeError("Official Tela archive failed SHA-256 verification. Retry the download.")


def _extract(archive, dest):
    lower_name = archive.name.lower()
    if not (lower_name.endswith(".zip") or lower_name.endswith(".zip.part")):
        with tarfile.open(archive, "r:*") as source:
            source.extractall(dest, filter="data")
        return
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            name = member.filename.replace("\\", "/")
            path = dest / name
            if (name.startswith("/") or ":" in name or ".." in name.split("/") or
                    not path.resolve().is_relative_to(dest.resolve()) or (member.external_attr >> 16) & 0o170000 == 0o120000):
                raise RuntimeError(f"Invalid path in the Tela archive: {name}")
            if member.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(member) as data, path.open("wb") as output:
                    shutil.copyfileobj(data, output, length=1024 * 1024)


def ensure(device, report=lambda _event: None, *, upgrade=False):
    if upgrade and os.environ.get("TELA_EXECUTABLE"):
        raise RuntimeError("Cannot auto-update while TELA_EXECUTABLE is set.")
    try:
        runtime = discover()
    except RuntimeMissing:
        if os.environ.get("TELA_AUTO_DOWNLOAD", "1") == "0":
            raise RuntimeError("Tela is missing and automatic downloads are disabled. Set TELA_EXECUTABLE to an official Tela installation.")
    else:
        if not upgrade or not update_available(runtime.version):
            diagnostics = doctor(runtime, device)
            _publish(report, "ready", **diagnostics)
            return runtime, diagnostics
        if os.environ.get("TELA_AUTO_DOWNLOAD", "1") == "0":
            raise RuntimeError("Automatic downloads are disabled. Update Tela manually or unset TELA_AUTO_DOWNLOAD.")

    while not _DOWNLOAD_LOCK.acquire(timeout=0.25):
        report(install_status())
    try:
        try:
            runtime = discover()
        except RuntimeMissing:
            return _install(device, report)
        if upgrade and update_available(runtime.version):
            return _install(device, report)
        diagnostics = doctor(runtime, device)
        _publish(report, "ready", **diagnostics)
        return runtime, diagnostics
    finally:
        _DOWNLOAD_LOCK.release()


def _install(device, report, version=VERSION, release=None, variant=None):
    _platform()
    resolved_variant = _cuda_variant(variant)
    asset, checksum = release or _release_asset(variant=resolved_variant)
    resolved_variant = _variant_from_asset(asset) or resolved_variant
    part_path, meta_path = _partial_paths(version, asset)
    try:
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        part_path.parent.mkdir(parents=True, exist_ok=True)
        with _DOWNLOAD_CONTROL_LOCK:
            _pause_event.clear()
            _cancel_event.clear()
        meta = _read_part_meta(meta_path)
        initial_bytes = part_path.stat().st_size if part_path.is_file() else 0
        initial_total = int((meta or {}).get("total") or 0) if initial_bytes else 0
        _publish(report, "download", bytes=initial_bytes, total=initial_total, version=version,
                 asset=asset, variant=resolved_variant, speed_bps=0)
        _download(part_path, asset, checksum, report, version,
                  meta_path=meta_path, variant=resolved_variant, reset_controls=False)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=INSTALL_DIR) as temp:
            staging = Path(temp)
            _publish(report, "extract", version=version, asset=asset, variant=resolved_variant)
            executable = _unpack_archive(part_path, staging)
            _publish(report, "verify", version=version, asset=asset, variant=resolved_variant)
            checked = _check(executable)
            if checked.version != version:
                raise RuntimeError("Downloaded executable reports the wrong version.")
            diagnostics = doctor(checked, device)
            runtime = _activate(checked, staging, version)
        _clear_partial(part_path, meta_path)
        diagnostics["executable"] = str(runtime.executable)
        _publish(report, "ready", **diagnostics)
        return runtime, diagnostics
    except DownloadPaused:
        meta = _read_part_meta(meta_path) or {}
        saved = part_path.stat().st_size if part_path.is_file() else 0
        _publish(report, "paused", bytes=saved, total=int(meta.get("total") or 0), version=version,
                 asset=asset, variant=resolved_variant, message=f"Paused download for Tela v{version}.")
        raise
    except DownloadCancelled:
        _clear_partial(part_path, meta_path)
        _publish(report, "idle", message="Download cancelled.")
        raise
    except BaseException as error:
        # Preserve .part file for resuming interrupted downloads; update polling clients.
        global _status
        _status = {"phase": "error", "message": str(error) or "Tela installation interrupted."}
        raise
