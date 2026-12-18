"""Phase 6 tests: Scene Copilot, Structured Edit Operations, Coreference, Ambiguity & Timestamps."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.edit_operations import apply_operations_transactional
from engine.scene_copilot import SceneCopilot
from engine.scene_graph import create_scene_graph


class TestV3SceneCopilot(unittest.TestCase):
    def _base_graph(self):
        return create_scene_graph([
            {
                "id": "scene_001",
                "narration": "A male and female meet.",
                "background": "PARK",
                "duration": 6.0,
                "characters": [
                    {"id": "character_001", "name": "Alex", "gender": "male", "start_x": 0.30, "end_x": 0.30},
                    {"id": "character_002", "name": "Maya", "gender": "female", "start_x": 0.72, "end_x": 0.72},
                ],
            },
            {
                "id": "scene_002",
                "narration": "Later at the office.",
                "background": "OFFICE",
                "duration": 16.0,
                "characters": [{"id": "character_001", "name": "Alex", "gender": "male", "start_x": 0.50}],
            },
        ])

    def test_copilot_sequence_lamp_glow_walk_dialogue_fall_airplane_and_rollback(self) -> None:
        cop = SceneCopilot()
        g = self._base_graph()

        # 1. Add a lamp beside him -> 2. Make the lamp glow -> 3. Walk toward girl -> 4. Ask name -> 5. Reply -> 6. Fall -> 7. Airplane -> 8. Camera zoom
        for cmd in (
            "Add a lamp beside him",
            "Make the lamp glow",
            "Make him walk toward the girl",
            "Make him ask her name",
            "Make the girl answer him",
            "Make him suddenly fall down",
            "Make an airplane fly across the sky above both characters",
            "Make both characters look at the airplane",
            "Make the camera zoom into his face",
            "Change the background into a railway station",
        ):
            res = cop.process_instruction(g, 0, cmd)
            self.assertTrue(res["ok"], f"{cmd} failed: {res}")
            g = res["after_graph"]

        sc0 = g["scenes"][0]
        self.assertEqual(sc0["background"], "STATION")
        self.assertEqual(sc0["camera"], "CLOSE_UP")
        self.assertTrue(any(o.get("glow") and "lamp" in o.get("description", "").lower() for o in sc0["objects"]))
        plane = next(o for o in sc0["objects"] if "airplane" in o.get("description", "").lower())
        self.assertEqual(plane["movement"]["type"], "fly_left_to_right")
        self.assertGreaterEqual(len(sc0["dialogue_tracks"]), 2)
        acts = [tr["action"] for tr in sc0["characters"][0]["action_tracks"]]
        self.assertIn("WALK_TO", acts)
        self.assertIn("FALL_DOWN", acts)
        self.assertEqual(sc0["characters"][1]["gaze_target"], plane["id"])

        # Transactional rollback on invalid operation never mutates existing graph
        bad = apply_operations_transactional(g, 0, [{"type": "invalid_op_xxx"}])
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["graph"]["scenes"][0]["background"], "STATION")

    def test_compound_selected_object_previous_color_clarify_and_timestamps(self) -> None:
        cop = SceneCopilot()
        g = self._base_graph()
        res1 = cop.process_instruction(g, 0, "Add a motorcycle beside him")
        self.assertTrue(res1["ok"])
        moto_id = res1["after_graph"]["scenes"][0]["objects"][0]["id"]
        g = res1["after_graph"]

        # Compound instruction targeting selected motorcycle
        res2 = cop.process_instruction(g, 0, "Make it red, turn on its headlights, and make the stickman ride it", selected_entity_id=moto_id)
        self.assertTrue(res2["ok"])
        g = res2["after_graph"]
        sc0 = g["scenes"][0]
        self.assertEqual(sc0["objects"][0]["color"], "#E53935")
        self.assertTrue(sc0["objects"][0]["glow"])
        self.assertEqual(sc0["characters"][0]["action"], "RIDE")

        # Previous color restore ("Change it back to the previous color")
        res_prev = cop.process_instruction(g, 0, "Change it back to the previous color", selected_entity_id=moto_id)
        self.assertTrue(res_prev["ok"])
        self.assertNotEqual(res_prev["after_graph"]["scenes"][0]["objects"][0]["color"], "#E53935")

        # Ambiguity clarification when two objects exist and neither is selected nor remembered
        g_ambig = cop.process_instruction(g, 0, "Add a lamp beside him")["after_graph"]
        cop_fresh = SceneCopilot()
        clarify_res = cop_fresh.process_instruction(g_ambig, 0, "Make it blue")
        self.assertEqual(clarify_res["status"], "clarify")
        self.assertEqual(len(clarify_res["clarification_candidates"]), 2)

        # Global timestamp edit ("At 00:08, ... and at 00:10 make an airplane fly past") -> lands in Scene 2 (start=6s)
        ts_res = cop.process_instruction(g, 0, "At 00:08, make the character look toward the sky, and at 00:10 make an airplane fly past")
        self.assertTrue(ts_res["ok"])
        self.assertEqual(ts_res["scene_idx"], 1)
        sc1 = ts_res["after_graph"]["scenes"][1]
        self.assertEqual(sc1["characters"][0]["action_tracks"][-1]["action"], "LOOK_AT")
        self.assertEqual(sc1["objects"][-1]["movement"]["type"], "fly_left_to_right")

    def test_llm_structured_fallback_for_unmatched_command(self) -> None:
        mock_llm = mock.MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_structured_json.return_value = {
            "scene_id": "scene_001",
            "operations": [{"type": "extend_scene", "delta_seconds": 4.0}],
        }
        cop = SceneCopilot(llm_manager=mock_llm)
        g = self._base_graph()
        res = cop.process_instruction(g, 0, "Give the opening moment some extra breathing room")
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(res["after_graph"]["scenes"][0]["duration"], 10.0, places=2)


if __name__ == "__main__":
    unittest.main()

