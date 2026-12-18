# Created by Atharv Hatwar
"""Score eligible compositions, then test the best candidates with the real renderers."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path
import random
import sqlite3

import numpy as np
from PIL import Image

from engine.scene_contract import STAGES, alternatives, number, protected
from engine.visual_memory import VisualMemory, token

# Cosmetic changes alone leave >= 89% similarity. Compare quantized visual data only.
WEIGHTS = (6, 19, 15, 12, 10, 8, 10, 9, 4, 4, 3)
PROFILES = {"low": (192, 1), "balanced": (288, 2), "high": (432, 3)}
SAMPLES = (.2, .5, .8)


def fingerprint(scene):
    from animation.stickman import POSE_SEQUENCES
    if scene.get("stage"):
        stage = scene["stage"]
        return fingerprint(dict(stage, camera=scene.get("motion_preset"),
                                palette_key=scene.get("palette_key"), accent_color=scene.get("accent_color")))
    chars = scene.get("characters", [])
    objects = scene.get("objects", [])
    sprites = scene.get("_sprite_plan", [])
    layout = scene.get("layout_archetype", scene.get("layout_mode", STAGES[0]))
    choreography = scene.get("choreography")
    special = not choreography and layout not in STAGES
    actions = [c["action"] for c in chars]
    if special:
        data = scene.get("archetype_data") or {}
        actions = [layout] + [v for k, v in sorted(data.items()) if k.endswith("_action")]
        chars, objects = [], []
    poses = [POSE_SEQUENCES.get(a, [a]) for a in actions]
    group = [s.get("sprite") for s in sprites]
    def coord(v):
        return round(float(v) * 12)
    positions = [(coord(c.get("start_x", .5)), coord(c.get("y", .62)), c.get("facing"),
                  coord(c.get("scale", 1))) for c in chars]
    paths = [(coord(c.get("end_x", .5)), c.get("motion_speed", 1)) for c in chars]
    for s in sprites:
        positions.append((round(s.get("cx0", 0)/80), round(s.get("cy0", 0)/80), s.get("w")))
        paths.append((s.get("anim"), s.get("cx1"), s.get("cy1"), s.get("hops")))
    assets = [(o.get("asset"), o.get("drawing")) for o in objects]
    arrangement = [(coord(o.get("x", .5)), coord(o.get("y", .5)), o.get("motion")) for o in objects]
    camera = scene.get("camera", scene.get("motion_preset"))
    return tuple(map(token, (
        len(chars) if not choreography else len(group),
        (actions, choreography, [c.get("held_object") for c in chars]), positions, (poses, paths), (assets, scene.get("prop_kind")),
        (arrangement, group), layout, scene.get("_metaphor") or choreography,
        scene.get("background", scene.get("video_profile")), camera,
        (scene.get("palette_key"), scene.get("accent_color"), scene.get("effects"),
         [c.get("color") for c in chars]),
    )))


def similarity(left, right):
    return sum(w for w, a, b in zip(WEIGHTS, left, right) if a == b) / 100


def frame_hash(frames):
    # Suppress nearly flat gradients. Temporal changes capture trajectories.
    arr = np.stack([np.asarray(frame.convert("L").resize((17, 16)), dtype=np.int16)
                    for frame in frames])
    if len(arr) != 3:
        raise ValueError("Three preview frames required")
    edges = np.diff(arr, axis=2)
    motion = np.abs(np.diff(arr[:, :, :16], axis=0)) > 12
    return int.from_bytes(np.packbits(np.concatenate((edges > 4, edges < -4, motion))).tobytes(), "big")


def visual_similarity(a, b):
    # Intersection over union excludes the large shared blank canvas.
    return (a & b).bit_count() / (a | b).bit_count() if a or b else 1.


def candidates(scene, seed):
    """Generate variations in blocking, timing and composition within the beat's meaning."""
    yield scene, 1.
    if scene.get("locked") or scene.get("contact_action") or scene.get("continuous_action") or scene.get("intentional_repeat"):
        return
    rng = random.Random(token([seed, scene.get("scene_id"), scene.get("narration")]))
    if scene.get("stage"):
        for stage, relevance in list(candidates(scene["stage"], seed))[1:]:
            yield dict(scene, stage=stage), relevance
        return
    if scene.get("choreography"):
        from engine.cis_storyboard_planner import LAYOUT_MODES, _score_choreographies
        if scene["choreography"] == "cta_celebration":
            return
        layouts = [m for m in LAYOUT_MODES if m != scene["layout_mode"]]
        rng.shuffle(layouts)
        scored = _score_choreographies(scene["narration"])
        supported = [name for score, name in scored if score >= scored[0][0] - 1
                     and name != scene["choreography"]]
        for i, layout in enumerate(layouts):
            sc = dict(scene, layout_mode=layout)
            if i % 2 and supported:
                sc["choreography"] = sc["composition_type"] = supported.pop(0)
            yield sc, .96 if sc["choreography"] == scene["choreography"] else .92
        return
    if scene.get("layout_archetype", STAGES[0]) not in STAGES:
        return
    hero = scene["characters"][0]
    action = hero["action"]
    travel = abs(hero.get("end_x", .5)-hero.get("start_x", .5)) > .3
    if any("drawing" in o for o in scene.get("objects", [])):
        return
    gestures = [] if protected(scene) else alternatives(action, scene["scene_id"], seed)
    slots = [.29, .69, .39, .59]
    rng.shuffle(slots)
    for i, slot in enumerate(slots):
        sc = deepcopy(scene)
        lead = sc["characters"][0]
        if gestures and i % 2:
            sc["action"] = lead["action"] = gestures.pop(0)
        if len(sc["characters"]) > 1:
            slot = .23 + i * .035
            sc["characters"][1].update(start_x=1-slot, end_x=.96-slot)
        if travel:
            span = .38 + .07*i
            start = .5 - span/2 if hero.get("facing") != "left" else .5 + span/2
            lead.update(start_x=start, end_x=1-start)
        else:
            lead.update(start_x=slot, end_x=slot + (.05 if slot < .5 else -.05))
            if action not in ("POINT_RIGHT", "POINT_LEFT", "GIVE", "RECEIVE"):
                lead["facing"] = "right" if slot < .5 else "left"
        lead["motion_speed"] = (.88, 1.08, .96, 1.15)[i]
        if len(sc["characters"]) == 1 and not travel:
            for obj in sc["objects"]:
                if obj.get("asset") in ("BED", "CHAIR", "TABLE"):
                    continue
                x = obj.get("x", .5)
                if (x < .5) == (slot < .5):
                    obj["x"] = 1-x
        yield sc, .96 if lead["action"] == action else .88


class Direction:
    def __init__(self, params, mode, log, memory=None):
        self.mode, self.log = mode, log
        self.size, self.retries = PROFILES.get(params.get("resource_profile"), PROFILES["balanced"])
        self.seed = int(number(params.get("generation_seed"), 0, 2**31-1, 17))
        self.threshold = number(params.get("similarity_threshold"), .5, 1, .86)
        self.pixel_threshold = number(params.get("pixel_threshold"), .5, 1, .82)
        self.strength = number(params.get("visual_diversity"), 0, 1, .75)
        self.enabled = params.get("auto_repair", True) and not params.get("preplanned_scenes")
        self.project = params.get("project_id") or token([params.get("topic"), params.get("script")])
        self.shared = bool(params.get("global_memory", False))
        self.memory = (memory or VisualMemory()) if params.get("scene_memory", False) else None
        self.history, self.accepted = [], []
        self.last_stage = None
        if self.memory:
            try:
                self.history = self.memory.recent(self.project, mode, self.shared)
            except (sqlite3.Error, OSError, ValueError) as exc:
                log(f"Visual history unavailable. Continuing with storyboard only. {exc}")
                self.memory = None
        self.counts = Counter()
        self.pairs = Counter()
        self.previous = None
        self.last_frames: dict[int, list[Image.Image]] = {}
        for dna, _ in self.history:
            self._count(dna)
        self.previous = None
        self.last_frames: dict[int, list[Image.Image]] = {}

    def _count(self, dna):
        self.counts.update((i, dna[i]) for i in (1, 3, 4, 6, 7))
        self.pairs[self.previous, dna[1]] += 1
        self.previous = dna[1]

    def rank(self, sc, relevance):
        dna = fingerprint(sc)
        closest = max((similarity(dna, old) * (1 if age < 4 else .7)
                       for age, (old, _) in enumerate(reversed(self.history))), default=0)
        freq = sum(min(4, self.counts[i, dna[i]]) for i in (1, 3, 4, 6, 7))
        sequence = min(3, self.pairs[self.previous, dna[1]])
        penalty = closest * .32 + max(0, closest - self.threshold) + freq*.012 + sequence*.05
        return relevance - self.strength * penalty

    def choose(self, scene, preview, cancelled, restore=None):
        if not self.enabled:
            return scene
        stage = scene.get("stage", scene)
        if self.last_stage and stage.get("characters") and not scene.get("locked"):
            from engine.story_context import continue_stage
            continue_stage(self.last_stage, stage)
        options = list(candidates(scene, self.seed))
        options.sort(key=lambda pair: self.rank(*pair), reverse=True)
        best, best_score = None, -10
        last = None
        mid_by_id: dict[int, Image.Image] = {}
        for attempts, (sc, relevance) in enumerate(options[:1+self.retries], 1):
            if cancelled():
                return None
            last = sc
            rendered = list(preview(sc))
            if rendered:
                mid_by_id[id(sc)] = rendered[len(rendered) // 2]
            bits = frame_hash(rendered)
            dna = fingerprint(sc)
            overlap = max((visual_similarity(bits, old) for _, old in self.history), default=0)
            score = self.rank(sc, relevance) - overlap
            if score > best_score:
                best, best_score = (sc, dna, bits, overlap), score
            if overlap < self.pixel_threshold:
                break
        chosen, dna, bits, overlap = best
        if chosen is not last and restore is not None and not cancelled():
            # The illustrator writes per-scene sprite names. Restore the winning files.
            restore(chosen)
        if id(chosen) in mid_by_id:
            self.last_frames[int(scene.get("scene_id", len(self.accepted) + 1)) - 1] = [mid_by_id[id(chosen)]]
        if overlap >= self.pixel_threshold:
            self.log(f"Scene {scene['scene_id']} remains visually similar ({overlap:.0%}, {attempts} previews).")
        self.last_stage = chosen.get("stage", chosen)
        self.history.append((dna, bits))
        self.accepted.append((dna, bits, attempts))
        self._count(dna)
        return chosen

    def finish(self):
        self.last_frames.clear()
        if self.memory and self.accepted:
            try:
                self.memory.record(self.project, self.mode, self.shared, self.accepted)
            except (sqlite3.Error, OSError) as exc:
                self.log(f"Video exported but visual history could not be saved. {exc}")


def moving_preview(composer, scene):
    duration = scene["duration"]
    end = max(0, round(composer.fps * duration) - 1)
    return composer.compose_scene_stream(scene, duration, sample_frames=tuple(round(t*end) for t in SAMPLES))


def cis_preview(scene, png, size, fmt):
    """Render actual animated sprite layers before speech timing, branding and captions."""
    from engine.cis_manifest_builder import _build_shot_layers, generate_shot_procedural_background
    from engine.cis_manifest_renderer import render_layers, _load_manifest_font
    root = Path(png).parent
    w, h = {"9:16": (size*9//16, size), "16:9": (size, size*9//16)}.get(fmt, (size, size))
    dur = float(scene.get("duration", 3))
    style = scene.get("visual_style", "B3")
    bg = root / "_preview_background.png"
    try:
        generate_shot_procedural_background(str(bg), scene, scene["scene_id"]-1, w, h,
            scene.get("bg_wash_tint") or "#FAF8F3", bool((scene.get("theme") or {}).get("is_dark")),
            style == "B1", style, scene.get("accent_color") or "#38BDF8", scene.get("topic", ""))
        layers = _build_shot_layers(scene, png, bg.name, root, dur, 1280, 1280*h/w, style)
        images, scaled = {}, {}
        def get_image(name):
            if name not in images:
                with Image.open(root / name) as img:
                    images[name] = img.convert("RGBA")
            return images[name]
        return [render_layers(layers, t*dur, w, h, get_image, _load_manifest_font, scaled) for t in SAMPLES]
    finally:
        bg.unlink(missing_ok=True)
