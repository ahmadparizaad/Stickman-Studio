# Created by Atharv Hatwar
"""Small serializable outdoor state, shared by both compositors and planning paths."""
from __future__ import annotations

import math
import re

from PIL import ImageDraw

OUTDOORS = frozenset(("PARK", "NATURE_FOREST", "CITY", "STREET", "MOUNTAIN", "MEDIEVAL_CASTLE",
                      "BEACH", "FARM", "VILLAGE", "DESERT", "GARDEN", "STATION",
                      "RAILWAY_STATION", "AIRPORT_TARMAC"))


def normalize(world, location):
    if not isinstance(world, dict) or location not in OUTDOORS:
        return {}
    light, weather = world.get("light"), world.get("weather")
    return {k: v for k, v, allowed in (
        ("light", light, ("sunrise", "day", "sunset", "night")),
        ("weather", weather, ("rain", "snow", "clear")),
    ) if v in allowed}


def advance(previous, location, text):
    if location not in OUTDOORS:
        return {}
    state = normalize(previous, location)
    if re.search(r"\b(another day|next (?:day|morning)|weeks? later|elsewhere)\b", text):
        state.clear()
    for light, pattern in (
        ("night", "night|nighttime|midnight|after dark|moonlight"),
        ("sunset", "sunset|dusk|evening"), ("sunrise", "sunrise|dawn|morning"),
        ("day", "noon|daylight|midday|sunny|afternoon|daytime"),
    ):
        if re.search(rf"\b(?:{pattern})\b", text):
            state["light"] = light
            break
    if re.search(r"\b(?:stops? (?:raining|snowing)|(?:rain|snow) (?:stops?|stopped|ends?|ended)|"
                 r"clear(?:s|ed)? (?:up|sky)|sunny|no (?:rain|snow)|after the rain)\b", text):
        state["weather"] = "clear"
    elif re.search(r"\b(?:rain(?:s|y|ing)?|downpour|drizzle|rainstorm)\b", text):
        state["weather"] = "rain"
    elif re.search(r"\b(?:snow(?:s|y|ing|fall)?|blizzard)\b", text):
        state["weather"] = "snow"
    return state


def draw_precipitation(canvas, weather, seconds, front=False, dark=False):
    """Two deterministic particle planes in stage space. No particle frame history."""
    if weather not in ("rain", "snow"):
        return
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    rain = weather == "rain"
    unit = max(1., min(w, h)/540)
    size = max(1, round(unit * (1.4 if front else .76)))
    color = ("#99BBD0" if dark else "#6F97B4") if rain else ("#FFFFFF" if front else "#EDF7FF")
    for i in range(16 if front else 58):
        seed = i + (127 if front else 1)
        speed = (1.55 if rain else .15) * (1.6 if front else 1) * (.85 + (seed*13 % 29)/92)
        phase = (seed * .75487766 + seconds * speed) % 1.
        drift = -.085 * phase if rain else math.sin(seconds * 1.4 + seed*2.3) * .026
        x = int(w * ((seed * .61803399 + drift) % 1.))
        y = int(h * phase * (1. if front else .74))
        if rain:
            dy = size * (9 if front else 6)
            draw.line((x, y, x+max(1, dy//6), y-dy), fill=color, width=size)
            if phase > .93 and not front:
                radius = int(1+100*(phase-.93)*unit)
                draw.arc((x-radius, int(h*.74)-size, x+radius, int(h*.74)+size), 10, 170,
                         fill=color, width=size)
        else:
            draw.ellipse((x-size, y-size, x+size, y+size), fill=color)
