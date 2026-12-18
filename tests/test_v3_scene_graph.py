"""Phase 3 tests: V3 persistent `.stickproj` Scene Graph, v1/v2 migration & .bak recovery."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.scene_contract import validate_scene
from engine.scene_graph import (
    SCENE_GRAPH_SCHEMA_VERSION,
    TRACK_NAMES,
    create_scene_graph,
    find_scene_by_timestamp,
    migrate_legacy_project,
    parse_timestamp_seconds,
    recompute_scene_times,
    to_legacy_scenes,
    validate_scene_graph,
)
from utils.project_store import (
    load_project,
    load_reusable_assets,
    restore_version,
    save_project,
    save_reusable_asset,
)


class TestV3SceneGraph(unittest.TestCase):
    def test_stickproj_round_trip_and_bak_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "projects"
            scenes = [
                {
                    "id": "scene_001",
                    "narration": "A man stands near a glowing lamp.",
                    "background": "STREET",
                    "duration": 4.0,
                    "characters": [
                        {
                            "id": "character_001",
                            "name": "Alex",
                            "gender": "male",
                            "action": "STAND",
                            "action_tracks": [{"start_s": 0.0, "end_s": 2.0, "action": "WALK_RIGHT"}],
                        }
                    ],
                    "objects": [
                        {
                            "id": "object_001",
                            "asset": "LAMP",
                            "glow": True,
                            "glow_intensity": 1.1,
                            "x": 0.25,
                            "y": 0.65,
                        }
                    ],
                },
                {
                    "id": "scene_002",
                    "narration": "An airplane flies overhead.",
                    "background": "STREET",
                    "duration": 5.0,
                    "characters": [{"id": "character_001", "name": "Alex", "gender": "male", "action": "STAND"}],
                },
            ]
            graph = create_scene_graph(scenes, topic="Night encounter", script="Scene script", seed=42)
            ok, errs = validate_scene_graph(graph)
            self.assertTrue(ok, errs)
            self.assertEqual(len(TRACK_NAMES), 13)
            self.assertEqual(graph["duration"], 9.0)
            self.assertEqual(graph["scenes"][1]["start_time"], 4.0)
            self.assertIn("character_001", graph["characters_registry"])

            proj_file = save_project(
                pdir,
                {
                    "topic": "Night encounter",
                    "script": "Scene script",
                    "scene_graph": graph,
                },
                snapshot_label="v3 initial",
            )
            self.assertEqual(proj_file.suffix, ".stickproj")
            self.assertTrue(Path(f"{proj_file}.bak").is_file())

            # Corrupt primary .stickproj and confirm automatic .bak recovery
            proj_file.write_text("{corrupt json!!!", encoding="utf-8")
            recovered = load_project(proj_file)
            self.assertEqual(recovered["schema_version"], SCENE_GRAPH_SCHEMA_VERSION)
            self.assertEqual(recovered["scene_graph"]["scenes"][0]["objects"][0]["glow"], True)
            self.assertEqual(recovered["preplanned_scenes"][0]["characters"][0]["action_tracks"][0]["action"], "WALK_RIGHT")

            # Additive V3 fields survive validate_scene() contract without loss
            validated = validate_scene(recovered["preplanned_scenes"][0], mode="moving", index=0)
            self.assertTrue(validated["objects"][0]["glow"])
            self.assertEqual(validated["characters"][0]["action_tracks"][0]["action"], "WALK_RIGHT")

    def test_v1_v2_legacy_migration_and_timestamp_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            legacy_path = Path(tmp) / "project_1700000000.json"
            legacy_data = {
                "version": 1,
                "topic": "Legacy Project",
                "script": "He builds a rocket.",
                "duration": 20,
                "preplanned_scenes": [
                    {"scene_id": 1, "narration": "Beat one", "duration": 6.0, "characters": ["PERSON_A"]},
                    {"scene_id": 2, "narration": "Beat two", "duration": 10.0, "characters": ["PERSON_A"]},
                ],
            }
            legacy_path.write_text(json.dumps(legacy_data), encoding="utf-8")
            loaded = load_project(legacy_path)
            self.assertEqual(loaded["schema_version"], 3)
            sg = loaded["scene_graph"]
            self.assertEqual(len(sg["scenes"]), 2)
            self.assertEqual(parse_timestamp_seconds("00:08"), 8.0)
            idx, sc, local_t = find_scene_by_timestamp(sg, 8.0)
            self.assertEqual(idx, 1)
            self.assertAlmostEqual(local_t, 2.0, places=2)
            self.assertEqual(sc["id"], "scene_002")

    def test_reusable_asset_library_and_version_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "projects"
            save_reusable_asset(pdir, "gen_lamp_01", {"asset": "VECTOR", "description": "Warm floor lamp"})
            reg = load_reusable_assets(pdir)
            self.assertIn("gen_lamp_01", reg)

            p = save_project(pdir, {"topic": "T", "preplanned_scenes": [{"scene_id": 1, "background": "PARK"}]}, snapshot_label="S1")
            save_project(pdir, {"topic": "T", "preplanned_scenes": [{"scene_id": 1, "background": "CITY"}]}, project_path=p, snapshot_label="S2")
            r0 = restore_version(p, 0)
            self.assertEqual(r0["preplanned_scenes"][0]["background"], "PARK")
            self.assertEqual(r0["scene_graph"]["scenes"][0]["background"], "PARK")


if __name__ == "__main__":
    unittest.main()

