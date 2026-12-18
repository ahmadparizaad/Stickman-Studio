# Created by Atharv Hatwar
"""
creator_tools.py - Content Creator Production Utilities (100% Offline).
======================================================================
- Thumbnail compositor from winning storyboard scenes
- Highlight identification & long-to-short extraction
- Offline topic-grounded hook suggestions
- Explicit heuristic audience-retention curve estimator (labeled heuristic)
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageFont

from animation.scene_composer import SceneComposer


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/calibrib.ttf"]
        if bold
        else ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, max(12, int(size)))
            except OSError:
                continue
    return ImageFont.load_default()


def _pick_hero_scene(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    if not scenes:
        return {"scene_id": 1, "narration": "Stickman Studio", "background": "STAGE", "emotion": "HAPPY"}
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, sc in enumerate(scenes):
        score = 0
        emo = str(sc.get("emotion", "NEUTRAL")).upper()
        if emo in ("EXCITED", "SURPRISED", "PROUD", "FEAR", "ANGRY"):
            score += 4
        if sc.get("story_role") in ("reversal", "resolution"):
            score += 3
        if sc.get("objects"):
            score += 2
        if str(sc.get("action", "")).upper() not in ("STAND", "NEUTRAL", ""):
            score += 2
        scored.append((score, -idx, sc))
    return max(scored, key=lambda item: (item[0], item[1]))[2]


def generate_thumbnail(
    scenes: list[dict[str, Any]],
    output_path: str | Path,
    *,
    style_id: str = "s1_rsa_whiteboard",
    style_variant: Optional[str] = None,
    title: str = "",
    brand_handle: str = "",
    width: int = 1280,
    height: int = 720,
) -> Path:
    """Compose a bold 16:9 / 9:16 thumbnail PNG from the strongest storyboard scene."""
    hero = copy.deepcopy(_pick_hero_scene(scenes))
    hero["camera"] = "CLOSE_UP" if hero.get("camera") not in ("WIDE", "CLOSE_UP") else hero.get("camera")
    dur = max(0.5, float(hero.get("duration", 2.0) or 2.0))
    composer = SceneComposer(style=style_id, width=width, height=height, fps=10, style_variant=style_variant)
    try:
        frames = list(composer.compose_scene_stream(hero, duration=dur, sample_frames=(min(4, max(0, int(dur * 5))),)))
    finally:
        SceneComposer.clear_caches()

    canvas = frames[0].convert("RGBA") if frames else Image.new("RGBA", (width, height), (20, 24, 34, 255))
    draw = ImageDraw.Draw(canvas)

    headline = (title or str(hero.get("narration", "STICKMAN STORY"))).strip()[:52].upper()
    if headline:
        fsize = max(14, int(height * 0.068))
        font = _load_font(fsize, bold=True)
        pad_x, pad_y = 20, 12
        bbox = draw.textbbox((0, 0), headline, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        while fsize > 12 and tw + pad_x * 2 > width - 28:
            fsize = max(12, fsize - 2)
            font = _load_font(fsize, bold=True)
            bbox = draw.textbbox((0, 0), headline, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        bx0 = max(14, (width - tw) // 2 - pad_x)
        by0 = int(height * 0.06)
        bx1 = min(width - 14, bx0 + tw + pad_x * 2)
        by1 = min(height - 14, by0 + th + pad_y * 2)
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=14, fill=(15, 23, 42, 220), outline=(250, 204, 21, 255), width=3)
        tx = (bx0 + bx1 - tw) // 2 - bbox[0]
        draw.text((tx, by0 + pad_y - bbox[1]), headline, fill=(255, 255, 255, 255), font=font)

    handle = (brand_handle or "").strip()
    if handle:
        small_font = _load_font(max(16, int(height * 0.032)), bold=True)
        draw.text((int(width * 0.04), int(height * 0.90)), handle[:32], fill=(226, 232, 240, 235), font=small_font)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out), "PNG")
    return out


def identify_highlights(
    scenes: list[dict[str, Any]],
    target_seconds: float = 15.0,
) -> dict[str, Any]:
    """Score scenes and extract contiguous/highest-signal highlights within *target_seconds*."""
    if not scenes:
        return {"selected_indices": [], "total_duration": 0.0, "scenes": []}

    ranked: list[tuple[float, int, dict[str, Any]]] = []
    for idx, sc in enumerate(scenes):
        score = 1.0
        role = str(sc.get("story_role", "")).lower()
        if role in ("setup", "reversal", "resolution"):
            score += 2.5 if role == "reversal" else 1.5
        emo = str(sc.get("emotion", "NEUTRAL")).upper()
        if emo in ("EXCITED", "SURPRISED", "FEAR", "ANGRY", "PROUD"):
            score += 1.8
        if sc.get("camera") in ("PUNCH_IN", "EXTREME_CLOSE", "CLOSE_UP", "REVEAL"):
            score += 1.2
        if sc.get("objects"):
            score += 1.0
        ranked.append((score, idx, sc))

    ranked.sort(key=lambda item: (-item[0], item[1]))
    chosen_idxs: list[int] = []
    accum = 0.0
    for _score, idx, sc in ranked:
        dur = max(0.8, float(sc.get("duration", 3.0) or 3.0))
        if chosen_idxs and accum + dur > target_seconds:
            continue
        chosen_idxs.append(idx)
        accum += dur
        if accum >= target_seconds:
            break

    chosen_idxs.sort()
    extracted = [copy.deepcopy(scenes[i]) for i in chosen_idxs]
    for new_i, sc in enumerate(extracted):
        sc["scene_id"] = new_i + 1
    return {
        "selected_indices": chosen_idxs,
        "total_duration": round(accum, 2),
        "scenes": extracted,
    }


def extract_short_format(scenes: list[dict[str, Any]], target_seconds: float = 30.0) -> list[dict[str, Any]]:
    """Produce a vertical 9:16 punchy short-form cut from longer scene boards."""
    res = identify_highlights(scenes, target_seconds=target_seconds)
    out = res["scenes"]
    for sc in out:
        if sc.get("camera") == "EXTREME_WIDE":
            sc["camera"] = "WIDE"
    return out


def suggest_script_hooks(topic: str, script: str = "") -> list[str]:
    """Generate offline high-retention opening hooks grounded in the topic and script nouns."""
    clean_topic = (topic or "").strip()
    if not clean_topic:
        tokens = [w for w in re.findall(r"[A-Za-z]{4,}", script or "") if w.lower() not in {"that", "this", "with", "from", "they"}]
        clean_topic = " ".join(tokens[:3]) or "this habit"
    return [
        f"Most people get {clean_topic} completely backwards — here is the 15-second truth.",
        f"What happens when you change just one piece of {clean_topic}?",
        f"Stop making this costly mistake with {clean_topic} before you start today.",
        f"A tiny visual experiment reveals why {clean_topic} actually works.",
    ]


def estimate_retention_curve(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Heuristic pacing/variety retention estimator.
    IMPORTANT: Explicit heuristic model only — never represents real audience analytics.
    """
    if not scenes:
        return {
            "is_heuristic": True,
            "disclaimer": "Heuristic estimate based on pacing, visual variety, camera cuts, and mood shifts — not real audience telemetry.",
            "estimated_avg_retention_pct": 0.0,
            "points": [],
            "notes": ["No scenes provided."],
        }

    ret = 100.0
    points: list[dict[str, Any]] = []
    notes: list[str] = []
    prev_bg = None
    prev_cam = None
    elapsed = 0.0

    for idx, sc in enumerate(scenes):
        dur = max(0.5, float(sc.get("duration", 3.0) or 3.0))
        bg = str(sc.get("background", "STUDIO")).upper()
        cam = str(sc.get("camera", "MEDIUM")).upper()
        drop = 2.8 + max(0.0, dur - 3.5) * 2.1
        if bg == prev_bg and cam == prev_cam:
            drop += 4.5
            notes.append(f"Scene {idx + 1} repeats both background and camera framing.")
        if sc.get("story_role") == "reversal" or cam in ("PUNCH_IN", "REVEAL", "EXTREME_CLOSE"):
            drop = max(0.8, drop - 2.2)
        if idx == 0 and "?" in str(sc.get("narration", "")):
            drop = max(0.5, drop - 1.5)
        ret = max(12.0, min(100.0, ret - (0.0 if idx == 0 else drop)))
        elapsed += dur
        points.append({"scene_id": idx + 1, "t_end_sec": round(elapsed, 2), "retention_pct": round(ret, 1)})
        prev_bg, prev_cam = bg, cam

    avg = round(sum(p["retention_pct"] for p in points) / len(points), 1)
    return {
        "is_heuristic": True,
        "disclaimer": "Heuristic estimate based on pacing, visual variety, camera cuts, and mood shifts — not real audience telemetry.",
        "estimated_avg_retention_pct": avg,
        "points": points,
        "notes": notes[:6],
    }

