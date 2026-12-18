# Created by Atharv Hatwar
"""
nl_editor.py - Safe Offline Natural-Language Scene & Storyboard Editor.
=======================================================================
Applies natural-language editing instructions ("Make the character look
disappointed", "Add rain and dark clouds", "Replace this background with
a city", "Change the camera to a close-up", "Add a second character",
"Make the animation smoother", "Regenerate this scene...") onto validated
scenes while preserving unrelated scenes, narration, and project state.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Callable, Optional

from engine.scene_contract import validate_scene

_EMOTION_ALIASES = {
    "disappointed": "SAD",
    "sad": "SAD",
    "unhappy": "SAD",
    "melancholy": "SAD",
    "happy": "HAPPY",
    "joyful": "HAPPY",
    "cheerful": "HAPPY",
    "excited": "EXCITED",
    "thrilled": "EXCITED",
    "calm": "CALM",
    "peaceful": "CALM",
    "relaxed": "CALM",
    "angry": "ANGRY",
    "furious": "ANGRY",
    "mad": "ANGRY",
    "surprised": "SURPRISED",
    "shocked": "SURPRISED",
    "confused": "CONFUSED",
    "puzzled": "CONFUSED",
    "fear": "FEAR",
    "scared": "FEAR",
    "nervous": "NERVOUS",
    "anxious": "NERVOUS",
    "proud": "PROUD",
    "confident": "CONFIDENT",
    "neutral": "NEUTRAL",
}

_BG_ALIASES = {
    "city": "CITY",
    "skyscraper": "CITY",
    "street": "STREET",
    "highway": "STREET",
    "office": "OFFICE",
    "classroom": "CLASSROOM",
    "school": "CLASSROOM",
    "library": "LIBRARY",
    "park": "PARK",
    "forest": "NATURE_FOREST",
    "woods": "NATURE_FOREST",
    "cafe": "CAFE",
    "coffee": "CAFE",
    "home": "HOME",
    "house": "HOME",
    "bedroom": "BEDROOM",
    "kitchen": "KITCHEN",
    "workshop": "WORKSHOP",
    "lab": "SCIENCE_LAB",
    "laboratory": "SCIENCE_LAB",
    "space": "SPACE_COSMOS",
    "cosmos": "SPACE_COSMOS",
    "mountain": "MOUNTAIN",
    "beach": "BEACH",
    "desert": "DESERT",
    "castle": "MEDIEVAL_CASTLE",
    "hospital": "HOSPITAL",
    "gym": "FITNESS_GYM",
    "studio": "STUDIO",
    "stage": "STAGE",
    "abstract": "ABSTRACT",
}

_CAMERA_ALIASES = {
    "extreme close": "EXTREME_CLOSE",
    "extreme closeup": "EXTREME_CLOSE",
    "extreme close-up": "EXTREME_CLOSE",
    "close-up": "CLOSE_UP",
    "closeup": "CLOSE_UP",
    "close up": "CLOSE_UP",
    "extreme wide": "EXTREME_WIDE",
    "wide": "WIDE",
    "over shoulder": "OVER_SHOULDER",
    "over-the-shoulder": "OVER_SHOULDER",
    "over the shoulder": "OVER_SHOULDER",
    "reveal": "REVEAL",
    "zoom in": "ZOOM_IN",
    "zoom out": "ZOOM_OUT",
    "pan left": "PAN_LEFT",
    "pan right": "PAN_RIGHT",
    "punch in": "PUNCH_IN",
    "medium": "MEDIUM",
    "shake": "CAMERA_SHAKE",
}

_ACTION_ALIASES = {
    "walk": "WALK_RIGHT",
    "run": "RUN",
    "sprint": "SPRINT_FAST",
    "jump": "JUMP",
    "sit": "SIT_DOWN",
    "stand": "STAND",
    "think": "THINK",
    "wave": "WAVE",
    "celebrate": "CELEBRATE",
    "cry": "CRY",
    "laugh": "LAUGH",
    "point": "POINT_RIGHT",
    "type": "TYPING_LAPTOP",
    "read": "READ",
    "climb": "CLIMB",
}


def apply_nl_command(
    scenes: list[dict[str, Any]],
    scene_idx: int,
    command: str,
    *,
    llm_manager: Any = None,
    regenerate_fn: Optional[Callable[[int, dict[str, Any]], dict[str, Any]]] = None,
) -> tuple[list[dict[str, Any]], str, bool]:
    """
    Parse and apply *command* to ``scenes[scene_idx]`` safely without side effects on other scenes.
    Returns ``(new_scenes, status_message, modified)``.
    """
    if not scenes or scene_idx < 0 or scene_idx >= len(scenes):
        return scenes, "No scene selected.", False

    raw_cmd = (command or "").strip()
    if not raw_cmd:
        return scenes, "Enter an editing instruction first.", False

    updated = [copy.deepcopy(s) for s in scenes]
    sc = updated[scene_idx]
    low = raw_cmd.lower()
    changes: list[str] = []

    # 1. Selective Regeneration with different visual concept
    if any(k in low for k in ("regenerate", "different concept", "different visual", "new concept", "recreate scene")):
        seed = int(sc.get("variant_seed", 42) or 42) + 137
        sc["variant_seed"] = seed
        sc["locked"] = False
        if regenerate_fn is not None:
            fresh = regenerate_fn(scene_idx, copy.deepcopy(sc))
            if isinstance(fresh, dict):
                fresh["variant_seed"] = seed
                updated[scene_idx] = validate_scene(fresh, index=scene_idx)
                return updated, f"Regenerated Scene {scene_idx + 1} with seed {seed}.", True
        # Deterministic concept shift fallback when offline without planner callback
        alts = ["WIDE", "CLOSE_UP", "PAN_RIGHT", "REVEAL"]
        sc["camera"] = alts[(alts.index(sc["camera"]) + 1) % len(alts)] if sc.get("camera") in alts else "REVEAL"
        updated[scene_idx] = validate_scene(sc, index=scene_idx)
        return updated, f"Refreshed Scene {scene_idx + 1} visual concept (seed {seed}).", True

    # 2. Emotion edits
    for kw, emo in _EMOTION_ALIASES.items():
        if re.search(rf"\b{re.escape(kw)}\b", low):
            sc["emotion"] = emo
            for ch in sc.get("characters", []):
                if isinstance(ch, dict):
                    ch["emotion"] = emo
            changes.append(f"emotion={emo}")
            break

    # 3. Weather / Dark Clouds / Night / Light edits
    world = dict(sc.get("world") or {})
    if any(w in low for w in ("rain", "storm", "rainy")):
        world["weather"] = "rain"
        changes.append("weather=rain")
    elif any(w in low for w in ("snow", "snowing", "snowy")):
        world["weather"] = "snow"
        changes.append("weather=snow")
    elif any(w in low for w in ("clear sky", "stop rain", "no rain")):
        world["weather"] = None
        changes.append("weather=clear")

    if any(w in low for w in ("dark cloud", "night", "dark sky", "midnight")):
        world["light"] = "night"
        changes.append("light=night")
    elif "sunset" in low or "dusk" in low:
        world["light"] = "sunset"
        changes.append("light=sunset")
    elif "sunrise" in low or "dawn" in low:
        world["light"] = "sunrise"
        changes.append("light=sunrise")
    elif "daylight" in low or "sunny" in low:
        world["light"] = "day"
        changes.append("light=day")
    # 4. Background replacement (and move outdoors automatically if weather requested on indoor room)
    bg_replaced = False
    if any(w in low for w in ("background", "setting", "place", "location", "scene to ", "replace", "change to")):
        for kw, bg in _BG_ALIASES.items():
            if re.search(rf"\b{re.escape(kw)}\b", low):
                sc["background"] = bg
                changes.append(f"background={bg}")
                bg_replaced = True
                break
    if world:
        from engine.world_state import OUTDOORS, normalize
        if world.get("weather") and not bg_replaced and str(sc.get("background", "")).upper() not in OUTDOORS:
            sc["background"] = "STREET"
        sc["world"] = normalize(world, sc.get("background"))

    # 5. Camera framing edits
    for kw, cam in _CAMERA_ALIASES.items():
        if kw in low:
            sc["camera"] = cam
            sc["locked"] = True
            changes.append(f"camera={cam}")
            break

    # 6. Action / pose edits
    for kw, act in _ACTION_ALIASES.items():
        if re.search(rf"\b{re.escape(kw)}(?:s|ing|ed)?\b", low):
            sc["action"] = act
            if sc.get("characters") and isinstance(sc["characters"][0], dict):
                sc["characters"][0]["action"] = act
            changes.append(f"action={act}")
            break

    # 7. Second character addition
    if any(ph in low for ph in ("second character", "another character", "add a friend", "add partner", "two characters")):
        chars = list(sc.get("characters") or [])
        if len(chars) < 2:
            if chars and isinstance(chars[0], dict):
                chars[0]["start_x"] = 0.30
                chars[0]["end_x"] = 0.30
                chars[0]["facing"] = "right"
            chars.append({
                "id": "person_b",
                "name": "Maya",
                "gender": "female",
                "color": "#F43F5E",
                "accessory": "ponytail",
                "action": "LISTEN",
                "emotion": sc.get("emotion", "NEUTRAL"),
                "start_x": 0.70,
                "end_x": 0.70,
                "facing": "left",
                "speaking": False,
            })
            sc["characters"] = chars
            changes.append("added 2nd character")

    # 8. Animation smoothness / pacing
    if any(ph in low for ph in ("smoother", "smooth", "fluid", "slower", "gentler")):
        sc["easing"] = "ease_in_out"
        sc["transition_in"] = sc.get("transition_in") if sc.get("transition_in") not in (None, "", "CUT") else "FADE"
        for ch in sc.get("characters", []):
            if isinstance(ch, dict):
                ch["motion_speed"] = 0.85
        changes.append("smoother motion (ease_in_out)")

    # Optional safe JSON fallback via local LLM if no heuristic rule matched
    if not changes and llm_manager is not None and getattr(llm_manager, "is_available", lambda: False)():
        try:
            prompt = (
                "Return ONLY compact JSON with subset of keys: "
                "{emotion, background, camera, action, add_character, smooth}. "
                f"Instruction: {raw_cmd}"
            )
            reply = llm_manager.generate(prompt, temperature=0.1, max_tokens=120) or ""
            m = re.search(r"\{[^{}]*\}", reply, re.S)
            if m:
                data = json.loads(m.group(0))
                if isinstance(data, dict):
                    if str(data.get("emotion", "")).lower() in _EMOTION_ALIASES:
                        emo = _EMOTION_ALIASES[str(data["emotion"]).lower()]
                        sc["emotion"] = emo
                        for ch in sc.get("characters", []):
                            if isinstance(ch, dict):
                                ch["emotion"] = emo
                        changes.append(f"emotion={emo}")
                    if str(data.get("background", "")).lower() in _BG_ALIASES:
                        sc["background"] = _BG_ALIASES[str(data["background"]).lower()]
                        changes.append(f"background={sc['background']}")
                    if str(data.get("camera", "")).lower() in _CAMERA_ALIASES:
                        sc["camera"] = _CAMERA_ALIASES[str(data["camera"]).lower()]
                        changes.append(f"camera={sc['camera']}")
        except Exception:
            pass

    if not changes:
        # Delegate rich V3 multi-step/object/dialogue/camera/timestamp edits to SceneCopilot
        try:
            from engine.scene_copilot import SceneCopilot
            from engine.scene_graph import to_legacy_scenes

            copilot = SceneCopilot(llm_manager=llm_manager)
            res = copilot.process_instruction(updated, scene_idx, raw_cmd)
            if res.get("ok") and isinstance(res.get("after_graph"), dict):
                out_scenes = to_legacy_scenes(res["after_graph"])
                out_scenes[scene_idx] = validate_scene(out_scenes[scene_idx], index=scene_idx)
                return out_scenes, str(res.get("message") or "Applied Copilot edit."), True
            if res.get("status") == "clarify":
                return scenes, str(res.get("clarification_prompt") or res.get("message")), False
        except Exception:
            pass
        return scenes, f"No editable scene command recognized in: '{raw_cmd}'.", False

    updated[scene_idx] = validate_scene(sc, index=scene_idx)
    return updated, f"Scene {scene_idx + 1}: " + ", ".join(changes), True

