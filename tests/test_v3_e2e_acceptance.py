"""
Phase 10 E2E Acceptance Scenario:
Executes the complete 15-step workflow from prompt specification end-to-end,
including .stickproj save/reload, undo rain, visual diffs across edits, real
FFmpeg MP4 export with LLM unloading, `-xerror` decode check, and error resilience.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from animation.scene_composer import SceneComposer
from engine.cis_pipeline import _resolve_ffmpeg_bin
from engine.dynamic_object_engine import synthesize_object
from engine.generative_scene_engine import GenerativeSceneEngine
from engine.llm_manager import LLMManager
from engine.scene_copilot import SceneCopilot
from engine.scene_graph import create_scene_graph, to_legacy_scenes
from tts.tts_manager import TTSManager
from ui.storyboard_dialog import StoryboardDialog
from utils.project_store import load_project, save_project
from video.pipeline import VideoPipeline


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


class TestV3EndToEndAcceptance(unittest.TestCase):
    def test_15_step_e2e_acceptance_scenario_and_mp4_export(self) -> None:
        app = _qapp()
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            pdir = troot / "projects"
            odir = troot / "out"
            tmpdir = troot / "tmp"
            vdir = troot / "voices"
            pdir.mkdir(); odir.mkdir(); tmpdir.mkdir(); vdir.mkdir()

            # Step 1: Generate initial scene containing male + female stickmen
            gse = GenerativeSceneEngine(projects_dir=str(pdir))
            graph, scenes = gse.plan(
                "A male stickman and a female stickman stand in the park together.",
                topic="E2E Acceptance",
                duration=6.0,
                seed=17,
            )
            self.assertEqual(len(scenes[0]["characters"]), 2)
            dlg = StoryboardDialog(scenes, style_id="s1_rsa_whiteboard", projects_dir=str(pdir))
            try:
                cop = SceneCopilot(projects_dir=str(pdir))

                def apply_step(cmd: str) -> dict:
                    nonlocal graph
                    cur = create_scene_graph(dlg.get_edited_scenes())
                    res = cop.process_instruction(cur, 0, cmd)
                    self.assertTrue(res["ok"], f"Step failed for {cmd!r}: {res}")
                    dlg._push_undo()
                    dlg._scenes = to_legacy_scenes(res["after_graph"])
                    graph = res["after_graph"]
                    return dlg._scenes[0]

                # Steps 2-11
                apply_step("Add a lamp beside him")
                apply_step("Make the lamp glow")
                apply_step("Make him walk toward the girl")
                apply_step("Make him ask her name")
                apply_step("Make the girl reply")
                apply_step("Make him suddenly fall down")
                apply_step("Generate an airplane and make it fly above both characters")
                apply_step("Make the female character react to his fall")
                sc_rain = apply_step("Add rain")
                self.assertEqual(sc_rain["world"]["weather"], "rain")
                apply_step("Change the camera angle")

                # Step 12: Undo camera + undo rain cleanly, then re-apply camera angle change
                dlg.undo()  # undoes camera change
                dlg.undo()  # Step 12: undoes rain!
                self.assertNotEqual((dlg.get_edited_scenes()[0].get("world") or {}).get("weather"), "rain")
                apply_step("Change the camera angle")  # re-apply camera change cleanly

                # Step 13: Save (.stickproj) and close dialog
                graph_saved = create_scene_graph(dlg.get_edited_scenes(), topic="E2E Acceptance", script="Male meets female in the park.")
                proj_path = save_project(pdir, {"topic": "E2E Acceptance", "script": "Male meets female.", "scene_graph": graph_saved}, snapshot_label="Step 13 Save")
            finally:
                dlg.close()
                dlg.deleteLater()
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                app.processEvents()

            # Step 14: Reopen .stickproj and edit airplane (red + fly right to left)
            reopened = load_project(proj_path)
            cop2 = SceneCopilot(projects_dir=str(pdir))
            edit_res = cop2.process_instruction(reopened["scene_graph"], 0, "Make the airplane red and make it fly from right to left")
            self.assertTrue(edit_res["ok"], edit_res)
            final_scenes = to_legacy_scenes(edit_res["after_graph"])
            plane_after = next(o for o in final_scenes[0]["objects"] if "airplane" in o.get("description", "").lower())
            self.assertEqual(plane_after["color"], "#E53935")
            self.assertEqual(plane_after["movement"]["type"], "fly_right_to_left")

            # Verify visual deltas across distinct time instants of final scene
            comp = SceneComposer(style="s1_rsa_whiteboard", width=320, height=180, fps=8)
            samp = list(comp.compose_scene_stream(final_scenes[0], duration=6.0, sample_frames=(4, 24, 44)))
            self.assertNotEqual(samp[0].tobytes(), samp[2].tobytes())

            # Step 15: Export final MP4 via VideoPipeline (verifying LLM unload + zero-error FFmpeg decode)
            ff = _resolve_ffmpeg_bin()
            if not (ff and (Path(ff).is_file() or shutil.which(ff))):
                self.skipTest("FFmpeg binary unavailable in environment.")
            llm = LLMManager(models_dir=str(troot / "llm"))
            llm.unload = mock.MagicMock()
            tts = TTSManager(models_dir=str(vdir), ffmpeg_path=ff)
            pipe = VideoPipeline(llm, tts, ffmpeg_path=ff, output_dir=str(odir), temp_dir=str(tmpdir))
            out_mp4 = pipe.generate_video({
                "topic": "E2E Acceptance",
                "script": "A male and female meet in the park.",
                "preplanned_scenes": final_scenes,
                "style": "s1_rsa_whiteboard",
                "format": "16:9",
                "resolution": "720p",
                "fps": 12,
                "preview_mode": True,
                "unload_llm": True,
                "use_hardware_encoding": False,
            })
            self.assertIsNotNone(out_mp4)
            self.assertTrue(Path(out_mp4).is_file())
            self.assertGreater(Path(out_mp4).stat().st_size, 5000)
            llm.unload.assert_called()

            # Real FFmpeg decode check with -xerror
            chk = subprocess.run(
                [ff, "-v", "error", "-xerror", "-i", out_mp4, "-f", "null", "-"],
                capture_output=True, text=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertEqual(chk.returncode, 0, chk.stderr)

    def test_unseen_objects_cancellation_and_corrupted_llm_recovery(self) -> None:
        # Unseen objects + GSE + malformed LLM GBNF recovery + cancelled generation
        mock_llm = mock.MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_structured_json.return_value = None  # simulates exhausted invalid output
        gse = GenerativeSceneEngine(llm_manager=mock_llm)
        graph, scenes = gse.plan("She adjusts a bronze astrolabe beside a geothermal lantern in the mountains.", duration=8.0)
        self.assertGreaterEqual(len(scenes), 1)
        obj = synthesize_object("a bronze astrolabe")
        self.assertEqual(obj["asset"], "VECTOR")
        # Cancellation leaves pipeline clean
        pipe = VideoPipeline(LLMManager(), TTSManager(models_dir=tempfile.gettempdir()), output_dir=tempfile.gettempdir())
        pipe._cancel_event.set()
        self.assertTrue(pipe._cancel_check())


if __name__ == "__main__":
    unittest.main()
