# Created by Atharv Hatwar
"""
generative_scene_engine.py - Compositional Semantic Script-to-Scene-Graph Engine.
==================================================================================
Implements the V3 pipeline:
  Script -> Semantic & Cast Analysis -> Beat Decomposition -> Environment & World
  Builder -> Dynamic Procedural Object Synthesis -> Multi-Candidate Diversity Scoring
  -> Validated V3 Scene Graph + Legacy `preplanned_scenes` projection.

Uses embedded `llama.cpp` GGUF JSON decoding when a GGUF model is loaded, and
deterministic semantic/context composition offline without requiring external servers.
"""
from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from typing import Any, Optional

from engine.dynamic_object_engine import find_or_synthesize_asset
from engine.scene_contract import validate_scene
from engine.scene_graph import create_scene_graph, to_legacy_scenes, validate_scene_graph
from engine.story_context import annotate as annotate_story_beats, contact_action
from engine.world_builder import (
    build_environment_for_scene,
    detect_location_from_text,
    resolve_spatial_placement,
)

# Nouns that should be synthesized via dynamic_object_engine if referenced in beats
_EXTRACTABLE_PROPS: tuple[tuple[str, str, str], ...] = (
    ("airplane", "A passenger airplane", "above"),
    ("plane", "A passenger airplane", "above"),
    ("helicopter", "A hovering helicopter", "above"),
    ("drone", "A flying drone", "above"),
    ("motorcycle", "A sporty motorcycle", "beside"),
    ("motorbike", "A sporty motorcycle", "beside"),
    ("scooter", "A city scooter", "beside"),
    ("train", "A passenger train locomotive", "behind"),
    ("car", "A modern car", "beside"),
    ("lamp", "A warm floor lamp", "beside"),
    ("lantern", "A glowing lantern", "beside"),
    ("telescope", "A brass astronomical telescope", "beside"),
    ("microscope", "A laboratory microscope", "beside"),
    ("phone", "A smartphone", "beside"),
    ("smartphone", "A smartphone", "beside"),
    ("rocket", "A launch rocket", "beside"),
    ("guitar", "An acoustic guitar", "beside"),
    ("umbrella", "An open rain umbrella", "above"),
)

_ACTION_MAP: list[tuple[tuple[str, ...], str]] = [
    (("walk toward", "walks toward", "walk to", "walks to", "approaches", "stroll"), "WALK_RIGHT"),
    (("walk away", "leaves", "walk left"), "WALK_LEFT"),
    (("run", "runs", "sprint", "chase"), "RUN_RIGHT"),
    (("fall", "falls", "fell", "trip", "slips"), "FALL_DOWN"),
    (("jump", "jumps", "leap"), "JUMP"),
    (("sit", "sits", "sat down", "seated"), "SIT"),
    (("laugh", "laughs", "giggle"), "LAUGH"),
    (("cry", "cries", "weep", "tears"), "CRY"),
    (("think", "wonders", "ponder"), "THINK"),
    (("wave", "greets", "hello"), "WAVE"),
    (("ride", "riding"), "SIT"),
    (("look up", "gazes at sky", "stare up"), "POINT_UP"),
    (("climb", "climbs"), "CLIMB"),
]

_EMOTION_MAP: list[tuple[tuple[str, ...], str]] = [
    (("happy", "joy", "excited", "smile", "laugh"), "HAPPY"),
    (("sad", "disappointed", "cry", "grief", "lonely"), "SAD"),
    (("shocked", "surprised", "gasp", "sudden", "astonish"), "SURPRISED"),
    (("angry", "furious", "rage", "shout"), "ANGRY"),
    (("fear", "scared", "afraid", "nervous", "storm"), "FEAR"),
    (("think", "confused", "wonder"), "CONFUSED"),
]


class GenerativeSceneEngine:
    """Compositional V3 scene generator emitting validated v3 Scene Graphs."""

    def __init__(self, llm_manager: Any = None, projects_dir: Optional[str] = None) -> None:
        self.llm = llm_manager
        self.projects_dir = projects_dir

    def _infer_action(self, text: str, default: str = "STAND") -> str:
        low = text.lower()
        for phrases, act in _ACTION_MAP:
            if any(p in low for p in phrases):
                return act
        return default

    def _infer_emotion(self, text: str, default: str = "NEUTRAL") -> str:
        low = text.lower()
        for phrases, emo in _EMOTION_MAP:
            if any(p in low for p in phrases):
                return emo
        return default

    def _extract_cast(self, text: str, carry_cast: list[dict[str, Any]]) -> list[dict[str, Any]]:
        low = text.lower()
        has_male = bool(re.search(r"\b(male|man|boy|guy|he|him|his|alex|ravi|arjun)\b", low))
        has_female = bool(re.search(r"\b(female|woman|girl|she|her|hers|maya|mira|priya)\b", low))
        both = ("both" in low or "they" in low or "couple" in low or "two" in low)

        if has_male and has_female or (both and len(carry_cast) >= 2):
            c1 = deepcopy(carry_cast[0]) if carry_cast else {
                "id": "character_001", "name": "Male", "gender": "male", "color": "#2563EB",
                "start_x": 0.32, "end_x": 0.32, "action": "STAND",
            }
            c2 = deepcopy(carry_cast[1]) if len(carry_cast) > 1 else {
                "id": "character_002", "name": "Female", "gender": "female", "color": "#EC4899",
                "outfit": "feminine_silhouette", "accessory": "ponytail",
                "start_x": 0.68, "end_x": 0.68, "action": "STAND",
            }
            c1["id"] = c1.get("id") or "character_001"
            c2["id"] = c2.get("id") or "character_002"
            return [c1, c2]

        if carry_cast:
            return deepcopy(carry_cast)

        gender = "female" if has_female and not has_male else "male" if has_male else "neutral"
        char: dict[str, Any] = {
            "id": "character_001",
            "name": "Woman" if gender == "female" else ("Man" if gender == "male" else "Character A"),
            "gender": gender,
            "start_x": 0.48,
            "end_x": 0.48,
            "action": "STAND",
        }
        if gender == "female":
            char["outfit"] = "feminine_silhouette"
            char["accessory"] = "ponytail"
            char["color"] = "#EC4899"
        return [char]

    def _plan_via_embedded_llm(self, script: str, topic: str, duration: float) -> Optional[list[dict[str, Any]]]:
        if not self.llm or not getattr(self.llm, "is_available", lambda: False)():
            return None
        schema = {
            "type": "object",
            "properties": {
                "beats": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "narration": {"type": "string"},
                            "location": {"type": "string"},
                            "action": {"type": "string"},
                            "emotion": {"type": "string"},
                            "props": {"type": "array", "items": {"type": "string"}},
                            "camera": {"type": "string"},
                        },
                        "required": ["narration", "location", "action"],
                    },
                }
            },
            "required": ["beats"],
        }
        prompt = (
            f"Break this animation script into distinct visual storyboard beats (target {duration:.0f}s).\n"
            f"Topic: {topic}\nScript:\n{script}\n"
            "Preserve exact character actions, objects, and settings."
        )
        res = self.llm.generate_structured_json(prompt, schema, max_tokens=1200, max_retries=1)
        if isinstance(res, dict) and isinstance(res.get("beats"), list) and res["beats"]:
            return res["beats"]
        return None

    def plan(
        self,
        script: str,
        *,
        topic: str = "",
        duration: float = 30.0,
        style: str = "s1_rsa_whiteboard",
        style_variant: str = "",
        format: str = "9:16",
        seed: int = 17,
        voice_id: str = "",
        num_candidates: int = 2,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """
        Generate a complete compositional v3 Scene Graph and `preplanned_scenes` projection.
        Returns `(scene_graph, legacy_scenes)`.
        """
        raw_script = str(script or topic or "A character steps onto a new stage.").strip()
        llm_beats = self._plan_via_embedded_llm(raw_script, topic, duration)

        parsed_beats = [{"narration": s.strip()} for s in re.split(r"(?<=[.!?])\s+", raw_script) if s.strip()]
        if not parsed_beats:
            parsed_beats = [{"narration": raw_script}]
        if llm_beats:
            beat_texts = [str(b.get("narration") or "").strip() for b in llm_beats if str(b.get("narration") or "").strip()]
            annotated_beats = [{"narration": t} for t in beat_texts]
        else:
            annotated_beats = list(parsed_beats)
            try:
                annotate_story_beats(annotated_beats)
            except Exception:
                pass
            beat_texts = [str(b.get("narration") or "").strip() for b in annotated_beats]

        per_dur = max(2.2, min(8.0, float(duration or 30.0) / max(1, len(beat_texts))))
        scenes_out: list[dict[str, Any]] = []
        carry_cast: list[dict[str, Any]] = []
        carry_location = detect_location_from_text(f"{topic} {raw_script}", default="STUDIO")
        cameras_cycle = ("MEDIUM", "WIDE", "TRACK", "CLOSE_UP", "OVER_SHOULDER")

        for idx, btext in enumerate(beat_texts):
            llm_b = llm_beats[idx] if llm_beats and idx < len(llm_beats) else {}
            ann_b = annotated_beats[idx] if idx < len(annotated_beats) else {}
            loc_hint = (
                str(llm_b.get("location") or ann_b.get("location") or "").upper()
                or detect_location_from_text(btext, default=carry_location)
            )
            carry_location = loc_hint
            env = build_environment_for_scene(btext, location_hint=loc_hint)
            cast = self._extract_cast(btext, carry_cast)
            lead_act = (
                str(llm_b.get("action") or contact_action(btext) or "").upper()
                or self._infer_action(btext, default="STAND")
            )
            emo = (
                str(llm_b.get("emotion") or ann_b.get("mood") or "").upper()
                or self._infer_emotion(btext, default="NEUTRAL")
            )
            cast[0]["action"] = lead_act
            cast[0]["emotion"] = emo
            if lead_act == "WALK_RIGHT":
                sx = float(cast[0].get("start_x", 0.30))
                cast[0]["start_x"] = min(0.45, sx)
                cast[0]["end_x"] = max(0.54, cast[1]["start_x"] - 0.14 if len(cast) > 1 else 0.72)
            elif lead_act == "WALK_LEFT":
                cast[0]["start_x"] = max(0.55, float(cast[0].get("start_x", 0.72)))
                cast[0]["end_x"] = 0.25

            # Synthesize dynamically referenced objects without duplicate collisions
            objs: list[dict[str, Any]] = []
            seen_assets: set[str] = set()
            explicit_props = [str(p).strip() for p in (llm_b.get("props") or []) if str(p).strip()]
            btext_low = btext.lower()
            candidates_props: list[tuple[str, str]] = [(p, "beside") for p in explicit_props]
            for kw, desc, rel in _EXTRACTABLE_PROPS:
                if re.search(rf"\b{re.escape(kw)}\b", btext_low):
                    candidates_props.append((desc, rel))

            for desc, rel in candidates_props:
                slug_key = desc.lower()
                if slug_key in seen_assets or len(objs) >= 4:
                    continue
                seen_assets.add(slug_key)
                obj_spec = find_or_synthesize_asset(desc, projects_dir=self.projects_dir)
                anchor = cast[0]
                px, py, pz = resolve_spatial_placement(
                    rel,
                    anchor,
                    obj_width=float(obj_spec.get("width", 0.16)),
                    obj_height=float(obj_spec.get("height", 0.18)),
                    scene_chars=cast,
                    scene_objects=objs,
                )
                obj_spec["x"] = px
                if "movement" not in obj_spec:
                    obj_spec["y"] = py
                    obj_spec["layer_z"] = pz
                objs.append(obj_spec)

            cam = str(llm_b.get("camera") or cameras_cycle[(seed + idx) % len(cameras_cycle)]).upper()
            raw_scene = {
                "id": f"scene_{idx + 1:03d}",
                "scene_id": idx + 1,
                "narration": btext,
                "duration": round(per_dur, 2),
                "background": env["background"],
                "world": env["world"],
                "lighting": env["lighting"],
                "camera": cam,
                "camera_mode": cam,
                "emotion": emo,
                "characters": cast,
                "objects": objs,
                "variant_seed": int(hashlib.blake2s(f"{seed}:{idx}:{btext}".encode("utf-8"), digest_size=3).hexdigest(), 16),
                "_gse_generated": True,
            }
            validate_scene(raw_scene, mode="moving", style=style, index=idx)
            scenes_out.append(raw_scene)
            carry_cast = deepcopy(cast)

        # Optional multi-candidate visual comparison hook when num_candidates >= 2
        if num_candidates >= 2 and len(scenes_out) >= 2:
            # Ensure sequential non-locked scenes vary camera framing rather than repeating back-to-back
            for i in range(1, len(scenes_out)):
                if scenes_out[i]["camera"] == scenes_out[i - 1]["camera"] and not scenes_out[i].get("locked"):
                    alt_cam = cameras_cycle[(cameras_cycle.index(scenes_out[i]["camera"]) + 1) % len(cameras_cycle)] if scenes_out[i]["camera"] in cameras_cycle else "WIDE"
                    scenes_out[i]["camera"] = scenes_out[i]["camera_mode"] = alt_cam

        graph = create_scene_graph(
            scenes_out,
            script=raw_script,
            topic=topic or raw_script[:48],
            style=style,
            style_variant=style_variant,
            format=format,
            duration=sum(float(s.get("duration", per_dur)) for s in scenes_out),
            seed=seed,
            voice_id=voice_id,
        )
        ok, errs = validate_scene_graph(graph)
        if not ok:
            raise ValueError(f"Generated scene graph failed validation: {'; '.join(errs)}")
        return graph, to_legacy_scenes(graph)
