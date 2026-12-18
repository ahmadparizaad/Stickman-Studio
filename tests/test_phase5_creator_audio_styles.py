"""Phase 5 regression tests: S16-S18 styles, custom styles, TTS pronunciation, creator tools, PNG/WebM exports."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from animation.scene_composer import SceneComposer
from engine.creator_tools import (
    estimate_retention_curve,
    extract_short_format,
    generate_thumbnail,
    identify_highlights,
    suggest_script_hooks,
)
from styles.style_packs import (
    ALL_STYLE_IDS,
    load_custom_styles,
    resolve_style_pack,
    save_custom_style,
)
from tts.tts_manager import TTSManager
from video.creator_exporter import export_image_sequence, export_transparent_video


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


class TestPhase5CreatorAudioStyles(unittest.TestCase):
    def test_extended_styles_custom_recipes_and_distinct_renders(self) -> None:
        for sid in ("s16_paper_cutout", "s17_clay_procedural", "s18_educational_infographic"):
            self.assertIn(sid, ALL_STYLE_IDS)

        scene = {
            "id": 1,
            "narration": "Learn fractions in the workshop.",
            "background": "WORKSHOP",
            "emotion": "HAPPY",
            "characters": [{"id": "a", "action": "EXPLAIN", "start_x": 0.5, "end_x": 0.5}],
        }
        imgs: dict[str, bytes] = {}
        for sid in ("s16_paper_cutout", "s17_clay_procedural", "s18_educational_infographic"):
            c = SceneComposer(style=sid, width=256, height=256, fps=10)
            frames = list(c.compose_scene_stream(scene, duration=0.5, sample_frames=(2,)))
            self.assertEqual(len(frames), 1)
            imgs[sid] = frames[0].tobytes()
        SceneComposer.clear_caches()
        self.assertEqual(len(set(imgs.values())), 3)

        # Custom style persistence and resolution
        with tempfile.TemporaryDirectory() as tmp:
            save_custom_style(tmp, "my_noir_gold", {
                "base": "s12_cinematic_noir",
                "name": "My Noir Gold",
                "accent": "#FACC15",
                "lighting_mode": "amber_noir",
            })
            customs = load_custom_styles(tmp)
            _pack, params = resolve_style_pack("my_noir_gold", custom_styles=customs)
            self.assertEqual(params["accent"], "#FACC15")
            self.assertEqual(params["name"], "My Noir Gold")

    def test_tts_pronunciation_devanagari_and_hinglish(self) -> None:
        text_hi = "AI और 24/7 work से १०/१० results मिलते हैं।"
        out = TTSManager._prepare_text_for_voice(
            text_hi, "hi", pronunciation_map={"AI": "A I", "K8s": "Kubernetes"}
        )
        self.assertIn("A I", out)
        self.assertIn("24 by 7", out)
        self.assertIn("10 out of 10", out)
        self.assertNotIn("।", out)

        mgr = TTSManager(models_dir=tempfile.gettempdir())
        mgr.set_pronunciation_map({"Stickman": "Stik-man"})
        self.assertEqual(mgr._pronunciation_map["Stickman"], "Stik-man")

    def test_creator_tools_thumbnails_highlights_retention_and_exports(self) -> None:
        scenes = [
            {"scene_id": 1, "narration": "Most learners miss this trick?", "background": "CLASSROOM", "emotion": "CONFUSED", "camera": "MEDIUM", "story_role": "setup", "duration": 4.0},
            {"scene_id": 2, "narration": "The reversal changes everything!", "background": "WORKSHOP", "emotion": "EXCITED", "camera": "PUNCH_IN", "story_role": "reversal", "objects": ["FRACTIONS"], "duration": 4.0},
            {"scene_id": 3, "narration": "Practice daily to master.", "background": "HOME", "emotion": "PROUD", "camera": "REVEAL", "story_role": "resolution", "duration": 4.0},
        ]

        hooks = suggest_script_hooks("Fractions", "A teacher explains fractions clearly.")
        self.assertGreaterEqual(len(hooks), 3)
        self.assertTrue(any("Fractions" in h for h in hooks))

        ret = estimate_retention_curve(scenes)
        self.assertTrue(ret["is_heuristic"])
        self.assertIn("not real audience", ret["disclaimer"].lower())
        self.assertEqual(len(ret["points"]), 3)

        hl = identify_highlights(scenes, target_seconds=8.0)
        self.assertGreaterEqual(len(hl["scenes"]), 1)
        self.assertLessEqual(hl["total_duration"], 8.5)
        short = extract_short_format(scenes, target_seconds=8.0)
        self.assertTrue(all(sc.get("camera") != "EXTREME_WIDE" for sc in short))

        with tempfile.TemporaryDirectory() as tmp:
            thumb = generate_thumbnail(
                scenes[:1], Path(tmp) / "thumb.png", style_id="s18_educational_infographic",
                title="FRACTIONS SECRET", brand_handle="@Atharv", width=320, height=180,
            )
            self.assertTrue(thumb.is_file())
            with Image.open(thumb) as im:
                self.assertEqual(im.size, (320, 180))

            seq_dir = Path(tmp) / "seq"
            pngs = export_image_sequence(scenes[:1], seq_dir, width=160, height=160, fps=6, transparent=True, max_frames=4)
            self.assertEqual(len(pngs), 4)
            with Image.open(pngs[0]) as fr:
                self.assertEqual(fr.mode, "RGBA")
                self.assertEqual(fr.getpixel((0, 0))[3], 0)

            alpha_res = export_transparent_video(
                scenes[:1], Path(tmp) / "overlay.webm", width=160, height=160, fps=6, max_frames=4
            )
            self.assertTrue(alpha_res["ok"])
            self.assertGreaterEqual(alpha_res["frames"], 1)

    def test_creator_tools_and_settings_dialogs_offscreen(self) -> None:
        from ui.creator_tools_dialog import CreatorToolsDialog
        from ui.settings_dialog import SettingsDialog

        app = _get_qapp()
        with tempfile.TemporaryDirectory() as tmp:
            dlg = CreatorToolsDialog(
                topic="Quantum Orbit",
                script="Atoms orbit cleanly.",
                scenes=[{"scene_id": 1, "narration": "Atoms orbit cleanly.", "background": "SCIENCE_LAB", "duration": 2.0}],
                output_dir=tmp,
                pronunciation_map={"Quark": "Kwork"},
            )
            dlg._on_analyze_hooks_and_retention()
            self.assertIn("HEURISTIC RETENTION", dlg._insights_box.toPlainText())
            dlg._pron_edit.setPlainText("AI = A I\nQuark = Kwork")
            pmap = dlg.get_pronunciation_map()
            self.assertEqual(pmap["AI"], "A I")
            dlg.close()
            dlg.deleteLater()

            sdlg = SettingsDialog()
            sdlg.load_settings({"creativity_level": 0.85, "animation_intensity": 1.2, "visual_complexity": "rich"})
            vals = sdlg.get_settings()
            self.assertAlmostEqual(vals["creativity_level"], 0.85, places=2)
            self.assertAlmostEqual(vals["animation_intensity"], 1.20, places=2)
            self.assertEqual(vals["visual_complexity"], "rich")
            sdlg.close()
            sdlg.deleteLater()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()

