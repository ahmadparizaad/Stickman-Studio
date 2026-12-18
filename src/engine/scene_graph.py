# Created by Atharv Hatwar
"""
scene_graph.py - Persistent V3 Editable Scene Graph & Migration Layer.
======================================================================
Unified representation connecting GenerativeSceneEngine, SceneCopilot,
Direct Canvas Manipulation, 13-Track Timeline, `.stickproj` persistence,
and backward-compatible `SceneContract.validate_scene` rendering pipelines.
"""
from __future__ import annotations

import math
import time
from copy import deepcopy
from typing import Any, Optional

SCENE_GRAPH_SCHEMA_VERSION = 3

TRACK_NAMES: tuple[str, ...] = (
    "Scenes",
    "Characters",
    "Objects",
    "Backgrounds",
    "Animations",
    "Dialogue",
    "Narration",
    "Music",
    "SFX",
    "Camera",
    "Lighting",
    "VFX",
    "Transitions",
)


def _finite(val: Any, default: float, lo: Optional[float] = None, hi: Optional[float] = None) -> float:
    try:
        n = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(n):
        return default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


def parse_timestamp_seconds(expr: str | float | int) -> Optional[float]:
    """Parse '00:15', '1:05.5', '15s', or numeric seconds -> float seconds."""
    if isinstance(expr, (int, float)):
        v = float(expr)
        return max(0.0, v) if math.isfinite(v) else None
    text = str(expr or "").strip().lower().rstrip("s")
    if not text:
        return None
    if ":" in text:
        parts = text.split(":")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return None
        if len(nums) == 2:
            return max(0.0, nums[0] * 60.0 + nums[1])
        if len(nums) == 3:
            return max(0.0, nums[0] * 3600.0 + nums[1] * 60.0 + nums[2])
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        return None


def _next_unique_id(prefix: str, candidate: Optional[str], used: set[str]) -> str:
    if candidate and str(candidate).strip() and str(candidate).strip() not in used:
        val = str(candidate).strip()
        used.add(val)
        return val
    n = 1
    while f"{prefix}_{n:03d}" in used:
        n += 1
    val = f"{prefix}_{n:03d}"
    used.add(val)
    return val


def default_track_states() -> dict[str, dict[str, bool]]:
    return {t: {"visible": True, "locked": False, "muted": False} for t in TRACK_NAMES}


def normalize_character_node(raw: Any, index: int, used_ids: Optional[set[str]] = None) -> dict[str, Any]:
    used = used_ids if used_ids is not None else set()
    if isinstance(raw, str):
        c: dict[str, Any] = {"id": raw}
    elif isinstance(raw, dict):
        c = deepcopy(raw)
    else:
        c = {}

    raw_id = str(c.get("id") or "").strip()
    if not raw_id:
        raw_id = f"character_{index + 1:03d}"
    cid = _next_unique_id("character", raw_id, used)
    c["id"] = cid
    c["entity_type"] = "character"
    c["name"] = str(c.get("name") or ("Character A" if index == 0 else f"Character {index + 1}"))[:48]
    c["gender"] = str(c.get("gender") or ("female" if "female" in c["name"].lower() or "girl" in c["name"].lower() else "neutral"))
    c["action"] = str(c.get("action") or "STAND").upper()
    c["emotion"] = str(c.get("emotion") or "NEUTRAL").upper()
    c["motion_speed"] = _finite(c.get("motion_speed"), 1.0, 0.3, 2.5)
    c["start_x"] = _finite(c.get("start_x"), 0.35 if index == 0 else 0.65, 0.02, 0.98)
    c["end_x"] = _finite(c.get("end_x"), c["start_x"], 0.02, 0.98)
    c["y"] = _finite(c.get("y"), 0.5, 0.05, 0.98)
    c["scale"] = _finite(c.get("scale"), 1.0, 0.25, 2.5)
    c["rotation"] = _finite(c.get("rotation"), 0.0, -360.0, 360.0)
    c["layer_z"] = int(_finite(c.get("layer_z"), 20 + index, 0, 200))
    c["visible"] = bool(c.get("visible", True))
    c["locked"] = bool(c.get("locked", False))
    if "color" in c and c["color"]:
        c["color"] = str(c["color"])[:32]
    if "outfit" in c:
        c["outfit"] = str(c["outfit"])[:40]
    if "accessory" in c:
        c["accessory"] = str(c["accessory"])[:40]
    if not isinstance(c.get("holding"), list):
        c["holding"] = [str(c["holding"])] if c.get("holding") else []
    if not isinstance(c.get("action_tracks"), list):
        c["action_tracks"] = []
    return c


def normalize_object_node(raw: Any, index: int, used_ids: Optional[set[str]] = None) -> dict[str, Any]:
    used = used_ids if used_ids is not None else set()
    if isinstance(raw, str):
        o: dict[str, Any] = {"asset": raw}
    elif isinstance(raw, dict):
        o = deepcopy(raw)
    else:
        o = {"asset": "PROP"}

    oid = _next_unique_id("object", o.get("id"), used)
    o["id"] = oid
    o["entity_type"] = "object"
    o["asset"] = str(o.get("asset") or ("VECTOR" if "drawing" in o else "PROP")).upper()
    if "drawing" in o:
        o["asset"] = "VECTOR"
    o["description"] = str(o.get("description") or o.get("label") or o["asset"])[:140]
    o["x"] = _finite(o.get("x"), 0.5, 0.0, 1.0)
    o["y"] = _finite(o.get("y"), 0.65, 0.0, 1.0)
    o["width"] = _finite(o.get("width"), 0.14, 0.02, 1.0)
    o["height"] = _finite(o.get("height"), 0.18, 0.02, 1.0)
    o["rotation"] = _finite(o.get("rotation"), 0.0, -360.0, 360.0)
    o["scale"] = _finite(o.get("scale"), 1.0, 0.15, 3.0)
    o["layer_z"] = int(_finite(o.get("layer_z"), 10 + index, 0, 200))
    o["visible"] = bool(o.get("visible", True))
    o["locked"] = bool(o.get("locked", False))
    o["glow"] = bool(o.get("glow", False))
    o["glow_color"] = str(o.get("glow_color") or "#FFD54F")[:24]
    o["glow_intensity"] = _finite(o.get("glow_intensity"), 0.85 if o["glow"] else 0.0, 0.0, 2.0)
    return o


def normalize_scene_node(
    raw: dict[str, Any],
    index: int,
    start_time: float = 0.0,
    style: str = "s1_rsa_whiteboard",
    used_scene_ids: Optional[set[str]] = None,
) -> dict[str, Any]:
    used_s = used_scene_ids if used_scene_ids is not None else set()
    s = deepcopy(raw) if isinstance(raw, dict) else {}

    raw_sid = s.get("id")
    if isinstance(raw_sid, int) or not raw_sid:
        raw_sid_str = f"scene_{index + 1:03d}"
    else:
        raw_sid_str = str(raw_sid)
    s["id"] = _next_unique_id("scene", raw_sid_str, used_s)
    s["scene_id"] = index + 1
    s["start_time"] = round(max(0.0, float(start_time)), 4)
    s["duration"] = _finite(s.get("duration"), 3.5, 0.1, 3600.0)
    s["narration"] = str(s.get("narration") or "").strip()
    s["background"] = str(s.get("background") or "STUDIO").upper()
    s["camera"] = str(s.get("camera") or s.get("camera_mode") or "MEDIUM").upper()
    s["camera_mode"] = s["camera"]
    s["emotion"] = str(s.get("emotion") or "NEUTRAL").upper()
    s["locked"] = bool(s.get("locked", False))
    s["variant_seed"] = int(_finite(s.get("variant_seed"), index + 17, 0, 2**31 - 1))
    if not isinstance(s.get("world"), dict):
        s["world"] = {"time_of_day": "day", "light": "bright", "weather": "clear", "mood": "neutral"}
    if not isinstance(s.get("lighting"), dict):
        s["lighting"] = {
            "mode": str(s["world"].get("light", "bright")),
            "ambient": 1.0 if s["world"].get("light") != "night" else 0.42,
            "warmth": 0.0,
            "tint": "",
        }
    if not isinstance(s.get("effects"), list):
        s["effects"] = []
    if not isinstance(s.get("camera_keyframes"), list):
        s["camera_keyframes"] = []

    char_ids: set[str] = set()
    raw_chars = s.get("characters") or ["character_001"]
    s["characters"] = [normalize_character_node(c, i, char_ids) for i, c in enumerate(raw_chars[:12])]
    if not s["characters"]:
        s["characters"] = [normalize_character_node("character_001", 0, char_ids)]
    s["action"] = str(s["characters"][0].get("action") or s.get("action") or "STAND").upper()

    obj_ids: set[str] = set()
    raw_objs = s.get("objects") or []
    s["objects"] = [normalize_object_node(o, i, obj_ids) for i, o in enumerate(raw_objs[:32])]

    if not isinstance(s.get("dialogue_tracks"), list):
        s["dialogue_tracks"] = []
    if not isinstance(s.get("audio_tracks"), dict):
        s["audio_tracks"] = {"narration": [], "music": [], "sfx": []}
    if not isinstance(s.get("tracks"), dict):
        s["tracks"] = default_track_states()
    else:
        base_t = default_track_states()
        for tname, tcfg in s["tracks"].items():
            if tname in base_t and isinstance(tcfg, dict):
                base_t[tname].update({
                    "visible": bool(tcfg.get("visible", True)),
                    "locked": bool(tcfg.get("locked", False)),
                    "muted": bool(tcfg.get("muted", False)),
                })
        s["tracks"] = base_t

    s.setdefault("transition_in", "cut")
    s.setdefault("transition_out", "cut")
    s["revision"] = int(_finite(s.get("revision"), 1, 1, 1_000_000))
    return s


def recompute_scene_times(graph: dict[str, Any]) -> dict[str, Any]:
    """Recompute contiguous start_time values and total project duration."""
    cursor = 0.0
    used_s: set[str] = set()
    scenes = graph.get("scenes") or []
    for idx, sc in enumerate(scenes):
        if isinstance(sc, dict):
            sc["id"] = _next_unique_id("scene", sc.get("id"), used_s)
            sc["scene_id"] = idx + 1
            dur = _finite(sc.get("duration"), 3.5, 0.1, 3600.0)
            sc["duration"] = round(dur, 4)
            sc["start_time"] = round(cursor, 4)
            cursor += sc["duration"]
    graph["duration"] = round(cursor, 4)
    return graph


def sync_registries(graph: dict[str, Any]) -> dict[str, Any]:
    """Synchronize persistent characters_registry & assets_registry from scene nodes."""
    creg = dict(graph.get("characters_registry") or {})
    areg = dict(graph.get("assets_registry") or {})
    for sc in graph.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        for ch in sc.get("characters") or []:
            if not isinstance(ch, dict) or not ch.get("id"):
                continue
            cid = str(ch["id"])
            prev = dict(creg.get(cid) or {})
            prev.update({
                "id": cid,
                "name": ch.get("name", prev.get("name", cid)),
                "gender": ch.get("gender", prev.get("gender", "neutral")),
                "color": ch.get("color", prev.get("color", "")),
                "outfit": ch.get("outfit", prev.get("outfit", "")),
                "accessory": ch.get("accessory", prev.get("accessory", "")),
                "scale": ch.get("scale", prev.get("scale", 1.0)),
                "last_emotion": ch.get("emotion", prev.get("last_emotion", "NEUTRAL")),
                "last_location": sc.get("background", prev.get("last_location", "STUDIO")),
                "held_objects": list(ch.get("holding") or prev.get("held_objects") or []),
            })
            creg[cid] = prev
        for ob in sc.get("objects") or []:
            if not isinstance(ob, dict) or not ob.get("id"):
                continue
            if "drawing" in ob and isinstance(ob["drawing"], dict):
                oid = str(ob["id"])
                areg[oid] = {
                    "id": oid,
                    "description": ob.get("description", ob.get("asset", "VECTOR")),
                    "asset": ob.get("asset", "VECTOR"),
                    "drawing": deepcopy(ob["drawing"]),
                    "anchors": deepcopy(ob.get("anchors") or ob["drawing"].get("anchors") or {}),
                    "glow": bool(ob.get("glow", False)),
                }
    graph["characters_registry"] = creg
    graph["assets_registry"] = areg
    return graph


def create_scene_graph(
    scenes: Optional[list[dict[str, Any]]] = None,
    *,
    script: str = "",
    topic: str = "",
    style: str = "s1_rsa_whiteboard",
    style_variant: str = "",
    format: str = "9:16",
    duration: float = 30.0,
    seed: int = 17,
    voice_id: str = "",
    output_path: str = "",
    assets_registry: Optional[dict[str, Any]] = None,
    characters_registry: Optional[dict[str, Any]] = None,
    ai_edit_history: Optional[list[dict[str, Any]]] = None,
    branches: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build a canonical v3 scene graph from scenes or script metadata."""
    used_s: set[str] = set()
    norm_scenes: list[dict[str, Any]] = []
    t = 0.0
    for idx, sc in enumerate(scenes or []):
        node = normalize_scene_node(sc, idx, start_time=t, style=style, used_scene_ids=used_s)
        norm_scenes.append(node)
        t += float(node["duration"])

    graph: dict[str, Any] = {
        "schema_version": SCENE_GRAPH_SCHEMA_VERSION,
        "updated_at": int(time.time()),
        "topic": str(topic or ""),
        "script": str(script or ""),
        "style": str(style or "s1_rsa_whiteboard"),
        "style_variant": str(style_variant or ""),
        "format": str(format or "9:16"),
        "seed": int(seed or 17),
        "voice_id": str(voice_id or ""),
        "output_path": str(output_path or ""),
        "duration": round(t if norm_scenes else float(duration or 30.0), 4),
        "scenes": norm_scenes,
        "characters_registry": deepcopy(characters_registry or {}),
        "assets_registry": deepcopy(assets_registry or {}),
        "active_branch": "main",
        "branches": deepcopy(branches or {}),
        "ai_edit_history": list(ai_edit_history or []),
    }
    if norm_scenes:
        recompute_scene_times(graph)
    sync_registries(graph)
    return graph


def to_legacy_scenes(graph_or_scenes: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract rendering/contract-compatible `preplanned_scenes` preserving additive V3 fields."""
    raw_list = graph_or_scenes.get("scenes", []) if isinstance(graph_or_scenes, dict) else (graph_or_scenes or [])
    out: list[dict[str, Any]] = []
    for idx, sc in enumerate(raw_list):
        if not isinstance(sc, dict):
            continue
        item = deepcopy(sc)
        item["scene_id"] = idx + 1
        item["node_id"] = str(sc.get("id") or f"scene_{idx + 1:03d}")
        item["id"] = idx + 1
        if item.get("characters"):
            item["action"] = str(item["characters"][0].get("action") or item.get("action") or "STAND").upper()
        out.append(item)
    return out


def migrate_legacy_project(raw_data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade v1/v2 `project_*.json` or normalize v3 `.stickproj` payload cleanly."""
    if not isinstance(raw_data, dict):
        raise ValueError("Project payload must be a JSON object.")
    data = deepcopy(raw_data)
    existing_graph = data.get("scene_graph")
    raw_scenes = (
        existing_graph.get("scenes")
        if isinstance(existing_graph, dict) and isinstance(existing_graph.get("scenes"), list)
        else data.get("preplanned_scenes") or []
    )
    graph = create_scene_graph(
        raw_scenes,
        script=str(data.get("script", "")),
        topic=str(data.get("topic", "")),
        style=str(data.get("style", "s1_rsa_whiteboard")),
        style_variant=str(data.get("style_variant", "")),
        format=str(data.get("format", "9:16")),
        duration=float(data.get("duration", 30) or 30),
        seed=int(data.get("seed", data.get("generation_seed", 17)) or 17),
        voice_id=str(data.get("voice_id", "")),
        output_path=str(data.get("output_path", "")),
        assets_registry=existing_graph.get("assets_registry") if isinstance(existing_graph, dict) else None,
        characters_registry=existing_graph.get("characters_registry") if isinstance(existing_graph, dict) else None,
        ai_edit_history=data.get("ai_edit_history") or (existing_graph.get("ai_edit_history") if isinstance(existing_graph, dict) else None),
        branches=data.get("branches") or (existing_graph.get("branches") if isinstance(existing_graph, dict) else None),
    )
    if isinstance(existing_graph, dict) and existing_graph.get("active_branch"):
        graph["active_branch"] = str(existing_graph["active_branch"])
    data["schema_version"] = SCENE_GRAPH_SCHEMA_VERSION
    data["version"] = SCENE_GRAPH_SCHEMA_VERSION
    data["scene_graph"] = graph
    data["preplanned_scenes"] = to_legacy_scenes(graph)
    return data


def find_scene_by_timestamp(graph: dict[str, Any], timestamp_s: float) -> tuple[int, Optional[dict[str, Any]], float]:
    """Locate scene containing global *timestamp_s*; return (index, scene_node, local_offset_s)."""
    scenes = graph.get("scenes") or []
    if not scenes:
        return -1, None, 0.0
    t = max(0.0, float(timestamp_s))
    cursor = 0.0
    for idx, sc in enumerate(scenes):
        dur = max(0.1, float(sc.get("duration", 3.5) or 3.5))
        if t < cursor + dur or idx == len(scenes) - 1:
            return idx, sc, max(0.0, min(dur, t - cursor))
        cursor += dur
    return 0, scenes[0], 0.0


def validate_scene_graph(graph: dict[str, Any]) -> tuple[bool, list[str]]:
    """Deterministic structural validation for v3 scene graphs."""
    errors: list[str] = []
    if not isinstance(graph, dict):
        return False, ["Scene graph root must be a dict."]
    if int(graph.get("schema_version", 0) or 0) < 3:
        errors.append("Missing or unsupported schema_version (expected >= 3).")
    scenes = graph.get("scenes")
    if not isinstance(scenes, list):
        errors.append("Field 'scenes' must be a list.")
        return False, errors

    from engine.vector_drawing import validate_drawing

    seen_scenes: set[str] = set()
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            errors.append(f"Scene[{idx}] is not a dict.")
            continue
        sid = str(sc.get("id") or "")
        if not sid:
            errors.append(f"Scene[{idx}] missing persistent string id.")
        elif sid in seen_scenes:
            errors.append(f"Duplicate scene id '{sid}'.")
        seen_scenes.add(sid)

        dur = sc.get("duration")
        if not isinstance(dur, (int, float)) or not math.isfinite(float(dur)) or float(dur) <= 0.0:
            errors.append(f"Scene '{sid or idx}' has invalid duration={dur!r}.")

        seen_chars: set[str] = set()
        for cidx, ch in enumerate(sc.get("characters") or []):
            if not isinstance(ch, dict):
                errors.append(f"Scene '{sid}' character[{cidx}] must be dict.")
                continue
            cid = str(ch.get("id") or "")
            if not cid or cid in seen_chars:
                errors.append(f"Scene '{sid}' duplicate or empty character id '{cid}'.")
            seen_chars.add(cid)
            for k in ("start_x", "end_x", "y", "scale"):
                if k in ch and (not isinstance(ch[k], (int, float)) or not math.isfinite(float(ch[k]))):
                    errors.append(f"Scene '{sid}' character '{cid}' non-finite {k}.")

        seen_objs: set[str] = set()
        for oidx, ob in enumerate(sc.get("objects") or []):
            if not isinstance(ob, dict):
                errors.append(f"Scene '{sid}' object[{oidx}] must be dict.")
                continue
            oid = str(ob.get("id") or "")
            if not oid or oid in seen_objs:
                errors.append(f"Scene '{sid}' duplicate or empty object id '{oid}'.")
            seen_objs.add(oid)
            if "drawing" in ob:
                try:
                    validate_drawing(ob["drawing"])
                except Exception as exc:
                    errors.append(f"Scene '{sid}' object '{oid}' invalid drawing: {exc}")

        for didx, dlg in enumerate(sc.get("dialogue_tracks") or []):
            if isinstance(dlg, dict):
                sp = str(dlg.get("speaker_id") or "")
                if sp and seen_chars and sp not in seen_chars:
                    errors.append(f"Scene '{sid}' dialogue[{didx}] references unknown speaker '{sp}'.")

    return len(errors) == 0, errors

