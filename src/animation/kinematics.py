# Created by Atharv Hatwar
"""Stateless stage constraints, evaluated identically for seeks, previews and exports."""
from __future__ import annotations

import math

TRAVEL = {"WALK_RIGHT", "WALK_LEFT", "WALK_TO", "SNEAK", "RUN", "SPRINT_FAST"}


def smooth(t):
    t = max(0., min(1., t))
    return t*t*(3-2*t)


def solve_chain(root, target, upper, lower, bend=1):
    """Two-link analytic IK. Clamp to reachable annulus and avoid a singular fold."""
    dx, dy = target[0]-root[0], target[1]-root[1]
    distance = math.hypot(dx, dy)
    ux, uy = (dx/distance, dy/distance) if distance else (0., 1.)
    reach = min(upper+lower-.001, max(abs(upper-lower)+.001, distance))
    along = (upper**2 - lower**2 + reach**2)/(2*reach)
    across = math.sqrt(max(0., upper**2 - along**2)) * bend
    joint = root[0]+ux*along+uy*across, root[1]+uy*along-ux*across
    return joint, (root[0]+ux*reach, root[1]+uy*reach)


def plant_stride(joints, distance, scale, facing, action, speed):
    """Feet travel backwards relative to the hips at ground speed while planted."""
    sign = -1 if facing == "left" else 1
    run = action in ("RUN", "SPRINT_FAST")
    sneak = action == "SNEAK"
    stride = (22. if run else 12. if sneak else 17.) / min(1.2, max(.88, speed))
    contact = .38 if run else .5
    cycle = 2*stride / contact
    phase = (distance / scale / cycle) % 1.
    bob = abs(math.sin(2*math.pi*phase))
    lift = (5 if run else 2.2) * bob
    shift = scale*((7 if sneak else 1) - lift) - joints["hips"][1]
    for key, (x, y) in joints.items():
        joints[key] = x, y + shift
    for side, offset in (("l", 0.), ("r", .5)):
        f = (phase+offset) % 1.
        if f <= contact:
            x, y = stride - cycle*f, 56.
        else:
            swing = (f-contact)/(1-contact)
            x = stride * (2*smooth(swing)-1)
            y = 56. - (19 if run else 10)*math.sin(math.pi*swing)**2
        target = (x*sign*scale, y*scale)
        length = (32 if run else 30.5)*scale
        joints[side+"_knee"], joints[side+"_foot"] = solve_chain(
            joints["hips"], target, length, length, sign)


def jump(t):
    """Normalized ballistic height with anticipation, flight and landing holds."""
    flight = max(0., min(1., (t-.16)/.64))
    return 4*flight*(1-flight)


def act(joints, actor, t, seconds, scale):
    """Blend torso posture and secondary motion without translating planted feet."""
    mood = actor.get("emotion", "NEUTRAL")
    lean, slump, tremble = {
        "SAD": (4, 6, 0), "DISAPPOINTED": (5, 5, 0), "EXHAUSTED": (8, 9, 0),
        "NERVOUS": (-2, 2, 1.2), "FEAR": (-6, 4, 1.8), "CONFIDENT": (1, -3, 0),
        "ANGRY": (5, 1, .6), "EXCITED": (2, -3, .4), "SURPRISED": (-4, -1, 0),
    }.get(mood, (0, 0, 0))
    strength = smooth(t/.35) * scale
    sign = -1 if actor.get("facing") == "left" else 1
    for key, amount in (("head", 1), ("neck", .7), ("l_shoulder", .6), ("r_shoulder", .6)):
        x, y = joints[key]
        joints[key] = (x+strength*amount*(sign*lean+tremble*math.sin(seconds*19)),
                       y+strength*amount*slump)
    if actor.get("held_object") and actor.get("action") in TRAVEL:
        target = (sign*27*scale, (-17+math.sin(seconds*4))*scale)
        joints["r_elbow"], joints["r_hand"] = solve_chain(
            joints["r_shoulder"], target, 22*scale, 22*scale, -sign)


def separate(configs, actors, scales, width):
    """Resolve horizontal body overlap for non-contact stage actions at each sample."""
    if len(actors) < 2 or any(a.get("action") in ("HUG", "FIGHT") for a in actors):
        return
    order = sorted(range(len(actors)), key=lambda i: actors[i].get("start_x", .5))
    for frame in range(len(configs[0]["positions"])):
        # Subtract required gaps, then find closest nondecreasing x values
        # by pooling adjacent violations. Pairwise nudges re-open earlier overlaps.
        points = [configs[i]["positions"][frame] for i in order]
        gaps = [0.]
        for a, b in zip(order, order[1:]):
            spacing = min(width/len(actors)*.85, 23*(scales[a]+scales[b]))
            ay, by = configs[a]["positions"][frame][1], configs[b]["positions"][frame][1]
            gaps.append(gaps[-1] + (spacing if abs(by-ay) < spacing else 0.))
        if all(x-g <= nx-ng for ((x, _), g), ((nx, _), ng) in
               zip(zip(points, gaps), zip(points[1:], gaps[1:]))):
            continue
        blocks = []
        for (x, _), gap in zip(points, gaps):
            blocks.append((x-gap, 1))
            while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
                right, n = blocks.pop()
                left, m = blocks.pop()
                blocks.append(((right*n + left*m)/(n+m), n+m))
        margin = min(width * .075, (width-gaps[-1])/2)
        k = 0
        for value, count in blocks:
            value = max(margin, min(width-margin-gaps[-1], value))
            for _ in range(count):
                configs[order[k]]["positions"][frame] = value + gaps[k], points[k][1]
                k += 1


# Distances in canonical rig units. A constraint and its rendered prop share anchors.
CRATE = {"PUSH", "PULL", "LIFT", "CARRY"}
SEATING = {"SIT_DOWN", "STAND_UP", "RIDE", "DRIVE"}
CONTACT = CRATE | SEATING | {"CLIMB", "RECOVER", "FALL", "FALL_DOWN"}


def crate_center(action, t):
    if action in ("PUSH", "PULL"):
        return 50., 32.
    lift = smooth((t-.28)/.56) if action == "LIFT" else 1.
    return 36. - 5*lift, 32. - 44*lift


def contact_pose(joints, action, t, scale, facing, distance):
    """Couple the hands, feet and moving props to the same coordinate system."""
    sign = -1 if facing == "left" else 1
    def at(x, y):
        return (sign*x*scale, y*scale)
    if action == "CLIMB":
        # Each half step advances the body one rung. A supporting foot
        # stays attached while the opposite foot travels two rung heights.
        steps = 4*smooth(t)
        rise = steps*16
        for key, (x, y) in joints.items():
            joints[key] = x, y - rise*scale
        for side, side_sign in (("l", -1), ("r", 1)):
            def rung(first):
                p = (steps + first)/2
                frac = p % 1.
                return (2*math.floor(p) - first + 2*smooth(frac*2))*16
            foot = at(12*side_sign, 56-rung(int(side=="r")))
            hand = at(20*side_sign, -56-rung(int(side=="l")))
            joints[side+"_knee"], joints[side+"_foot"] = solve_chain(
                joints["hips"], foot, 31*scale, 31*scale, side_sign*sign)
            joints[side+"_elbow"], joints[side+"_hand"] = solve_chain(
                joints[side+"_shoulder"], hand, 21*scale, 21*scale, side_sign*sign)
    elif action in CRATE:
        if action != "LIFT":
            plant_stride(joints, distance, scale, "left" if (action == "PULL") == (sign == 1)
                         else "right", "SNEAK" if action != "CARRY" else "WALK_RIGHT", 1.)
        crouch = smooth(t/.28)*(1-smooth((t-.28)/.56)) if action == "LIFT" else 0.
        work = action in ("PUSH", "PULL")
        lean = (11 if action == "PUSH" else -4 if action == "PULL" else 0) + 17*crouch
        for key in ("head", "neck", "l_shoulder", "r_shoulder"):
            x, y = joints[key]
            reach_forward = 5 if key == "l_shoulder" and action == "PULL" else 0
            joints[key] = x+sign*(lean+reach_forward)*scale, y+(31*crouch+9*work)*scale
        if crouch:
            joints["hips"] = at(-3*crouch, 21*crouch)
            for side in ("l", "r"):
                joints[side+"_knee"], joints[side+"_foot"] = solve_chain(
                    joints["hips"], joints[side+"_foot"], 30*scale, 30*scale, sign)
        cx, cy = crate_center(action, t)
        for side, offset in (("l", 0), ("r", 1)):
            target = at(cx-23, cy-22+8*offset) if work else at(cx-21+17*offset, cy-6)
            reach = smooth(t/.26) if action == "LIFT" else 1.
            target = tuple(a+(b-a)*reach for a, b in zip(joints[side+"_hand"], target))
            joints[side+"_elbow"], joints[side+"_hand"] = solve_chain(
                joints["r_shoulder" if side == "r" else "l_shoulder"], target, 28*scale, 28*scale, -sign)


def _find_char_anchor_x(target_ref: str, all_chars: list[dict], fallback_x: float) -> float:
    ref = str(target_ref or "").strip().lower()
    if not ref:
        return fallback_x
    for c in all_chars:
        if str(c.get("id", "")).lower() == ref or str(c.get("name", "")).lower() == ref:
            return float(c.get("start_x", fallback_x))
    return fallback_x


def evaluate_action_tracks(char: dict, all_chars: list[dict], time_sec: float, duration: float) -> dict | None:
    """
    Stateless deterministic evaluator for per-character `action_tracks`.
    Sparse frame samples match sequential streaming identically.
    """
    tracks = char.get("action_tracks")
    if not isinstance(tracks, list) or not tracks:
        return None
    cur_x = float(char.get("start_x", 0.5))
    cur_facing = str(char.get("facing", "right"))
    prev_act = None
    active_tr = None
    track_start_x = cur_x
    track_end_x = cur_x

    ordered = sorted((t for t in tracks if isinstance(t, dict)), key=lambda item: float(item.get("start_s", 0.0)))
    for tr in ordered:
        s_t = max(0.0, float(tr.get("start_s", 0.0)))
        e_t = max(s_t + 0.05, float(tr.get("end_s", duration)))
        act = str(tr.get("action") or "STAND").upper()

        is_move = act in TRAVEL or "WALK" in act or "RUN" in act
        seg_sx = float(tr["start_x"]) if "start_x" in tr else cur_x
        if is_move:
            if "target_x" in tr:
                seg_ex = float(tr["target_x"])
            elif tr.get("destination"):
                tx = _find_char_anchor_x(str(tr["destination"]), all_chars, cur_x)
                seg_ex = (tx - 0.14) if seg_sx <= tx else (tx + 0.14)
            elif "LEFT" in act:
                seg_ex = max(0.09, seg_sx - 0.25)
            else:
                seg_ex = min(0.91, seg_sx + 0.25)
            seg_ex = max(0.07, min(0.93, seg_ex))
            seg_facing = "left" if seg_ex < seg_sx - 0.01 else ("right" if seg_ex > seg_sx + 0.01 else cur_facing)
        else:
            seg_ex = seg_sx
            seg_facing = cur_facing
            if tr.get("destination") or tr.get("gaze_target"):
                tx = _find_char_anchor_x(str(tr.get("destination") or tr.get("gaze_target")), all_chars, seg_sx)
                if abs(tx - seg_sx) > 0.02:
                    seg_facing = "left" if tx < seg_sx else "right"

        if time_sec >= e_t:
            cur_x = seg_ex
            cur_facing = seg_facing
            prev_act = act
            active_tr = tr
            track_start_x = seg_sx
            track_end_x = seg_ex
        elif s_t <= time_sec < e_t:
            prog = smooth((time_sec - s_t) / max(0.05, e_t - s_t))
            cur_x = seg_sx + (seg_ex - seg_sx) * prog
            return {
                "action": act,
                "x_frac": cur_x,
                "start_x": seg_sx,
                "end_x": seg_ex,
                "facing": seg_facing,
                "emotion": tr.get("emotion"),
                "speech": tr.get("speech", ""),
                "gaze_target": tr.get("gaze_target") or tr.get("look_at"),
                "attached_to": tr.get("attached_to"),
                "local_t": max(0.0, min(1.0, (time_sec - s_t) / max(0.05, e_t - s_t))),
                "local_dur": e_t - s_t,
                "local_time_sec": time_sec - s_t,
                "prev_action": prev_act,
            }

    return {
        "action": str((active_tr or {}).get("action") or char.get("action") or "STAND").upper(),
        "x_frac": cur_x,
        "start_x": track_start_x,
        "end_x": track_end_x,
        "facing": cur_facing,
        "emotion": (active_tr or {}).get("emotion"),
        "speech": "",
        "gaze_target": (active_tr or {}).get("gaze_target") or (active_tr or {}).get("look_at"),
        "attached_to": (active_tr or {}).get("attached_to"),
        "local_t": 1.0,
        "local_dur": max(0.1, duration),
        "local_time_sec": time_sec,
        "prev_action": prev_act,
    }


def pose_vehicle_rider(joints: dict, seat_rel: tuple[float, float], handle_rel: tuple[float, float] | None, scale: float, facing: str) -> None:
    """Adjust hips to seat anchor and solve hands cleanly onto steering handlebars."""
    dx, dy = seat_rel
    for key in list(joints.keys()):
        jx, jy = joints[key]
        joints[key] = (jx + dx, jy + dy)
    if handle_rel is not None:
        sign = -1 if facing == "left" else 1
        hx, hy = handle_rel
        for side in ("l", "r"):
            sh = joints[f"{side}_shoulder"]
            joints[f"{side}_elbow"], joints[f"{side}_hand"] = solve_chain(
                sh, (hx, hy), 22.0 * scale, 22.0 * scale, -sign
            )
    # Place feet resting cleanly near footpegs
    sign = -1 if facing == "left" else 1
    for side, off in (("l", -4.0), ("r", 4.0)):
        foot_t = (joints["hips"][0] + sign * (10.0 + off) * scale, joints["hips"][1] + 28.0 * scale)
        joints[f"{side}_knee"], joints[f"{side}_foot"] = solve_chain(
            joints["hips"], foot_t, 28.0 * scale, 28.0 * scale, sign
        )
