# Created by Atharv Hatwar
"""
visual_critic.py - Deterministic CV + Metadata Visual Critic & Auto-Repair.
============================================================================
Reviews storyboard metadata and optional rendered preview frames for:
  - Script relevance & narrative continuity
  - Character collisions, duration bounds, audio sync & transitions
  - Frame brightness/contrast, dead empty canvas, safe-area crowding, and visual similarity
Reports evaluation_mode honestly ("metadata_and_frames" vs "metadata_only").
"""

from __future__ import annotations

import copy
import logging
import math
import re
from collections import Counter
from typing import Any, Callable, Optional

from PIL import Image, ImageStat

logger = logging.getLogger(__name__)


def _extract_tokens(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z]+", (text or "").lower())
        if len(w) >= 4 and w not in {
            "that", "this", "with", "from", "they", "them", "have", "been",
            "will", "what", "when", "where", "then", "into", "very", "just",
        }
    }


def _evaluate_frame_cv(frame: Image.Image) -> dict[str, Any]:
    """Run lightweight CPU-only CV metrics on a single PIL frame."""
    rgb = frame.convert("RGB")
    w, h = rgb.size
    thumb = rgb.resize((96, 96), Image.Resampling.BILINEAR)
    gray = thumb.convert("L")
    stat = ImageStat.Stat(gray)
    mean_luma = float(stat.mean[0])
    std_luma = float(stat.stddev[0])

    # Center activity vs outer 8% safe margins
    cx0, cy0, cx1, cy1 = int(96 * 0.14), int(96 * 0.12), int(96 * 0.86), int(96 * 0.84)
    center_std = float(ImageStat.Stat(gray.crop((cx0, cy0, cx1, cy1))).stddev[0])
    bottom_band = gray.crop((8, int(96 * 0.86), 88, 95))
    bottom_std = float(ImageStat.Stat(bottom_band).stddev[0])

    issues: list[str] = []
    if std_luma < 4.5:
        issues.append("blank_or_flat_frame")
    elif std_luma < 11.0 and center_std < 9.0:
        issues.append("excessive_empty_space")
    if mean_luma < 10.0:
        issues.append("underexposed_dark_frame")
    elif mean_luma > 250.0:
        issues.append("overexposed_white_frame")
    if bottom_std > 52.0:
        issues.append("bottom_safe_area_crowded")

    return {
        "mean_luma": round(mean_luma, 1),
        "contrast_std": round(std_luma, 1),
        "center_std": round(center_std, 1),
        "bottom_band_std": round(bottom_std, 1),
        "issues": issues,
    }


class VisualCritic:
    """Offline visual critic evaluating storyboard structure and optional rendered frames."""

    @classmethod
    def review_storyboard(
        cls,
        scenes: list[dict[str, Any]],
        sentence_audio: Optional[list[dict[str, Any]]] = None,
        frames_by_scene: Optional[dict[int, list[Image.Image]]] = None,
        llm_manager: Any = None,
    ) -> dict[str, Any]:
        """Evaluate storyboard metadata and optional rendered frames honestly."""
        frames_map = frames_by_scene or {}
        reviewed_any_frames = any(bool(v) for v in frames_map.values())
        evaluation_mode = "metadata_and_frames" if reviewed_any_frames else "metadata_only"

        scene_reports: list[dict[str, Any]] = []
        warnings: list[str] = []
        prev_bg = None
        prev_act = None
        seen_signatures: Counter[tuple[str, str, str]] = Counter()
        prev_hashes: list[Any] = []

        from engine.visual_direction import frame_hash, visual_similarity

        for idx, sc in enumerate(scenes):
            sc_issues: list[str] = []
            narr = str(sc.get("narration", "")).strip()
            dur = float(sc.get("duration", 0.0) or 0.0)
            bg = str(sc.get("background", "STUDIO")).upper()
            cam = str(sc.get("camera", "MEDIUM")).upper()
            chars = sc.get("characters") or []
            hero = chars[0] if chars and isinstance(chars[0], dict) else {}
            act = str(hero.get("action") or sc.get("action") or "STAND").upper()
            emo = str(hero.get("emotion") or sc.get("emotion") or "NEUTRAL").upper()

            if dur < 1.0 or dur > 14.0:
                sc_issues.append("scene_duration_out_of_bounds")
            if idx > 0 and not sc.get("transition_in"):
                sc_issues.append("missing_transition_in")

            # Character presence, continuity & horizontal collisions
            if not chars and "choreography" not in sc:
                sc_issues.append("missing_character")
            if len(chars) >= 2:
                xs = [float(c.get("start_x", 0.35 + 0.3 * i)) for i, c in enumerate(chars) if isinstance(c, dict)]
                non_contact = act not in {"FIGHT", "HUG", "GIVE", "RECEIVE"}
                if len(xs) >= 2 and non_contact and abs(xs[0] - xs[1]) < 0.14:
                    sc_issues.append("character_collision")

            # Bounds, floating static props, overlapping objects, vector validity, dialogue overlap
            for ch in chars:
                if isinstance(ch, dict):
                    sx = float(ch.get("start_x", 0.5))
                    ex = float(ch.get("end_x", sx))
                    if sx < 0.02 or sx > 0.98 or ex < 0.02 or ex > 0.98:
                        if "entity_out_of_bounds" not in sc_issues:
                            sc_issues.append("entity_out_of_bounds")

            objs = [o for o in (sc.get("objects") or []) if isinstance(o, dict) and o.get("visible", True)]
            grounded_xs: list[float] = []
            for ob in objs:
                ox = float(ob.get("x", 0.5))
                oy = float(ob.get("y", 0.65))
                if ox < 0.02 or ox > 0.98 or oy < 0.02 or oy > 0.98:
                    if "entity_out_of_bounds" not in sc_issues:
                        sc_issues.append("entity_out_of_bounds")
                desc_l = str(ob.get("description") or ob.get("asset") or "").lower()
                is_static_ground = any(w in desc_l for w in ("lamp", "table", "chair", "motorcycle", "car", "tree", "house", "train"))
                if is_static_ground and "movement" not in ob and oy < 0.36:
                    if "floating_static_prop" not in sc_issues:
                        sc_issues.append("floating_static_prop")
                if "drawing" in ob:
                    try:
                        from engine.vector_drawing import validate_drawing
                        validate_drawing(ob["drawing"])
                    except Exception:
                        if "invalid_vector_geometry" not in sc_issues:
                            sc_issues.append("invalid_vector_geometry")
                if int(ob.get("layer_z", 12)) < 22 and not ob.get("movement"):
                    if any(abs(ox - prev_x) < 0.04 for prev_x in grounded_xs):
                        if "object_overlap" not in sc_issues:
                            sc_issues.append("object_overlap")
                    grounded_xs.append(ox)

            dlgs = [d for d in (sc.get("dialogue_tracks") or []) if isinstance(d, dict)]
            for i_d in range(len(dlgs)):
                s1 = float(dlgs[i_d].get("start_s", 0.0) or 0.0)
                e1 = s1 + max(0.2, float(dlgs[i_d].get("duration_s", 1.5) or 1.5))
                for j_d in range(i_d + 1, len(dlgs)):
                    s2 = float(dlgs[j_d].get("start_s", 0.0) or 0.0)
                    e2 = s2 + max(0.2, float(dlgs[j_d].get("duration_s", 1.5) or 1.5))
                    if min(e1, e2) - max(s1, s2) > 0.6:
                        if "dialogue_timing_overlap" not in sc_issues:
                            sc_issues.append("dialogue_timing_overlap")
                        break

            # Metadata repetition & relevance
            sig = (bg, act, str(sc.get("choreography", "")))
            seen_signatures[sig] += 1
            if seen_signatures[sig] > 2 and prev_act == act and prev_bg == bg and not sc.get("locked"):
                sc_issues.append("metadata_repetition")

            # Script relevance check (does negative narration pair with HAPPY + CONFETTI?)
            low = narr.lower()
            neg_text = any(w in low for w in ("sad", "cried", "cry", "fear", "afraid", "lost", "grief", "alone"))
            effects = [str(e).upper() for e in sc.get("effects", [])]
            if neg_text and ("CONFETTI" in effects or emo == "EXCITED"):
                sc_issues.append("emotion_mismatch_with_script")

            # Audio sync per beat
            if sentence_audio and idx < len(sentence_audio):
                a_dur = float(sentence_audio[idx].get("duration", 0.0) or 0.0)
                if a_dur > 0.2 and dur + 0.05 < a_dur:
                    sc_issues.append("audio_exceeds_scene_duration")

            # Real pixel inspection if frames were provided for this scene
            cv_metrics: list[dict[str, Any]] = []
            sc_frames = frames_map.get(idx) or []
            if sc_frames:
                mid = sc_frames[len(sc_frames) // 2]
                m = _evaluate_frame_cv(mid)
                cv_metrics.append(m)
                for iss in m["issues"]:
                    if iss not in sc_issues:
                        sc_issues.append(iss)
                triplet = list(sc_frames[:3]) if len(sc_frames) >= 3 else [sc_frames[0], mid, sc_frames[-1]]
                h_bits = frame_hash(triplet)
                if any(visual_similarity(h_bits, old) >= 0.94 for old in prev_hashes[-3:]):
                    sc_issues.append("near_duplicate_rendered_frame")
                prev_hashes.append(h_bits)

            # Optional local LLM semantic critique (never raises / never executes output)
            llm_note = ""
            if llm_manager is not None and len(scenes) <= 12 and idx == 0:
                try:
                    llm_note = str(cls._optional_llm_check(scenes, llm_manager) or "")
                except Exception:
                    llm_note = ""

            score = max(0, 100 - len(sc_issues) * 18)
            for iss in sc_issues:
                warnings.append(f"Scene {idx + 1}: {iss}")

            scene_reports.append({
                "scene_index": idx,
                "scene_id": sc.get("scene_id", idx + 1),
                "score": score,
                "issues": sc_issues,
                "frames_inspected": len(sc_frames),
                "cv": cv_metrics,
                "llm_note": llm_note,
                "narration_tokens": len(_extract_tokens(narr)),
            })
            prev_bg, prev_act = bg, act

        avg_score = round(sum(r["score"] for r in scene_reports) / max(1, len(scene_reports)), 1)
        return {
            "evaluation_mode": evaluation_mode,
            "reviewed_frames": reviewed_any_frames,
            "overall_score": avg_score,
            "scene_reports": scene_reports,
            "warnings": warnings,
        }

    @classmethod
    def _optional_llm_check(cls, scenes: list[dict[str, Any]], llm_manager: Any) -> Optional[str]:
        """Lightweight advisory coherence check when a local LLM is already active."""
        if not getattr(llm_manager, "is_available", None) or not llm_manager.is_available():
            return None
        lines = [f"{i+1}. {sc.get('narration', '')[:60]} [{sc.get('background')}/{sc.get('camera')}]"
                 for i, sc in enumerate(scenes[:8])]
        prompt = (
            "Reply in 1 short sentence with any continuity or relevance mismatch across these scenes, or OK:\n"
            + "\n".join(lines)
        )
        reply = llm_manager.generate(prompt, temperature=0.1, max_tokens=60)
        return (reply or "").strip()[:160] if reply else None

    @classmethod
    def audit_and_repair(
        cls,
        scenes: list[dict[str, Any]],
        sentence_audio: Optional[list[dict[str, Any]]] = None,
        frames_by_scene: Optional[dict[int, list[Image.Image]]] = None,
        max_repairs: int = 2,
        regenerate_fn: Optional[Callable[[int, dict[str, Any]], dict[str, Any]]] = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Evaluate scenes and apply bounded automatic repairs for fixable issues."""
        repaired = [copy.deepcopy(s) for s in scenes]
        applied: list[str] = []

        for _pass in range(max(1, min(3, int(max_repairs)))):
            report = cls.review_storyboard(repaired, sentence_audio=sentence_audio, frames_by_scene=frames_by_scene)
            changed = False
            for r in report["scene_reports"]:
                idx = r["scene_index"]
                sc = repaired[idx]
                issues = r["issues"]
                if not issues:
                    continue

                if "scene_duration_out_of_bounds" in issues:
                    sc["duration"] = max(1.5, min(12.0, float(sc.get("duration", 3.0) or 3.0)))
                    applied.append(f"Clamped Scene {idx + 1} duration to {sc['duration']:.1f}s")
                    changed = True

                if "audio_exceeds_scene_duration" in issues and sentence_audio and idx < len(sentence_audio):
                    needed = round(float(sentence_audio[idx].get("duration", 0.0)) + 0.25, 2)
                    if needed > float(sc.get("duration", 0.0) or 0.0):
                        sc["duration"] = min(14.0, needed)
                        applied.append(f"Extended Scene {idx + 1} to {sc['duration']:.2f}s to fit narration audio")
                        changed = True

                if "missing_transition_in" in issues:
                    sc["transition_in"] = "CUT" if idx % 2 else "FADE"
                    applied.append(f"Set transition_in={sc['transition_in']} on Scene {idx + 1}")
                    changed = True

                if "character_collision" in issues and isinstance(sc.get("characters"), list) and len(sc["characters"]) >= 2:
                    sc["characters"][0]["start_x"] = 0.28
                    sc["characters"][0]["end_x"] = 0.28
                    sc["characters"][1]["start_x"] = 0.72
                    sc["characters"][1]["end_x"] = 0.72
                    applied.append(f"Separated colliding actors in Scene {idx + 1}")
                    changed = True

                if "emotion_mismatch_with_script" in issues:
                    sc["emotion"] = "SAD"
                    sc["effects"] = [e for e in sc.get("effects", []) if str(e).upper() not in ("CONFETTI", "SPARKLES")]
                    for ch in sc.get("characters", []):
                        if isinstance(ch, dict):
                            ch["emotion"] = "SAD"
                    applied.append(f"Aligned Scene {idx + 1} mood to SAD and removed celebration FX")
                    changed = True

                if "entity_out_of_bounds" in issues:
                    for ch in sc.get("characters", []):
                        if isinstance(ch, dict):
                            ch["start_x"] = max(0.08, min(0.92, float(ch.get("start_x", 0.5))))
                            ch["end_x"] = max(0.08, min(0.92, float(ch.get("end_x", ch["start_x"]))))
                    for ob in sc.get("objects", []):
                        if isinstance(ob, dict):
                            ob["x"] = max(0.08, min(0.92, float(ob.get("x", 0.5))))
                            ob["y"] = max(0.10, min(0.90, float(ob.get("y", 0.65))))
                    applied.append(f"Clamped out-of-bounds entities in Scene {idx + 1}")
                    changed = True

                if "floating_static_prop" in issues:
                    for ob in sc.get("objects", []):
                        if isinstance(ob, dict) and not ob.get("movement"):
                            desc_l = str(ob.get("description") or ob.get("asset") or "").lower()
                            if any(w in desc_l for w in ("lamp", "table", "chair", "motorcycle", "car", "tree", "house", "train")) and float(ob.get("y", 0.65)) < 0.36:
                                ob["y"] = 0.65
                    applied.append(f"Grounded floating static props in Scene {idx + 1}")
                    changed = True

                if (
                    any(k in issues for k in ("near_duplicate_rendered_frame", "blank_or_flat_frame"))
                    and regenerate_fn is not None
                    and not sc.get("locked")
                ):
                    new_sc = regenerate_fn(idx, sc)
                    if isinstance(new_sc, dict):
                        repaired[idx] = new_sc
                        applied.append(f"Regenerated Scene {idx + 1} due to visual repetition/contrast defect")
                        changed = True

            if not changed:
                break

        final_report = cls.review_storyboard(repaired, sentence_audio=sentence_audio, frames_by_scene=frames_by_scene)
        final_report["repairs_applied"] = applied
        return repaired, final_report
