import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import runtime


class EngineManagerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = self.root / "config.json"
        self.enterContext(patch.multiple(runtime, INSTALL_DIR=self.root, CONFIG_PATH=self.config,
                                         _catalog=(0, None, {}, ""), _status={"phase": "idle"}))
        self.enterContext(patch.object(runtime, "_platform"))
        self.enterContext(patch.object(runtime.sys, "platform", "win32"))
        self.enterContext(patch.dict(runtime.os.environ, TELA_CUDA="cu128", TELA_EXECUTABLE="", TELA_AUTO_DOWNLOAD="1"))
        self.asset = runtime._release_asset()[0]

    def test_latest_and_installable_are_separate_and_cached(self):
        def release(tag, digest="sha256:" + "a" * 64, **flags):
            return dict(tag_name=tag, assets=[dict(name=self.asset, digest=digest)], **flags)

        releases = [release("v0.7.0"), release("v0.6.99", draft=True), release("v0.6.98", prerelease=True),
                    release("v0.6.97", None), release("v0.6.96"), release("v0.5.4")]
        with patch.object(runtime, "urlopen", side_effect=[io.BytesIO(json.dumps(releases).encode()), OSError("offline")]) as fetch:
            catalog = runtime.engine_versions()
            self.assertEqual(catalog["latest"], "0.7.0")
            self.assertEqual(catalog["available"][:2], ["0.6.96", runtime.VERSION])
            self.assertNotIn("0.5.4", catalog["available"])
            self.assertNotIn("0.7.0", catalog["available"])
            self.assertEqual(runtime.engine_versions(), catalog)
            self.assertEqual(fetch.call_count, 1)
            self.assertIn("offline", runtime.engine_versions(refresh=True)["warning"])

    def test_offline_downgrade_and_failed_switch_preserve_selection(self):
        def installed(version):
            exe = self.root / f"v{version}" / "bin" / "tela.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            return runtime.Runtime(exe, exe, exe.parent.parent, version)

        old, new = installed("0.5.8"), installed(runtime.VERSION)
        self.config.write_text('{"other": 123}')
        with patch.object(runtime, "urlopen") as fetch, patch.object(runtime, "_check", return_value=old) as check, \
                patch.object(runtime, "doctor") as doctor, patch.dict(runtime.os.environ, TELA_AUTO_DOWNLOAD="0"):
            runtime.select_version(old.version, 0)
            self.assertEqual(runtime.discover(), old)
            check.assert_called_with(old.executable.resolve())
            check.return_value = new
            doctor.side_effect = RuntimeError("CUDA failure")
            with self.assertRaisesRegex(RuntimeError, "CUDA failure"):
                runtime.select_version(new.version, 0)
            saved = json.loads(self.config.read_text())
            self.assertEqual(saved["other"], 123)
            self.assertEqual(saved["executable"], str(old.executable))
            fetch.assert_not_called()

    def test_verified_download_progress_and_switch(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("tela/bin/tela.exe", b"x" * 1100000)
        data.seek(0)
        data.headers = {"Content-Length": str(len(data.getvalue()))}
        digest = hashlib.sha256(data.getvalue()).hexdigest()
        version = "0.5.19"
        events = []
        publish = runtime._publish

        def record(report, phase, **values):
            publish(report, phase, **values)
            events.append(runtime.install_status())

        def check(path):
            return runtime.Runtime(path, path, path.parent.parent, version)

        with patch.dict(runtime._PINNED, {version: {self.asset: digest}}), patch.object(runtime, "_publish", record), \
                patch.object(runtime, "urlopen", return_value=data) as fetch, patch.object(runtime, "_check", check), \
                patch.object(runtime, "doctor", return_value={"version": version}):
            runtime.select_version(version, 0)
            self.assertIn(f"/v{version}/{self.asset}", fetch.call_args.args[0].full_url)
            self.assertEqual(runtime.discover().version, version)
            self.assertEqual(runtime.installed_versions(), [version])
        self.assertEqual([e["phase"] for e in events], ["download"] * 3 + ["extract", "verify", "ready"])
        self.assertLess(events[1]["bytes"], events[1]["total"])
        self.assertEqual(events[2]["bytes"], events[2]["total"])
        self.assertTrue(all(e["version"] == version for e in events))

    def test_invalid_selection_and_server_policy(self):
        with patch.object(runtime, "urlopen") as fetch:
            for version in ("../../tela", "0.7.0", "0.5.4", None):
                with self.assertRaises(ValueError):
                    runtime.select_version(version, 0)
            with patch.dict(runtime.os.environ, TELA_EXECUTABLE="/locked"):
                with self.assertRaisesRegex(RuntimeError, "TELA_EXECUTABLE"):
                    runtime.select_version(runtime.VERSION, 0)
            with patch.dict(runtime.os.environ, TELA_AUTO_DOWNLOAD="0"):
                with self.assertRaisesRegex(RuntimeError, "TELA_AUTO_DOWNLOAD"):
                    runtime.select_version(runtime.VERSION, 0)
            fetch.assert_not_called()

    def test_local_executable_and_folder_persist_without_download(self):
        folder = self.root / "Tela Release"
        exe = folder / "bin" / "tela.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        engine = runtime.Runtime(exe, exe.with_suffix(".dll"), folder, "0.5.18")
        with patch.object(runtime, "_check", return_value=engine) as check, \
                patch.object(runtime, "doctor") as doctor, patch.object(runtime, "urlopen") as download:
            for path in (f'"{exe}"', str(folder), str(exe.parent)):
                self.assertEqual(runtime.load_local(path, 0), engine)
                check.assert_called_with(exe.resolve())
                doctor.assert_called_with(engine, 0)
                self.assertEqual(runtime.get_custom_executable(), str(exe))
            download.assert_not_called()

    def test_invalid_local_path_keeps_engine(self):
        self.config.write_text('{"executable":"previous"}')
        exe = self.root / "tela.exe"
        exe.touch()
        with patch.object(runtime, "_run") as run:
            with self.assertRaisesRegex(runtime.RuntimeMissing, "shared library"):
                runtime.load_local(str(exe), 0)
            for path in ("", "relative/tela.exe", str(self.root / "other.exe")):
                with self.assertRaises(ValueError):
                    runtime.load_local(path, 0)
            with patch.dict(runtime.os.environ, TELA_EXECUTABLE="locked"):
                with self.assertRaisesRegex(RuntimeError, "TELA_EXECUTABLE"):
                    runtime.load_local(str(exe), 0)
            run.assert_not_called()
        self.assertEqual(runtime.get_custom_executable(), "previous")

    def test_local_archive_switches_to_verified_older_version_offline(self):
        archive = self.root / "download.zip"
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("release/bin/tela.exe", b"engine")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        version = "0.5.16"
        self.config.write_text('{"executable":"previous"}')

        def check(path):
            return runtime.Runtime(path, path, path.parent.parent, version)

        with patch.dict(runtime._PINNED, {version: {self.asset: digest}}), patch.object(runtime, "_check", check), \
                patch.object(runtime, "doctor") as doctor, patch.object(runtime, "urlopen") as download:
            doctor.side_effect = RuntimeError("CUDA failed")
            with self.assertRaisesRegex(RuntimeError, "CUDA failed"):
                runtime.load_local(str(archive), 0)
            self.assertEqual(runtime.get_custom_executable(), "previous")
            self.assertFalse((self.root / f"v{version}").exists())
            doctor.side_effect = None
            engine = runtime.load_local(str(archive), 0)
            self.assertEqual(engine.executable.read_bytes(), b"engine")
            self.assertEqual(runtime.get_custom_executable(), str(engine.executable))
            self.assertTrue(archive.is_file())
            download.assert_not_called()

    def _make_zip(self, payload_len=1100000, body=b"x"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("tela/bin/tela.exe", body * payload_len)
        raw = buf.getvalue()
        return raw, hashlib.sha256(raw).hexdigest()

    def test_cuda_info_detection_warnings_and_override(self):
        from subprocess import CompletedProcess
        cases = [
            ("| NVIDIA-SMI 620.10  Driver Version: 620.10  CUDA UMD Version: 13.4 |\n", None, "cu134", "nvidia-smi", ""),
            ("| NVIDIA-SMI 580.12  Driver Version: 580.12  CUDA Version: 13.4 |\n", None, "cu134", "nvidia-smi", ""),
            ("| NVIDIA-SMI 575.00  Driver Version: 575.00  CUDA Version: 13.1 |\n", None, "cu134", "nvidia-smi", "< 13.4"),
            ("| NVIDIA-SMI 570.12  Driver Version: 570.12  CUDA Version: 12.8 |\n", None, "cu128", "nvidia-smi", ""),
            ("| NVIDIA-SMI 550.54  Driver Version: 550.54  CUDA Version: 12.4 |\n", None, "cu128", "nvidia-smi", "< 12.8"),
            ("| NVIDIA-SMI 580.12  Driver Version: 580.12  CUDA Version: 13.4 |\n", "cu128", "cu128", "override", ""),
        ]
        with patch.dict(runtime.os.environ, TELA_CUDA=""):
            for stdout, requested, expected_variant, expected_source, expected_warn in cases:
                smi = CompletedProcess([], 0, stdout, "")
                with patch.object(runtime.subprocess, "run", return_value=smi):
                    info = runtime.cuda_info(requested)
                self.assertEqual(info["variant"], expected_variant)
                self.assertEqual(info["source"], expected_source)
                self.assertFalse(info["locked"])
                if expected_warn:
                    self.assertIn(expected_warn, info["warning"])
                else:
                    self.assertEqual(info["warning"], "")
            with patch.object(runtime.subprocess, "run", side_effect=OSError("missing")), \
                    patch.object(runtime, "_probe_cuda_driver", return_value=None):
                info = runtime.cuda_info()
                self.assertEqual(info["variant"], "cu128")
                self.assertEqual(info["source"], "fallback")
                self.assertIsNone(info["driver_cuda"])
                self.assertIn("no CUDA driver", info["detail"])
            with patch.object(runtime.subprocess, "run", return_value=CompletedProcess([], 9, "", "NVML error")), \
                    patch.object(runtime, "_probe_cuda_driver", return_value=None):
                info = runtime.cuda_info()
                self.assertEqual(info["source"], "fallback")
                self.assertIn("exited 9", info["detail"])
            driver_cases = [
                ((13, 4), "cu134", "13.4", ""),
                ((12, 8), "cu128", "12.8", ""),
                ((12, 4), "cu128", "12.4", "< 12.8"),
            ]
            for pair, expected_variant, expected_cuda, expected_warn in driver_cases:
                with patch.object(runtime.subprocess, "run", side_effect=FileNotFoundError), \
                        patch.object(runtime, "_probe_cuda_driver", return_value=pair):
                    info = runtime.cuda_info()
                    self.assertEqual(runtime._cuda_variant(), expected_variant)
                self.assertEqual(info["variant"], expected_variant)
                self.assertEqual(info["source"], "cuda-driver")
                self.assertEqual(info["driver_cuda"], expected_cuda)
                self.assertEqual(info["detail"], "")
                if expected_warn:
                    self.assertIn(expected_warn, info["warning"])
                else:
                    self.assertEqual(info["warning"], "")
            with patch.object(runtime.subprocess, "run", side_effect=FileNotFoundError), \
                    patch.dict(runtime.sys.modules, {"torch": type("T", (), {"_C": type("C", (), {"_cuda_getDriverVersion": staticmethod(lambda: 13040)})})()}), \
                    patch.object(runtime.ctypes, "CDLL", side_effect=OSError("no libcuda")), \
                    patch.object(runtime.ctypes, "WinDLL", side_effect=OSError("no nvcuda"), create=True):
                info = runtime.cuda_info()
                self.assertEqual(info["variant"], "cu134")
                self.assertEqual(info["source"], "cuda-driver")
                self.assertEqual(info["driver_cuda"], "13.4")
            with self.assertRaises(ValueError):
                runtime.cuda_info("cu999")
        # Env lock rejects conflicting explicit override.
        with patch.dict(runtime.os.environ, TELA_CUDA="cu128"):
            with patch.object(runtime.subprocess, "run", side_effect=OSError), \
                    patch.object(runtime, "_probe_cuda_driver", return_value=None):
                info = runtime.cuda_info("auto")
                self.assertTrue(info["locked"])
                self.assertEqual(info["source"], "env")
                self.assertEqual(info["variant"], "cu128")
                self.assertEqual(info["detail"], "")
            with self.assertRaisesRegex(ValueError, "locked"):
                runtime.cuda_info("cu134")

    def test_pause_and_resume_with_http_range(self):
        raw, digest = self._make_zip(1100000)
        version = "0.5.19"
        seen_headers = []

        class FakeResponse(io.BytesIO):
            def __init__(self, data, headers, status=200):
                super().__init__(data)
                self.headers = headers
                self.status = status

        def fake_urlopen(req, timeout=35):
            headers = {k.lower(): v for k, v in req.header_items()}
            seen_headers.append(headers)
            range_hdr = headers.get("range")
            if not range_hdr:
                return FakeResponse(raw, {"Content-Length": str(len(raw)), "ETag": '"etag-v1"'}, status=200)
            offset = int(range_hdr.split("=")[1].split("-")[0])
            chunk = raw[offset:]
            return FakeResponse(chunk, {
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {offset}-{len(raw) - 1}/{len(raw)}",
                "ETag": '"etag-v1"',
            }, status=206)

        orig_publish = runtime._publish
        paused_once = False

        def pause_after_first_chunk(report, phase, **values):
            nonlocal paused_once
            orig_publish(report, phase, **values)
            if phase == "download" and values.get("bytes", 0) > 0 and not paused_once:
                paused_once = True
                runtime.pause_download()

        def check(path):
            return runtime.Runtime(path, path, path.parent.parent, version)

        with patch.dict(runtime._PINNED, {version: {self.asset: digest}}), \
                patch.object(runtime, "urlopen", side_effect=fake_urlopen), \
                patch.object(runtime, "_publish", side_effect=pause_after_first_chunk), \
                patch.object(runtime, "_check", check), \
                patch.object(runtime, "doctor", return_value={"version": version}):
            with self.assertRaises(runtime.DownloadPaused):
                runtime.select_version(version, 0)
            self.assertEqual(runtime.install_status()["phase"], "paused")
            pending = runtime.pending_download()
            self.assertIsNotNone(pending)
            self.assertEqual(pending["version"], version)
            self.assertEqual(pending["total"], len(raw))
            self.assertGreater(pending["bytes"], 0)
            self.assertLess(pending["bytes"], len(raw))
            first_bytes = pending["bytes"]

            # Resume from the saved byte offset.
            runtime.select_version(version, 0)
            self.assertEqual(seen_headers[1].get("range"), f"bytes={first_bytes}-")
            self.assertEqual(seen_headers[1].get("if-range"), '"etag-v1"')
            self.assertEqual(runtime.discover().version, version)
            self.assertEqual(runtime.installed_variants().get(version), "cu128")
            self.assertIsNone(runtime.pending_download())

    def test_resume_handles_200_full_body_416_and_cancel(self):
        from urllib.error import HTTPError
        raw, digest = self._make_zip(200)
        version = "0.5.19"
        part_path, meta_path = runtime._partial_paths(version, self.asset)
        part_path.parent.mkdir(parents=True, exist_ok=True)
        part_path.write_bytes(raw[:50])
        runtime._write_part_meta(meta_path, {
            "version": version, "asset": self.asset, "variant": "cu128",
            "total": len(raw), "checksum": digest, "etag": "", "last_modified": "",
        })

        class FakeResponse(io.BytesIO):
            def __init__(self, data, headers, status=200):
                super().__init__(data)
                self.headers = headers
                self.status = status

        calls = []

        def side_effect(req, timeout=35):
            calls.append(dict(req.header_items()))
            if len(calls) == 1:
                raise HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)
            return FakeResponse(raw, {"Content-Length": str(len(raw))}, status=200)

        with patch.object(runtime, "urlopen", side_effect=side_effect):
            runtime._download(part_path, self.asset, digest, lambda _e: None, version, meta_path=meta_path)
        self.assertEqual(len(calls), 2)
        self.assertIn("Range", calls[0])
        self.assertNotIn("Range", calls[1])
        self.assertEqual(part_path.read_bytes(), raw)

        # Cancelling while paused removes partial files.
        runtime._status = {"phase": "paused"}
        result = runtime.cancel_download(version, self.asset)
        self.assertEqual(result["cleared"], 1)
        self.assertIsNone(runtime.pending_download())
        self.assertEqual(runtime.install_status()["phase"], "idle")

        # Server returning 200 OK instead of 206 replaces partial file cleanly.
        part_path.parent.mkdir(parents=True, exist_ok=True)
        part_path.write_bytes(b"stale-prefix")
        runtime._write_part_meta(meta_path, {
            "version": version, "asset": self.asset, "variant": "cu128",
            "total": len(raw), "checksum": digest, "etag": "", "last_modified": "",
        })
        with patch.object(runtime, "urlopen", return_value=FakeResponse(raw, {"Content-Length": str(len(raw))}, status=200)):
            runtime._download(part_path, self.asset, digest, lambda _e: None, version, meta_path=meta_path)
        self.assertEqual(part_path.read_bytes(), raw)

    def test_explicit_cuda_variant_switch_redownloads_version(self):
        raw_134, digest_134 = self._make_zip(200, body=b"y")
        version = "0.5.19"
        exe = self.root / f"v{version}" / "bin" / "tela.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"cu128-old")
        self.config.write_text(json.dumps({"executable": str(exe), "variants": {version: "cu128"}}))
        asset_134 = runtime.RELEASES_CU134["win32"][0]

        class FakeResponse(io.BytesIO):
            headers = {"Content-Length": str(len(raw_134))}
            status = 200

        def check(path):
            return runtime.Runtime(path, path, path.parent.parent, version)

        with patch.dict(runtime.os.environ, TELA_CUDA=""), \
                patch.dict(runtime._PINNED, {version: {asset_134: digest_134}}), \
                patch.object(runtime, "urlopen", return_value=FakeResponse(raw_134)) as fetch, \
                patch.object(runtime, "_check", check), \
                patch.object(runtime, "doctor", return_value={"version": version}):
            runtime.select_version(version, 0, variant="cu134")
            self.assertIn(asset_134, fetch.call_args.args[0].full_url)
            self.assertEqual(runtime.installed_variants().get(version), "cu134")

    def test_061_checksums_and_doctor_kernel_image_probe(self):
        self.assertEqual(runtime.VERSION, "0.6.1")
        for ver in ("0.5.20", "0.5.21", "0.5.22", "0.5.23", "0.5.24", "0.5.25", "0.5.26", "0.6.0", "0.6.1"):
            self.assertIn(ver, runtime._PINNED)
            self.assertEqual(len(runtime._PINNED[ver]), 4)
        self.assertTrue(runtime.update_available("0.5.26"))
        self.assertTrue(runtime.update_available("0.6.0"))
        self.assertFalse(runtime.update_available("0.6.1"))

        fake_engine = runtime.Runtime(self.root / "tela.exe", self.root / "tela.dll", self.root, "0.5.21")
        bad_payload = json.dumps({
            "abi_version": 5,
            "build": {"cuda_toolkit": "13.4", "cuda_architectures": "80;86;89;90;120"},
            "gpu": {"ok": True, "name": "Tesla T4", "cc": 75, "support": "no_kernel_image",
                    "kernel_image_ok": False, "kernel_image_error": "cudaErrorNoKernelImageForDevice",
                    "vram_free_mb": 14000, "vram_total_mb": 15000},
            "host": {"ram_avail_mb": 32000, "ram_total_mb": 32768},
            "media": {"ffmpeg": True, "ffprobe": True},
        })
        ok_payload = json.dumps({
            "abi_version": 5,
            "build": {"cuda_toolkit": "13.4", "cuda_architectures": "75;80;86;89;90;120"},
            "gpu": {"ok": True, "name": "Tesla T4", "cc": 75, "support": "supported",
                    "kernel_image_ok": True, "kernel_image_error": "",
                    "vram_free_mb": 14000, "vram_total_mb": 15000},
            "host": {"ram_avail_mb": 32000, "ram_total_mb": 32768},
            "media": {"ffmpeg": True, "ffprobe": True},
        })

        class _Proc:
            def __init__(self, stdout):
                self.stdout = stdout

        with patch.object(runtime, "_run", return_value=_Proc(bad_payload)):
            with self.assertRaisesRegex(RuntimeError, "kernel image.*sm_75.*80;86"):
                runtime.doctor(fake_engine, 0)

        with patch.object(runtime, "_run", return_value=_Proc(ok_payload)):
            info = runtime.doctor(fake_engine, 0)
            self.assertEqual(info["ram_total_mib"], 32768)
            self.assertTrue(info["kernel_image_ok"])
            self.assertEqual(info["cuda_architectures"], "75;80;86;89;90;120")
            self.assertEqual(info["gpu_support"], "supported")
