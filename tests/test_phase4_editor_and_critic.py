"""Phase 4 regression tests: VisualCritic, NL editing, project recovery, and StoryboardDialog."""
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

from engine.nl_editor import apply_nl_command
from engine.quality_control import QualityControlValidator
from engine.visual_critic import VisualCritic
from utils.project_store import (
    check_crash_recovery,
    load_project,
    load_reusable_templates,
    mark_clean_shutdown,
    restore_version,
    save_project,
    save_reusable_template,
    write_autosave,
)


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


class TestPhase4EditorAndCritic(unittest.TestCase):
    def test_visual_critic_honesty_cv_and_bounded_repair(self) -> None:
        scenes = [
            {
                "scene_id": 1,
                "narration": "He lost everything and cried.",
                "background": "HOME",
                "duration": 0.4,  # out of bounds
                "emotion": "EXCITED",
                "effects": ["CONFETTI"],
                "characters": [
                    {"id": "a", "action": "CRY", "start_x": 0.48, "end_x": 0.48},
                    {"id": "b", "action": "STAND", "start_x": 0.50, "end_x": 0.50},
                ],
            },
            {
                "scene_id": 2,
                "narration": "Then they rebuilt together.",
                "background": "WORKSHOP",
                "duration": 3.0,
                "emotion": "CALM",
                "characters": [{"id": "a", "action": "BUILD", "start_x": 0.5, "end_x": 0.5}],
            },
        ]

        # Metadata-only check must report evaluation_mode="metadata_only"
        meta_rep = VisualCritic.review_storyboard(scenes)
        self.assertEqual(meta_rep["evaluation_mode"], "metadata_only")
        self.assertFalse(meta_rep["reviewed_frames"])
        self.assertIn("scene_duration_out_of_bounds", meta_rep["scene_reports"][0]["issues"])
        self.assertIn("character_collision", meta_rep["scene_reports"][0]["issues"])
        self.assertIn("emotion_mismatch_with_script", meta_rep["scene_reports"][0]["issues"])

        # Real blank frame must trigger blank_or_flat_frame and metadata_and_frames
        blank = Image.new("RGB", (128, 128), (20, 20, 20))
        frame_rep = VisualCritic.review_storyboard(scenes, frames_by_scene={0: [blank]})
        self.assertEqual(frame_rep["evaluation_mode"], "metadata_and_frames")
        self.assertTrue(frame_rep["reviewed_frames"])
        self.assertIn("blank_or_flat_frame", frame_rep["scene_reports"][0]["issues"])

        # QualityControlValidator auto-repairs collision, transition, duration, and emotion
        ok, repaired, _logs = QualityControlValidator.validate_and_repair(
            scenes, sentence_audio=[{"duration": 2.0}, {"duration": 2.5}], auto_repair=True
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(repaired[0]["duration"], 2.0)
        self.assertNotIn("CONFETTI", repaired[0]["effects"])
        xs = [c["start_x"] for c in repaired[0]["characters"]]
        self.assertGreaterEqual(abs(xs[0] - xs[1]), 0.14)
        self.assertEqual(QualityControlValidator.last_critic_report["evaluation_mode"], "metadata_only")

    def test_nl_editing_commands_preserve_unrelated_scenes(self) -> None:
        base = [
            {
                "scene_id": 1,
                "narration": "Ravi stood in the office.",
                "background": "OFFICE",
                "camera": "MEDIUM",
                "emotion": "NEUTRAL",
                "duration": 3.0,
                "characters": [{"id": "person_a", "name": "Ravi", "action": "STAND", "start_x": 0.5, "end_x": 0.5}],
            },
            {
                "scene_id": 2,
                "narration": "Mira walked home.",
                "background": "HOME",
                "camera": "WIDE",
                "emotion": "CALM",
                "duration": 3.0,
                "characters": [{"id": "person_a", "name": "Mira", "action": "WALK_RIGHT", "start_x": 0.3, "end_x": 0.7}],
            },
        ]

        s1, _m1, ok1 = apply_nl_command(base, 0, "Make the character look disappointed")
        self.assertTrue(ok1)
        self.assertEqual(s1[0]["emotion"], "SAD")
        self.assertEqual(s1[1], base[1])

        s2, _m2, ok2 = apply_nl_command(s1, 0, "Add rain and dark clouds")
        self.assertTrue(ok2)
        self.assertEqual(s2[0]["world"]["weather"], "rain")
        self.assertEqual(s2[0]["world"]["light"], "night")

        s3, _m3, ok3 = apply_nl_command(s2, 0, "Replace this background with a city")
        self.assertTrue(ok3)
        self.assertEqual(s3[0]["background"], "CITY")

        s4, _m4, ok4 = apply_nl_command(s3, 0, "Change the camera to a close-up")
        self.assertTrue(ok4)
        self.assertEqual(s4[0]["camera"], "CLOSE_UP")
        self.assertTrue(s4[0]["locked"])

        s5, _m5, ok5 = apply_nl_command(s4, 0, "Add a second character and make the animation smoother")
        self.assertTrue(ok5)
        self.assertEqual(len(s5[0]["characters"]), 2)
        self.assertEqual(s5[0]["easing"], "ease_in_out")

        s6, _m6, ok6 = apply_nl_command(s5, 0, "Regenerate this scene with a completely different visual concept")
        self.assertTrue(ok6)
        self.assertNotEqual(s6[0]["variant_seed"], s5[0].get("variant_seed"))
        self.assertEqual(s6[1], base[1])

    def test_project_round_trip_version_history_templates_and_crash_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "projects"
            state1 = {
                "topic": "Fractions",
                "script": "A teacher explains fractions.",
                "duration": 30,
                "style": "s1_rsa_whiteboard",
                "preplanned_scenes": [{"scene_id": 1, "narration": "A teacher explains fractions.", "background": "CLASSROOM"}],
            }
            proj_path = save_project(pdir, state1, snapshot_label="Initial")
            state2 = dict(state1, script="Updated script!", preplanned_scenes=[{"scene_id": 1, "narration": "Updated script!", "background": "SCIENCE_LAB"}])
            save_project(pdir, state2, project_path=proj_path, snapshot_label="Edit 2")

            loaded = load_project(proj_path)
            self.assertEqual(len(loaded["version_history"]), 2)
            self.assertEqual(loaded["preplanned_scenes"][0]["background"], "SCIENCE_LAB")

            restored = restore_version(proj_path, 0)
            self.assertEqual(restored["script"], "A teacher explains fractions.")
            self.assertEqual(restored["preplanned_scenes"][0]["background"], "CLASSROOM")

            # Crash recovery only triggers on unclean autosave
            write_autosave(pdir, state2, dirty=True)
            rec = check_crash_recovery(pdir)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["topic"], "Fractions")
            mark_clean_shutdown(pdir)
            self.assertIsNone(check_crash_recovery(pdir))

            # Reusable templates
            save_reusable_template(pdir, "Lab Hero", state2["preplanned_scenes"][0])
            tpls = load_reusable_templates(pdir)
            self.assertEqual(len(tpls), 1)
            self.assertEqual(tpls[0]["name"], "Lab Hero")

    def test_storyboard_dialog_undo_redo_keyframes_and_critic_offscreen(self) -> None:
        app = _get_qapp()
        from ui.storyboard_dialog import StoryboardDialog

        with tempfile.TemporaryDirectory() as tmp:
            dlg = StoryboardDialog(
                [
                    {"scene_id": 1, "narration": "First beat.", "background": "OFFICE", "camera": "MEDIUM", "emotion": "CALM", "action": "STAND", "duration": 2.5},
                    {"scene_id": 2, "narration": "Second beat.", "background": "PARK", "camera": "WIDE", "emotion": "HAPPY", "action": "WALK_RIGHT", "duration": 3.0},
                ],
                projects_dir=tmp,
            )
            self.assertEqual(len(dlg.get_edited_scenes()), 2)

            dlg.duplicate_current_scene()
            self.assertEqual(len(dlg.get_edited_scenes()), 3)
            dlg.undo()
            self.assertEqual(len(dlg.get_edited_scenes()), 2)
            dlg.redo()
            self.assertEqual(len(dlg.get_edited_scenes()), 3)
            dlg.delete_current_scene()
            self.assertEqual(len(dlg.get_edited_scenes()), 2)

            dlg._scene_list.setCurrentRow(0)
            dlg._nl_edit.setText("Change camera to extreme close-up")
            dlg.apply_nl_instruction()
            self.assertEqual(dlg.get_edited_scenes()[0]["camera"], "EXTREME_CLOSE")

            dlg._start_x_spin.setValue(0.25)
            dlg._end_x_spin.setValue(0.75)
            dlg._attach_asset_to_scene()
            self.assertTrue(len(dlg.get_edited_scenes()[0].get("objects", [])) >= 1)

            dlg.run_visual_critic()
            self.assertIn("metadata_and_frames", dlg._status_lbl.text())

            dlg.close()
            dlg.deleteLater()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()

    def test_main_window_autosave_crash_recovery_and_project_round_trip(self) -> None:
        from engine.llm_manager import LLMManager
        from tts.tts_manager import TTSManager
        from ui.main_window import MainWindow
        from utils.config_manager import ConfigManager
        from video.pipeline import VideoPipeline

        app = _get_qapp()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigManager(app_data_dir=tmp)
            llm = LLMManager()
            tts = TTSManager(models_dir=cfg.get_voices_dir())
            pipe = VideoPipeline(llm, tts, output_dir=cfg.get_output_dir(), temp_dir=cfg.get_temp_dir())

            # Simulate prior unclean crash autosave with unsaved script + edited scenes
            write_autosave(cfg.get_projects_dir(), {
                "topic": "Recovered Topic",
                "script": "Mira fixed the rocket.",
                "preplanned_scenes": [{"scene_id": 1, "narration": "Mira fixed the rocket.", "background": "SCIENCE_LAB"}],
            }, dirty=True)

            # Even outside offscreen mode, __init__ must not block on QMessageBox behind splash screen
            from unittest import mock
            prev_plat = os.environ.pop("QT_QPA_PLATFORM", None)
            try:
                with mock.patch("ui.main_window.QMessageBox.question") as q_mock:
                    win = MainWindow(cfg, llm, tts, pipe)
                    q_mock.assert_not_called()
            finally:
                if prev_plat is not None:
                    os.environ["QT_QPA_PLATFORM"] = prev_plat

            self.assertIsNotNone(win._recoverable_session)
            self.assertTrue(win.recover_session(restore=True))
            self.assertEqual(win._topic_edit.text(), "Recovered Topic")
            self.assertEqual(len(win._edited_scenes), 1)
            saved_path = win.save_current_project(snapshot_label="Test Save")
            self.assertIsNotNone(saved_path)
            self.assertTrue(Path(saved_path).is_file())
            win.close()
            self.assertIsNone(check_crash_recovery(cfg.get_projects_dir()))
            win.deleteLater()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()


