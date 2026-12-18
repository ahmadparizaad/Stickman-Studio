"""Physical and render regressions for the shared actor rig."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from animation import kinematics as rig
from animation.scene_composer import SceneComposer
from engine.scene_contract import validate_scene
from engine.story_context import continue_stage


class MotionTests(unittest.TestCase):
    def test_chain_handles_singular_and_out_of_reach_targets(self):
        for x, y in ((0, 0), (0, 18), (4, -11), (100, 400)):
            joint, tip = rig.solve_chain((0, 0), (x, y), 12, 10)
            self.assertAlmostEqual(math.hypot(*joint), 12)
            self.assertAlmostEqual(math.dist(joint, tip), 10)
            self.assertAlmostEqual(math.hypot(*tip), min(21.999, max(2.001, math.hypot(x, y))))
            self.assertAlmostEqual(x*tip[1], y*tip[0])

    def test_feet_at_rest_in_world_coordinates_during_stance(self):
        for action in rig.TRAVEL:
            for sign, facing in ((1, 'right'), (-1, 'left')):
                contacts = []
                for step in range(0, 24, 2):
                    j = {"hips": (0, 0)}
                    rig.plant_stride(j, step*2, 2, facing, action, 1.)
                    x, y = j['l_foot']
                    contacts.append(x+sign*step*2)
                    self.assertAlmostEqual(y, 112)
                self.assertAlmostEqual(max(contacts), min(contacts))

    def test_crowded_cast_keeps_order_and_gaps(self):
        for count in (2, 3, 12):
            configs = [{"positions": [(10, 90)]} for _ in range(count)]
            rig.separate(configs, [{}]*count, [1]*count, 320)
            x = [c["positions"][0][0] for c in configs]
            self.assertTrue(0 < x[0] < x[-1] < 320)
            for a, b in zip(x, x[1:]):
                self.assertGreaterEqual(b-a+.001, min(46, 320*.85/count))

    def test_jump_and_idle_root(self):
        c = SceneComposer("s1_rsa_whiteboard", 480, 270, 25)
        jump, idle = c._build_char_configs([dict(action='JUMP', start_x=.2, end_x=.8),
                                            dict(action='STAND')], 101, [160, 160])
        p = jump['positions']
        self.assertEqual(p[0], p[16])
        self.assertEqual(p[-1], p[80])
        self.assertLess(p[48][1], p[0][1])
        self.assertEqual(p[-1][1], p[0][1])
        self.assertEqual(set(idle["positions"]), {(240, 160)})

    def test_named_stop_reuses_landing_pose_and_book(self):
        c = SceneComposer("s1_rsa_whiteboard", 360, 240, 12)
        old = validate_scene(dict(duration=2, background="PARK", characters=[dict(
            action="WALK_RIGHT", start_x=.25, end_x=.72, name="Ira", held_object="BOOK", scale=1.25)]))
        new = validate_scene(dict(background="PARK", characters=[dict(
            name="Ira", action="WAVE", held_object="BOOK")], objects=[dict(asset="DOODLE_ARROW")]))
        continue_stage(old, new)
        self.assertTrue(new["continuous_action"])
        self.assertEqual(new["characters"][0]["start_x"], .72)
        with patch.object(c.renderer, 'render_character_on_frame') as draw:
            next(c.compose_scene_stream(old, 2, sample_frames=(23,)))
            list(c.compose_scene_stream(new, 2, sample_frames=(0, 6)))
            a, b, d = [call.kwargs["joints_override"] for call in draw.call_args_list]
            self.assertEqual(a, b)
            self.assertNotEqual(b, d)

    def test_tracking_seek_matches_stream_for_both_orientations(self):
        for w, h in ((192, 320), (320, 192)):
            c = SceneComposer("s1_rsa_whiteboard", w, h, 10)
            sc = validate_scene(dict(camera="TRACK", background="PARK", transition_in="CUT",
                characters=[dict(action="RUN", start_x=.2, end_x=.8, facing="right")]))
            full = list(c.compose_scene_stream(sc, 1.))
            for index, sample in zip((2, 5, 8), c.compose_scene_stream(sc, 1., sample_frames=(2, 5, 8))):
                self.assertEqual(sample.size, (w, h))
                self.assertEqual(sample.tobytes(), full[index].tobytes())
            self.assertNotEqual(full[2].tobytes(), full[8].tobytes())


    def test_contacts_and_pronouns_through_planners(self):
        from engine.cis_storyboard_planner import CISStoryboardPlanner
        from engine.scene_planner import ScenePlanner
        from engine.semantic_scene_brain import SemanticSceneBrain
        from engine.story_context import contact_action
        from engine.visual_direction import candidates
        story = ("Ira sits down in the park. She stands up. She fell down. She gets back up. "
                 "She climbs a ladder. She pushes a box. She pulls a crate. She lifts a box. She carries it away.")
        with patch.object(SemanticSceneBrain, "get_instance", return_value=SemanticSceneBrain()):
            boards = [ScenePlanner(None).plan_scenes(story),
                      [s["stage"] for s in CISStoryboardPlanner().plan(story)]]
        for board in boards:
            self.assertEqual([s["action"] for s in board],
                ["SIT_DOWN", "STAND_UP", "FALL", "RECOVER", "CLIMB", "PUSH", "PULL", "LIFT", "CARRY"])
            for s in board:
                self.assertEqual(len(list(candidates(s, 17))), 1)
                self.assertEqual(s["background"], "PARK")
            self.assertEqual(board[-2]["characters"][0]["end_x"], board[-1]["characters"][0]["start_x"])
        for phrase in ("push the limits", "stand up for someone", "lift your spirits", "climb a mountain"):
            self.assertIsNone(contact_action(phrase))

    def test_local_model_action_conflict(self):
        from unittest.mock import Mock
        from engine.scene_planner import ScenePlanner
        llm = Mock()
        llm.generate.return_value = '[{"action":"RUN","narration":"Ira lifts a box.","duration":3}]'
        with self.assertLogs("engine.scene_planner", "INFO") as log:
            board = ScenePlanner(llm).plan_scenes("Ira lifts a box.")
        self.assertIn("LLM produced", str(log.output))
        self.assertEqual(board[0]["characters"][0]["action"], "LIFT")

    def test_contact_coordinates_and_real_renders(self):
        c = SceneComposer("s1_rsa_whiteboard", 360, 240, 12)
        for a in rig.CONTACT:
            scene = validate_scene(dict(camera="WIDE", transition_in="CUT",
                characters=[dict(action=a, start_x=.4, end_x=.6 if a in ("PUSH", "CARRY") else .4)]))
            frames = list(c.compose_scene_stream(scene, 2, sample_frames=(0, 10, 23)))
            self.assertNotEqual(frames[0].tobytes(), frames[-1].tobytes(), a)
        for f in range(101):
            t = f/100
            j = c.renderer.get_animated_joints("CLIMB", t)
            rig.contact_pose(j, "CLIMB", t, 1., "right", 0)
            heights = [j[k][1] for k in ("l_foot", "r_foot")]
            self.assertTrue(any(abs((56-y)/16-round((56-y)/16)) < .001 for y in heights))
            for action in rig.CRATE:
                j = c.renderer.get_animated_joints(action, t)
                rig.contact_pose(j, action, t, 1., "right", t*100)
                if action == "LIFT" and t < .28:
                    continue
                cx, cy = rig.crate_center(action, t)
                for key in ("l_hand", "r_hand"):
                    x, y = j[key]
                    self.assertLessEqual(max(abs(cx-x), abs(cy-y)), 24, (action, key, t))
