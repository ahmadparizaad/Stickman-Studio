"""Phase 5 tests: Multi-actor sequential action tracks, walk_to, fall/reaction, ride anchors & gaze tracking."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from animation.kinematics import evaluate_action_tracks
from animation.scene_composer import SceneComposer
from engine.dynamic_object_engine import synthesize_object


class TestV3Choreography(unittest.TestCase):
    def test_sparse_vs_sequential_action_tracks_and_walk_to_fall_react(self) -> None:
        male = {
            "id": "character_001",
            "name": "Alex",
            "gender": "male",
            "start_x": 0.22,
            "action": "STAND",
            "action_tracks": [
                {"start_s": 0.0, "end_s": 2.0, "action": "WALK_TO", "destination": "character_002"},
                {"start_s": 2.0, "end_s": 3.5, "action": "TALK", "emotion": "NEUTRAL"},
                {"start_s": 3.5, "end_s": 5.0, "action": "FALL_DOWN", "emotion": "SURPRISED"},
            ],
        }
        female = {
            "id": "character_002",
            "name": "Maya",
            "gender": "female",
            "start_x": 0.72,
            "action": "STAND",
            "action_tracks": [
                {"start_s": 0.0, "end_s": 3.5, "action": "STAND", "emotion": "NEUTRAL", "gaze_target": "character_001"},
                {"start_s": 3.5, "end_s": 5.0, "action": "LAUGH", "emotion": "HAPPY", "gaze_target": "character_001"},
            ],
        }
        chars = [male, female]
        # Walk converges cleanly beside character_002 without teleporting backwards when falling
        st_start = evaluate_action_tracks(male, chars, 0.0, 5.0)
        st_mid = evaluate_action_tracks(male, chars, 1.0, 5.0)
        st_talk = evaluate_action_tracks(male, chars, 2.5, 5.0)
        st_fall = evaluate_action_tracks(male, chars, 4.5, 5.0)
        self.assertAlmostEqual(st_start["x_frac"], 0.22, places=3)
        self.assertTrue(0.22 < st_mid["x_frac"] < 0.58)
        self.assertAlmostEqual(st_talk["x_frac"], 0.58, places=2)
        self.assertEqual(st_talk["action"], "TALK")
        self.assertEqual(st_fall["action"], "FALL_DOWN")
        self.assertAlmostEqual(st_fall["x_frac"], 0.58, places=2)

        scene = {
            "id": 1,
            "background": "PARK",
            "duration": 5.0,
            "characters": chars,
            "dialogue_tracks": [
                {"speaker_id": "character_001", "text": "What's your name?", "start_s": 2.0, "duration_s": 1.3},
                {"speaker_id": "character_002", "text": "I'm Maya!", "start_s": 3.6, "duration_s": 1.2},
            ],
        }
        comp = SceneComposer(style="s1_rsa_whiteboard", width=320, height=180, fps=6)
        sparse_indices = (0, 14, 27)
        sparse_frames = [f.tobytes() for f in comp.compose_scene_stream(scene, duration=5.0, sample_frames=sparse_indices)]
        all_frames = [f.tobytes() for f in comp.compose_scene_stream(scene, duration=5.0)]
        for idx, b in zip(sparse_indices, sparse_frames):
            self.assertEqual(b, all_frames[idx])

    def test_vehicle_ride_anchor_and_aerial_gaze_follow(self) -> None:
        moto = synthesize_object("A red motorcycle with headlight", glow=True)
        moto["id"] = "obj_moto"
        moto["movement"] = {"type": "drive_left_to_right", "from_x": 0.25, "to_x": 0.75, "y": 0.66}

        plane = synthesize_object("A passenger airplane")
        plane["id"] = "obj_plane"

        scene = {
            "id": 1,
            "background": "CITY",
            "duration": 3.0,
            "characters": [
                {"id": "c1", "gender": "male", "action": "RIDE", "attached_to": "obj_moto", "gaze_target": "obj_plane"},
                {"id": "c2", "gender": "female", "start_x": 0.80, "action": "LOOK_AT", "gaze_target": "obj_plane"},
            ],
            "objects": [moto, plane],
        }
        comp = SceneComposer(style="s1_rsa_whiteboard", width=320, height=180, fps=10)
        frames = list(comp.compose_scene_stream(scene, duration=3.0, sample_frames=(2, 15, 27)))
        self.assertEqual(len(frames), 3)
        self.assertNotEqual(frames[0].tobytes(), frames[2].tobytes())


if __name__ == "__main__":
    unittest.main()

