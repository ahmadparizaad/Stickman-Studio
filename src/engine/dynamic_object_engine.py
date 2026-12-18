# Created by Atharv Hatwar
"""
dynamic_object_engine.py - Open-Ended Procedural Vector Object & Safe SVG Engine.
==================================================================================
Synthesizes animated, anchor-aware `vector_drawing` assets for any requested object
description (lamp, airplane, motorcycle, train, phone, oscilloscope, lantern, etc.)
using safe declarative geometry — ZERO arbitrary Python/JS/shell execution.

Includes a `defusedxml`-backed SVG sanitizer that rejects <script>, event handlers,
foreignObject, external resource links, and unsafe URLs before normalizing safe paths.
"""
from __future__ import annotations

import hashlib
import math
import re
from copy import deepcopy
from typing import Any, Optional

from engine.vector_drawing import validate_drawing
from utils.project_store import load_reusable_assets, save_reusable_asset

try:
    from defusedxml import ElementTree as DefusedET
except Exception:  # pragma: no cover
    DefusedET = None  # type: ignore[assignment]

_COLOR_WORDS: dict[str, str] = {
    "red": "#E53935",
    "crimson": "#C62828",
    "blue": "#1E88E5",
    "navy": "#1565C0",
    "sky": "#38BDF8",
    "cyan": "#06B6D4",
    "green": "#16A34A",
    "emerald": "#10B981",
    "yellow": "#FACC15",
    "gold": "#F59E0B",
    "golden": "#F59E0B",
    "amber": "#F59E0B",
    "warm": "#FFB74D",
    "orange": "#FB8C00",
    "purple": "#7C3AED",
    "violet": "#8B5CF6",
    "pink": "#EC4899",
    "white": "#F8FAFC",
    "silver": "#CBD5E1",
    "gray": "#64748B",
    "grey": "#64748B",
    "black": "#1E293B",
    "dark": "#0F172A",
    "brown": "#8D6E63",
    "wood": "#A16207",
    "wooden": "#A16207",
    "neon": "#22D3EE",
}

_DISALLOWED_SVG_TAGS = {"script", "foreignobject", "iframe", "object", "embed", "audio", "video"}


def _extract_palette(description: str, accent_override: str = "") -> tuple[str, str, str]:
    low = str(description or "").lower()
    primary = ""
    for word, hx in _COLOR_WORDS.items():
        if re.search(rf"\b{re.escape(word)}\b", low):
            primary = hx
            break
    if accent_override and re.fullmatch(r"#[0-9A-Fa-f]{6}", accent_override):
        primary = accent_override
    if not primary:
        if any(w in low for w in ("bus", "school bus", "taxi", "cab", "sun", "star", "trophy", "crown", "bulb")):
            primary = "#F59E0B"
        elif any(w in low for w in ("tree", "oak", "pine", "plant", "leaf", "bush", "forest")):
            primary = "#16A34A"
        elif any(w in low for w in ("coffee", "mug", "doughnut", "donut", "cake", "bread", "chocolate", "table", "counter", "desk", "bench", "chair")):
            primary = "#92400E"
        elif any(w in low for w in ("fire", "flame", "rocket")):
            primary = "#EF4444"
        elif any(w in low for w in ("building", "house", "shop", "bakery", "store", "apartment")):
            primary = "#64748B"
        elif any(w in low for w in ("bicycle", "bike", "cycle")):
            primary = "#DC2626"
        else:
            digest = int(hashlib.blake2s(low.encode("utf-8"), digest_size=4).hexdigest(), 16)
            palette = ("#3B82F6", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899", "#06B6D4", "#64748B")
            primary = palette[digest % len(palette)]
    secondary = "#1E293B" if "dark" not in low else "#94A3B8"
    highlight = "#FFF3B0" if ("glow" in low or "lamp" in low or "light" in low) else "#E2E8F0"
    return primary, secondary, highlight


def _safe_id_slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:32]
    h = hashlib.blake2s(str(text or "obj").encode("utf-8"), digest_size=3).hexdigest()
    return f"gen_{slug or 'prop'}_{h}"


def _spinning_part(cx: float, cy: float, radius: float, rim_color: str, hub_color: str, is_propeller: bool = False) -> dict[str, Any]:
    """Pivot a wheel or propeller around its own `(cx, cy)` center using nested groups."""
    inner_layers: list[dict[str, Any]]
    if is_propeller:
        inner_layers = [
            {"kind": "line", "points": [[0.50, round(0.50 - radius, 4)], [0.50, round(0.50 + radius, 4)]], "color": rim_color, "stroke": 0.032},
            {"kind": "line", "points": [[round(0.50 - radius * 0.55, 4), 0.50], [round(0.50 + radius * 0.55, 4), 0.50]], "color": hub_color, "stroke": 0.022},
            {"kind": "ellipse", "points": [[0.46, 0.46], [0.54, 0.54]], "color": hub_color},
        ]
    else:
        r_in = radius * 0.62
        inner_layers = [
            {"kind": "ellipse", "points": [[round(0.5 - radius, 4), round(0.5 - radius, 4)], [round(0.5 + radius, 4), round(0.5 + radius, 4)]], "color": rim_color},
            {"kind": "ellipse", "points": [[round(0.5 - r_in, 4), round(0.5 - r_in, 4)], [round(0.5 + r_in, 4), round(0.5 + r_in, 4)]], "color": hub_color},
            {"kind": "line", "points": [[round(0.5 - r_in, 4), 0.5], [round(0.5 + r_in, 4), 0.5]], "color": rim_color, "stroke": 0.022},
            {"kind": "line", "points": [[0.5, round(0.5 - r_in, 4)], [0.5, round(0.5 + r_in, 4)]], "color": rim_color, "stroke": 0.022},
        ]
    return {
        "kind": "group",
        "keys": [[0.0, round(cx - 0.5, 4), round(cy - 0.5, 4), 1.0, 0.0]],
        "layers": [
            {
                "kind": "group",
                "keys": [[0.0, 0.0, 0.0, 1.0, 0.0], [0.5, 0.0, 0.0, 1.0, 180.0], [1.0, 0.0, 0.0, 1.0, 360.0]],
                "layers": inner_layers,
            }
        ],
    }


def _build_lamp_drawing(primary: str, dark: str, highlight: str, glowing: bool) -> dict[str, Any]:
    shade = "#FFE082" if glowing else primary
    shade_grad = "#FFF8E1" if glowing else "#94A3B8"
    return {
        "anchors": {"base": [0.5, 0.95], "bulb": [0.5, 0.27], "input": [0.5, 0.45]},
        "layers": [
            {"kind": "ellipse", "points": [[0.28, 0.89], [0.72, 0.97]], "color": dark},
            {"kind": "rect", "points": [[0.47, 0.34], [0.53, 0.92]], "color": "#475569", "gradient": dark},
            {"kind": "line", "points": [[0.50, 0.36], [0.40, 0.44]], "color": "#64748B", "stroke": 0.02},
            {"kind": "ellipse", "points": [[0.38, 0.43], [0.42, 0.47]], "color": "#F59E0B"},
            {"kind": "path", "points": [[0.30, 0.14], [0.70, 0.14], [0.80, 0.36], [0.20, 0.36]], "color": shade, "gradient": shade_grad},
            {"kind": "ellipse", "points": [[0.43, 0.22], [0.57, 0.33]], "color": "#FFF9C4" if glowing else highlight},
        ],
    }


def _build_airplane_drawing(primary: str, dark: str, highlight: str) -> dict[str, Any]:
    return {
        "anchors": {"input": [0.5, 0.5], "cockpit": [0.76, 0.47], "tail": [0.14, 0.32], "propeller": [0.92, 0.5]},
        "layers": [
            # Tail stabilizer
            {"kind": "path", "points": [[0.14, 0.46], [0.24, 0.22], [0.33, 0.22], [0.28, 0.46]], "color": primary},
            # Lower wing shadow
            {"kind": "path", "points": [[0.42, 0.52], [0.60, 0.52], [0.48, 0.80], [0.34, 0.80]], "color": "#475569"},
            # Fuselage body
            {"kind": "ellipse", "points": [[0.12, 0.40], [0.88, 0.60]], "color": "#F1F5F9", "gradient": "#CBD5E1"},
            # Racing stripe & nose cone
            {"kind": "rect", "points": [[0.22, 0.49], [0.80, 0.53]], "color": primary},
            # Upper wing
            {"kind": "path", "points": [[0.44, 0.46], [0.62, 0.46], [0.50, 0.20], [0.37, 0.20]], "color": primary, "gradient": highlight},
            # Cockpit & windows
            {"kind": "path", "points": [[0.71, 0.44], [0.83, 0.47], [0.79, 0.52], [0.70, 0.52]], "color": "#0284C7"},
            {"kind": "ellipse", "points": [[0.36, 0.44], [0.42, 0.49]], "color": "#38BDF8"},
            {"kind": "ellipse", "points": [[0.48, 0.44], [0.54, 0.49]], "color": "#38BDF8"},
            {"kind": "ellipse", "points": [[0.60, 0.44], [0.66, 0.49]], "color": "#38BDF8"},
            # Nose propeller pivoting cleanly around aircraft nose (0.89, 0.50)
            _spinning_part(0.89, 0.50, 0.16, dark, primary, is_propeller=True),
        ],
    }


def _build_motorcycle_drawing(primary: str, dark: str, highlight: str, headlight: bool) -> dict[str, Any]:
    return {
        "anchors": {"base": [0.5, 0.90], "seat": [0.42, 0.45], "handle": [0.69, 0.34], "input": [0.5, 0.5]},
        "layers": [
            _spinning_part(0.24, 0.72, 0.15, dark, "#CBD5E1"),
            _spinning_part(0.76, 0.72, 0.15, dark, "#CBD5E1"),
            # Frame, fork & swingarm
            {"kind": "line", "points": [[0.24, 0.72], [0.50, 0.62]], "color": "#475569", "stroke": 0.04},
            {"kind": "line", "points": [[0.76, 0.72], [0.66, 0.36]], "color": "#94A3B8", "stroke": 0.04},
            # Engine & fuel tank & seat
            {"kind": "rect", "points": [[0.42, 0.52], [0.62, 0.68]], "color": "#334155", "gradient": dark},
            {"kind": "path", "points": [[0.44, 0.44], [0.65, 0.42], [0.68, 0.53], [0.46, 0.54]], "color": primary, "gradient": highlight},
            {"kind": "path", "points": [[0.26, 0.47], [0.46, 0.44], [0.46, 0.52], [0.24, 0.52]], "color": "#111827"},
            # Handlebar & headlight
            {"kind": "line", "points": [[0.65, 0.36], [0.73, 0.32]], "color": dark, "stroke": 0.035},
            {"kind": "ellipse", "points": [[0.73, 0.38], [0.83, 0.48]], "color": "#FFF59D" if headlight else "#94A3B8"},
        ],
    }


def _build_car_drawing(primary: str, dark: str, headlight: bool) -> dict[str, Any]:
    return {
        "anchors": {"base": [0.5, 0.88], "seat": [0.5, 0.42], "handle": [0.62, 0.45], "input": [0.5, 0.5]},
        "layers": [
            {"kind": "path", "points": [[0.10, 0.54], [0.26, 0.34], [0.68, 0.34], [0.88, 0.54], [0.90, 0.72], [0.08, 0.72]], "color": primary, "gradient": dark},
            {"kind": "path", "points": [[0.29, 0.38], [0.64, 0.38], [0.74, 0.53], [0.22, 0.53]], "color": "#7DD3FC"},
            {"kind": "ellipse", "points": [[0.16, 0.62], [0.34, 0.84]], "color": "#0F172A"},
            {"kind": "ellipse", "points": [[0.64, 0.62], [0.82, 0.84]], "color": "#0F172A"},
            {"kind": "ellipse", "points": [[0.84, 0.55], [0.92, 0.63]], "color": "#FFF59D" if headlight else "#E2E8F0"},
        ],
    }


def _build_train_drawing(primary: str, dark: str, highlight: str) -> dict[str, Any]:
    return {
        "anchors": {"base": [0.5, 0.90], "input": [0.5, 0.5]},
        "layers": [
            # Smokestack + bezier steam
            {"kind": "rect", "points": [[0.70, 0.22], [0.80, 0.42]], "color": dark},
            {"kind": "bezier", "points": [[0.74, 0.20], [0.64, 0.12], [0.50, 0.16], [0.36, 0.08]], "color": "#CBD5E1", "stroke": 0.045},
            # Engine boiler & cab
            {"kind": "rect", "points": [[0.12, 0.28], [0.40, 0.72]], "color": primary, "gradient": highlight},
            {"kind": "rect", "points": [[0.40, 0.40], [0.84, 0.72]], "color": dark, "gradient": primary},
            {"kind": "rect", "points": [[0.18, 0.34], [0.33, 0.48]], "color": "#BAE6FD"},
            # Cowcatcher & wheels
            {"kind": "path", "points": [[0.84, 0.56], [0.94, 0.74], [0.84, 0.74]], "color": "#F59E0B"},
            {"kind": "ellipse", "points": [[0.16, 0.64], [0.34, 0.86]], "color": "#334155"},
            {"kind": "ellipse", "points": [[0.44, 0.66], [0.60, 0.86]], "color": "#334155"},
            {"kind": "ellipse", "points": [[0.66, 0.66], [0.82, 0.86]], "color": "#334155"},
        ],
    }


def _build_phone_drawing(primary: str, dark: str) -> dict[str, Any]:
    return {
        "anchors": {"grip": [0.5, 0.55], "input": [0.5, 0.5]},
        "layers": [
            {"kind": "rect", "points": [[0.30, 0.10], [0.70, 0.90]], "color": dark},
            {"kind": "rect", "points": [[0.34, 0.17], [0.66, 0.80]], "color": "#38BDF8", "gradient": primary},
            {"kind": "line", "points": [[0.44, 0.13], [0.56, 0.13]], "color": "#94A3B8", "stroke": 0.02},
            {"kind": "ellipse", "points": [[0.47, 0.83], [0.53, 0.87]], "color": "#64748B"},
        ],
    }


def _build_bus_drawing(primary: str, dark: str, highlight: str, headlight: bool) -> dict[str, Any]:
    """Multi-layer transit/school bus with panoramic windows, door, roof vent, bumper, and spinning wheels."""
    return {
        "anchors": {"base": [0.5, 0.88], "seat": [0.34, 0.48], "door": [0.69, 0.65], "input": [0.5, 0.5]},
        "layers": [
            # Roof hatch & transit destination light
            {"kind": "rect", "points": [[0.24, 0.14], [0.42, 0.19]], "color": dark},
            {"kind": "rect", "points": [[0.72, 0.13], [0.85, 0.19]], "color": "#FFF59D" if headlight else "#CBD5E1"},
            # Coach body & lower chassis trim
            {"kind": "path", "points": [[0.06, 0.22], [0.10, 0.18], [0.88, 0.18], [0.94, 0.38], [0.94, 0.74], [0.06, 0.74]], "color": primary, "gradient": highlight},
            {"kind": "rect", "points": [[0.06, 0.54], [0.94, 0.61]], "color": dark},
            {"kind": "rect", "points": [[0.06, 0.69], [0.95, 0.75]], "color": "#334155"},
            # Passenger windows + front windshield + entry door
            {"kind": "rect", "points": [[0.11, 0.26], [0.24, 0.48]], "color": "#BAE6FD"},
            {"kind": "rect", "points": [[0.27, 0.26], [0.40, 0.48]], "color": "#BAE6FD"},
            {"kind": "rect", "points": [[0.43, 0.26], [0.56, 0.48]], "color": "#BAE6FD"},
            {"kind": "rect", "points": [[0.60, 0.26], [0.71, 0.70]], "color": "#475569"},
            {"kind": "rect", "points": [[0.62, 0.29], [0.69, 0.52]], "color": "#7DD3FC"},
            {"kind": "path", "points": [[0.75, 0.25], [0.88, 0.25], [0.92, 0.49], [0.75, 0.49]], "color": "#7DD3FC"},
            # Headlight, taillight & bumpers
            {"kind": "ellipse", "points": [[0.88, 0.58], [0.95, 0.66]], "color": "#FFF59D" if headlight else "#FDE68A"},
            {"kind": "rect", "points": [[0.05, 0.56], [0.09, 0.65]], "color": "#EF4444"},
            # Dual spinning wheels pivoting locally
            _spinning_part(0.24, 0.76, 0.12, "#0F172A", "#CBD5E1"),
            _spinning_part(0.76, 0.76, 0.12, "#0F172A", "#CBD5E1"),
        ],
    }


def _build_bicycle_drawing(primary: str, dark: str) -> dict[str, Any]:
    return {
        "anchors": {"base": [0.5, 0.88], "seat": [0.40, 0.36], "handle": [0.68, 0.32], "input": [0.5, 0.5]},
        "layers": [
            _spinning_part(0.24, 0.70, 0.16, dark, "#94A3B8"),
            _spinning_part(0.76, 0.70, 0.16, dark, "#94A3B8"),
            # Diamond tubular frame, fork & handlebars
            {"kind": "line", "points": [[0.24, 0.70], [0.44, 0.44]], "color": primary, "stroke": 0.032},
            {"kind": "line", "points": [[0.44, 0.44], [0.66, 0.44]], "color": primary, "stroke": 0.032},
            {"kind": "line", "points": [[0.44, 0.44], [0.48, 0.70]], "color": primary, "stroke": 0.032},
            {"kind": "line", "points": [[0.24, 0.70], [0.48, 0.70]], "color": primary, "stroke": 0.032},
            {"kind": "line", "points": [[0.48, 0.70], [0.66, 0.44]], "color": primary, "stroke": 0.032},
            {"kind": "line", "points": [[0.76, 0.70], [0.64, 0.33]], "color": "#475569", "stroke": 0.032},
            {"kind": "line", "points": [[0.62, 0.33], [0.72, 0.30]], "color": dark, "stroke": 0.035},
            {"kind": "rect", "points": [[0.36, 0.38], [0.48, 0.43]], "color": "#111827"},
            {"kind": "ellipse", "points": [[0.44, 0.66], [0.52, 0.74]], "color": "#CBD5E1"},
        ],
    }


def _build_building_drawing(primary: str, dark: str, highlight: str) -> dict[str, Any]:
    return {
        "anchors": {"base": [0.5, 0.92], "door": [0.50, 0.78], "input": [0.5, 0.5]},
        "layers": [
            # Gable/cornice roof + chimney
            {"kind": "rect", "points": [[0.68, 0.10], [0.78, 0.28]], "color": dark},
            {"kind": "path", "points": [[0.10, 0.32], [0.50, 0.10], [0.90, 0.32]], "color": dark, "gradient": primary},
            # Main facade
            {"kind": "rect", "points": [[0.14, 0.32], [0.86, 0.92]], "color": primary, "gradient": highlight},
            # Entry door + doorknob
            {"kind": "rect", "points": [[0.42, 0.64], [0.58, 0.92]], "color": "#78350F"},
            {"kind": "ellipse", "points": [[0.53, 0.77], [0.56, 0.80]], "color": "#F59E0B"},
            # Upper & lower windows
            {"kind": "rect", "points": [[0.22, 0.40], [0.36, 0.54]], "color": "#BAE6FD"},
            {"kind": "rect", "points": [[0.64, 0.40], [0.78, 0.54]], "color": "#BAE6FD"},
            {"kind": "rect", "points": [[0.22, 0.64], [0.36, 0.78]], "color": "#BAE6FD"},
            {"kind": "rect", "points": [[0.64, 0.64], [0.78, 0.78]], "color": "#BAE6FD"},
        ],
    }


def _build_tree_drawing(primary: str, dark: str) -> dict[str, Any]:
    foliage = primary if primary not in ("#3B82F6", "#64748B") else "#16A34A"
    return {
        "anchors": {"base": [0.5, 0.92], "input": [0.5, 0.45]},
        "layers": [
            {"kind": "path", "points": [[0.44, 0.46], [0.56, 0.46], [0.60, 0.92], [0.40, 0.92]], "color": "#78350F"},
            {"kind": "line", "points": [[0.50, 0.58], [0.34, 0.42]], "color": "#78350F", "stroke": 0.04},
            {"kind": "line", "points": [[0.50, 0.56], [0.66, 0.40]], "color": "#78350F", "stroke": 0.04},
            {"kind": "ellipse", "points": [[0.14, 0.24], [0.56, 0.62]], "color": foliage},
            {"kind": "ellipse", "points": [[0.44, 0.24], [0.86, 0.62]], "color": foliage},
            {"kind": "ellipse", "points": [[0.24, 0.08], [0.76, 0.52]], "color": "#22C55E", "gradient": foliage},
        ],
    }


def _build_furniture_drawing(low: str, primary: str, dark: str) -> dict[str, Any]:
    if any(w in low for w in ("chair", "bench", "sofa", "couch")):
        return {
            "anchors": {"base": [0.5, 0.90], "seat": [0.5, 0.54], "input": [0.5, 0.5]},
            "layers": [
                {"kind": "rect", "points": [[0.24, 0.22], [0.34, 0.60]], "color": primary},
                {"kind": "rect", "points": [[0.24, 0.54], [0.76, 0.64]], "color": primary, "gradient": dark},
                {"kind": "rect", "points": [[0.26, 0.64], [0.33, 0.90]], "color": dark},
                {"kind": "rect", "points": [[0.67, 0.64], [0.74, 0.90]], "color": dark},
            ],
        }
    return {
        "anchors": {"base": [0.5, 0.90], "top": [0.5, 0.40], "input": [0.5, 0.5]},
        "layers": [
            {"kind": "rect", "points": [[0.10, 0.36], [0.90, 0.48]], "color": primary, "gradient": dark},
            {"kind": "rect", "points": [[0.14, 0.48], [0.86, 0.88]], "color": "#78350F"}
            if "counter" in low
            else {"kind": "rect", "points": [[0.16, 0.48], [0.24, 0.90]], "color": dark},
            {"kind": "rect", "points": [[0.76, 0.48], [0.84, 0.90]], "color": dark},
        ],
    }


def _build_food_or_cup_drawing(low: str, primary: str, dark: str, highlight: str) -> dict[str, Any]:
    if any(w in low for w in ("doughnut", "donut")):
        return {
            "anchors": {"grip": [0.5, 0.5], "input": [0.5, 0.5]},
            "layers": [
                {"kind": "ellipse", "points": [[0.16, 0.18], [0.84, 0.82]], "color": "#D97706"},
                {"kind": "ellipse", "points": [[0.20, 0.20], [0.80, 0.72]], "color": "#78350F", "gradient": primary},
                {"kind": "ellipse", "points": [[0.40, 0.40], [0.60, 0.60]], "color": "#F8FAFC"},
                {"kind": "line", "points": [[0.30, 0.32], [0.36, 0.30]], "color": "#F472B6", "stroke": 0.03},
                {"kind": "line", "points": [[0.62, 0.34], [0.68, 0.38]], "color": "#38BDF8", "stroke": 0.03},
            ],
        }
    return {
        "anchors": {"grip": [0.5, 0.55], "input": [0.5, 0.55]},
        "layers": [
            {"kind": "bezier", "points": [[0.40, 0.22], [0.34, 0.12], [0.48, 0.08], [0.42, 0.02]], "color": "#CBD5E1", "stroke": 0.03},
            {"kind": "bezier", "points": [[0.56, 0.22], [0.50, 0.12], [0.62, 0.08], [0.56, 0.02]], "color": "#CBD5E1", "stroke": 0.03},
            {"kind": "path", "points": [[0.68, 0.38], [0.84, 0.40], [0.84, 0.68], [0.68, 0.70]], "color": dark, "stroke": 0.045},
            {"kind": "path", "points": [[0.24, 0.30], [0.70, 0.30], [0.64, 0.84], [0.30, 0.84]], "color": primary, "gradient": highlight},
            {"kind": "ellipse", "points": [[0.25, 0.25], [0.69, 0.35]], "color": "#451A03"},
        ],
    }


def _build_animal_or_bird_drawing(low: str, primary: str, dark: str, highlight: str) -> dict[str, Any]:
    if "bird" in low or "eagle" in low or "pigeon" in low:
        return {
            "anchors": {"input": [0.5, 0.5]},
            "layers": [
                {"kind": "path", "points": [[0.44, 0.48], [0.64, 0.18], [0.72, 0.46]], "color": highlight},
                {"kind": "ellipse", "points": [[0.26, 0.42], [0.74, 0.66]], "color": primary},
                {"kind": "ellipse", "points": [[0.66, 0.36], [0.84, 0.54]], "color": primary},
                {"kind": "path", "points": [[0.82, 0.43], [0.94, 0.47], [0.82, 0.52]], "color": "#F59E0B"},
                {"kind": "ellipse", "points": [[0.73, 0.41], [0.77, 0.45]], "color": "#0F172A"},
            ],
        }
    return {
        "anchors": {"base": [0.5, 0.88], "input": [0.5, 0.55]},
        "layers": [
            {"kind": "rect", "points": [[0.24, 0.42], [0.68, 0.64]], "color": primary, "gradient": highlight},
            {"kind": "rect", "points": [[0.26, 0.62], [0.34, 0.88]], "color": dark},
            {"kind": "rect", "points": [[0.58, 0.62], [0.66, 0.88]], "color": dark},
            {"kind": "ellipse", "points": [[0.62, 0.28], [0.84, 0.50]], "color": primary},
            {"kind": "path", "points": [[0.66, 0.20], [0.72, 0.32], [0.62, 0.32]], "color": dark},
            {"kind": "line", "points": [[0.24, 0.46], [0.12, 0.34]], "color": dark, "stroke": 0.04},
        ],
    }


def _compose_open_ended_drawing(description: str, primary: str, dark: str, highlight: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    True open-ended morphological vectorizer for any arbitrary object phrase.
    Builds distinct multi-part `vector_drawing` silhouettes from shape & motion tokens.
    """
    low = str(description or "").lower()
    h = int(hashlib.blake2s(low.encode("utf-8"), digest_size=4).hexdigest(), 16)
    layers: list[dict[str, Any]] = []
    anchors: dict[str, list[float]] = {"base": [0.5, 0.90], "input": [0.5, 0.5]}
    meta: dict[str, Any] = {"layer_z": 12, "y": 0.65, "glow": False}

    is_flying = any(k in low for k in ("fly", "drone", "helicopter", "bird", "rocket", "spaceship", "ufo", "balloon", "kite"))
    is_wheeled = any(k in low for k in ("wheel", "cart", "scooter", "wagon", "rover", "robot", "bicycle", "roller"))
    is_tall = any(k in low for k in ("tower", "pillar", "tree", "stand", "tripod", "telescope", "statue", "lamp", "street"))
    is_screen = any(k in low for k in ("screen", "monitor", "tv", "console", "tablet", "computer", "radar", "panel", "oscilloscope", "analyzer", "scanner", "waveform"))
    is_container = any(k in low for k in ("cup", "mug", "bottle", "flask", "beaker", "pot", "vase", "trophy", "box", "chest"))
    glows = any(k in low for k in ("glow", "light", "lantern", "beacon", "crystal", "neon", "fire", "flame", "torch"))
    if glows:
        meta["glow"] = True

    if is_flying:
        meta["y"] = 0.20
        meta["layer_z"] = 26
        meta["movement"] = {"type": "fly_left_to_right", "from_x": 0.10, "to_x": 0.90, "y": 0.20}
        layers.append({"kind": "ellipse", "points": [[0.24, 0.38], [0.76, 0.64]], "color": primary, "gradient": highlight})
        layers.append({"kind": "path", "points": [[0.35, 0.42], [0.65, 0.42], [0.56, 0.24], [0.44, 0.24]], "color": dark})
        layers.append({
            "kind": "group",
            "keys": [[0.0, 0.0, 0.0, 1.0, 0.0], [1.0, 0.0, 0.0, 1.0, 360.0]],
            "layers": [{"kind": "line", "points": [[0.18, 0.28], [0.82, 0.28]], "color": "#CBD5E1", "stroke": 0.03}],
        })
    elif is_wheeled:
        layers.append({"kind": "rect", "points": [[0.20, 0.34], [0.80, 0.64]], "color": primary, "gradient": highlight})
        layers.append({"kind": "rect", "points": [[0.30, 0.18], [0.70, 0.34]], "color": dark})
        layers.append({"kind": "ellipse", "points": [[0.22, 0.62], [0.40, 0.84]], "color": dark})
        layers.append({"kind": "ellipse", "points": [[0.60, 0.62], [0.78, 0.84]], "color": dark})
        anchors["handle"] = [0.20, 0.38]
    elif is_screen:
        layers.append({"kind": "rect", "points": [[0.14, 0.16], [0.86, 0.68]], "color": dark})
        layers.append({"kind": "rect", "points": [[0.19, 0.21], [0.81, 0.61]], "color": primary, "gradient": highlight})
        layers.append({"kind": "line", "points": [[0.24, 0.42], [0.42, 0.32]], "color": "#FFFFFF", "stroke": 0.025})
        layers.append({"kind": "line", "points": [[0.42, 0.32], [0.60, 0.48]], "color": "#FFFFFF", "stroke": 0.025})
        layers.append({"kind": "rect", "points": [[0.44, 0.68], [0.56, 0.84]], "color": "#475569"})
        layers.append({"kind": "rect", "points": [[0.30, 0.84], [0.70, 0.90]], "color": dark})
    elif is_tall:
        layers.append({"kind": "line", "points": [[0.50, 0.22], [0.26, 0.90]], "color": dark, "stroke": 0.035})
        layers.append({"kind": "line", "points": [[0.50, 0.22], [0.74, 0.90]], "color": dark, "stroke": 0.035})
        layers.append({"kind": "path", "points": [[0.26, 0.24], [0.78, 0.12], [0.84, 0.24], [0.28, 0.34]], "color": primary, "gradient": highlight})
        if glows:
            layers.append({"kind": "ellipse", "points": [[0.42, 0.12], [0.58, 0.28]], "color": "#FFF59D"})
    elif is_container:
        layers.append({"kind": "path", "points": [[0.30, 0.24], [0.70, 0.24], [0.78, 0.84], [0.22, 0.84]], "color": primary, "gradient": highlight})
        layers.append({"kind": "ellipse", "points": [[0.30, 0.18], [0.70, 0.30]], "color": dark})
        layers.append({"kind": "bezier", "points": [[0.50, 0.20], [0.44, 0.12], [0.58, 0.08], [0.48, 0.03]], "color": "#E2E8F0", "stroke": 0.025})
    else:
        # Multi-layered bespoke emblem composition parameterized deterministically by hash
        if h % 2 == 0:
            layers.append({"kind": "path", "points": [[0.20, 0.34], [0.50, 0.14], [0.80, 0.34], [0.76, 0.84], [0.24, 0.84]], "color": primary, "gradient": highlight})
        else:
            layers.append({"kind": "ellipse", "points": [[0.18, 0.18], [0.82, 0.82]], "color": primary, "gradient": highlight})
        layers.append({"kind": "rect", "points": [[0.34, 0.36], [0.66, 0.66]], "color": dark})
        layers.append({"kind": "ellipse", "points": [[0.42, 0.44], [0.58, 0.60]], "color": "#FFF59D" if glows else "#F8FAFC"})
        if h % 3 == 0:
            layers.append({"kind": "line", "points": [[0.50, 0.10], [0.50, 0.24]], "color": dark, "stroke": 0.03})

    if glows:
        anchors["bulb"] = [0.5, 0.25]
    return {"anchors": anchors, "layers": layers}, meta


def synthesize_object(
    description: str,
    *,
    color_hint: str = "",
    glow: Optional[bool] = None,
    object_id: Optional[str] = None,
    projects_dir: Optional[str] = None,
) -> dict[str, Any]:
    """
    Generate a validated declarative procedural vector object for *description*.
    Always returns a schema-valid dict ready for `SceneContract` & `SceneComposer`.
    """
    desc = str(description or "custom object").strip()
    low = desc.lower()
    primary, dark, highlight = _extract_palette(f"{desc} {color_hint}".strip(), accent_override=color_hint if color_hint.startswith("#") else "")
    is_glowing = bool(glow) if glow is not None else any(w in low for w in ("glow", "lit", "bright", "warm", "headlight", "beam"))

    meta: dict[str, Any] = {"layer_z": 12, "y": 0.65, "width": 0.16, "height": 0.18}
    movement: Optional[dict[str, Any]] = None

    if any(w in low for w in ("lamp", "lantern", "streetlamp", "floor lamp")):
        drawing = _build_lamp_drawing(primary, dark, highlight, is_glowing)
        meta.update({"width": 0.13, "height": 0.26, "y": 0.60, "layer_z": 11})
    elif any(w in low for w in ("airplane", "aeroplane", "plane", "airliner", "jet")):
        drawing = _build_airplane_drawing(primary, dark, highlight)
        meta.update({"width": 0.22, "height": 0.15, "y": 0.18, "layer_z": 28})
        direction = "fly_right_to_left" if "right to left" in low else "fly_left_to_right"
        from_x, to_x = (0.90, 0.08) if direction == "fly_right_to_left" else (0.08, 0.90)
        movement = {"type": direction, "from_x": from_x, "to_x": to_x, "y": 0.18, "speed": 1.0}
    elif re.search(r"\b(?:school\s+bus|city\s+bus|minibus|coach|shuttle|bus)\b", low):
        drawing = _build_bus_drawing(primary, dark, highlight, is_glowing)
        meta.update({"width": 0.34, "height": 0.22, "y": 0.62, "layer_z": 14})
        if any(w in low for w in ("move", "drive", "passing", "left to right", "right to left")):
            direction = "drive_right_to_left" if "right to left" in low else "drive_left_to_right"
            fx, tx = (0.86, 0.14) if "right_to_left" in direction else (0.14, 0.86)
            movement = {"type": direction, "from_x": fx, "to_x": tx, "y": 0.62, "speed": 1.0}
    elif any(w in low for w in ("bicycle", "bike", "cycle", "tricycle")):
        drawing = _build_bicycle_drawing(primary, dark)
        meta.update({"width": 0.22, "height": 0.17, "y": 0.65, "layer_z": 15})
    elif any(w in low for w in ("motorcycle", "motorbike", "scooter")):
        drawing = _build_motorcycle_drawing(primary, dark, highlight, is_glowing)
        meta.update({"width": 0.20, "height": 0.18, "y": 0.66, "layer_z": 15})
    elif any(w in low for w in ("car", "taxi", "sedan", "suv", "truck", "van")):
        drawing = _build_car_drawing(primary, dark, is_glowing)
        meta.update({"width": 0.24, "height": 0.17, "y": 0.67, "layer_z": 14})
    elif any(w in low for w in ("train", "locomotive", "subway", "tram")):
        drawing = _build_train_drawing(primary, dark, highlight)
        meta.update({"width": 0.28, "height": 0.20, "y": 0.65, "layer_z": 13})
    elif any(w in low for w in ("phone", "smartphone", "mobile", "cellphone")):
        drawing = _build_phone_drawing(primary, dark)
        meta.update({"width": 0.08, "height": 0.13, "y": 0.56, "layer_z": 25})
    elif any(w in low for w in ("house", "building", "bakery", "shop", "store", "school", "apartment")):
        drawing = _build_building_drawing(primary, dark, highlight)
        meta.update({"width": 0.26, "height": 0.28, "y": 0.56, "layer_z": 8})
    elif any(w in low for w in ("tree", "oak", "pine", "bush")):
        drawing = _build_tree_drawing(primary, dark)
        meta.update({"width": 0.22, "height": 0.28, "y": 0.56, "layer_z": 9})
    elif any(w in low for w in ("table", "counter", "desk", "chair", "bench", "sofa", "couch")):
        drawing = _build_furniture_drawing(low, primary, dark)
        meta.update({"width": 0.22, "height": 0.18, "y": 0.66, "layer_z": 12})
    elif any(w in low for w in ("coffee", "cup", "mug", "doughnut", "donut")):
        drawing = _build_food_or_cup_drawing(low, primary, dark, highlight)
        meta.update({"width": 0.10, "height": 0.11, "y": 0.56, "layer_z": 22})
    elif any(w in low for w in ("bird", "eagle", "pigeon", "dog", "cat")):
        drawing = _build_animal_or_bird_drawing(low, primary, dark, highlight)
        is_b = any(w in low for w in ("bird", "eagle", "pigeon"))
        meta.update({"width": 0.15, "height": 0.13, "y": 0.22 if is_b else 0.68, "layer_z": 26 if is_b else 15})
    else:
        drawing, open_meta = _compose_open_ended_drawing(desc, primary, dark, highlight)
        meta.update(open_meta)
        movement = open_meta.get("movement")
        if open_meta.get("glow") and glow is None:
            is_glowing = True

    validate_drawing(drawing)
    oid = object_id or _safe_id_slug(desc)
    result: dict[str, Any] = {
        "id": oid,
        "asset": "VECTOR",
        "description": desc[:140],
        "semantic_tags": [w for w in re.findall(r"[a-z0-9]+", low)[:8]],
        "x": 0.5,
        "y": float(meta.get("y", 0.65)),
        "width": float(meta.get("width", 0.16)),
        "height": float(meta.get("height", 0.18)),
        "rotation": 0.0,
        "scale": 1.0,
        "layer_z": int(meta.get("layer_z", 12)),
        "visible": True,
        "locked": False,
        "glow": is_glowing,
        "glow_color": "#FFD54F",
        "glow_intensity": 1.0 if is_glowing else 0.0,
        "color": primary,
        "anchors": deepcopy(drawing.get("anchors") or {}),
        "bbox": {"x": 0.5, "y": float(meta.get("y", 0.65)), "w": float(meta.get("width", 0.16)), "h": float(meta.get("height", 0.18))},
        "collision_radius": round(max(0.04, float(meta.get("width", 0.16)) * 0.45), 4),
        "drawing": drawing,
    }
    if movement:
        result["movement"] = movement

    if projects_dir:
        try:
            save_reusable_asset(projects_dir, oid, {k: result[k] for k in ("id", "asset", "description", "width", "height", "anchors", "glow", "drawing")})
        except Exception:
            pass
    return result


def svg_to_vector_drawing(svg_text: str) -> dict[str, Any]:
    """
    Parse a restrictive safe SVG subset via `defusedxml` into a validated
    `vector_drawing` dict. Rejects <script>, event attributes, and external URLs.
    """
    if DefusedET is None:
        raise RuntimeError("defusedxml is required for safe SVG parsing.")
    text = str(svg_text or "").strip()
    if not text:
        raise ValueError("Empty SVG input.")
    low = text.lower()
    if "javascript:" in low or "onload=" in low or "onerror=" in low or "<script" in low:
        raise ValueError("Unsafe SVG content rejected (script or inline event handler).")

    root = DefusedET.fromstring(text)
    if re.search(r"url\s*\(|@import", low):
        raise ValueError("External or CSS URL references in SVG are forbidden.")

    # Resolve viewBox for normalized [0..1] scaling
    vb = root.attrib.get("viewBox", "0 0 100 100").replace(",", " ").split()
    try:
        vx, vy, vw, vh = (float(vb[0]), float(vb[1]), max(1e-3, float(vb[2])), max(1e-3, float(vb[3]))) if len(vb) == 4 else (0.0, 0.0, 100.0, 100.0)
    except ValueError:
        vx, vy, vw, vh = (0.0, 0.0, 100.0, 100.0)

    def nx(val: Any, default: float = 0.0) -> float:
        try:
            return round(min(1.0, max(0.0, (float(val) - vx) / vw)), 4)
        except (TypeError, ValueError):
            return default

    def ny(val: Any, default: float = 0.0) -> float:
        try:
            return round(min(1.0, max(0.0, (float(val) - vy) / vh)), 4)
        except (TypeError, ValueError):
            return default

    def safe_hex(raw: Optional[str], fallback: str = "#38BDF8") -> str:
        if not raw:
            return fallback
        s = raw.strip()
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", s):
            return s
        if re.fullmatch(r"#[0-9A-Fa-f]{3}", s):
            return "#" + "".join(c * 2 for c in s[1:])
        return _COLOR_WORDS.get(s.lower(), fallback)

    layers: list[dict[str, Any]] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in _DISALLOWED_SVG_TAGS:
            raise ValueError(f"Disallowed SVG element <{tag}> rejected.")
        for k, v in elem.attrib.items():
            kl = k.split("}")[-1].lower()
            vl = str(v or "").strip().lower()
            if kl.startswith("on"):
                raise ValueError(f"Unsafe SVG event handler '{k}' rejected.")
            if kl in ("href", "xlink:href", "src") or "javascript:" in vl or vl.startswith("http"):
                raise ValueError(f"External or unsafe SVG link '{k}={v}' rejected.")
        if len(layers) >= 40:
            break

        fill_col = safe_hex(elem.attrib.get("fill") or elem.attrib.get("stroke"), "#38BDF8")
        if tag == "rect":
            rx = nx(elem.attrib.get("x", 0))
            ry = ny(elem.attrib.get("y", 0))
            rw = float(elem.attrib.get("width", 10) or 10) / vw
            rh = float(elem.attrib.get("height", 10) or 10) / vh
            layers.append({"kind": "rect", "points": [[rx, ry], [round(min(1.0, rx + max(0.02, rw)), 4), round(min(1.0, ry + max(0.02, rh)), 4)]], "color": fill_col})
        elif tag == "circle":
            cx = nx(elem.attrib.get("cx", 50))
            cy = ny(elem.attrib.get("cy", 50))
            r_x = float(elem.attrib.get("r", 10) or 10) / vw
            r_y = float(elem.attrib.get("r", 10) or 10) / vh
            layers.append({"kind": "ellipse", "points": [[round(max(0.0, cx - r_x), 4), round(max(0.0, cy - r_y), 4)], [round(min(1.0, cx + r_x), 4), round(min(1.0, cy + r_y), 4)]], "color": fill_col})
        elif tag == "ellipse":
            cx = nx(elem.attrib.get("cx", 50))
            cy = ny(elem.attrib.get("cy", 50))
            rx_r = float(elem.attrib.get("rx", 12) or 12) / vw
            ry_r = float(elem.attrib.get("ry", 8) or 8) / vh
            layers.append({"kind": "ellipse", "points": [[round(max(0.0, cx - rx_r), 4), round(max(0.0, cy - ry_r), 4)], [round(min(1.0, cx + rx_r), 4), round(min(1.0, cy + ry_r), 4)]], "color": fill_col})
        elif tag == "line":
            layers.append({
                "kind": "line",
                "points": [[nx(elem.attrib.get("x1", 0)), ny(elem.attrib.get("y1", 0))], [nx(elem.attrib.get("x2", vw)), ny(elem.attrib.get("y2", vh))]],
                "color": safe_hex(elem.attrib.get("stroke") or elem.attrib.get("fill"), "#1E293B"),
                "stroke": 0.03,
            })
        elif tag in ("polygon", "polyline"):
            raw_pts = re.findall(r"(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)", elem.attrib.get("points", ""))
            pts = [[nx(px), ny(py)] for px, py in raw_pts[:30]]
            if len(pts) >= 3:
                layers.append({"kind": "path", "points": pts, "color": fill_col})
        elif tag == "path":
            d = elem.attrib.get("d", "")
            raw_pts = re.findall(r"(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)", d)
            pts = [[nx(px), ny(py)] for px, py in raw_pts[:30]]
            if len(pts) >= 3:
                layers.append({"kind": "path", "points": pts, "color": fill_col})

    if not layers:
        raise ValueError("SVG contained no valid normalized shape primitives.")
    drawing = {"anchors": {"input": [0.5, 0.5]}, "layers": layers}
    validate_drawing(drawing)
    return drawing


def synthesize_object_with_llm(
    description: str,
    llm_manager: Any = None,
    *,
    color_hint: str = "",
    glow: Optional[bool] = None,
    projects_dir: Optional[str] = None,
) -> dict[str, Any]:
    """
    Attempt bounded GBNF-constrained LLM geometry generation when an embedded GGUF model
    is loaded, falling back safely to deterministic compositional synthesis.
    """
    base = synthesize_object(description, color_hint=color_hint, glow=glow, projects_dir=projects_dir)
    if not llm_manager or not getattr(llm_manager, "is_available", lambda: False)():
        return base

    schema = {
        "type": "object",
        "properties": {
            "layers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": ["line", "rect", "ellipse", "path"]},
                        "points": {"type": "array"},
                        "color": {"type": "string"},
                    },
                    "required": ["kind", "points", "color"],
                },
            },
            "anchors": {"type": "object"},
        },
        "required": ["layers"],
    }
    prompt = (
        f"Design normalized [0..1] vector drawing JSON for prop: {description}.\n"
        "Use kinds line, rect, ellipse, or path with points=[[x,y],...] and #RRGGBB colors."
    )
    try:
        cand = llm_manager.generate_structured_json(prompt, schema, max_tokens=600, max_retries=1)
        if isinstance(cand, dict):
            validate_drawing(cand)
            base["drawing"] = cand
            if isinstance(cand.get("anchors"), dict):
                base["anchors"] = cand["anchors"]
    except Exception:
        pass
    return base


def find_or_synthesize_asset(description: str, projects_dir: Optional[str] = None, **kwargs: Any) -> dict[str, Any]:
    """Reuse an already persisted generated asset when matching, else synthesize & store."""
    desc = str(description or "").strip()
    if projects_dir:
        lib = load_reusable_assets(projects_dir)
        slug = _safe_id_slug(desc)
        if slug in lib and isinstance(lib[slug].get("drawing"), dict):
            try:
                validate_drawing(lib[slug]["drawing"])
                out = synthesize_object(desc, projects_dir=None, **kwargs)
                out["id"] = lib[slug].get("id", slug)
                out["drawing"] = deepcopy(lib[slug]["drawing"])
                if isinstance(lib[slug].get("anchors"), dict):
                    out["anchors"] = deepcopy(lib[slug]["anchors"])
                return out
            except Exception:
                pass
    return synthesize_object(desc, projects_dir=projects_dir, **kwargs)

