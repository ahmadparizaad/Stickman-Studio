# Created by Atharv Hatwar
"""
world_builder.py - Spatial Relationship Solver & Modular Environment Builder.
=============================================================================
Translates spatial relations (`beside`, `left_of`, `right_of`, `above`, `below`,
`behind`, `in_front_of`, `between`, `near`, `far`) into collision-aware stage
coordinates `(x, y, layer_z)` inside safe composition margins, and constructs
script-coherent backgrounds, time-of-day lighting, weather, and props.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from engine.world_state import normalize as normalize_world_state

_LOCATION_LEXICON: list[tuple[tuple[str, ...], str]] = [
    (("railway station", "train station", "platform", "subway", "metro station"), "STATION"),
    (("airport", "runway", "tarmac", "terminal"), "AIRPORT_TARMAC"),
    (("cafe", "coffee shop", "espresso"), "CAFE"),
    (("library", "bookstore", "bookshelf"), "LIBRARY"),
    (("classroom", "school", "lecture hall"), "CLASSROOM"),
    (("hospital", "clinic", "ward"), "HOSPITAL"),
    (("science lab", "laboratory", "chemistry", "microscope"), "SCIENCE_LAB"),
    (("office", "desk", "cubicle", "boardroom"), "OFFICE"),
    (("kitchen", "cooking", "stove"), "KITCHEN"),
    (("bedroom", "bed", "pillow"), "BEDROOM"),
    (("living room", "sofa", "home", "apartment", "house"), "HOME"),
    (("workshop", "workbench", "garage"), "WORKSHOP"),
    (("park", "bench", "trees", "meadow"), "PARK"),
    (("garden", "flowerbed"), "GARDEN"),
    (("forest", "woods"), "NATURE_FOREST"),
    (("street", "sidewalk", "road", "alley", "highway"), "STREET"),
    (("city", "downtown", "skyline"), "CITY"),
    (("beach", "shore", "ocean", "sea"), "BEACH"),
    (("desert", "dunes"), "DESERT"),
    (("mountain", "summit", "cliff"), "MOUNTAIN"),
    (("castle", "fortress", "throne"), "MEDIEVAL_CASTLE"),
    (("space", "moon", "cosmos", "planet"), "SPACE_COSMOS"),
    (("farm", "barn"), "FARM"),
]


def detect_location_from_text(text: str, default: str = "STUDIO") -> str:
    low = str(text or "").lower()
    for phrases, loc in _LOCATION_LEXICON:
        if any(p in low for p in phrases):
            return loc
    return default


def parse_spatial_relation(instruction: str) -> str:
    low = str(instruction or "").lower()
    if re.search(r"\bto\s+the\s+left\b|\bleft\s+of\b|\bon\s+the\s+left\b", low):
        return "left_of"
    if re.search(r"\bto\s+the\s+right\b|\bright\s+of\b|\bon\s+the\s+right\b", low):
        return "right_of"
    if re.search(r"\bbetween\b", low):
        return "between"
    if re.search(r"\babove\b|\bover\b|\bin\s+the\s+sky\b|\boverhead\b", low):
        return "above"
    if re.search(r"\bbelow\b|\bunder\b|\bunderneath\b", low):
        return "below"
    if re.search(r"\bbehind\b|\bin\s+back\b", low):
        return "behind"
    if re.search(r"\bin\s+front\s+of\b|\bahead\s+of\b", low):
        return "in_front_of"
    if re.search(r"\bfar\b|\bdistance\b", low):
        return "far"
    if re.search(r"\binside\b|\bon\s+top\b|\bon\b", low):
        return "inside"
    if re.search(r"\bbeside\b|\bnext\s+to\b|\bnear\b|\balongside\b", low):
        return "beside"
    return "beside"


def resolve_spatial_placement(
    relation: str,
    anchor_entity: Optional[dict[str, Any]] = None,
    secondary_entity: Optional[dict[str, Any]] = None,
    *,
    obj_width: float = 0.14,
    obj_height: float = 0.18,
    scene_chars: Optional[list[dict[str, Any]]] = None,
    scene_objects: Optional[list[dict[str, Any]]] = None,
) -> tuple[float, float, int]:
    """
    Compute collision-aware `(x, y, layer_z)` inside composition margins `[0.09..0.91]`
    from a semantic spatial relation (`beside`, `left_of`, `right_of`, `above`, etc.).
    """
    rel = str(relation or "beside").lower().strip()
    ax = float(anchor_entity.get("x", anchor_entity.get("start_x", 0.45))) if isinstance(anchor_entity, dict) else 0.45
    ay = float(anchor_entity.get("y", 0.65)) if isinstance(anchor_entity, dict) else 0.65
    bx = float(secondary_entity.get("x", secondary_entity.get("start_x", 0.68))) if isinstance(secondary_entity, dict) else 0.68
    by = float(secondary_entity.get("y", 0.65)) if isinstance(secondary_entity, dict) else 0.65

    half_clear = max(0.11, obj_width * 0.72)
    x, y, z = ax, ay, 12

    if rel in ("left_of", "left"):
        x = ax - half_clear
        y = max(0.54, min(0.72, ay))
    elif rel in ("right_of", "right"):
        x = ax + half_clear
        y = max(0.54, min(0.72, ay))
    elif rel in ("beside", "near", "next_to"):
        # Pick side with greater free room toward stage center/edges
        if ax >= 0.52:
            x = ax - half_clear
        else:
            x = ax + half_clear
        y = max(0.54, min(0.72, ay))
    elif rel == "between" and isinstance(secondary_entity, dict):
        x = (ax + bx) * 0.5
        y = (ay + by) * 0.5
    elif rel == "above":
        x = ax
        y = max(0.14, min(0.32, ay - 0.38))
        z = 26
    elif rel == "below":
        x = ax
        y = min(0.84, max(0.58, ay + 0.16))
        z = 16
    elif rel == "behind":
        x = ax + (0.04 if ax < 0.6 else -0.04)
        y = max(0.46, ay - 0.06)
        z = 6
    elif rel == "in_front_of":
        x = ax + (0.08 if ax < 0.5 else -0.08)
        y = min(0.78, ay + 0.05)
        z = 28
    elif rel == "far":
        x = 0.84 if ax < 0.5 else 0.16
        y = 0.52
        z = 8
    elif rel == "inside":
        x = ax
        y = max(0.20, min(0.78, ay - 0.04))
        z = 18

    # Collision check against non-anchor props when grounded
    if z < 24 and scene_objects:
        occupied = [
            float(o.get("x", 0.5))
            for o in scene_objects
            if isinstance(o, dict) and o.get("visible", True) and int(o.get("layer_z", 12)) < 24
        ]
        for step in (0.0, -0.09, 0.09, -0.17, 0.17):
            cand = max(0.09, min(0.91, x + step))
            if all(abs(cand - ox) >= 0.09 for ox in occupied):
                x = cand
                break

    x = round(max(0.09, min(0.91, x)), 4)
    y = round(max(0.12, min(0.88, y)), 4)
    return x, y, z


def build_environment_for_scene(
    narration: str,
    *,
    location_hint: str = "",
    time_of_day: str = "",
    weather: str = "",
    lighting_override: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build coherent `background`, `world`, and `lighting` dictionaries for a scene."""
    low = f"{location_hint} {narration}".lower()
    bg = str(location_hint).upper() if location_hint else detect_location_from_text(narration, default="STUDIO")

    if not time_of_day:
        if any(w in low for w in ("night", "midnight", "moon", "darkness", "stars", "evening")):
            time_of_day = "night"
        elif any(w in low for w in ("sunset", "dusk", "evening glow")):
            time_of_day = "sunset"
        elif any(w in low for w in ("sunrise", "dawn", "morning")):
            time_of_day = "sunrise"
        else:
            time_of_day = "day"

    if not weather:
        if any(w in low for w in ("rain", "storm", "thunder", "lightning", "drizzle")):
            weather = "rain"
        elif any(w in low for w in ("snow", "blizzard", "winter")):
            weather = "snow"
        else:
            weather = "clear"

    world = normalize_world_state(
        {
            "time_of_day": time_of_day,
            "light": "night" if time_of_day == "night" else ("bright" if time_of_day == "day" else time_of_day),
            "weather": weather,
        },
        bg,
    )
    ambient = 0.42 if world.get("light") == "night" else 1.0
    lighting = {
        "mode": world.get("light", "bright"),
        "ambient": ambient,
        "warmth": 0.25 if time_of_day in ("sunset", "sunrise") else 0.0,
        "tint": "#1E293B" if world.get("light") == "night" else "",
    }
    if isinstance(lighting_override, dict):
        lighting.update(lighting_override)

    return {
        "background": bg,
        "world": world,
        "lighting": lighting,
    }

