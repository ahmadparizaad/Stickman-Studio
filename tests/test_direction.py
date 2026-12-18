"""Direction regressions independent of installed model weights."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine.scene_contract import validate_scene
from engine.quality_control import QualityControlValidator as QC
from engine.procedural_scene_engine import ProceduralSceneEngine
from engine.cis_storyboard_planner import _pick_choreography
from engine.semantic_scene_brain import SemanticSceneBrain
from animation.scene_composer import SceneComposer


class DirectionTests(unittest.TestCase):
    def test_nested_lead_and_distinct_listener(self):
        raw = {"action": "RUN", "characters": [{"action": "THINK"}, {"action": "WAVE"}]}
        ok, board, logs = QC.validate_and_repair([raw] * 3, [{"duration": 12}])
        self.assertTrue(ok)
        self.assertEqual(board[0]["action"], "THINK")
        self.assertNotEqual(board[-1]["action"], "THINK")
        self.assertEqual(board[-1]["action"], board[-1]["characters"][0]["action"])
        self.assertEqual(board[-1]["characters"][1]["action"], "WAVE")
        self.assertEqual(raw["action"], "RUN")
        self.assertGreaterEqual(sum(s["duration"] for s in board), 12)
        self.assertTrue(any("Anti-Repetition" in m for m in logs))

    def test_preserve_continuity_and_edits(self):
        for flag in ("continuous_action", "intentional_repeat", "locked", "_explicit_action"):
            raw = {"action": "PRESENT", flag: True, "transition": "FADE", "transition_in": "CUT"}
            board = QC.validate_and_repair([raw] * 4, [])[1]
            self.assertTrue(all(s["action"] == "PRESENT" and s["transition_in"] == "CUT" for s in board))
        board = QC.validate_and_repair([{"action": "THINK"}] * 4, [], auto_repair=False)[1]
        self.assertEqual(board[-1]["action"], "THINK")

    def test_schema_and_legacy(self):
        sc = validate_scene({"duration": float("nan"), "characters": ["A", {"action": "BED_REST"}],
                             "action": "GIVE", "objects": [{"width": 4000}]})
        self.assertEqual(sc["characters"][1]["action"], "BED_REST")
        self.assertEqual(sc["action"], "GIVE")
        self.assertEqual(sc["duration"], 3.5)
        self.assertEqual(sc["objects"][0]["width"], 1)
        self.assertEqual(validate_scene({"composition_type": "phone_trap"}, "cis")["choreography"], "phone_trap")
        self.assertEqual(validate_scene({"layout_mode": "bad"}, "cis")["layout_mode"], "clean_stage")
        with self.assertRaises(ValueError):
            validate_scene(None)

    @patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain())
    def test_verbs_survive_layout_and_qc(self, _):
        engine = ProceduralSceneEngine()
        self.assertIsNone(engine._detect_explicit_action_verb("hope in a workshop"))
        for i, line in enumerate(["She walks in the park.", "She walks past trees.", "She walks on."]):
            engine.generate_scene_for_narration(line, i, 3)
        _, board, _ = QC.validate_and_repair(engine.history, [])
        for scene in board:
            self.assertEqual((scene["action"], scene["background"], scene["layout_archetype"]),
                             ("WALK_RIGHT", "PARK", "STAGE_STANDARD"))
            self.assertEqual(len(scene["characters"]), 1)
        self.assertNotEqual(engine._rotate_to_progression_action("THINK", 0, 3),
                            engine._rotate_to_progression_action("THINK", 1, 3))

    def test_background_reaches_renderer(self):
        composer = SceneComposer("s1_rsa_whiteboard", 256, 256, 3)
        def render(bg):
            return next(composer.compose_scene_stream({"narration": "Same.", "background": bg,
                                                       "transition_in": "CUT"}, 1)).tobytes()
        self.assertNotEqual(render("PARK"), render("OFFICE"))

    @patch("engine.cis_storyboard_planner._score_choreographies")
    def test_cis_relevance(self, score):
        args = ("coding", 1, 4, "tech_software", 8, "terminal_code_deploy", {"terminal_code_deploy"})
        score.return_value = [(10, "terminal_code_deploy"), (3, "puzzle_assembly")]
        self.assertEqual(_pick_choreography(*args), ("terminal_code_deploy", 10))
        score.return_value = [(5, "terminal_code_deploy"), (4, "puzzle_assembly")]
        self.assertEqual(_pick_choreography(*args), ("puzzle_assembly", 4))
        score.return_value = []
        self.assertEqual(_pick_choreography(*args), ("dynamic_synthesizer", 0))

    def test_phase3d_grounding_cis_diversity_and_cameras(self):
        from PIL import Image
        from animation.scene_composer import SceneComposer
        from engine.cis_storyboard_planner import CISStoryboardPlanner
        from engine.procedural_scene_engine import ProceduralSceneEngine
        from engine.script_intelligence import ScriptIntelligenceEngine as Script
        from engine.smart_video_director import SmartVideoDirector
        from engine.story_context import stage_context

        lines = [
            "Hope grows in the workshop.",
            "Fear makes decisions difficult.",
            "I miss my friend.",
            "The teacher explains fractions.",
            "Atoms orbit a nucleus.",
            "She counted money at home.",
            "The ancient empire lost its crown.",
            "The fox ran into the woods.",
        ]
        script = "\n".join(lines)
        beats = Script.parse_script_to_story_beats(script)
        engine = ProceduralSceneEngine()
        scenes = [stage_context(engine.generate_scene_for_narration(b["narration"], i, len(beats)), b.get("context"))
                  for i, b in enumerate(beats)]

        self.assertEqual(scenes[0]["background"], "WORKSHOP")
        self.assertNotEqual(scenes[0]["emotion"], "SAD")
        self.assertNotIn("PRESENT_CHART", str(scenes[2]["characters"][0]["action"]))
        self.assertEqual(scenes[3]["background"], "CLASSROOM")
        self.assertNotIn("BAR_CHART", scenes[3]["objects"])
        self.assertEqual(scenes[4]["background"], "SCIENCE_LAB")
        self.assertTrue(any(isinstance(o, dict) and o.get("asset") == "VECTOR" and "drawing" in o for o in scenes[4]["objects"]))
        self.assertNotIn("ROCKET", scenes[4]["objects"])
        self.assertEqual(scenes[5]["background"], "HOME")
        self.assertEqual(scenes[6]["background"], "MEDIEVAL_CASTLE")
        self.assertEqual(scenes[7]["background"], "NATURE_FOREST")
        self.assertEqual(scenes[7]["characters"][0]["action"], "SPRINT_FAST")

        cis_scenes = CISStoryboardPlanner().plan(script)
        cis_choreos = {sc.get("choreography") for sc in cis_scenes if sc.get("choreography") != "cta_celebration"}
        self.assertGreaterEqual(len(cis_choreos), 5)
        self.assertEqual(cis_scenes[4]["background"], "SCIENCE_LAB")
        self.assertEqual(cis_scenes[6]["background"], "MEDIEVAL_CASTLE")

        composer = SceneComposer("S1_CLEAN_INK", width=320, height=320, fps=12)
        frame = Image.new("RGBA", (320, 320), (245, 245, 245, 255))
        for cam in ("CLOSE_UP", "EXTREME_CLOSE", "EXTREME_WIDE", "OVER_SHOULDER", "REVEAL"):
            out = composer._apply_camera(frame, cam, 0.5, subject_x=0.35, subject_y=0.45)
            self.assertEqual(out.size, (320, 320))

        directed = SmartVideoDirector.direct_storyboard([
            {"narration": "Look at the mountains.", "background": "MOUNTAIN", "story_role": "setup", "characters": [{"action": "STAND"}]},
            {"narration": "Two friends talk.", "story_role": "development", "characters": [{"action": "TALK", "speech": "Hi"}, {"action": "LISTEN"}]},
            {"narration": "The secret is locked.", "locked": True, "camera": "CLOSE_UP", "characters": [{"action": "THINK"}]},
            {"narration": "Everything became clear.", "story_role": "resolution", "characters": [{"action": "WAVE"}]},
        ])
        self.assertEqual(directed[0]["camera"], "EXTREME_WIDE")
        self.assertEqual(directed[1]["camera"], "OVER_SHOULDER")
        self.assertEqual(directed[2]["camera"], "CLOSE_UP")
        self.assertEqual(directed[3]["camera"], "REVEAL")
