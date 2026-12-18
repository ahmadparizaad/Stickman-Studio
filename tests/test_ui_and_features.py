"""Headless PySide6 UI/UX and feature integration tests (QT_QPA_PLATFORM=offscreen)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.llm_manager import LLMManager
from tts.tts_manager import TTSManager
from ui.batch_queue_panel import BatchQueuePanel, load_batch_queue, run_batch_queue
from ui.brand_kit_dialog import BrandKitDialog
from ui.main_window import MainWindow
from ui.preview_player import PreviewPlayer
from ui.progress_dialog import ProgressDialog
from ui.settings_dialog import SettingsDialog
from ui.storyboard_dialog import StoryboardDialog
from utils.config_manager import ConfigManager
from video.pipeline import VideoPipeline


def _app() -> QApplication:
    inst = QApplication.instance()
    return inst if inst is not None else QApplication([])


class _DummyPipeline:
    def generate_video(self, params, log_callback=None):
        p = Path(params["out_target"])
        p.write_bytes(b"MP4")
        return str(p)


class TestUIAndFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _app()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.app is not None:
            # processEvents alone does not flush deferred multimedia widget deletion.
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            cls.app.processEvents()

    def test_progress_dialog_failure_not_100_and_settings_flags(self) -> None:
        dlg = ProgressDialog()
        dlg.update_stage("Mixing audio", 48)
        dlg.mark_complete(False, "")
        self.assertEqual(dlg._progress_bar.value(), 48)
        dlg.mark_complete(True, "out.mp4")
        self.assertEqual(dlg._progress_bar.value(), 100)
        dlg.close()
        dlg.deleteLater()

        sd = SettingsDialog()
        sd.load_settings({"enable_editor_badge": True, "auto_export_srt": False, "llm_temperature": 0.5})
        got = sd.get_settings()
        self.assertTrue(got["enable_editor_badge"])
        self.assertFalse(got["auto_export_srt"])
        self.assertAlmostEqual(got["llm_temperature"], 0.5, places=2)
        sd._stop_worker_threads()
        sd.close()
        sd.deleteLater()

    def test_brand_kit_and_storyboard_and_batch_runner(self) -> None:
        bk = BrandKitDialog({"brand_handle": "@Creator", "brand_watermark_enabled": True})
        res = bk.get_brand_kit()
        self.assertEqual(res["brand_handle"], "@Creator")
        self.assertTrue(res["brand_watermark_enabled"])
        bk.close()
        bk.deleteLater()

        sb = StoryboardDialog([{"narration": "Line 1", "emotion": "CALM", "background": "CITY", "camera": "WIDE", "action": "STAND", "duration": 2.5}])
        sb._emo_combo.setCurrentText("HAPPY")
        edited = sb.get_edited_scenes()
        self.assertEqual(edited[0]["emotion"], "HAPPY")
        sb.close()
        sb.deleteLater()

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "batch_out.mp4"
            q_file = Path(tmp) / "queue.json"
            panel = BatchQueuePanel(
                queue_path=q_file,
                pipeline_factory=lambda _c: _DummyPipeline(),
                collect_params_fn=lambda: (False, {"topic": "Batch", "script": "Hello batch.", "out_target": str(out_file)}),
            )
            panel.add_current_project()
            saved = load_batch_queue(q_file)
            self.assertEqual(len(saved), 1)
            results = run_batch_queue(saved, pipeline_factory=lambda _c: _DummyPipeline())
            self.assertEqual(results[0]["status"], "done")
            self.assertTrue(out_file.exists())
            panel.close()
            panel.deleteLater()

    def test_main_window_tabs_mnemonics_mode_sync_and_preview_hud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigManager(app_data_dir=tmp)
            llm = LLMManager()
            tts = TTSManager(models_dir=cfg.get_voices_dir())
            pipe = VideoPipeline(llm, tts, output_dir=cfg.get_output_dir(), temp_dir=cfg.get_temp_dir())
            win = MainWindow(cfg, llm, tts, pipe)

            self.assertIn("&&", win._tabs.tabText(1))
            self.assertIn("&&", win._tabs.tabText(2))
            self.assertIn("&&", win._tabs.tabText(3))
            self.assertEqual(win._tabs.count(), 5)

            win._on_gen_mode_changed(True)
            self.assertEqual(win._style_stack.currentIndex(), 1)
            win._on_gen_mode_changed(False)
            self.assertEqual(win._style_stack.currentIndex(), 0)

            pp = PreviewPlayer()
            self.assertTrue(hasattr(pp, "_safe_zone_btn"))
            self.assertTrue(hasattr(pp, "_srt_btn"))
            pp.stop()
            pp.close()
            pp.deleteLater()
            win.cleanup_workers()
            self.assertFalse(win._startup_status.isActive())
            self.assertFalse(win._startup_update.isActive())
            win.close()
            win.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()

