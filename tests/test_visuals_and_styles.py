"""Tests for StylePacks, AIBackgroundEngine 50 horizons, Asset cache, Lip-sync & Captions."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from animation.assets import AssetLibrary
from animation.scene_composer import SceneComposer
from animation.stickman import StickmanRenderer
from captions.generator import CaptionGenerator
from captions.renderer import CaptionRenderer
from engine.ai_background_engine import AIBackgroundEngine
from styles.style_packs import STYLE_PACKS, resolve_style_pack


class TestVisualsAndStyles(unittest.TestCase):
    def test_all_50_horizons_render_without_fallback_circle_failure(self) -> None:
        import random
        self.assertEqual(len(AIBackgroundEngine.HORIZONS), 50)
        for h_name in AIBackgroundEngine.HORIZONS:
            im = Image.new("RGBA", (320, 320), (15, 23, 42, 255))
            d = ImageDraw.Draw(im)
            AIBackgroundEngine.render_procedural_environment(
                draw=d,
                sky_type="TWILIGHT_VIOLET",
                horizon_type=h_name,
                w=320,
                h=320,
                floor_y=236,
                fg="#E2E8F0",
                acc="#7C3AED",
                acc2="#38BDF8",
                lw=2,
                rng=random.Random(42),
                is_dark=True,
            )
            self.assertGreater(len(im.getcolors(maxcolors=65536) or []), 5, f"Blank horizon: {h_name}")

    def test_style_packs_is_dark_and_legacy_resolution(self) -> None:
        self.assertTrue(STYLE_PACKS["s2_cyberpunk_neon"].is_dark)
        self.assertTrue(STYLE_PACKS["s12_cinematic_noir"].is_dark)
        self.assertFalse(STYLE_PACKS["s1_rsa_whiteboard"].is_dark)

        pack, sp = resolve_style_pack("b3_retro_tv")
        self.assertEqual(pack.id, "s9_retro_arcade")
        self.assertIn("is_dark", sp)

    def test_asset_static_prop_cache_and_cleanup(self) -> None:
        AssetLibrary.clear_caches()
        AssetLibrary.configure_ram_budget(2)
        _, sp = resolve_style_pack("s1_rsa_whiteboard")
        lib = AssetLibrary(sp)
        canvas = Image.new("RGBA", (320, 320), (255, 255, 255, 255))
        lib.render_asset_aa(canvas, "LAPTOP", 40, 60, 80, 60)
        self.assertEqual(len(AssetLibrary._PROP_CACHE), 1)
        lib.render_asset_aa(canvas, "LAPTOP", 100, 60, 80, 60)
        self.assertEqual(len(AssetLibrary._PROP_CACHE), 1)
        SceneComposer.clear_caches()
        self.assertEqual(len(AssetLibrary._PROP_CACHE), 0)

    def test_stickman_rms_mouth_openness_and_all_styles(self) -> None:
        im_closed = Image.new("RGBA", (240, 320), (255, 255, 255, 255))
        im_wide = Image.new("RGBA", (240, 320), (255, 255, 255, 255))
        sr = StickmanRenderer("s1_rsa_whiteboard")
        sr.render_character_on_frame(im_closed, 120, 210, speaking=True, mouth_openness=0.02)
        sr.render_character_on_frame(im_wide, 120, 210, speaking=True, mouth_openness=0.88)
        self.assertNotEqual(im_closed.tobytes(), im_wide.tobytes())

    def test_caption_srt_vtt_export_and_renderer_fonts(self) -> None:
        cues = [
            {"text": "Hello world of animation.", "start": 0.0, "end": 1.4, "words": [{"word": "Hello", "start": 0.0, "end": 0.5}]},
            {"text": "Built completely offline.", "start": 1.5, "end": 3.0, "words": []},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            srt_p = Path(tmp) / "test.srt"
            vtt_p = Path(tmp) / "test.vtt"
            self.assertTrue(CaptionGenerator.export_srt(cues, str(srt_p)))
            self.assertTrue(CaptionGenerator.export_vtt(cues, str(vtt_p)))
            self.assertIn("00:00:00,000 --> 00:00:01,400", srt_p.read_text(encoding="utf-8"))
            self.assertIn("WEBVTT", vtt_p.read_text(encoding="utf-8"))

        cr = CaptionRenderer(width=720, height=720, style="minimal", font_size=48, style_id="s4_notion_startup")
        font = cr.load_font(28)
        self.assertIsNotNone(font)
        frame = Image.new("RGB", (720, 720), (240, 240, 240))
        rendered = cr.render_caption(frame, cues[0], 0.3)
        self.assertNotEqual(frame.tobytes(), rendered.tobytes())


if __name__ == "__main__":
    unittest.main()

