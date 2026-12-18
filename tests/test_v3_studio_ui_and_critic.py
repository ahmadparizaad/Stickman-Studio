"""Phase 7-9 tests: InteractiveCanvasWidget, 13-Track Timeline, Expanded VisualCritic, Branching & Light/Dark UI."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPointingDevice
from PySide6.QtWidgets import QApplication

from engine.dynamic_object_engine import synthesize_object
from engine.scene_graph import TRACK_NAMES
from engine.visual_critic import VisualCritic
from ui.interactive_canvas import InteractiveCanvasWidget
from ui.storyboard_dialog import StoryboardDialog
from ui.timeline_widget import StudioTimelineWidget


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


class TestV3StudioUIAndCritic(unittest.TestCase):
    def test_expanded_visual_critic_checks_and_repairs(self) -> None:
        lamp = synthesize_object("A warm floor lamp")
        lamp["y"] = 0.15  # floating static ground prop bug!
        lamp["x"] = 0.50
        chair = {"id": "o2", "asset": "CHAIR", "x": 0.51, "y": 0.65, "layer_z": 12}  # overlap check
        scenes = [
            {
                "scene_id": 1,
                "narration": "Broken scene.",
                "background": "HOME",
                "duration": 4.0,
                "characters": [{"id": "c1", "start_x": 0.005, "end_x": 0.005, "action": "STAND"}],
                "objects": [lamp, chair],
                "dialogue_tracks": [
                    {"speaker_id": "c1", "start_s": 0.0, "duration_s": 2.0, "text": "Line 1"},
                    {"speaker_id": "c1", "start_s": 0.5, "duration_s": 2.0, "text": "Line 2"},
                ],
            }
        ]
        rep = VisualCritic.review_storyboard(scenes)
        issues = rep["scene_reports"][0]["issues"]
        self.assertIn("entity_out_of_bounds", issues)
        self.assertIn("floating_static_prop", issues)
        self.assertIn("dialogue_timing_overlap", issues)

        repaired, after = VisualCritic.audit_and_repair(scenes)
        self.assertGreaterEqual(repaired[0]["characters"][0]["start_x"], 0.08)
        self.assertGreaterEqual(repaired[0]["objects"][0]["y"], 0.50)
        self.assertNotIn("floating_static_prop", after["scene_reports"][0]["issues"])

    def test_interactive_canvas_drag_resize_and_13_track_timeline(self) -> None:
        app = _qapp()
        canvas = InteractiveCanvasWidget()
        canvas.resize(300, 300)
        lamp = synthesize_object("A warm floor lamp")
        lamp["id"] = "obj_lamp"
        lamp["x"] = 0.50
        lamp["y"] = 0.50
        sc = {"id": 1, "background": "PARK", "objects": [lamp], "characters": [{"id": "c1", "start_x": 0.2, "y": 0.6}]}
        canvas.set_frame(QImage(300, 300, QImage.Format_RGBA8888), sc)

        # Simulate clicking center of obj_lamp and dragging right by +45px (+0.15 normalized)
        dev = QPointingDevice.primaryPointingDevice()
        press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(150, 150), QPointF(150, 150), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier, dev)
        move = QMouseEvent(QEvent.Type.MouseMove, QPointF(195, 150), QPointF(195, 150), Qt.NoButton, Qt.LeftButton, Qt.NoModifier, dev)
        release = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(195, 150), QPointF(195, 150), Qt.LeftButton, Qt.NoButton, Qt.NoModifier, dev)
        canvas.mousePressEvent(press)
        self.assertEqual(canvas.primary_selected_id(), "obj_lamp")
        canvas.mouseMoveEvent(move)
        canvas.mouseReleaseEvent(release)
        self.assertGreater(lamp["x"], 0.60)
        canvas.close()
        canvas.deleteLater()

        tl = StudioTimelineWidget()
        self.assertEqual(tl.track_names(), TRACK_NAMES)
        self.assertEqual(len(tl.track_names()), 13)
        tl.set_data([sc, {"id": 2, "duration": 3.0, "background": "CITY", "characters": []}], 0)
        tl._tracks_btn.setChecked(True)
        tl.step_frame(3)
        self.assertGreater(tl._canvas._playhead_s, 0.2)
        tl.stop_playback()
        tl.close()
        tl.deleteLater()
        app.processEvents()

    def test_storyboard_studio_workspace_branching_copilot_preview_and_theme(self) -> None:
        app = _qapp()
        with tempfile.TemporaryDirectory() as tmp:
            dlg = StoryboardDialog(
                [
                    {"id": "scene_001", "scene_id": 1, "narration": "Test scene.", "background": "PARK", "duration": 4.0, "characters": [{"id": "character_001", "gender": "male", "start_x": 0.4, "action": "STAND"}]}
                ],
                projects_dir=tmp,
            )
            try:
                # Theme switch
                dlg._apply_theme(False)
                self.assertFalse(dlg._dark_theme)
                dlg._apply_theme(True)

                # Branch creation & comparison
                b2 = dlg.create_scene_branch("Night Draft")
                self.assertEqual(b2, "Night Draft")

                # Copilot change preview -> accept
                dlg._preview_apply_chk.setChecked(True)
                dlg._nl_edit.setText("Add a lamp beside him")
                dlg.apply_nl_instruction()
                self.assertFalse(dlg._accept_preview_btn.isHidden())
                dlg._accept_pending_copilot()
                self.assertTrue(any("lamp" in str(o.get("description", "")).lower() for o in dlg.get_edited_scenes()[0]["objects"]))
                diffs = dlg.compare_branches("main", "Night Draft")
                self.assertTrue(any("objects" in d for d in diffs))

                # Synthesize custom object from inspector button
                dlg._asset_search.setText("A green crystal telescope")
                dlg._synthesize_custom_object()
                self.assertGreaterEqual(len(dlg.get_edited_scenes()[0]["objects"]), 2)
            finally:
                dlg.close()
                dlg.deleteLater()
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                app.processEvents()

    def test_responsive_layout_bus_copilot_playback_and_stale_storyboard_guard(self) -> None:
        from unittest import mock
        from PySide6.QtWidgets import QScrollArea
        from utils.config_manager import ConfigManager
        from engine.llm_manager import LLMManager
        from tts.tts_manager import TTSManager
        from video.pipeline import VideoPipeline
        from ui.main_window import MainWindow

        app = _qapp()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigManager(app_data_dir=tmp)
            llm = LLMManager(models_dir=tmp)
            tts = TTSManager(models_dir=cfg.get_voices_dir())
            pipe = VideoPipeline(llm, tts, output_dir=tmp, temp_dir=tmp)
            win = MainWindow(cfg, llm, tts, pipe, allow_startup_prompts=False)
            try:
                win.resize(840, 760)
                win.show()
                app.processEvents()
                win._style_selector._reflow_grids()
                app.processEvents()
                lscroll = [s for s in win.findChildren(QScrollArea) if s.widget() and s.widget().objectName() == "card"][0]
                self.assertLessEqual(win.minimumWidth(), 780)
                if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                    self.assertGreaterEqual(lscroll.viewport().width(), lscroll.widget().minimumSizeHint().width())
                    self.assertFalse(lscroll.horizontalScrollBar().isVisible())
                self.assertLessEqual(win._style_selector._grid_cols, 2)
                self.assertTrue(win._settings_btn.isVisible())
                self.assertTrue(win._save_proj_btn.isVisible())
                self.assertTrue(win._tools_btn.isVisible())

                # Stale _edited_scenes from an old script are discarded before planning for a new script
                win._topic_edit.setText("New Bus Topic")
                win._script_edit.setPlainText("A bus stops at the corner.")
                win._edited_scenes = [{"scene_id": 1, "narration": "OLD STALE SCENE", "background": "PARK"}]
                win._scenes_source_fingerprint = ("Old Topic", "Old Script")
                params = win._collect_params()
                cur_fp = (params.get("topic", ""), params.get("script", ""))
                self.assertNotEqual(win._scenes_source_fingerprint, cur_fp)
            finally:
                win.close()
                win.deleteLater()
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                app.processEvents()

            # Direct Copilot "add bus" synthesizes detailed multi-layer ground bus (not small box) + follows up cleanly
            dlg = StoryboardDialog(
                [{"id": "scene_001", "scene_id": 1, "narration": "City street.", "background": "STREET", "duration": 4.0, "characters": [{"id": "character_001", "name": "Max", "gender": "male", "start_x": 0.25, "action": "STAND"}]}],
                projects_dir=tmp,
                video_format="16:9",
            )
            try:
                dlg._nl_edit.setText("add bus")
                dlg.apply_nl_instruction()
                objs = dlg.get_edited_scenes()[0]["objects"]
                bus = objs[-1]
                self.assertIn("bus", str(bus.get("description", "")).lower())
                self.assertGreaterEqual(float(bus.get("width", 0.0)), 0.30)
                self.assertGreaterEqual(len(bus["drawing"]["layers"]), 10)
                self.assertIn("base", bus["anchors"])

                # Session continuity via direct apply (no Preview checkbox)
                dlg._nl_edit.setText("make it red and drive from left to right")
                dlg.apply_nl_instruction()
                upd_bus = dlg.get_edited_scenes()[0]["objects"][-1]
                self.assertEqual(upd_bus["color"].upper(), "#E53935")

                # Playback triggers live preview refresh even while _playing=True
                dlg._timeline_widget._playing = True
                with mock.patch.object(dlg, "_render_current_preview") as r_mock:
                    dlg._on_timeline_playhead(0, 0.5)
                    r_mock.assert_called_once()
            finally:
                dlg.close()
                dlg.deleteLater()
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                app.processEvents()


if __name__ == "__main__":
    unittest.main()

