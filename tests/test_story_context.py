"""Continuity regressions through both production planners."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine.cis_storyboard_planner import CISStoryboardPlanner
from engine.scene_planner import ScenePlanner
from engine.script_intelligence import ScriptIntelligenceEngine as Script
from engine.semantic_scene_brain import SemanticSceneBrain
from engine.smart_video_director import SmartVideoDirector
from engine.visual_direction import candidates

STORY = "Mira picks up a book in the library. She gives it to Ravi. Ravi walks to the park. He smiles."


@patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain())
class ContextTests(unittest.TestCase):
    def test_two_planners_track_owner_and_location(self, _):
        for board in (ScenePlanner(None).plan_scenes(STORY),
                      [s["stage"] for s in CISStoryboardPlanner().plan(STORY)]):
            self.assertEqual([s["scene_id"] for s in board], [1, 2, 3, 4])
            self.assertEqual([s["background"] for s in board], ["LIBRARY", "LIBRARY", "PARK", "PARK"])
            leads = [s["characters"][0] for s in board]
            self.assertEqual([c["name"] for c in leads], ["Mira", "Mira", "Ravi", "Ravi"])
            self.assertEqual([c["held_object"] for c in leads], ["BOOK"]*4)
            self.assertEqual([c["action"] for c in board[1]["characters"]], ["GIVE", "RECEIVE"])
            self.assertEqual(board[1]["characters"][1]["id"], leads[2]["id"])
            self.assertEqual(board[1]["characters"][1]["color"], leads[2]["color"])
            self.assertEqual(len(list(candidates(board[1], 1))), 1)
            self.assertEqual(leads[-1]["emotion"], "HAPPY")

    def test_named_dialogue_and_mood(self, _):
        text = "Ravi: Can you hear me?\nIra: I am nervous.\nRavi: We have time.\nIra: I feel relieved."
        board = ScenePlanner(None).plan_scenes(text, name1="Ravi", name2="Ira")
        self.assertEqual([s["speaker"] for s in board], [1, 2, 1, 2])
        last = board[-1]["characters"][0]
        self.assertEqual(last["prior_emotion"], "NERVOUS")
        self.assertEqual(last["emotion"], "HAPPY")
        self.assertTrue(last["speaking"])
        self.assertEqual(board[0]["characters"][1]["name"], "Ira")
        self.assertFalse(board[0]["characters"][1]["speaking"])

    def test_visual_hint_and_short_beats(self, _):
        beats = Script.parse_script_to_story_beats("[Visual: walks in the forest] Wait! Stop. She cried.")
        self.assertEqual([b["narration"] for b in beats], ["Wait!", "Stop.", "She cried."])
        sc = Script.plan_visual_for_beat(beats[0])
        self.assertEqual(sc["narration"], "Wait!")
        self.assertEqual(sc["characters"][0]["action"], "WALK_RIGHT")
        self.assertEqual(sc["background"], "NATURE_FOREST")
        self.assertNotIn("CONFETTI", SmartVideoDirector.analyze_narrative_beat("She cried.", 2, 3)["effects"])

    def test_one_word_and_long_story(self, _):
        text = " ".join(["Mira walks in the park. She waves goodbye."] * 75)
        beats = Script.parse_script_to_story_beats(text)
        self.assertEqual(len(beats), 150)
        self.assertEqual(beats[-1]["context"]["name"], "Mira")
        self.assertEqual(beats[-1]["context"]["location"], "PARK")

    def test_pronoun_gender_profiles_and_uninherited_beats(self, _):
        from engine.procedural_scene_engine import ProceduralSceneEngine
        from engine.story_context import annotate, stage_context

        beats = [
            {"narration": "Mira walks in the workshop.", "visual_hint": ""},
            {"narration": "My friend joins in.", "visual_hint": ""},
            {"narration": "Atoms orbit a nucleus.", "visual_hint": ""},
            {"narration": "She counted money at home.", "visual_hint": ""},
        ]
        profiles = {"mira": {"gender": "female", "accessory": "glasses", "color": "#DB4264"}}
        annotated = annotate(beats, dialogue=False, profiles=profiles)
        self.assertEqual(annotated[0]["context"]["location"], "WORKSHOP")
        self.assertEqual(annotated[1]["context"]["relationship"], "friend")
        self.assertIsNone(annotated[2]["context"]["location"])
        self.assertIsNone(annotated[2]["context"].get("name"))
        self.assertEqual(annotated[3]["context"]["location"], "HOME")
        self.assertEqual(annotated[3]["context"]["gender"], "female")
        self.assertNotEqual(annotated[3]["context"].get("name"), "Ravi")

        engine = ProceduralSceneEngine()
        scene = stage_context(engine.generate_scene_for_narration("Mira walks in the workshop.", 0, 4), annotated[0]["context"])
        self.assertEqual(scene["background"], "WORKSHOP")
        self.assertEqual(scene["characters"][0]["accessory"], "glasses")
        anon = stage_context(engine.generate_scene_for_narration("She counted money at home.", 3, 4), annotated[3]["context"])
        self.assertEqual(anon["background"], "HOME")
        self.assertEqual(anon["characters"][0]["gender"], "female")
