# Created by Atharv Hatwar
"""
scene_copilot.py - Conversational Scene Copilot & Structured Operation Planner.
==============================================================================
Translates natural language editing commands into validated V3 `edit_operations`,
resolves pronouns and entity references (`him`, `her`, `it`, `there`, `that airplane`,
`previous color`), asks clarification on genuine target ambiguity instead of guessing,
handles timestamped instructions (`At 00:15, ...`), and leverages embedded GGUF LLM
structured JSON generation cleanly when needed.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Optional

from engine.edit_operations import (
    STRUCTURED_OPS_JSON_SCHEMA,
    apply_operations_transactional,
)
from engine.scene_graph import (
    create_scene_graph,
    find_scene_by_timestamp,
    parse_timestamp_seconds,
)
from engine.world_builder import detect_location_from_text

_CAMERA_ROTATE = ("MEDIUM", "WIDE", "CLOSE_UP", "OVER_SHOULDER", "REVEAL")


class SceneCopilot:
    """Stateful conversational Scene Copilot bound to a project session."""

    def __init__(self, llm_manager: Any = None, projects_dir: Optional[str] = None) -> None:
        self.llm = llm_manager
        self.projects_dir = projects_dir
        self.last_selected_entity_id: Optional[str] = None
        self.last_object_id: Optional[str] = None
        self.last_male_id: Optional[str] = None
        self.last_female_id: Optional[str] = None
        self.previous_colors: dict[str, str] = {}
        self.history: list[dict[str, Any]] = []

    def _identify_actors(self, scene: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
        chars = scene.get("characters") or []
        male_id: Optional[str] = None
        female_id: Optional[str] = None
        for ch in chars:
            g = str(ch.get("gender", "")).lower()
            nm = str(ch.get("name", "")).lower()
            cid = str(ch.get("id", ""))
            if g == "female" or any(w in nm for w in ("female", "girl", "woman", "maya", "mira", "priya")):
                if not female_id:
                    female_id = cid
            elif g == "male" or any(w in nm for w in ("male", "boy", "man", "alex", "ravi", "arjun")):
                if not male_id:
                    male_id = cid
        if not male_id and chars:
            male_id = str(chars[0].get("id"))
        if not female_id and len(chars) > 1:
            female_id = str(chars[1].get("id"))
        self.last_male_id = male_id or self.last_male_id
        self.last_female_id = female_id or self.last_female_id
        return male_id, female_id

    def _resolve_object_ref(
        self,
        scene: dict[str, Any],
        clause_low: str,
        selected_entity_id: Optional[str],
    ) -> tuple[Optional[str], Optional[list[dict[str, str]]]]:
        """
        Resolve object target by explicit noun, selection, or session pronoun (`it`).
        Returns `(resolved_id, None)` or `(None, clarification_candidates)`.
        """
        objs = [o for o in (scene.get("objects") or []) if isinstance(o, dict)]
        if not objs:
            return None, None

        # Explicit noun match in clause ("that airplane", "the lamp", "the motorcycle")
        for ob in reversed(objs):
            desc = str(ob.get("description") or ob.get("asset") or "").lower()
            for tok in re.findall(r"[a-z]{3,}", desc):
                if tok not in ("the", "and", "with", "warm", "red", "blue", "modern", "passenger", "floor", "prop"):
                    if re.search(rf"\b{re.escape(tok)}\b", clause_low):
                        return str(ob["id"]), None

        if selected_entity_id and any(str(o.get("id")) == selected_entity_id for o in objs):
            return selected_entity_id, None

        # Pronoun `it` / `its` when multiple distinct objects exist and context doesn't pin one
        uses_pronoun = bool(re.search(r"\b(it|its|that one|them)\b", clause_low))
        if uses_pronoun:
            if len(objs) == 1:
                return str(objs[0]["id"]), None
            if self.last_object_id and any(str(o.get("id")) == self.last_object_id for o in objs):
                return self.last_object_id, None
            cands = [{"id": str(o["id"]), "description": str(o.get("description") or o.get("asset"))} for o in objs]
            return None, cands

        return str(objs[-1]["id"]), None

    def _parse_clause_to_ops(
        self,
        scene: dict[str, Any],
        clause: str,
        selected_entity_id: Optional[str],
        override_start_s: Optional[float] = None,
    ) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
        """Parse one clause into validated V3 operations or an ambiguity clarification notice."""
        low = clause.strip().lower()
        ops: list[dict[str, Any]] = []
        male_id, female_id = self._identify_actors(scene)

        def actor_for_pronoun(default_first: bool = True) -> Optional[str]:
            # Check explicit character names first by earliest position, then gendered subject pronouns by earliest position
            candidates: list[tuple[int, str]] = []
            for ch in scene.get("characters") or []:
                nm = str(ch.get("name", "")).strip().lower()
                if nm and nm not in ("character a", "character 1", "character 2"):
                    m_n = re.search(rf"\b{re.escape(nm)}\b", low)
                    if m_n:
                        candidates.append((m_n.start(), str(ch["id"])))
            m_f = re.search(r"\b(female|girl|woman|she|her)\b", low)
            m_m = re.search(r"\b(male|boy|man|he|him|his)\b", low)
            if m_f and female_id:
                candidates.append((m_f.start(), female_id))
            if m_m and male_id:
                candidates.append((m_m.start(), male_id))
            if candidates:
                candidates.sort(key=lambda item: item[0])
                return candidates[0][1]
            if selected_entity_id and any(str(c.get("id")) == selected_entity_id for c in (scene.get("characters") or [])):
                return selected_entity_id
            return (scene["characters"][0]["id"] if default_first and scene.get("characters") else None)

        # 1. Previous color restoration ("Change it back to the previous color")
        if "previous color" in low or "original color" in low:
            oid, clarify = self._resolve_object_ref(scene, low, selected_entity_id)
            if clarify:
                return [], {"prompt": "Which object's color should be restored?", "candidates": clarify}
            if oid and oid in self.previous_colors:
                ops.append({"type": "update_object", "target": oid, "color": self.previous_colors[oid]})
                return ops, None

        # 2. Extend scene duration ("Extend this scene by 10 seconds")
        m_ext = re.search(r"\bextend\b.*?\bby\s+(\d+(?:\.\d+)?)\s*(?:s|sec|seconds)?\b", low)
        if m_ext:
            ops.append({"type": "extend_scene", "delta_seconds": float(m_ext.group(1))})
            return ops, None

        # 3. Remove object ("Remove the chair")
        m_rem = re.search(r"\b(?:remove|delete|hide)\s+(?:the\s+|that\s+)?([a-z0-9 _-]+)$", low)
        if m_rem:
            tgt_phrase = m_rem.group(1).strip()
            oid, clarify = self._resolve_object_ref(scene, tgt_phrase, selected_entity_id)
            if clarify:
                return [], {"prompt": f"Which object should be removed?", "candidates": clarify}
            if oid:
                ops.append({"type": "remove_object", "target": oid})
                return ops, None

        # 4. Relative / coordinate nudge ("Move it a little to the left", "put another one beside it")
        if re.search(r"\b(move|shift|slide|nudge)\b", low):
            oid, clarify = self._resolve_object_ref(scene, low, selected_entity_id)
            if clarify:
                return [], {"prompt": "Which object would you like to move?", "candidates": clarify}
            dx = -0.10 if "left" in low else (0.10 if "right" in low else 0.0)
            dy = -0.10 if ("up" in low or "higher" in low) else (0.10 if ("down" in low or "lower" in low) else 0.0)
            tgt = oid or selected_entity_id
            if tgt:
                ops.append({"type": "move_object", "target": tgt, "dx": dx, "dy": dy})
                return ops, None

        # 5. Flying or moving vehicles ("Make an airplane fly...", "make the bus drive left to right", "make it move")
        mentions_fly_vehicle = any(w in low for w in ("airplane", "aeroplane", "plane", "jet", "helicopter", "drone"))
        mentions_fly_dir = any(w in low for w in ("fly", "flying", "right to left", "left to right"))
        if (mentions_fly_vehicle and any(w in low for w in ("fly", "flying", "add", "create", "generate", "pass", "past", "overhead", "above", "edit", "right to left", "left to right"))) or (mentions_fly_dir and re.search(r"\b(it|its|that)\b", low)):
            existing_plane = next((o for o in (scene.get("objects") or []) if o.get("id") == selected_entity_id or "airplane" in str(o.get("description", "")).lower() or "plane" in str(o.get("description", "")).lower() or "movement" in o), None)
            if existing_plane and not any(w in low for w in ("add", "create", "generate", "make an", "another")):
                col = next((c for c in ("red", "blue", "gold", "silver", "green", "yellow", "white", "black") if re.search(rf"\b{c}\b", low)), "")
                mv = "fly_right_to_left" if "right to left" in low else ("fly_left_to_right" if "left to right" in low else None)
                upd: dict[str, Any] = {"type": "update_object", "target": existing_plane["id"]}
                if col:
                    upd["color"] = col
                if mv:
                    upd["movement"] = {"type": mv, "from_x": 0.90 if "right_to_left" in mv else 0.08, "to_x": 0.08 if "right_to_left" in mv else 0.90, "y": 0.18, "speed": 1.0}
                if "bigger" in low or "larger" in low:
                    upd["scale"] = min(2.2, float(existing_plane.get("scale", 1.0)) * 1.35)
                ops.append(upd)
            else:
                clean_desc = re.sub(r"^(?:generate|add|create|make)\s+(?:an?\s+|the\s+)?", "", clause.strip(), flags=re.I)
                ops.append({
                    "type": "create_animated_object",
                    "description": clean_desc or "airplane",
                    "movement": "right to left" if "right to left" in low else "fly across the sky above both characters",
                    "start_s": override_start_s,
                })
            return ops, None

        # 5b. Ground vehicle drive / move ("Make the bus drive across", "Make it drive right to left")
        mentions_ground_vehicle = bool(re.search(r"\b(bus|car|taxi|truck|van|train|motorcycle|bike|bicycle|scooter)\b", low))
        if mentions_ground_vehicle and any(w in low for w in ("drive", "driving", "across", "left to right", "right to left", "pass")):
            if not any(w in low for w in ("add", "create", "generate", "spawn")):
                existing_veh = next((o for o in (scene.get("objects") or []) if any(k in str(o.get("description", "")).lower() for k in ("bus", "car", "taxi", "truck", "van", "train", "motorcycle", "bike", "bicycle", "scooter"))), None)
                if existing_veh:
                    mv = "drive_right_to_left" if "right to left" in low or "to the left" in low else "drive_left_to_right"
                    fx, tx = (0.86, 0.14) if "right_to_left" in mv else (0.14, 0.86)
                    ops.append({
                        "type": "update_object",
                        "target": existing_veh["id"],
                        "movement": {"type": mv, "from_x": fx, "to_x": tx, "y": float(existing_veh.get("y", 0.62)), "speed": 1.0},
                    })
                    return ops, None

        # 6. Create object ("Add a lamp beside him", "Add a bus", "Make a red bus", "Add rain and lightning")
        is_explicit_create = bool(
            re.search(r"\b(?:add|put|create|place|generate|spawn|draw)\b", low)
            or re.match(r"^\s*make\s+(?:a|an)\s+(?!camera\b)", low)
        )
        if is_explicit_create:
            if any(w in low for w in ("rain", "storm", "snow", "lightning", "thunder", "clouds")):
                effs = ["LIGHTNING"] if "lightning" in low else []
                env_op: dict[str, Any] = {"type": "modify_environment", "effects": effs}
                if "rain" in low or "storm" in low:
                    env_op["weather"] = "rain"
                elif "snow" in low:
                    env_op["weather"] = "snow"
                if "dark" in low or "night" in low:
                    env_op["time_of_day"] = "night"
                ops.append(env_op)
                return ops, None
            if any(w in low for w in ("second character", "another character", "add a girl", "add a female", "add a friend")):
                ops.append({"type": "create_character", "gender": "female" if any(w in low for w in ("girl", "female", "woman")) else "neutral"})
                return ops, None

            # Extract noun phrase cleanly after verb & strip spatial qualifiers
            m_add = re.search(
                r"\b(?:add|put|create|place|generate|spawn|draw|make)\s+(?:a\s+|an\s+|the\s+)?(.+)$",
                low,
            )
            desc_raw = (m_add.group(1) if m_add else clause).strip(" .,!?")
            rel_txt = "beside"
            rel_target = actor_for_pronoun(default_first=True)
            for rel_kw, norm_rel in (
                ("to the left of", "left_of"),
                ("on the left of", "left_of"),
                ("on the left", "left_of"),
                ("to the right of", "right_of"),
                ("on the right of", "right_of"),
                ("on the right", "right_of"),
                ("left of", "left_of"),
                ("right of", "right_of"),
                ("in front of", "in_front_of"),
                ("next to", "beside"),
                ("behind", "behind"),
                ("above", "above"),
                ("below", "below"),
                ("beside", "beside"),
                ("near", "beside"),
                ("in the sky", "above"),
            ):
                if re.search(rf"\b{re.escape(rel_kw)}\b", desc_raw):
                    norm_parts = re.split(rf"\b{re.escape(rel_kw)}\b", desc_raw, maxsplit=1)
                    if norm_parts[0].strip():
                        desc_raw = norm_parts[0].strip(" ,")
                    rel_txt = norm_rel
                    if len(norm_parts) > 1 and ("left" in norm_parts[1] or "right" in norm_parts[1]):
                        if not norm_parts[0].strip():
                            rel_target = None
                    break
            if "another one" in low and self.last_object_id:
                prev_obj = next((o for o in (scene.get("objects") or []) if o.get("id") == self.last_object_id), None)
                if prev_obj:
                    desc_raw = str(prev_obj.get("description") or "prop")
                    rel_target = self.last_object_id
            ops.append({
                "type": "create_object",
                "description": desc_raw or "custom prop",
                "position": {"relative_to": rel_target, "relation": rel_txt},
            })
            return ops, None

        # 7. Object lighting / glow / color / scale tweaks ("Make the lamp glow", "Make it red", "turn on its headlights", "Make that airplane bigger")
        if any(w in low for w in ("glow", "headlight", "bigger", "larger", "smaller", "huge", "tiny")) or (
            re.search(r"\b(red|blue|green|gold|golden|yellow|purple|orange|pink|white|silver|gray|grey|black)\b", low)
            and "shirt" not in low and "background" not in low
        ):
            oid, clarify = self._resolve_object_ref(scene, low, selected_entity_id)
            if clarify:
                return [], {"prompt": "Which object should be modified?", "candidates": clarify}
            if oid:
                target_obj = next((o for o in (scene.get("objects") or []) if str(o.get("id")) == oid), {})
                upd_op: dict[str, Any] = {"type": "update_object", "target": oid}
                for cword in ("red", "blue", "green", "gold", "golden", "yellow", "purple", "orange", "pink", "white", "silver", "gray", "grey", "black"):
                    if re.search(rf"\b{cword}\b", low):
                        upd_op["color"] = cword
                        if target_obj.get("color"):
                            self.previous_colors[oid] = str(target_obj["color"])
                        break
                if any(w in low for w in ("glow", "turn on", "headlight", "lit", "bright")):
                    upd_op["glow"] = True
                    upd_op["glow_intensity"] = 1.15
                if "bigger" in low or "larger" in low or "huge" in low:
                    upd_op["scale"] = min(2.4, float(target_obj.get("scale", 1.0) or 1.0) * 1.35)
                elif "smaller" in low or "tiny" in low:
                    upd_op["scale"] = max(0.35, float(target_obj.get("scale", 1.0) or 1.0) * 0.72)
                ops.append(upd_op)
                return ops, None

        # 8. Background / environment / nighttime ("Change the background into a railway station", "Make it nighttime")
        if any(w in low for w in (
            "background", "setting", "railway", "station", "city", "park", "street", "beach", "office",
            "nighttime", "night", "sunrise", "sunset", "classroom", "school", "library", "cafe",
            "hospital", "lab", "workshop", "kitchen", "bedroom", "home", "house", "forest",
            "mountain", "desert", "castle", "space", "airport", "farm", "studio", "stage",
        )):
            env_op = {"type": "modify_environment"}
            loc = detect_location_from_text(low, default="")
            if loc:
                env_op["background"] = loc
            if "night" in low or "nighttime" in low:
                env_op["time_of_day"] = "night"
            elif "sunset" in low:
                env_op["time_of_day"] = "sunset"
            elif "sunrise" in low:
                env_op["time_of_day"] = "sunrise"
            if len(env_op) > 1:
                ops.append(env_op)
                return ops, None

        # 9. Camera controls ("Make the camera zoom into his face", "Change the camera angle")
        if "camera" in low or "zoom" in low or "close-up" in low or "close up" in low or "wide shot" in low:
            if "extreme close" in low:
                cam = "EXTREME_CLOSE"
            elif "close" in low or "face" in low or "zoom into" in low:
                cam = "CLOSE_UP"
            elif "wide" in low:
                cam = "WIDE"
            elif "over" in low and "shoulder" in low:
                cam = "OVER_SHOULDER"
            else:
                cur_c = str(scene.get("camera") or "MEDIUM").upper()
                cam = _CAMERA_ROTATE[(_CAMERA_ROTATE.index(cur_c) + 1) % len(_CAMERA_ROTATE)] if cur_c in _CAMERA_ROTATE else "WIDE"
            ops.append({"type": "add_camera", "camera": cam, "target": actor_for_pronoun(True) or ""})
            return ops, None

        # 10. Multi-character or single-character gaze ("Make both characters look at the airplane", "look toward the sky")
        if any(w in low for w in ("look at", "look toward", "gaze at", "stare at", "watch")):
            oid, _ = self._resolve_object_ref(scene, low, selected_entity_id)
            gaze_tgt = oid or ("sky" if "sky" in low else (female_id if "her" in low or "girl" in low else male_id))
            if "both" in low or "all" in low or "everyone" in low:
                ops.append({"type": "update_character", "target": "both", "gaze_target": gaze_tgt or "sky"})
            else:
                cid = actor_for_pronoun(True)
                if cid:
                    ops.append({"type": "animate_character", "target": cid, "action": "LOOK_AT", "gaze_target": gaze_tgt or "sky", "start_s": override_start_s, "duration_seconds": 1.6})
            return ops, None

        # 11. Dialogue interactions ("Make him ask her name", "Make her reply", "Make the girl answer him")
        if any(w in low for w in ("ask", "reply", "answer", "say", "tell")):
            cid = actor_for_pronoun(True)
            if "ask" in low and "name" in low:
                spoken = "What's your name?"
            elif any(w in low for w in ("reply", "answer")):
                spoken = "I'm Maya! Are you alright?" if any(str(c.get("action", "")).upper() in ("FALL", "FALL_DOWN") for c in (scene.get("characters") or [])) else "Hi! I'm Maya."
            else:
                m_q = re.search(r"['\"]([^'\"]+)['\"]", clause)
                spoken = m_q.group(1) if m_q else clause.strip()[:80]
            if cid:
                ops.append({"type": "add_dialogue", "target": cid, "text": spoken, "start_after": "previous_action" if override_start_s is None else None, "start_s": override_start_s, "duration_seconds": 1.8})
                return ops, None

        # 12. Actions & Reactions + Emotions ("walk toward the girl", "suddenly fall down", "laugh", "make him sad", "dance")
        if any(w in low for w in (
            "walk", "fall", "laugh", "react", "ride", "drive", "call", "phone",
            "sit", "jump", "wave", "cry", "run", "dance", "celebrate", "think",
            "point", "sleep", "stand",
        )):
            cid = actor_for_pronoun(True)
            if cid:
                if "walk" in low:
                    dest = female_id if any(w in low for w in ("girl", "female", "her", "woman")) else None
                    ops.append({"type": "animate_character", "target": cid, "action": "WALK_TO", "destination": dest, "start_after": "previous_action", "duration_seconds": 2.0})
                elif "react" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "SHRUG", "emotion": "SURPRISED", "gaze_target": male_id, "start_after": "previous_action", "duration_seconds": 1.6})
                elif "fall" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "FALL_DOWN", "emotion": "SURPRISED", "start_after": "previous_action", "duration_seconds": 1.8})
                elif "laugh" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "LAUGH", "emotion": "HAPPY", "start_after": "previous_action", "duration_seconds": 1.8})
                elif "ride" in low or "drive" in low:
                    oid, clarify = self._resolve_object_ref(scene, low, selected_entity_id)
                    if clarify:
                        return [], {"prompt": "Which vehicle should the character ride?", "candidates": clarify}
                    ops.append({"type": "animate_character", "target": cid, "action": "RIDE", "target_object": oid, "duration_seconds": 2.5})
                elif "phone" in low or "call" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "PHONE_CALL", "duration_seconds": 2.0})
                elif "jump" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "JUMP", "duration_seconds": 1.5})
                elif "cry" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "CRY", "emotion": "SAD", "duration_seconds": 2.0})
                elif "wave" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "WAVE", "emotion": "HAPPY", "duration_seconds": 1.5})
                elif "sit" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "SIT_DOWN", "duration_seconds": 1.5})
                elif "run" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "RUN", "duration_seconds": 1.8})
                elif "dance" in low or "celebrate" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "CELEBRATE", "emotion": "HAPPY", "duration_seconds": 2.0})
                elif "think" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "THINK", "duration_seconds": 1.8})
                elif "point" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "POINT_RIGHT", "duration_seconds": 1.5})
                elif "sleep" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "SLEEP", "duration_seconds": 2.0})
                elif "stand" in low:
                    ops.append({"type": "animate_character", "target": cid, "action": "STAND", "duration_seconds": 1.5})
                return ops, None

        for emo_kw, emo_val in (
            ("disappointed", "SAD"), ("sad", "SAD"), ("unhappy", "SAD"),
            ("happy", "HAPPY"), ("smile", "HAPPY"), ("excited", "EXCITED"),
            ("angry", "ANGRY"), ("mad", "ANGRY"), ("surprised", "SURPRISED"),
            ("shocked", "SURPRISED"), ("confused", "CONFUSED"),
            ("scared", "FEAR"), ("nervous", "NERVOUS"), ("confident", "CONFIDENT"),
        ):
            if re.search(rf"\b{emo_kw}\b", low):
                cid = actor_for_pronoun(True)
                if cid:
                    ops.append({"type": "update_character", "target": cid, "emotion": emo_val})
                    return ops, None

        return ops, None

    def _plan_via_llm(self, scene: dict[str, Any], instruction: str) -> list[dict[str, Any]]:
        if not self.llm or not getattr(self.llm, "is_available", lambda: False)():
            return []
        ctx_chars = [{"id": c.get("id"), "name": c.get("name"), "gender": c.get("gender"), "action": c.get("action")} for c in (scene.get("characters") or [])]
        ctx_objs = [{"id": o.get("id"), "description": o.get("description") or o.get("asset")} for o in (scene.get("objects") or [])]
        prompt = (
            f"Scene context: id={scene.get('id')}, bg={scene.get('background')}, duration={scene.get('duration')}s, "
            f"characters={ctx_chars}, objects={ctx_objs}.\n"
            f"Convert instruction into structured scene edit operations JSON:\n{instruction}"
        )
        res = self.llm.generate_structured_json(prompt, STRUCTURED_OPS_JSON_SCHEMA, max_tokens=700, max_retries=2)
        if isinstance(res, dict) and isinstance(res.get("operations"), list):
            return res["operations"]
        return []

    def process_instruction(
        self,
        graph_or_scenes: dict[str, Any] | list[dict[str, Any]],
        scene_idx: int,
        instruction: str,
        *,
        selected_entity_id: Optional[str] = None,
        apply_immediately: bool = True,
    ) -> dict[str, Any]:
        """
        Interpret *instruction* against *graph_or_scenes* (targeting *scene_idx* or explicit timestamps).
        Returns `{ok, status, message, operations, scene_idx, before_graph, after_graph, clarification_prompt, clarification_candidates, continuity_warnings}`.
        """
        raw = str(instruction or "").strip()
        if not raw:
            return {"ok": False, "status": "noop", "message": "Enter an editing instruction.", "operations": []}

        if isinstance(graph_or_scenes, list):
            graph = create_scene_graph(graph_or_scenes)
        else:
            graph = copy.deepcopy(graph_or_scenes)

        scenes = graph.get("scenes") or []
        if not scenes:
            return {"ok": False, "status": "error", "message": "No scenes in project.", "operations": []}

        target_idx = max(0, min(len(scenes) - 1, int(scene_idx)))
        if selected_entity_id:
            self.last_selected_entity_id = selected_entity_id

        # Check explicit global timestamps ("At 00:15, ..., and at 00:18 ...")
        ts_matches = list(re.finditer(r"(?:at\s+)?(\d{1,2}:\d{2}(?:\.\d+)?|\d+(?:\.\d+)?s)\b", raw.lower()))
        all_ops: list[dict[str, Any]] = []
        if ts_matches:
            # Segment instructions by timestamp clauses
            cur_graph = copy.deepcopy(graph)
            applied_any: list[str] = []
            warnings_all: list[str] = []
            collected_ops: list[dict[str, Any]] = []
            for i, m in enumerate(ts_matches):
                t_val = parse_timestamp_seconds(m.group(1))
                end_pos = ts_matches[i + 1].start() if i + 1 < len(ts_matches) else len(raw)
                sub_clause = raw[m.end():end_pos].lstrip(" ,;")
                s_idx, sc_node, local_s = find_scene_by_timestamp(cur_graph, t_val or 0.0)
                if sc_node is None:
                    continue
                target_idx = s_idx
                ops, clarify = self._parse_clause_to_ops(sc_node, sub_clause, selected_entity_id, override_start_s=local_s)
                if clarify:
                    return {
                        "ok": False, "status": "clarify", "message": clarify["prompt"],
                        "clarification_prompt": clarify["prompt"], "clarification_candidates": clarify["candidates"],
                        "operations": [], "scene_idx": s_idx,
                    }
                if not ops:
                    ops = self._plan_via_llm(sc_node, sub_clause)
                if ops:
                    collected_ops.extend(ops)
                    if apply_immediately:
                        res = apply_operations_transactional(cur_graph, s_idx, ops, projects_dir=self.projects_dir, command_text=sub_clause)
                        if res["ok"]:
                            cur_graph = res["graph"]
                            applied_any.extend(res["applied"])
                            warnings_all.extend(res["continuity_warnings"])
            if collected_ops:
                return {
                    "ok": True, "status": "applied" if apply_immediately else "preview",
                    "message": "Copilot applied: " + ", ".join(applied_any or ["timestamped edit"]),
                    "operations": collected_ops, "scene_idx": target_idx,
                    "before_graph": graph, "after_graph": cur_graph if apply_immediately else graph,
                    "continuity_warnings": warnings_all,
                }

        working_graph = copy.deepcopy(graph)
        scene = working_graph["scenes"][target_idx]
        clauses = [c.strip() for c in re.split(r"\s*(?:;|,\s*and\s+|\band\s+(?=make\s+|turn\s+|add\s+|then\s+)|,\s*(?=turn on|make it))\s*", raw, flags=re.I) if c.strip()]
        for clause in clauses or [raw]:
            ops, clarify = self._parse_clause_to_ops(scene, clause, selected_entity_id)
            if clarify:
                return {
                    "ok": False,
                    "status": "clarify",
                    "message": clarify["prompt"],
                    "clarification_prompt": clarify["prompt"],
                    "clarification_candidates": clarify["candidates"],
                    "operations": [],
                    "scene_idx": target_idx,
                    "before_graph": graph,
                    "after_graph": graph,
                }
            if ops:
                step_res = apply_operations_transactional(working_graph, target_idx, ops, projects_dir=self.projects_dir, command_text=clause)
                if step_res["ok"]:
                    working_graph = step_res["graph"]
                    scene = working_graph["scenes"][target_idx]
                    for generated_op in ops:
                        if generated_op.get("target"):
                            selected_entity_id = str(generated_op["target"])
                        elif generated_op.get("type") in ("create_object", "create_animated_object") and scene.get("objects"):
                            selected_entity_id = str(scene["objects"][-1]["id"])
            all_ops.extend(ops)

        if not all_ops:
            all_ops = self._plan_via_llm(scene, raw)

        if not all_ops:
            return {
                "ok": False,
                "status": "noop",
                "message": f"Could not interpret instruction: '{raw}'",
                "operations": [],
                "scene_idx": target_idx,
                "before_graph": graph,
                "after_graph": graph,
            }

        if not apply_immediately:
            return {
                "ok": True,
                "status": "preview",
                "message": f"Prepared {len(all_ops)} operation(s).",
                "operations": all_ops,
                "scene_idx": target_idx,
                "before_graph": graph,
                "after_graph": graph,
                "continuity_warnings": [],
            }

        res = apply_operations_transactional(
            graph, target_idx, all_ops, projects_dir=self.projects_dir, command_text=raw
        )
        if not res["ok"]:
            return {
                "ok": False,
                "status": "error",
                "message": f"Transaction rolled back: {res['error']}",
                "operations": all_ops,
                "scene_idx": target_idx,
                "before_graph": graph,
                "after_graph": graph,
                "continuity_warnings": [],
            }

        # Update session entity memory cleanly
        new_sc = res["graph"]["scenes"][target_idx]
        for op in all_ops:
            if op["type"] in ("create_object", "create_animated_object") and new_sc.get("objects"):
                self.last_object_id = str(new_sc["objects"][-1]["id"])
            elif op.get("target") and any(str(o.get("id")) == str(op["target"]) for o in (new_sc.get("objects") or [])):
                self.last_object_id = str(op["target"])

        self.history.append({"instruction": raw, "scene_idx": target_idx, "operations": copy.deepcopy(all_ops)})
        return {
            "ok": True,
            "status": "applied",
            "message": f"Scene {target_idx + 1}: " + ", ".join(res["applied"]),
            "operations": all_ops,
            "scene_idx": target_idx,
            "before_graph": graph,
            "after_graph": res["graph"],
            "continuity_warnings": res["continuity_warnings"],
        }

