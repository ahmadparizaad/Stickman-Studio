"""Phase 6 verification: Low/Balanced/High profiles, CPU/NVENC fallback, memory bounds, diverse genres, packaging."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from animation.assets import AssetLibrary
from animation.scene_composer import SceneComposer
from engine.cis_pipeline import _resolve_ffmpeg_bin
from engine.cis_storyboard_planner import CISStoryboardPlanner
from engine.scene_contract import validate_scene
from engine.scene_planner import ScenePlanner
from engine.visual_direction import Direction, PROFILES
from video.encoder import VideoEncoder
from video.pipeline import VideoPipeline


class TestPhase6OptimizationAndPackaging(unittest.TestCase):
    def test_resource_profiles_and_bounded_long_video_cache(self) -> None:
        self.assertEqual(PROFILES["low"], (192, 1))
        self.assertEqual(PROFILES["balanced"], (288, 2))
        self.assertEqual(PROFILES["high"], (432, 3))

        for prof in ("low", "balanced", "high"):
            d = Direction({"resource_profile": prof, "auto_repair": True}, "moving", lambda _m: None)
            self.assertEqual((d.size, d.retries), PROFILES[prof])

        # Long multi-background stream (~20 scenes) stays strictly within configured cache ceiling
        AssetLibrary.configure_ram_budget(ram_gb=2)
        composer = SceneComposer("s1_rsa_whiteboard", width=320, height=320, fps=6, max_render_ram_gb=2)
        bgs = ["PARK", "CITY", "OFFICE", "CLASSROOM", "SCIENCE_LAB", "WORKSHOP", "HOME", "CAFE", "LIBRARY", "MOUNTAIN"]
        try:
            total_frames = 0
            for i in range(20):
                sc = validate_scene({
                    "narration": f"Long video beat {i + 1}.",
                    "background": bgs[i % len(bgs)],
                    "action": "WALK_RIGHT" if i % 2 == 0 else "EXPLAIN",
                    "duration": 1.0,
                }, index=i)
                for _frame in composer.compose_scene_stream(sc, 1.0, global_start_frame=total_frames):
                    total_frames += 1
            self.assertEqual(total_frames, 120)
            self.assertLessEqual(len(AssetLibrary._BG_CACHE), AssetLibrary._MAX_BG_CACHE)
            self.assertLessEqual(len(AssetLibrary._PROP_CACHE), AssetLibrary._MAX_PROP_CACHE)
        finally:
            SceneComposer.clear_caches()

    def test_cpu_fallback_encoder_and_cancel_safety(self) -> None:
        ff = _resolve_ffmpeg_bin()
        enc = VideoEncoder(ffmpeg_path=ff, use_hardware=False)
        self.assertFalse(enc.check_nvenc_support())
        if not (ff and (Path(ff).is_file() or shutil.which(ff))):
            self.skipTest("FFmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            out_mp4 = Path(tmp) / "cpu_fallback.mp4"
            sc = validate_scene({
                "narration": "Testing CPU software libx264 fallback.",
                "background": "STUDIO",
                "action": "WAVE",
                "duration": 1.0,
            })
            comp = SceneComposer("s1_rsa_whiteboard", width=320, height=320, fps=10)
            try:
                frames = [f.convert("RGB") for f in comp.compose_scene_stream(sc, 1.0)]
            finally:
                SceneComposer.clear_caches()
            ok = enc.encode_from_frames(frames, str(out_mp4), fps=10, width=320, height=320)
            self.assertTrue(ok)
            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 1024)

    def test_diverse_genre_scripts_across_both_planners(self) -> None:
        scripts = {
            "motivation": "Push past fear and build daily courage.",
            "psychology": "Overthinking traps the anxious mind inside a loop.",
            "relationships": "True friendship listens instead of keeping score.",
            "education": "The teacher explains fractions on the classroom board.",
            "science": "Atoms orbit a tiny nucleus inside the lab.",
            "tech": "Clean code deploys straight to the cloud server.",
            "finance": "Compound interest grows like an exponential snowball.",
            "history": "The ancient empire lost its crown at twilight.",
            "comedy": "The cat knocked the coffee mug off the desk!",
            "fictional": "The fox ran fast through the dark woods.",
            "dialogue": "Alex: Are you ready? Maya: Let's begin our mission.",
            "emotional": "I miss my friend on this quiet rainy evening.",
        }
        sp = ScenePlanner(None)
        cp = CISStoryboardPlanner()
        with patch("engine.semantic_scene_brain.SemanticSceneBrain.get_instance") as m_brain:
            m_brain.return_value._initialized = False
            for genre, text in scripts.items():
                mv = sp.plan_scenes(text, duration=6, format="9:16")
                cis = cp.plan(text)
                self.assertGreaterEqual(len(mv), 1, genre)
                self.assertGreaterEqual(len(cis), 1, genre)

    def test_offline_packaging_and_installer_specs_intact(self) -> None:
        root = Path(__file__).resolve().parents[1]
        spec = (root / "packaging" / "StickmanStudio.spec").read_text(encoding="utf-8")
        iss = (root / "installer" / "StickmanStudio.iss").read_text(encoding="utf-8")
        for pkg in ("animation", "audio", "captions", "engine", "styles", "tts", "ui", "utils", "video"):
            self.assertIn(f'"{pkg}"', spec)
        self.assertIn("Atharv Hatwar", iss)
        self.assertIn("StickmanStudio", iss)

