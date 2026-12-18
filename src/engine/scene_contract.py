# Created by Atharv Hatwar
"""Boundary adapters for the two on-disk scene formats. No model or UI imports."""
from __future__ import annotations

import math
from copy import deepcopy

STAGES = ("STAGE_STANDARD", "STAGE_INTERACTION")

# Alternatives for non-literal gestures. No substitution for specific physical actions.
GROUPS = (
    ("STAND", "THINK", "PRESENT", "POINT_RIGHT", "POINT_UP"),
    ("CONFUSED", "SHRUG", "CONFUSED_WONDERING", "THINK"),
    ("COWER", "FACEPALM", "HEADACHE_STRESS", "DISAPPOINTED"),
    ("CELEBRATE", "TRIUMPH_FIST", "LAUGH"),
    ("SCROLL_PHONE", "LOOK_PHONE", "CHECK_NOTIFICATIONS"),
)


def alternatives(action, index, total):
    group = next((g for g in GROUPS if action in g), ())
    options = [a for a in group if a != action]
    if options:
        offset = (index + total) % len(options)
        return options[offset:] + options[:offset]
    return []


def number(value, low, high, default):
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(high, max(low, n)) if math.isfinite(n) else default


def validate_scene(raw, mode="moving", style="s1_rsa_whiteboard", index=0):
    """Copy caller-owned data, constrain rendering inputs and mirror the visible action."""
    if not isinstance(raw, dict) or mode not in ("moving", "cis"):
        raise ValueError("Expected a moving or CIS scene dictionary")
    scene = deepcopy(raw)
    scene["scene_id"] = index + 1
    scene["narration"] = str(raw.get("narration") or "").strip()
    if "duration" in raw or mode == "moving":
        scene["duration"] = number(raw.get("duration"), .05, 86400, 3.5)
    if mode == "cis":
        from engine.cis_storyboard_planner import CHOREOGRAPHY_TYPES, LAYOUT_MODES
        if scene.get("stage"):
            scene["stage"] = validate_scene(scene["stage"], index=index)
        choreo = scene.get("choreography") or scene.get("composition_type")
        if choreo not in CHOREOGRAPHY_TYPES:
            choreo = "dynamic_synthesizer"
        scene["choreography"] = scene["composition_type"] = choreo
        if scene.get("layout_mode") not in LAYOUT_MODES:
            scene["layout_mode"] = "clean_stage"
        for key in ("scene_title", "scene_subtitle"):
            scene[key] = str(scene.get(key) or "")[:120]
        if not isinstance(scene.get("theme"), dict):
            scene.pop("theme", None)
        if not isinstance(scene.get("steps"), list):
            scene.pop("steps", None)
        elif scene.get("steps"):
            scene["steps"] = [str(v)[:24] for v in scene["steps"][:4]]
            scene["steps"].extend([""] * (4 - len(scene["steps"])))
        scene["variant_seed"] = int(number(scene.get("variant_seed"), 0, 2**32-1, index))
        return scene

    from animation.stickman import POSE_SEQUENCES, _BASE_POSES
    from engine.scene_templates import normalize_scene_for_composer

    scene["id"] = index + 1
    for field, limit in (("characters", 12), ("objects", 32), ("effects", 16)):
        items = scene.get(field)
        if not isinstance(items, list):
            items = []
        scene[field] = [v for v in items[:limit] if isinstance(v, (str, dict)) and v]
    if not scene["characters"]:
        scene["characters"] = ["PERSON_A"]
    for field, key in (("characters", "id"), ("objects", "asset")):
        if any(isinstance(v, dict) for v in scene[field]):
            scene[field] = [{key: v} if isinstance(v, str) else v for v in scene[field]]
    scene = normalize_scene_for_composer(scene, style_id=style)
    from engine.world_state import normalize
    scene["world"] = normalize(scene.get("world"), scene.get("background"))
    for i, char in enumerate(scene["characters"]):
        act = str(char.get("action") or (scene.get("action") if not i else "STAND")).upper()
        char["action"] = act if act in POSE_SEQUENCES or act in _BASE_POSES else "STAND"
        if "previous_action" in char:
            if not isinstance(char["previous_action"], str) or char["previous_action"] not in POSE_SEQUENCES:
                char.pop("previous_action")
            char["previous_speed"] = number(char.get("previous_speed"), .4, 2, 1)
            char["previous_span"] = number(char.get("previous_span"), 0, 1, 0)
            char["previous_time"] = number(char.get("previous_time"), 0, 86400, 0)
        char["motion_speed"] = number(char.get("motion_speed"), .4, 2, 1)
        char.setdefault("emotion", scene.get("emotion", "NEUTRAL"))
        for key in ("start_x", "end_x", "y", "scale"):
            if key in char:
                char[key] = number(char[key], .1 if key == "scale" else 0,
                                   3 if key == "scale" else 1, 1 if key == "scale" else .5)
    scene["action"] = scene["characters"][0]["action"]
    from engine.vector_drawing import validate_drawing
    drawings = 0
    for obj in scene["objects"]:
        if "drawing" in obj:
            drawings += 1
            if drawings > 4:
                raise ValueError("At most four vector drawings per scene")
            validate_drawing(obj["drawing"])
            obj["asset"] = "VECTOR"
        for key in ("x", "y", "width", "height"):
            if key in obj:
                obj[key] = number(obj[key], 0, 1, .5 if key in ("x", "y") else .15)
    return scene


def protected(scene):
    return any(scene.get(k) for k in ("_explicit_action", "intentional_repeat", "continuous_action", "locked"))


def repair_runs(scenes, logs):
    """Only change the leading actor, and only when the renderer uses its pose."""
    recent = []
    for i, scene in enumerate(scenes):
        action = scene["action"]
        if (not protected(scene) and scene.get("layout_archetype", STAGES[0]) in STAGES
                and recent[-2:] == [action, action]):
            choices = alternatives(action, i, len(scenes))
            if choices:
                replacement = min(choices, key=lambda a: recent[-5:].count(a))
                scene["characters"][0]["action"] = scene["action"] = replacement
                logs.append(f"Anti-Repetition: Scene #{i+1} lead {action} -> {replacement}.")
            else:
                logs.append(f"Scene #{i+1} retains repeated physical action {action}.")
        recent.append(scene["action"])
