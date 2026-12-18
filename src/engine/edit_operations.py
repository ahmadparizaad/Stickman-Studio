# Created by Atharv Hatwar
"""
edit_operations.py - Versioned Transactional Structured Scene Edit Operations.
=============================================================================
Validated declarative operation executor (`v3`) backing Scene Copilot and direct
timeline/canvas programmatic mutations. Never executes arbitrary code; validates every
op against explicit schema & bounds and applies transactionally over a deep copy.
"""
from __future__ import annotations

import copy
import math
import time
from typing import Any, Optional

from engine.dynamic_object_engine import find_or_synthesize_asset, synthesize_object
from engine.scene_contract import validate_scene
from engine.scene_graph import (
    create_scene_graph,
    normalize_character_node,
    recompute_scene_times,
    sync_registries,
    to_legacy_scenes,
    validate_scene_graph,
)
from engine.world_builder import (
    build_environment_for_scene,
    detect_location_from_text,
    resolve_spatial_placement,
)

EDIT_OPS_SCHEMA_VERSION = 3

OPERATION_TYPES: tuple[str, ...] = (
    "create_object",
    "remove_object",
    "update_object",
    "move_object",
    "create_character",
    "update_character",
    "animate_character",
    "add_dialogue",
    "create_animated_object",
    "modify_environment",
    "change_lighting",
    "add_camera",
    "extend_scene",
    "split_scene",
    "create_transition",
    "global_change",
)

STRUCTURED_OPS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scene_id": {"type": "string"},
        "operations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": list(OPERATION_TYPES)},
                    "target": {"type": "string"},
                    "description": {"type": "string"},
                    "action": {"type": "string"},
                    "destination": {"type": "string"},
                    "text": {"type": "string"},
                    "color": {"type": "string"},
                    "glow": {"type": "boolean"},
                    "background": {"type": "string"},
                    "weather": {"type": "string"},
                    "time_of_day": {"type": "string"},
                    "camera": {"type": "string"},
                    "movement": {"type": "string"},
                    "duration_seconds": {"type": "number"},
                    "delta_seconds": {"type": "number"},
                    "start_s": {"type": "number"},
                },
                "required": ["type"],
            },
        },
    },
    "required": ["operations"],
}


def validate_operation_payload(op: Any) -> tuple[bool, str]:
    """Deterministically validate a single structured edit operation."""
    if not isinstance(op, dict):
        return False, "Operation must be a JSON object."
    otype = str(op.get("type") or "").strip()
    if otype not in OPERATION_TYPES:
        return False, f"Unsupported operation type: {otype!r}"
    for num_key in ("duration_seconds", "delta_seconds", "start_s", "at_seconds", "dx", "dy", "x", "y", "scale", "rotation", "ambient", "warmth", "glow_intensity"):
        if num_key in op and op[num_key] is not None:
            try:
                v = float(op[num_key])
                if not math.isfinite(v):
                    return False, f"Non-finite value for {num_key}."
            except (TypeError, ValueError):
                return False, f"Invalid numeric field {num_key}={op[num_key]!r}."
    return True, "ok"


def _find_char(scene: dict[str, Any], target: Optional[str]) -> Optional[dict[str, Any]]:
    chars = scene.get("characters") or []
    if not chars:
        return None
    if not target:
        return chars[0]
    t = str(target).strip().lower()
    for ch in chars:
        if t in (str(ch.get("id", "")).lower(), str(ch.get("name", "")).lower()):
            return ch
    for ch in chars:
        if t in str(ch.get("name", "")).lower() or t == str(ch.get("gender", "")).lower():
            return ch
    if t in ("first", "primary", "character_1"):
        return chars[0]
    if t in ("second", "partner", "character_2") and len(chars) > 1:
        return chars[1]
    return None


def _find_obj(scene: dict[str, Any], target: Optional[str]) -> Optional[dict[str, Any]]:
    objs = scene.get("objects") or []
    if not objs:
        return None
    if not target:
        return objs[-1]
    t = str(target).strip().lower()
    for ob in objs:
        if str(ob.get("id", "")).lower() == t:
            return ob
    for ob in objs:
        desc = str(ob.get("description", "") or ob.get("asset", "")).lower()
        if t in desc or any(t == tg for tg in (ob.get("semantic_tags") or [])):
            return ob
    return None


def _next_track_start(scene: dict[str, Any], char: Optional[dict[str, Any]]) -> float:
    end_t = 0.0
    if char and isinstance(char.get("action_tracks"), list):
        for tr in char["action_tracks"]:
            if isinstance(tr, dict):
                end_t = max(end_t, float(tr.get("end_s", 0.0) or 0.0))
    for dlg in scene.get("dialogue_tracks") or []:
        if isinstance(dlg, dict):
            end_t = max(end_t, float(dlg.get("start_s", 0.0) or 0.0) + float(dlg.get("duration_s", 0.0) or 0.0))
    return round(min(max(0.0, end_t), max(0.2, float(scene.get("duration", 4.0) or 4.0) - 0.3)), 3)


def analyze_continuity_impact(before_graph: dict[str, Any], after_graph: dict[str, Any], edited_idx: int) -> list[str]:
    """Identify downstream scenes potentially impacted by entity, location, or state changes."""
    warnings: list[str] = []
    b_scenes = before_graph.get("scenes") or []
    a_scenes = after_graph.get("scenes") or []
    if not (0 <= edited_idx < len(a_scenes)) or edited_idx >= len(b_scenes):
        return warnings

    old_sc = b_scenes[edited_idx]
    new_sc = a_scenes[edited_idx]
    if edited_idx + 1 >= len(a_scenes):
        return warnings

    nxt = a_scenes[edited_idx + 1]
    if old_sc.get("background") != new_sc.get("background"):
        warnings.append(
            f"Scene {edited_idx + 1} background changed to {new_sc.get('background')}; Scene {edited_idx + 2} is still {nxt.get('background')}."
        )
    old_ids = {str(o.get("id")) for o in (old_sc.get("objects") or [])}
    new_ids = {str(o.get("id")) for o in (new_sc.get("objects") or [])}
    removed = old_ids - new_ids
    if removed:
        nxt_ids = {str(o.get("id")) for o in (nxt.get("objects") or [])}
        still_used = removed & nxt_ids
        if still_used:
            warnings.append(f"Removed object(s) {', '.join(sorted(still_used))} still appear in Scene {edited_idx + 2}.")
    for ch in new_sc.get("characters") or []:
        if str(ch.get("action", "")).upper() in ("FALL", "FALL_DOWN"):
            warnings.append(f"'{ch.get('name') or ch.get('id')}' fell in Scene {edited_idx + 1}; check Scene {edited_idx + 2} recovery continuity.")
    return warnings


def apply_operations_transactional(
    graph: dict[str, Any],
    scene_idx: int,
    operations: list[dict[str, Any]],
    *,
    projects_dir: Optional[str] = None,
    command_text: str = "",
) -> dict[str, Any]:
    """
    Validate and atomically execute a batch of structured edit operations against
    *graph*. Rolls back cleanly (returning original graph unmodified) on any failure.
    """
    if not isinstance(graph, dict) or not isinstance(graph.get("scenes"), list):
        return {"ok": False, "error": "Invalid v3 scene graph.", "graph": graph, "applied": [], "continuity_warnings": []}
    if not operations:
        return {"ok": False, "error": "No operations provided.", "graph": graph, "applied": [], "continuity_warnings": []}

    for op in operations:
        valid, msg = validate_operation_payload(op)
        if not valid:
            return {"ok": False, "error": msg, "graph": graph, "applied": [], "continuity_warnings": []}

    working = copy.deepcopy(graph)
    scenes = working["scenes"]
    if scene_idx < 0 or scene_idx >= len(scenes):
        return {"ok": False, "error": f"Scene index {scene_idx} out of range.", "graph": graph, "applied": [], "continuity_warnings": []}

    applied_summaries: list[str] = []
    last_created_obj_id: Optional[str] = None
    last_action_end_s: Optional[float] = None

    try:
        sc = scenes[scene_idx]
        used_obj_ids = {str(o.get("id")) for o in sc.get("objects") or [] if isinstance(o, dict)}
        used_char_ids = {str(c.get("id")) for c in sc.get("characters") or [] if isinstance(c, dict)}

        for op in operations:
            otype = str(op["type"])

            if otype == "create_object":
                desc = str(op.get("description") or "custom prop")
                glow = op.get("glow")
                color = str(op.get("color") or "")
                obj_spec = find_or_synthesize_asset(desc, projects_dir=projects_dir, color_hint=color, glow=glow)
                n_idx = len(used_obj_ids) + 1
                while f"object_{n_idx:03d}" in used_obj_ids:
                    n_idx += 1
                obj_spec["id"] = f"object_{n_idx:03d}"
                used_obj_ids.add(obj_spec["id"])

                pos = op.get("position") or {}
                if isinstance(pos, dict) and pos.get("relative_to"):
                    anchor = _find_char(sc, pos["relative_to"]) or _find_obj(sc, pos["relative_to"])
                    sec = _find_char(sc, pos.get("secondary_entity"))
                    px, py, pz = resolve_spatial_placement(
                        str(pos.get("relation") or "beside"),
                        anchor,
                        sec,
                        obj_width=float(obj_spec.get("width", 0.16)),
                        obj_height=float(obj_spec.get("height", 0.18)),
                        scene_chars=sc.get("characters"),
                        scene_objects=sc.get("objects"),
                    )
                    obj_spec["x"], obj_spec["y"], obj_spec["layer_z"] = px, py, pz
                elif isinstance(pos, dict) and ("x" in pos or "y" in pos):
                    obj_spec["x"] = max(0.06, min(0.94, float(pos.get("x", obj_spec["x"]))))
                    obj_spec["y"] = max(0.08, min(0.92, float(pos.get("y", obj_spec["y"]))))

                sc.setdefault("objects", []).append(obj_spec)
                last_created_obj_id = obj_spec["id"]
                applied_summaries.append(f"+object({obj_spec['id']}: {desc[:30]})")

            elif otype == "create_animated_object":
                desc = str(op.get("description") or "passenger airplane")
                glow = op.get("glow")
                color = str(op.get("color") or "")
                obj_spec = synthesize_object(desc, color_hint=color, glow=glow)
                n_idx = len(used_obj_ids) + 1
                while f"object_{n_idx:03d}" in used_obj_ids:
                    n_idx += 1
                obj_spec["id"] = f"object_{n_idx:03d}"
                used_obj_ids.add(obj_spec["id"])

                mv_raw = op.get("movement")
                if isinstance(mv_raw, dict):
                    obj_spec["movement"] = dict(mv_raw)
                else:
                    mv_str = str(mv_raw or desc).lower()
                    direction = "fly_right_to_left" if ("right to left" in mv_str or "to the left" in mv_str) else (
                        "drive_right_to_left" if ("drive" in mv_str or "ride" in mv_str) and "left" in mv_str else
                        "drive_left_to_right" if ("drive" in mv_str or "ride" in mv_str) else
                        "fly_left_to_right"
                    )
                    from_x, to_x = (0.90, 0.08) if "right_to_left" in direction else (0.08, 0.90)
                    y_pos = 0.66 if "drive" in direction else 0.18
                    obj_spec["movement"] = {"type": direction, "from_x": from_x, "to_x": to_x, "y": y_pos, "speed": 1.0}
                    obj_spec["y"] = y_pos
                    obj_spec["layer_z"] = 28 if y_pos < 0.35 else 15
                sc.setdefault("objects", []).append(obj_spec)
                last_created_obj_id = obj_spec["id"]
                applied_summaries.append(f"+animated_object({obj_spec['id']}: {obj_spec['movement']['type']})")

            elif otype == "remove_object":
                obj = _find_obj(sc, op.get("target"))
                if obj is None:
                    raise ValueError(f"Object target {op.get('target')!r} not found.")
                sc["objects"] = [o for o in sc.get("objects", []) if o.get("id") != obj.get("id")]
                applied_summaries.append(f"-object({obj.get('id')})")

            elif otype == "update_object":
                obj = _find_obj(sc, op.get("target") or last_created_obj_id)
                if obj is None:
                    raise ValueError(f"Object target {op.get('target')!r} not found.")
                props = dict(op.get("properties") or {})
                for k in ("color", "glow", "glow_intensity", "glow_color", "scale", "rotation", "layer_z", "visible", "description", "width", "height", "x", "y", "movement"):
                    if k in op and k not in props:
                        props[k] = op[k]
                new_col = str(props.get("color") or obj.get("color") or "")
                new_glow = bool(props.get("glow", obj.get("glow", False)))
                re_synth = ("color" in props or "glow" in props or "description" in props) and obj.get("asset") == "VECTOR"
                if re_synth:
                    fresh = synthesize_object(
                        str(props.get("description") or obj.get("description") or "prop"),
                        color_hint=new_col,
                        glow=new_glow,
                        object_id=obj["id"],
                    )
                    obj["drawing"] = fresh["drawing"]
                    obj["anchors"] = fresh["anchors"]
                    obj["color"] = fresh["color"]
                for k, v in props.items():
                    if k in ("scale", "rotation", "glow_intensity", "width", "height", "x", "y"):
                        obj[k] = float(v)
                    elif k == "layer_z":
                        obj[k] = int(v)
                    elif k in ("glow", "visible", "locked"):
                        obj[k] = bool(v)
                    elif k == "color" and re_synth and not str(v).startswith("#"):
                        pass  # keep resolved #RRGGBB color produced by re-synthesis
                    else:
                        obj[k] = v
                if new_glow and "glow_intensity" not in props:
                    obj["glow_intensity"] = 1.05
                if props.get("movement"):
                    obj["movement"] = props["movement"]
                last_created_obj_id = obj["id"]
                applied_summaries.append(f"~object({obj['id']})")

            elif otype == "move_object":
                tgt_id = op.get("target") or last_created_obj_id
                ent = _find_obj(sc, tgt_id) or _find_char(sc, tgt_id)
                if ent is None:
                    raise ValueError(f"Move target {tgt_id!r} not found.")
                is_char = ent.get("entity_type") == "character" or "start_x" in ent
                if op.get("relative_to") and op.get("relation"):
                    anc = _find_char(sc, op["relative_to"]) or _find_obj(sc, op["relative_to"])
                    nx, ny, nz = resolve_spatial_placement(op["relation"], anc, scene_chars=sc.get("characters"), scene_objects=sc.get("objects"))
                else:
                    cur_x = float(ent.get("start_x", ent.get("x", 0.5)))
                    cur_y = float(ent.get("y", 0.65))
                    nx = float(op["x"]) if "x" in op and op["x"] is not None else cur_x + float(op.get("dx", 0.0) or 0.0)
                    ny = float(op["y"]) if "y" in op and op["y"] is not None else cur_y + float(op.get("dy", 0.0) or 0.0)
                    nz = int(ent.get("layer_z", 12))
                nx = max(0.06, min(0.94, nx))
                ny = max(0.08, min(0.92, ny))
                if is_char:
                    ent["start_x"] = nx
                    ent["end_x"] = nx
                else:
                    ent["x"] = nx
                    ent["y"] = ny
                    ent["layer_z"] = nz
                applied_summaries.append(f"move({ent.get('id')} -> {nx:.2f},{ny:.2f})")

            elif otype == "create_character":
                idx_c = len(sc.get("characters") or [])
                gender = str(op.get("gender") or ("female" if "girl" in str(op.get("name", "")).lower() else "neutral"))
                raw_c = {
                    "id": f"character_{idx_c + 1:03d}",
                    "name": str(op.get("name") or f"Character {idx_c + 1}"),
                    "gender": gender,
                    "action": str(op.get("action") or "STAND").upper(),
                    "emotion": str(op.get("emotion") or "NEUTRAL").upper(),
                    "start_x": 0.72 if idx_c == 1 else 0.5,
                    "end_x": 0.72 if idx_c == 1 else 0.5,
                }
                if gender == "female":
                    raw_c.update({"outfit": "feminine_silhouette", "accessory": "ponytail", "color": "#EC4899"})
                node = normalize_character_node(raw_c, idx_c, used_char_ids)
                sc.setdefault("characters", []).append(node)
                applied_summaries.append(f"+char({node['id']})")

            elif otype == "update_character":
                targets = sc.get("characters") if str(op.get("target") or "").lower() == "both" else [_find_char(sc, op.get("target"))]
                targets = [c for c in (targets or []) if c is not None]
                if not targets:
                    raise ValueError(f"Character target {op.get('target')!r} not found.")
                props = dict(op.get("properties") or {})
                for k in ("emotion", "gaze_target", "look_at", "attached_to", "action", "color", "outfit", "accessory", "scale"):
                    if k in op and k not in props:
                        props[k] = op[k]
                for ch in targets:
                    for k, v in props.items():
                        ch[k] = str(v).upper() if k in ("emotion", "action") else v
                        if k in ("gaze_target", "look_at") and isinstance(ch.get("action_tracks"), list):
                            for tr in ch["action_tracks"]:
                                tr["gaze_target"] = v
                    applied_summaries.append(f"~char({ch['id']})")

            elif otype == "animate_character":
                ch = _find_char(sc, op.get("target"))
                if ch is None:
                    raise ValueError(f"Character target {op.get('target')!r} not found.")
                act = str(op.get("action") or "STAND").upper()
                dur_seg = max(0.5, float(op.get("duration_seconds") or 2.0))
                if op.get("start_s") is not None:
                    st = max(0.0, float(op["start_s"]))
                elif op.get("start_after") == "previous_action" and last_action_end_s is not None:
                    st = last_action_end_s
                elif ch.get("action_tracks"):
                    st = _next_track_start(sc, ch)
                else:
                    st = 0.0
                en = round(st + dur_seg, 3)
                if en > float(sc.get("duration", 3.5)):
                    sc["duration"] = round(en + 0.3, 2)
                seg: dict[str, Any] = {
                    "start_s": round(st, 3),
                    "end_s": en,
                    "action": act,
                }
                if op.get("destination"):
                    seg["destination"] = str(op["destination"])
                if op.get("emotion"):
                    seg["emotion"] = str(op["emotion"]).upper()
                    ch["emotion"] = seg["emotion"]
                if op.get("gaze_target"):
                    seg["gaze_target"] = str(op["gaze_target"])
                tgt_obj = op.get("target_object") or (last_created_obj_id if act in ("RIDE", "DRIVE") else None)
                if tgt_obj and act in ("RIDE", "DRIVE", "HOLD_OBJECT", "PHONE_CALL"):
                    seg["attached_to"] = str(tgt_obj)
                    ch["attached_to"] = str(tgt_obj)
                ch.setdefault("action_tracks", []).append(seg)
                ch["action"] = act
                if act in ("RIDE", "DRIVE") and last_created_obj_id:
                    veh = _find_obj(sc, tgt_obj)
                    if veh and "movement" not in veh:
                        veh["movement"] = {"type": "drive_left_to_right", "from_x": float(veh.get("x", 0.45)), "to_x": min(0.88, float(veh.get("x", 0.45)) + 0.28), "y": float(veh.get("y", 0.66)), "speed": 1.0}
                if sc["characters"] and ch is sc["characters"][0]:
                    sc["action"] = act
                last_action_end_s = en
                applied_summaries.append(f"anim({ch['id']}: {act}@{st:.1f}-{en:.1f}s)")

            elif otype == "add_dialogue":
                ch = _find_char(sc, op.get("target"))
                if ch is None:
                    raise ValueError(f"Dialogue speaker {op.get('target')!r} not found.")
                text = str(op.get("text") or "...").strip()
                dur_seg = max(0.8, float(op.get("duration_seconds") or 1.8))
                if op.get("start_s") is not None:
                    st = max(0.0, float(op["start_s"]))
                elif op.get("start_after") == "previous_action" and last_action_end_s is not None:
                    st = last_action_end_s
                else:
                    st = _next_track_start(sc, ch)
                en = round(st + dur_seg, 3)
                if en > float(sc.get("duration", 3.5)):
                    sc["duration"] = round(en + 0.3, 2)
                sc.setdefault("dialogue_tracks", []).append({
                    "id": f"dlg_{len(sc.get('dialogue_tracks') or []) + 1:03d}",
                    "speaker_id": ch["id"],
                    "speaker_name": ch.get("name", ch["id"]),
                    "text": text,
                    "start_s": round(st, 3),
                    "duration_s": round(dur_seg, 3),
                    "emotion": str(op.get("emotion") or ch.get("emotion") or "NEUTRAL").upper(),
                })
                ch["speech"] = text
                last_action_end_s = en
                applied_summaries.append(f"dlg({ch['id']}: {text[:24]})")

            elif otype == "modify_environment":
                cur_bg = str(op.get("background") or sc.get("background") or "STUDIO").upper()
                cur_bg = detect_location_from_text(cur_bg, default=cur_bg)
                cur_w = dict(sc.get("world") or {})
                if op.get("weather"):
                    cur_w["weather"] = str(op["weather"]).lower()
                if op.get("time_of_day") or op.get("light"):
                    tod = str(op.get("time_of_day") or op.get("light")).lower()
                    cur_w["time_of_day"] = tod
                    cur_w["light"] = "night" if tod in ("night", "nighttime") else tod
                env = build_environment_for_scene(
                    "",
                    location_hint=cur_bg,
                    time_of_day=str(cur_w.get("time_of_day") or cur_w.get("light") or "day"),
                    weather=str(cur_w.get("weather") or "clear"),
                )
                # Ensure rain/weather requested on an indoor set transitions outdoors cleanly unless bg explicitly set indoor
                from engine.world_state import OUTDOORS
                if cur_w.get("weather") in ("rain", "snow") and cur_bg not in OUTDOORS and not op.get("background"):
                    env = build_environment_for_scene("", location_hint="STREET", time_of_day=cur_w.get("light", "day"), weather=cur_w["weather"])
                sc["background"] = env["background"]
                sc["world"] = env["world"]
                sc["lighting"] = env["lighting"]
                if isinstance(op.get("effects"), list):
                    for ef in op["effects"]:
                        ef_u = str(ef).upper()
                        if ef_u and ef_u not in sc.get("effects", []):
                            sc.setdefault("effects", []).append(ef_u)
                applied_summaries.append(f"env({sc['background']}, {sc['world']})")

            elif otype == "change_lighting":
                lt = dict(sc.get("lighting") or {"mode": "bright", "ambient": 1.0, "warmth": 0.0, "tint": ""})
                for k in ("mode", "tint"):
                    if k in op and op[k] is not None:
                        lt[k] = str(op[k])
                for k in ("ambient", "warmth"):
                    if k in op and op[k] is not None:
                        lt[k] = max(0.0, min(2.0, float(op[k])))
                sc["lighting"] = lt
                if lt.get("mode") in ("night", "sunset", "sunrise", "day"):
                    w = dict(sc.get("world") or {})
                    w["light"] = lt["mode"]
                    sc["world"] = w
                applied_summaries.append(f"lighting({lt.get('mode')}, amb={lt.get('ambient')})")

            elif otype == "add_camera":
                cam = str(op.get("camera") or "CLOSE_UP").upper()
                sc["camera"] = cam
                sc["camera_mode"] = cam
                sc["locked"] = True
                sc.setdefault("camera_keyframes", []).append({
                    "start_s": float(op.get("start_s") or 0.0),
                    "camera": cam,
                    "target": op.get("target", ""),
                    "zoom": float(op.get("zoom") or (1.35 if "CLOSE" in cam else 1.0)),
                })
                applied_summaries.append(f"camera({cam})")

            elif otype == "extend_scene":
                delta = float(op.get("delta_seconds") or op.get("duration_seconds") or 5.0)
                sc["duration"] = round(max(1.0, float(sc.get("duration", 3.5)) + delta), 2)
                applied_summaries.append(f"extend(duration={sc['duration']}s)")

            elif otype == "split_scene":
                dur = float(sc.get("duration", 4.0))
                at_s = max(0.5, min(dur - 0.5, float(op.get("at_seconds") or dur * 0.5)))
                sc["duration"] = round(at_s, 2)
                right_half = copy.deepcopy(sc)
                right_half["id"] = f"scene_{len(scenes) + 1:03d}"
                right_half["duration"] = round(dur - at_s, 2)
                scenes.insert(scene_idx + 1, right_half)
                applied_summaries.append(f"split(@{at_s:.1f}s)")

            elif otype == "create_transition":
                if op.get("transition_in"):
                    sc["transition_in"] = str(op["transition_in"]).upper()
                if op.get("transition_out"):
                    sc["transition_out"] = str(op["transition_out"]).upper()
                applied_summaries.append("transition")

            elif otype == "global_change":
                if op.get("style"):
                    working["style"] = str(op["style"])
                if op.get("weather") or op.get("light"):
                    for s_item in scenes:
                        w = dict(s_item.get("world") or {})
                        if op.get("weather"):
                            w["weather"] = str(op["weather"]).lower()
                        if op.get("light"):
                            w["light"] = str(op["light"]).lower()
                        s_item["world"] = w
                applied_summaries.append("global_change")

        sc["revision"] = int(sc.get("revision", 1) or 1) + 1
        sc["last_edit_summary"] = ", ".join(applied_summaries)[:180]
        # Validate legacy contract per edited scene before committing transaction
        validate_scene(to_legacy_scenes([sc])[0], mode="moving", style=working.get("style", "s1_rsa_whiteboard"), index=scene_idx)

        recompute_scene_times(working)
        sync_registries(working)
        ok_g, errs_g = validate_scene_graph(working)
        if not ok_g:
            raise ValueError("; ".join(errs_g))

        working.setdefault("ai_edit_history", []).append({
            "timestamp": int(time.time()),
            "scene_id": sc["id"],
            "command": str(command_text or ""),
            "operations": copy.deepcopy(operations),
            "summary": ", ".join(applied_summaries),
        })
        impacts = analyze_continuity_impact(graph, working, scene_idx)
        return {
            "ok": True,
            "error": "",
            "graph": working,
            "applied": applied_summaries,
            "continuity_warnings": impacts,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "graph": graph,
            "applied": [],
            "continuity_warnings": [],
        }

