"""Phase 4 tests: GenerativeSceneEngine, Dynamic Procedural Objects, SVG Sanitizer & WorldBuilder."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image

from animation.scene_composer import SceneComposer
from engine.ai_background_engine import AIBackgroundEngine
from engine.dynamic_object_engine import (
    find_or_synthesize_asset,
    svg_to_vector_drawing,
    synthesize_object,
)
from engine.generative_scene_engine import GenerativeSceneEngine
from engine.scene_graph import validate_scene_graph
from engine.vector_drawing import render_drawing, validate_drawing
from engine.world_builder import build_environment_for_scene, parse_spatial_relation, resolve_spatial_placement


class TestV3GSEAndObjects(unittest.TestCase):
    def test_open_ended_procedural_objects_and_render(self) -> None:
        descriptions = [
            "A modern floor lamp with a warm glowing shade",
            "A passenger airplane",
            "A red motorcycle with headlight",
            "A vintage passenger train",
            "A crystalline quantum oscilloscope",
            "A wooden steampunk coffee cart",
        ]
        canvas = Image.new("RGBA", (640, 360), (245, 248, 252, 255))
        for desc in descriptions:
            obj = synthesize_object(desc)
            validate_drawing(obj["drawing"])
            render_drawing(canvas, obj["drawing"], (40, 40, 140, 140), 0.5)
        self.assertGreater(canvas.getbbox()[2], 40)

        with tempfile.TemporaryDirectory() as tmp:
            a1 = find_or_synthesize_asset("A glowing emerald lantern", projects_dir=tmp)
            a2 = find_or_synthesize_asset("A glowing emerald lantern", projects_dir=tmp)
            self.assertEqual(a1["id"], a2["id"])
            self.assertEqual(a1["drawing"], a2["drawing"])

    def test_svg_sanitizer_rejects_scripts_and_external_links(self) -> None:
        good_svg = (
            '<svg viewBox="0 0 100 100">'
            '<rect x="10" y="20" width="80" height="50" fill="#2563EB"/>'
            '<circle cx="50" cy="50" r="15" fill="#FACC15"/>'
            "</svg>"
        )
        drawing = svg_to_vector_drawing(good_svg)
        validate_drawing(drawing)

        bad_svgs = [
            '<svg><script>alert(1)</script><rect x="0" y="0" width="10" height="10"/></svg>',
            '<svg><rect x="0" y="0" width="10" height="10" onclick="evil()"/></svg>',
            '<svg><image href="https://evil.example/track.png" x="0" y="0" width="10" height="10"/></svg>',
            '<svg><foreignObject width="10" height="10"><div>x</div></foreignObject></svg>',
            '<svg><rect x="0" y="0" width="10" height="10" fill="url(https://evil.example/a)"/></svg>',
        ]
        for bad in bad_svgs:
            with self.assertRaises(ValueError):
                svg_to_vector_drawing(bad)

    def test_spatial_solver_and_station_horizon(self) -> None:
        self.assertEqual(len(AIBackgroundEngine.HORIZONS), 50)
        anchor = {"start_x": 0.45, "y": 0.65}
        lx, ly, lz = resolve_spatial_placement("left_of", anchor, obj_width=0.14)
        rx, _, _ = resolve_spatial_placement("right_of", anchor, obj_width=0.14)
        _, ay, az = resolve_spatial_placement("above", anchor, obj_height=0.14)
        self.assertLess(lx, 0.45)
        self.assertGreater(rx, 0.45)
        self.assertLess(ay, 0.35)
        self.assertGreater(az, lz)
        self.assertEqual(parse_spatial_relation("put it behind him"), "behind")

        env_station = build_environment_for_scene("She waits at a busy railway station platform at night.")
        self.assertEqual(env_station["background"], "STATION")
        self.assertEqual(env_station["world"]["light"], "night")

        from PIL import ImageDraw
        bg_img = Image.new("RGB", (320, 180), (245, 248, 252))
        bg_draw = ImageDraw.Draw(bg_img)
        AIBackgroundEngine.render_ai_background(
            bg_draw, "Railway train station", scene_idx=0, w=320, h=180, floor_y=133,
            style_params={"fg": "#111111", "accent": "#E94560"}, location="STATION",
        )
        self.assertGreater(len(set(bg_img.get_flattened_data())), 12)

    def test_scene_composer_glow_and_flying_airplane_and_gse(self) -> None:
        lamp_off = synthesize_object("A floor lamp", glow=False)
        lamp_off["x"] = 0.25
        lamp_on = synthesize_object("A glowing floor lamp", glow=True)
        lamp_on["x"] = 0.25

        composer = SceneComposer(style="s1_rsa_whiteboard", width=320, height=180, fps=10)
        s_off = {
            "id": 1, "background": "STREET", "duration": 2.0,
            "world": {"light": "night", "weather": "clear"},
            "lighting": {"ambient": 0.42, "warmth": 0.0},
            "characters": [{"id": "c1", "start_x": 0.55, "end_x": 0.55, "action": "STAND"}],
            "objects": [lamp_off],
        }
        s_on = {
            "id": 1, "background": "STREET", "duration": 2.0,
            "world": {"light": "night", "weather": "clear"},
            "lighting": {"ambient": 0.42, "warmth": 0.1},
            "characters": [{"id": "c1", "start_x": 0.55, "end_x": 0.55, "action": "STAND"}],
            "objects": [lamp_on],
        }
        f_off = list(composer.compose_scene_stream(s_off, duration=2.0, sample_frames=(10,)))[0]
        f_on = list(composer.compose_scene_stream(s_on, duration=2.0, sample_frames=(10,)))[0]
        # Warm yellow glow halo around lamp increases R+G luminance cleanly
        c_off = f_off.crop((50, 50, 110, 120)).convert("RGB")
        c_on = f_on.crop((50, 50, 110, 120)).convert("RGB")
        lum_off = sum(r + g for r, g, _b in c_off.get_flattened_data())
        lum_on = sum(r + g for r, g, _b in c_on.get_flattened_data())
        self.assertGreater(lum_on, lum_off)

        # Flying airplane movement shifts centroid from left to right across t=0.1 -> t=0.9
        plane = synthesize_object("A passenger airplane")
        s_plane = {
            "id": 2, "background": "PARK", "duration": 3.0,
            "characters": [{"id": "c1", "start_x": 0.45, "end_x": 0.45, "action": "STAND"}],
            "objects": [plane],
        }
        frames = list(composer.compose_scene_stream(s_plane, duration=3.0, sample_frames=(2, 26)))
        self.assertNotEqual(frames[0].tobytes(), frames[1].tobytes())

        # Full GSE script-to-scene-graph plan
        gse = GenerativeSceneEngine()
        graph, scenes = gse.plan(
            "A male and female stand in the park beside a floor lamp. Suddenly an airplane flies overhead and he points.",
            topic="Encounter",
            duration=12,
        )
        ok, errs = validate_scene_graph(graph)
        self.assertTrue(ok, errs)
        self.assertEqual(len(scenes), 2)
        self.assertGreaterEqual(len(scenes[0]["characters"]), 2)
        self.assertTrue(any("lamp" in o.get("description", "").lower() for o in scenes[0]["objects"]))
        self.assertTrue(any("airplane" in o.get("description", "").lower() for o in scenes[1]["objects"]))


if __name__ == "__main__":
    unittest.main()
