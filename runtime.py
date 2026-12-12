"""Locate, verify and install the unmodified official Tela runtime."""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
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
from threading import Lock
from urllib.request import Request, urlopen
import zipfile


VERSION = "0.5.20"
ABI = 5
MIN_PATCH = 5
ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "native_worker.py"
INSTALL_DIR = ROOT / ".runtime"
CONFIG_PATH = INSTALL_DIR / "config.json"
RELEASES = {
    "linux": ("tela-linux-x86_64-cu128.tar.gz", "dab5251d125615d40a5582885b649e90bce7a2dab7bdd65ddb8ecf45065046ca"),
    "win32": ("tela-windows-x86_64-cu128.zip", "5d75428e4c04ff92f2f535a30825bc18baa607284d01f0b460bff7813f8e86f9"),
}
RELEASES_CU134 = {
    "linux": ("tela-linux-x86_64-cu134.tar.gz", "6373b491c480e939c54376e5869a8ffdaf061dbabad8d6c7c039af7defee96ee"),
    "win32": ("tela-windows-x86_64-cu134.zip", "51f6dfc75a0fed0338b61370accd031f584ac8974571079fe7e7d9a59490e8fc"),
}
_DOWNLOAD_LOCK = Lock()
_status = {"phase": "idle"}


class RuntimeMissing(RuntimeError):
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


def _cuda_variant():
    override = os.environ.get("TELA_CUDA", "").strip().lower()
    if override:
        if override not in ("cu128", "cu134"):
            raise ValueError("Invalid TELA_CUDA value. Choose cu128 or cu134.")
        return override
    try:
        result = subprocess.run(
            ["nvidia-smi"], capture_output=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode == 0:
            match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", result.stdout)
            if match and int(match[1]) >= 13:
                return "cu134"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "cu128"


def _release_asset(platform_name=None, variant=None):
    plat = sys.platform if platform_name is None else platform_name
    selected = _cuda_variant() if variant is None else variant
    table = RELEASES_CU134 if selected == "cu134" else RELEASES
    return table[plat]


def _accepted_checksums(platform_name=None):
    plat = sys.platform if platform_name is None else platform_name
    checksums = {RELEASES[plat][1]}
    if plat in RELEASES_CU134:
        checksums.add(RELEASES_CU134[plat][1])
    return checksums


def update_available(version):
    current = _supported_patch(version)
    target = _supported_patch(VERSION)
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


def _supported_patch(version):
    match = re.fullmatch(r"0\.5\.(0|[1-9][0-9]*)", version)
    if match:
        patch = int(match[1])
        if patch >= MIN_PATCH:
            return patch
    return None


@lru_cache(maxsize=12)
def _validate(executable, library, _executable_sig, _library_sig, _search_path):
    candidate = Runtime(executable, library, _root(executable), "")
    result = _run(candidate, (executable, "--version"))
    identity = re.fullmatch(r"sfumato tela ([\w.\-]+) \(abi v(\d+)\)", result.stdout.strip())
    if result.returncode or not identity:
        raise RuntimeError("The executable did not report a valid Tela version.")
    version, abi = identity.groups()
    if _supported_patch(version) is None or int(abi) != ABI:
        raise RuntimeError(f"Found Tela {version} (ABI {abi}); use a stable Tela version >=0.5.{MIN_PATCH}, <0.6.0 with ABI {ABI}.")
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


def install_archive(archive_path):
    archive = Path(archive_path).expanduser().resolve()
    if not archive.is_file():
        raise RuntimeMissing(f"Tela archive not found: {archive}")
    _platform()
    checksums = _accepted_checksums()
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() not in checksums:
            raise ValueError(f"Upload the official Tela {VERSION} archive for this server platform.")
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    with _DOWNLOAD_LOCK, tempfile.TemporaryDirectory(prefix=".install-", dir=INSTALL_DIR) as temp:
        staging = Path(temp)
        return _activate(_check(_unpack_archive(archive, staging)), staging)


def _unpack_archive(archive, staging):
    unpacked = staging / "unpacked"
    unpacked.mkdir()
    _extract(archive, unpacked)
    exe = _exe_name()
    apps = [file for file in unpacked.rglob(exe) if file.is_file() and file.parent.name == "bin"]
    if len(apps) != 1:
        raise RuntimeError(f"The official Tela archive must contain a unique bin/{exe}.")
    return apps[0]


def _activate(checked, staging):
    if checked.version != VERSION:
        raise RuntimeError("The verified archive reports the wrong version.")
    destination = INSTALL_DIR / f"v{VERSION}"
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
    installed = []
    for directory in INSTALL_DIR.glob("v0.5.*"):
        patch = _supported_patch(directory.name.removeprefix("v"))
        if patch is not None:
            installed.append((patch, directory / "bin" / _exe_name()))
    candidates = [path for _, path in sorted(installed, reverse=True)]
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
        if data["abi_version"] != ABI or not gpu["ok"]:
            raise RuntimeError(f"Tela could not initialize CUDA device {device}. Check the NVIDIA driver and device visibility.")
        vram, ram = int(gpu["vram_free_mb"]), int(host["ram_avail_mb"])
        total = int(gpu.get("vram_total_mb", vram))
        if vram <= 0 or ram <= 0:
            raise RuntimeError("Tela did not report available CUDA VRAM and system RAM.")
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Tela did not return a valid JSON CUDA/RAM diagnostic.") from error
    return {"version": runtime.version, "abi": ABI, "gpu": gpu.get("name", "NVIDIA CUDA"),
            "device": device, "vram_mib": vram, "vram_total_mib": total, "ram_mib": ram,
            "executable": str(runtime.executable), "custom_path": get_custom_executable(),
            "install_dir": str(INSTALL_DIR), "target_version": VERSION,
            "update_available": update_available(runtime.version),
            "has_image_tools": all(data.get("media", {}).get(tool) for tool in ("ffmpeg", "ffprobe"))}


def install_status():
    return _status.copy()


def _publish(report, phase, **data):
    global _status
    _status = {"phase": phase, **data}
    report(_status.copy())


def _download(archive, asset, checksum, report):
    url = f"https://github.com/sfumato-ai/tela/releases/download/v{VERSION}/{asset}"
    digest = hashlib.sha256()
    with urlopen(Request(url, headers={"User-Agent": "ComfyUI-Tela"}), timeout=35) as source, archive.open("wb") as output:
        total = int(source.headers.get("Content-Length", "0"))
        current = 0
        for block in iter(lambda: source.read(1024 * 1024), b""):
            output.write(block)
            digest.update(block)
            current += len(block)
            _publish(report, "download", bytes=current, total=total, version=VERSION)
    if digest.hexdigest() != checksum:
        raise RuntimeError("Official Tela archive failed SHA-256 verification. Retry the download.")


def _extract(archive, dest):
    if archive.suffix.lower() != ".zip":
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


def _install(device, report):
    _platform()
    asset, checksum = _release_asset()
    try:
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=INSTALL_DIR) as temp:
            staging = Path(temp)
            archive = staging / asset
            _publish(report, "download", bytes=0, total=0, version=VERSION)
            _download(archive, asset, checksum, report)
            _publish(report, "extract", version=VERSION)
            executable = _unpack_archive(archive, staging)
            _publish(report, "verify", version=VERSION)
            checked = _check(executable)
            if checked.version != VERSION:
                raise RuntimeError("Downloaded executable reports the wrong version.")
            diagnostics = doctor(checked, device)
            runtime = _activate(checked, staging)
        diagnostics["executable"] = str(runtime.executable)
        _publish(report, "ready", **diagnostics)
        return runtime, diagnostics
    except BaseException as error:
        # Update polling clients even when the caller interrupted the job.
        global _status
        _status = {"phase": "error", "message": str(error) or "Tela installation interrupted."}
        raise
