"""Declarative drawing schema, script and export-boundary checks."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from animation.scene_composer import SceneComposer
from engine.cis_manifest_builder import _stage_mapper
from engine.procedural_scene_engine import ProceduralSceneEngine
from engine.scene_contract import validate_scene
from engine.scene_planner import ScenePlanner
from engine.semantic_scene_brain import SemanticSceneBrain
from engine.vector_drawing import compose_network, validate_drawing, render_drawing, transform
from styles.style_packs import resolve_style_pack


class VectorTests(unittest.TestCase):
    def test_reject_invalid_untrusted_data(self):
        node = {"kind": "line", "points": [[0, 0], [1, 1]], "color": "#ff6600"}
        for bad in (dict(node, code="eval()"), dict(node, kind="script"),
                    dict(node, points=[[float("nan"), 0], [1, 1]]),
                    dict(node, keys=[[0, 1, 0, 9000, 0]]), dict(node, color="url(example)")):
            with self.assertRaises(ValueError):
                validate_drawing({"layers": [bad]})
        with self.assertRaises(ValueError):
            validate_drawing({"layers": [node]*49})
        group = node
        for _ in range(5):
            group = {"kind": "group", "layers": [group]}
        with self.assertRaises(ValueError):
            validate_drawing({"layers": [group]})

    def test_hierarchy_and_placement(self):
        keys = [[0, 0, 0, .5, 0], [1, .25, 0, 1, 90]]
        self.assertEqual(transform(keys, .5), (.125, 0, .75, 45))
        drawing = {"layers": [{"kind": "group", "keys": keys, "layers": [
            {"kind": "rect", "points": [[.2,.1],[.8,.9]], "color": "#ed7a34", "gradient": "#343448"},
            {"kind": "path", "points": [[.2,.3],[.5,.2],[.7,.6]], "color": "#343448"}]}]}
        im = Image.new("RGBA", (200, 200))
        render_drawing(im, drawing, (50, 50, 100, 100), 0)
        self.assertEqual(im.getbbox(), (85, 80, 115, 120))
        pack, _ = resolve_style_pack("s1_rsa_whiteboard")
        result = ScenePlanner(None)._validate_scene({"objects": [{"drawing":drawing}]}, pack)
        self.assertEqual(result["objects"][0]["drawing"], drawing)
        self.assertEqual(validate_scene(result)["objects"][0]["asset"], "VECTOR")

    @patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain())
    def test_script_to_rendered_object(self, _):
        engine = ProceduralSceneEngine()
        sc = validate_scene(engine.generate_scene_for_narration("Our network has 6 nodes."))
        self.assertEqual(len(sc["objects"][0]["drawing"]["layers"]), 11)
        self.assertEqual(len(compose_network(6, False, "#556677", "#334455")["layers"]), 10)
        composer = SceneComposer("s1_rsa_whiteboard", 320, 320, 12)
        def sample(scene):
            return next(composer.compose_scene_stream(scene, 2, sample_frames=(12,))).tobytes()
        self.assertNotEqual(sample(sc), sample(dict(sc, objects=[])))

    def test_square_stage_preserves_domino_baseline(self):
        point, _, _ = _stage_mapper(1280, 1280)
        self.assertLess(point(640, 1420)[1], 1280*.76)
        self.assertEqual(point(640, 1420)[0], 640)

    @patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain())
    def test_cis_rig_and_continuous_location(self, _):
        from tempfile import TemporaryDirectory
        from engine.cis_storyboard_planner import CISStoryboardPlanner
        from engine.cis_scene_illustrator import CISSceneIllustrator
        from engine.visual_direction import cis_preview
        board = CISStoryboardPlanner().plan("Mira walks in the park. She jumps over a puddle. She waves goodbye.")
        self.assertEqual([s["stage"]["action"] for s in board], ["WALK_RIGHT", "JUMP", "WAVE"])
        self.assertTrue(all(s["background"] == "PARK" for s in board))
        with TemporaryDirectory() as tmp:
            png = str(Path(tmp) / "shot.png")
            self.assertTrue(CISSceneIllustrator().illustrate(board[1], png))
            frames = cis_preview(board[1], png, 288, "1:1")
            self.assertEqual(len({im.crop((0,80,288,230)).tobytes() for im in frames}), 3)
            self.assertFalse((Path(tmp) / "_preview_background.png").exists())

    @patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain())
    def test_cis_named_dialogue_and_stopped_chain(self, _):
        from engine.cis_storyboard_planner import CISStoryboardPlanner
        from engine.cis_scene_illustrator import CISSceneIllustrator
        from tempfile import TemporaryDirectory
        board = CISStoryboardPlanner().plan("Ravi: A single domino falls.\nIra: A gap stops the domino effect.",
                                            name1="Ravi", name2="Ira")
        self.assertEqual([s["speaker"] for s in board], [1, 2])
        for sc in board:
            self.assertEqual(sc["choreography"], "domino_ripple")
            self.assertNotIn("Clarity", sc["steps"])
        with TemporaryDirectory() as tmp:
            CISSceneIllustrator().illustrate(board[-1], str(Path(tmp)/"shot.png"))
            self.assertEqual(board[-1]["_sprite_plan"][-1]["ang1"], 0.)
