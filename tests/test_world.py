"""Outdoor continuity, weather and cache regressions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from engine.world_state import advance, draw_precipitation
from engine.scene_planner import ScenePlanner
from engine.cis_storyboard_planner import CISStoryboardPlanner
from engine.semantic_scene_brain import SemanticSceneBrain
from animation.scene_composer import SceneComposer


class WorldTests(unittest.TestCase):
    @patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain())
    def test_both_planners_indoor_and_reset(self, _):
        text = ("Ira walks in the park at night in the rain. She waves. She sits down in the library. "
                "She runs through the village at sunrise. She walks through snow on the farm.")
        for board in (ScenePlanner(None).plan_scenes(text), [s["stage"] for s in CISStoryboardPlanner().plan(text)]):
            dark = dict(light="night", weather="rain")
            self.assertEqual([s["world"] for s in board], [dark, dark, {}, {"light":"sunrise"}, {"weather":"snow"}])
        self.assertEqual(advance(dark, "PARK", "the rain stopped")["weather"], "clear")
        self.assertEqual(advance(dark, "PARK", "the next morning"), {"light":"sunrise"})
        self.assertEqual(advance({}, "PARK", "training tonight for a brainstorm"), {})

    def test_world_in_background_cache(self):
        c = SceneComposer("s1_rsa_whiteboard", 320, 240, 12)
        def render(world):
            s = dict(narration="Walk in the park.", background="PARK", world=world,
                     characters=[dict(action="STAND")])
            return next(c.compose_scene_stream(s, 2, sample_frames=(12,))).tobytes()
        day = render({"light":"day"})
        self.assertNotEqual(day, render({"light":"night"}))
        self.assertEqual(day, render({"light":"day"}))

    def test_particle_depth_and_seeking(self):
        def layer(time, front):
            canvas = Image.new("RGBA", (256, 200))
            draw_precipitation(canvas, "rain", time, front)
            return canvas.tobytes()
        self.assertNotEqual(layer(0, False), layer(1, False))
        self.assertNotEqual(layer(1, True), layer(1, False))
        self.assertEqual(layer(1, True), layer(1, True))


    def test_physical_stage_omits_unrelated_comparison_titles(self):
        from engine.cis_manifest_builder import _build_shot_layers
        sc = dict(stage=dict(action="CARRY"), scene_title="Carries", layout_mode="split_screen")
        layers = _build_shot_layers(sc, "", "background.png", Path("."), 2., 1280, 1280, "B3")
        self.assertEqual([layer["type"] for layer in layers], ["image", "stage"])
