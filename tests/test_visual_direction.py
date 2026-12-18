"""Offline visual director tests with isolated SQLite files and real Pillow frames."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from animation.scene_composer import SceneComposer
from engine.scene_contract import validate_scene
from engine.visual_direction import (Direction, candidates, fingerprint, frame_hash, moving_preview,
                                     similarity, visual_similarity)
from engine.visual_memory import VisualMemory


class VisualDirectionTests(unittest.TestCase):
    def setUp(self):
        self.scene = validate_scene({"narration": "PRIVATE_TEXT", "background": "PARK", "duration": 2,
                                     "characters": [{"action": "THINK", "start_x": .4, "end_x": .45}]})
        self.probe = SceneComposer("s1_rsa_whiteboard", 288, 288, fps=12)

    def samples(self, sc):
        return list(moving_preview(self.probe, sc))

    def test_fingerprint_and_render_calibration(self):
        dna = fingerprint(self.scene)
        cosmetic = dict(self.scene, background="CITY", camera="WIDE", accent_color="#ffcc00")
        self.assertGreater(similarity(dna, fingerprint(cosmetic)), .86)
        other = validate_scene(dict(self.scene, characters=[{"action": "RUN", "start_x": .1, "end_x": .8}]))
        self.assertLess(similarity(dna, fingerprint(other)), .86)
        samples = self.samples(self.scene)
        bits = frame_hash(samples)
        self.assertEqual(visual_similarity(bits, frame_hash(self.samples(self.scene))), 1)
        self.assertLess(visual_similarity(bits, frame_hash(self.samples(other))), .82)
        full = self.probe.compose_scene(self.scene, 2)
        for sample, i in zip(samples, (5, 12, 18)):
            self.assertEqual(sample.tobytes(), full[i].tobytes())

    def test_retry_cap_and_cancellation(self):
        frames = self.samples(self.scene)
        logs = []
        director = Direction({"resource_profile": "balanced"}, "moving", logs.append)
        director.choose(self.scene, lambda _: frames, lambda: False)
        director.choose(self.scene, lambda _: frames, lambda: False)
        self.assertEqual(director.accepted[-1][2], 3)
        self.assertIn("visually similar", logs[-1])
        self.assertIsNone(director.choose(self.scene, self.samples, lambda: True))
        self.assertEqual(len(director.accepted), 2)
        self.assertEqual(len(list(candidates(dict(self.scene, continuous_action=True), 5))), 1)
        disabled = Direction({"preplanned_scenes": [self.scene]}, "moving", self.fail)
        self.assertIs(disabled.choose(self.scene, self.fail, lambda: False), self.scene)

    def test_project_isolation_opt_in_limit_and_reset(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "history.db"
            memory = VisualMemory(p, limit=2)
            params = {"scene_memory": True, "project_id": "PRIVATE_TITLE"}
            direction = Direction(params, "moving", self.fail, memory)
            direction.choose(self.scene, self.samples, lambda: False)
            self.assertEqual(memory.recent("PRIVATE_TITLE", "moving"), [])
            direction.finish()
            self.assertEqual(len(VisualMemory(p).recent("PRIVATE_TITLE", "moving")), 1)
            self.assertEqual(memory.recent("another", "moving", True), [])
            memory.record("another", "moving", True, direction.accepted * 3)
            self.assertEqual(len(memory.recent("PRIVATE_TITLE", "moving", True)), 2)
            self.assertFalse(memory.recent("PRIVATE_TITLE", "moving"))
            self.assertNotIn(b"PRIVATE", p.read_bytes())
            memory.reset("another")
            self.assertFalse(memory.recent("another", "moving"))
            memory.reset()

    def test_seeds_and_relevance(self):
        literal = dict(self.scene, _explicit_action=True)
        self.assertEqual(list(candidates(literal, 17)), list(candidates(literal, 17)))
        self.assertNotEqual(list(candidates(literal, 17)), list(candidates(literal, 71)))
        for sc, _ in candidates(literal, 2):
            self.assertEqual(sc["characters"][0]["action"], "THINK")
            self.assertEqual(sc["background"], "PARK")

    def test_settings_round_trip(self):
        from PySide6.QtWidgets import QApplication
        from ui.settings_dialog import SettingsDialog
        app = QApplication.instance() or QApplication([])
        dialog = SettingsDialog()
        try:
            cfg = {"resource_profile": "high", "generation_seed": 234, "scene_memory": True,
                   "global_memory": True, "auto_repair": True, "visual_diversity": .55}
            dialog.load_settings(cfg)
            for key, val in cfg.items():
                self.assertEqual(dialog.get_settings()[key], val)
            dialog._memory.setChecked(False)
            self.assertFalse(dialog.get_settings()["global_memory"])
        finally:
            dialog._stop_worker_threads()
            dialog.close()
            dialog.deleteLater()
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()


    def test_corrupt_history_and_bounded_restore(self):
        from contextlib import closing
        with TemporaryDirectory() as tmp:
            memory = VisualMemory(Path(tmp)/"history.db")
            with closing(memory.connect()) as db, db:
                db.execute("INSERT INTO visuals(mode,shared,dna,pixels) VALUES ('cis',1,'[]','0')")
            logs = []
            d = Direction(dict(scene_memory=True, global_memory=True, resource_profile="low"), "cis", logs.append, memory)
            self.assertIsNone(d.memory)
            self.assertIn("unavailable", logs[0])
            frames = self.samples(self.scene)
            d.choose(self.scene, lambda _: frames, lambda: False)
            sampled, restored = [], []
            chosen = d.choose(self.scene, lambda s: sampled.append(s) or frames, lambda: False, restored.append)
            self.assertEqual(len(sampled), 2)
            self.assertIs((restored or sampled)[-1], chosen)
