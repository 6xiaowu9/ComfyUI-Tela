"""Check the native RelayVSR transport with a synthetic CPU renderer."""

import ctypes
from fractions import Fraction
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock

import numpy as np

import native_worker as worker
import sampling
import video_io


class RelayTests(unittest.TestCase):
    def test_reference_short_edge_cap(self):
        for w, h in [(4608, 3072), (3072, 4608)]:
            self.assertEqual(sampling.reference_megapixels("max", h, w, 1.5), 6)
        self.assertEqual(sampling.reference_megapixels("max", 512, 1024, 1.5), 0.5)

    def test_memory_bound_and_stride(self):
        media = dict(video="file", frames=1536, width=1600, height=960)
        bound = sampling.relay_chunk_frames
        self.assertEqual(bound(media, 2, 61, 15, 8192), 61)
        self.assertEqual(bound(media, 4, 61, 15, 8192), 31)
        self.assertEqual(bound(media, 4, 8, 15, 8192), 8)
        self.assertEqual(bound(dict(media, frames=4), 4, 61, 15, 8192), 4)
        with self.assertRaisesRegex(RuntimeError, "RAM"):
            bound(media, 4, 61, 15, 3000)

    def render(self, root, job, factor):
        api = MagicMock(utf8_paths=True)
        sizes = []

        def spec(engine, pointer):
            ctypes.cast(pointer, ctypes.POINTER(worker.OutputSpec)).contents.family = b"relayvsr"
            return 0

        def render(engine, source, target):
            inputs = ctypes.cast(source, ctypes.POINTER(worker.Inputs)).contents
            out = ctypes.cast(target, ctypes.POINTER(worker.Outputs)).contents
            n = inputs.frames
            sizes.append(n)
            self.assertEqual((inputs.width, inputs.height), (0, 0))
            if job.get("video"):
                self.assertEqual(inputs.guide_frames, n)
                self.assertAlmostEqual(inputs.guide_fps, float(Fraction(job["fps"])), places=4)
            else:
                self.assertTrue(inputs.sheet)
            batch = np.ctypeslib.as_array(inputs.guide or inputs.sheet, shape=(n, 32, 64, 3))
            self.buffer = batch.repeat(factor, axis=1).repeat(factor, axis=2)
            out.frames = self.buffer.ctypes.data_as(worker.RGB)
            out.frame_count, out.height, out.width = self.buffer.shape[:3]
            return 0

        api.get_output_spec.side_effect = spec
        api.render.side_effect = render
        worker.render(root, dict(job, relayvsr=True, width=64, height=32, seed=10,
                                 options=["upscaler=test"], preview_frames=0), api)
        api.close.assert_called_once()
        return sizes

    def test_still_and_wrong_native_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rgb = np.full((1, 32, 64, 3), 99, dtype="uint8")
            np.save(root / "input.npy", rgb)
            job = dict(image=str(root / "input.npy"), frames=1, scale=4, fps="0")
            self.assertEqual(self.render(root, job, 4), [1])
            result = np.load(root / "image-output.npy")
            self.assertEqual(result.shape, (1, 128, 256, 3))
            self.assertTrue((result == 99).all())
            with self.assertRaisesRegex(RuntimeError, "wrong scale"):
                self.render(root, job, 2)

    @unittest.skipUnless(importlib.util.find_spec("av") and shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "Needs ComfyUI's PyAV and FFmpeg")
    def test_video_keeps_frame_order_fps_and_audio(self):
        import av
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.mp4"
            fps = Fraction(30000, 1001)
            values = np.arange(19, dtype=np.uint8) * 11 + 20
            rgb = np.broadcast_to(values[:, None, None, None], (19, 32, 64, 3))
            subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "64x32",
                            "-r", str(fps), "-i", "pipe:0", "-f", "lavfi", "-i", "sine=duration=0.63",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)],
                           input=rgb.tobytes(), check=True)
            job = dict(video=str(source), audio_codec="aac", frames=19, scale=2, fps=str(fps), chunk_frames=8)
            self.assertEqual(self.render(root, job, 2), [8, 8, 5])
            target = root / "clip.mp4"
            video_io.verify(target, 19, lambda: None, fps=fps, dimensions=(128, 64))
            with av.open(str(target)) as clip:
                self.assertEqual(len(clip.streams.audio), 1)
                actual = [frame.to_ndarray(format="rgb24").mean() for frame in clip.decode(video=0)]
            np.testing.assert_allclose(actual, values, atol=5)
            trimmed = dict(job, frames=8, trim=(float(3 / fps), float(8 / fps)))
            self.assertEqual(self.render(root, trimmed, 2), [8])
            with av.open(str(target)) as clip:
                audio = clip.streams.audio[0]
                self.assertAlmostEqual(float(audio.duration * audio.time_base), float(8 / fps), delta=0.025)
                actual = [frame.to_ndarray(format="rgb24").mean() for frame in clip.decode(video=0)]
            np.testing.assert_allclose(actual, values[3:11], atol=5)
