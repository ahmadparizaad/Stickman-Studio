"""Tests for Mode 2 CIS builder/renderer and Mode 1/2 end-to-end FFmpeg video generation."""
from __future__ import annotations

import json
import math
import shutil
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.cis_manifest_builder import build_manifest
from engine.cis_manifest_renderer import CISManifestRenderer, _interpolate_keys
from engine.cis_pipeline import CISPipeline, _resolve_ffmpeg_bin
from engine.cis_scene_illustrator import _choreo_tether_break
from engine.llm_manager import LLMManager
from tts.tts_manager import TTSManager
from video.pipeline import VideoPipeline


def _make_wav(path: Path, duration: float = 0.8) -> None:
    sr = 24000
    n = int(sr * duration)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        raw = bytearray()
        for i in range(n):
            v = int(9000 * math.sin(2.0 * math.pi * 330.0 * (i / sr)))
            raw.extend(struct.pack("<h", v))
        wf.writeframes(bytes(raw))


class TestCISMode2AndPipelines(unittest.TestCase):
    def test_cis_manifest_1_to_1_and_tether_angles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spr_dir = Path(tmp) / "sprites"
            spr_dir.mkdir(parents=True, exist_ok=True)
            hero_p = spr_dir / "hero.png"
            im = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
            ImageDraw.Draw(im).ellipse([10, 10, 110, 110], fill=(124, 58, 237, 255))
            im.save(hero_p, "PNG")

            wav = Path(tmp) / "voice.wav"
            _make_wav(wav, duration=1.0)

            scene = {
                "scene_id": 1,
                "visual_style": "B1",
                "narration": "Break free from heavy distractions.",
                "scene_title": "FOCUS",
                "layout_mode": "clean_stage",
                "duration": 1.0,
                "_audio_start": 0.0,
                "_sprites": {"hero": {"path": str(hero_p), "w": 120, "h": 120}},
                "_sprite_plan": [{"sprite": "hero", "anim": "tilt_pivot", "cx0": 640, "cy0": 900, "w": 220, "angles": [0.0, -0.14, -0.05]}],
            }
            m_path = build_manifest([scene], [], str(wav), 1.0, None, tmp, aspect_ratio="1:1", resolution="720p")
            manifest = json.loads(Path(m_path).read_text(encoding="utf-8"))
            self.assertEqual(manifest["width"], 720)
            self.assertEqual(manifest["height"], 720)

            _, plan, _ = _choreo_tether_break(scene, "#7C3AED", spr_dir, "s1")
            anchor_spec = plan[0]
            self.assertAlmostEqual(anchor_spec["ang0"], 0.0)
            self.assertAlmostEqual(anchor_spec["ang1"], -0.05)

            # Check keyframe interpolator smoothly blends midpoint
            st = _interpolate_keys([{"t": 0.0, "x": 0.0, "alpha": 0.0}, {"t": 1.0, "x": 100.0, "alpha": 1.0}], 0.5, {"x": 0.0, "alpha": 1.0})
            self.assertAlmostEqual(st["x"], 50.0, places=2)
            self.assertAlmostEqual(st["alpha"], 0.5, places=2)

    def test_cis_manifest_renderer_e2e_outputs_valid_mp4(self) -> None:
        ff = _resolve_ffmpeg_bin()
        if not (ff and (Path(ff).is_file() or shutil.which(ff))):
            self.skipTest("FFmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            spr_dir = Path(tmp) / "assets" / "sprites"
            spr_dir.mkdir(parents=True, exist_ok=True)
            spr = spr_dir / "hero.png"
            im = Image.new("RGBA", (140, 140), (0, 0, 0, 0))
            ImageDraw.Draw(im).rounded_rectangle([12, 12, 128, 128], radius=16, fill=(230, 57, 70, 255))
            im.save(spr, "PNG")

            wav = Path(tmp) / "voice.wav"
            _make_wav(wav, duration=0.8)
            scene = {
                "scene_id": 1,
                "visual_style": "B3",
                "narration": "Tiny focus steps build momentum.",
                "scene_title": "MOMENTUM",
                "layout_mode": "clean_stage",
                "duration": 0.8,
                "_audio_start": 0.0,
                "_sprites": {"hero": {"path": str(spr), "w": 140, "h": 140}},
                "_sprite_plan": [{"sprite": "hero", "anim": "walk_to", "cx0": 320, "cy0": 900, "cx1": 900, "cy1": 900, "w": 220, "hops": 2}],
            }
            m_path = build_manifest([scene], [], str(wav), 0.8, None, tmp, aspect_ratio="1:1", resolution="720p")
            manifest_data = json.loads(Path(m_path).read_text(encoding="utf-8"))
            self.assertEqual(len(manifest_data["shots"]), 1)
            out_mp4 = str(Path(tmp) / "out.mp4")
            res = CISManifestRenderer.render_from_manifest(
                manifest_path=m_path,
                audio_path=str(wav),
                output_mp4=out_mp4,
                ffmpeg_bin=ff,
                caption_style="bold_social",
                brand_kit={"handle": "@TestBrand", "watermark_enabled": True, "watermark_opacity": 0.7, "primary_color": "#7C3AED"},
            )
            self.assertIsNotNone(res)
            self.assertTrue(Path(out_mp4).exists())
            self.assertGreater(Path(out_mp4).stat().st_size, 5000)

    def test_cis_pipeline_generate_video_e2e(self) -> None:
        ff = _resolve_ffmpeg_bin()
        if not (ff and (Path(ff).is_file() or shutil.which(ff))):
            self.skipTest("FFmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            llm = LLMManager("http://127.0.0.1:11434")
            tts = TTSManager(models_dir=str(Path(tmp) / "voices"), ffmpeg_path=ff)
            pipe = CISPipeline(llm_manager=llm, tts_manager=tts, output_dir=str(Path(tmp) / "out"), temp_dir=str(Path(tmp) / "tmp"))
            out_mp4 = pipe.generate_video({
                "topic": "CIS Mode 2 Smoke",
                "script": "Tiny habits compound every day. Stay consistent.",
                "script_mode": "use_as_is",
                "duration": 5,
                "format": "1:1",
                "resolution": "720",
                "preview_mode": True,
                "cis_visual_style": "B3",
                "cis_illustration_mode": "pil",
                "cis_scene_density": "minimal",
                "auto_export_srt": True,
                "brand_handle": "@CisTest",
                "brand_watermark_enabled": True,
            })
            self.assertIsNotNone(out_mp4)
            self.assertTrue(Path(out_mp4).exists())
            self.assertGreater(Path(out_mp4).stat().st_size, 5000)
            self.assertTrue(Path(out_mp4).with_suffix(".srt").exists())

    def test_video_pipeline_e2e_preview_with_srt(self) -> None:
        ff = _resolve_ffmpeg_bin()
        if not (ff and (Path(ff).is_file() or shutil.which(ff))):
            self.skipTest("FFmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            llm = LLMManager("http://127.0.0.1:11434")
            tts = TTSManager(models_dir=str(Path(tmp) / "voices"), ffmpeg_path=ff)
            out_dir = Path(tmp) / "output"
            tmp_dir = Path(tmp) / "temp"
            pipe = VideoPipeline(llm, tts, ffmpeg_path=ff, output_dir=str(out_dir), temp_dir=str(tmp_dir))

            out_mp4 = pipe.generate_video({
                "topic": "Focus Test",
                "script": "Small consistent habits build lasting focus.",
                "script_mode": "use_as_is",
                "duration": 5,
                "style": "s4_notion_startup",
                "format": "1:1",
                "resolution": "720",
                "preview_mode": False,
                "fps": 12,
                "auto_export_srt": True,
                "enable_editor_badge": True,
                "brand_handle": "@FocusTest",
                "brand_watermark_enabled": True,
                "music_style": "calm",
            })
            self.assertIsNotNone(out_mp4)
            self.assertTrue(Path(out_mp4).exists())
            self.assertTrue(Path(out_mp4).with_suffix(".srt").exists())


if __name__ == "__main__":
    unittest.main()
