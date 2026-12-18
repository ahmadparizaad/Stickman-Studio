# Created by Atharv Hatwar
"""Resolve named subjects, physical transactions and connected beats before staging."""
from __future__ import annotations

import re

LOCATIONS = {
    "park": "PARK", "forest": "NATURE_FOREST", "woods": "NATURE_FOREST", "office": "OFFICE", "bedroom": "BEDROOM",
    "cafe": "CAFE", "classroom": "CLASSROOM", "library": "LIBRARY", "hospital": "HOSPITAL_CLINIC",
    "beach": "BEACH", "farm": "FARM", "village": "VILLAGE", "desert": "DESERT", "garden": "GARDEN",
    "mountain": "MOUNTAIN", "street": "STREET", "home": "HOME", "city": "CITY", "castle": "MEDIEVAL_CASTLE",
    "kingdom": "MEDIEVAL_CASTLE", "empire": "MEDIEVAL_CASTLE", "palace": "MEDIEVAL_CASTLE",
    "workshop": "WORKSHOP", "lab": "SCIENCE_LAB", "laboratory": "SCIENCE_LAB",
    "kitchen": "KITCHEN", "gym": "FITNESS_GYM", "studio": "STUDIO", "stage": "STAGE",
}
PROPS = {"book": "BOOK", "phone": "PHONE", "coin": "COIN", "money": "MONEY",
         "key": "KEY", "trophy": "TROPHY", "cup": "COFFEE_CUP", "laptop": "LAPTOP",
         "crown": "CROWN", "atom": "ATOM"}
MOODS = {
    "DISAPPOINTED": "disappointed|let down|hopeless",
    "SAD": r"sad|upset|lonely|cried|crying|grief|missed|miss(?:es|ed|ing)?\s+(?:my|you|her|him|them|home|friend)",
    "ANGRY": "angry|furious|rage",
    "CONFUSED": "confused|puzzled|unsure",
    "EXCITED": "excited|thrilled|delighted",
    "HAPPY": r"happy|smiles?|smiled|joyful|relieved|hope(?:s|ful|fully)?",
    "CONFIDENT": "confident|proud|determined",
    "SURPRISED": "surprised|shocked|startled",
    "FEAR": "afraid|terrified|fearful|scared|fear",
    "EXHAUSTED": "exhausted|worn out",
    "NERVOUS": "nervous|anxious",
}
SUBJECT = re.compile(r"^([A-Z][a-z]{1,24})\s+(?=(?:is|was|has|will|walks?|walked|runs?|ran|"
                     r"jumps?|jumped|picks?|picked|holds?|held|gives?|gave|hands?|handed|waves?|waved|"
                     r"sits?|sat|stands?|stood|climbs?|climbed|pushes|pushed|pulls?|pulled|lifts?|lifted|falls?|fell|recovers?|gets?|got|"
                     r"carries|carried|takes?|took|feels?|felt|smiles?|smiled|cries|cried|opens?|reads?)\b)")
TRANSFER = re.compile(r"\b(?:gives?|gave|hands?|handed|passes?|passed)\b", re.I)
PICK = re.compile(r"\b(?:picks? up|picked up|holds?|held|carries|carried|takes?|took)\b", re.I)
DROP = re.compile(r"\b(?:puts? down|sets? down|drops?|dropped|leaves? behind)\b", re.I)


def contact_action(text):
    """Interpret literal contact events. Keep abstract uses out of the rig."""
    if re.search(r"\bclimb(?:s|ed|ing)?\b.{0,22}\bladder\b", text):
        return "CLIMB"
    if re.search(r"\b(?:sits?|sat|sitting) (?:down|on (?:a |the )?chair|in (?:a |the )?chair)\b", text):
        return "SIT_DOWN"
    if re.search(r"\b(?:stands?|standing|stood) up\b(?! for| to)", text):
        return "STAND_UP"
    if re.search(r"\b(?:(?:gets?|got|getting) back up|back on (?:his|her|their) feet|recovers? from (?:the |a )?fall)\b", text):
        return "RECOVER"
    if re.search(r"\b(?:box|crate|parcel)\b", text):
        for act, verb in (("PUSH", "push(?:es|ed|ing)?"), ("PULL", "pull(?:s|ed|ing)?"),
                          ("LIFT", "lift(?:s|ed|ing)?|pick(?:s|ed|ing)? up"), ("CARRY", "carry|carr(?:ies|ied|ying)")):
            if re.search(rf"\b(?:{verb})\b.{{0,26}}\b(?:crate|box|parcel)\b", text):
                return act
    return None


def annotate(beats, dialogue=False, names=("Alex", "Maya"), profiles=None):
    """A bounded, deterministic two-pass analysis. Leave uncertain subjects unassigned."""
    subjects = [SUBJECT.search(b["narration"]) for b in beats]
    cast = dict.fromkeys(names if dialogue else [])
    for m in subjects:
        if m and m[1] not in ("She", "He", "It", "The", "This", "That", "You", "We", "They"):
            cast[m[1]] = None
    for beat in beats:
        target = re.search(r"\b(?:gives?|gave|hands?|handed|passes?|passed)\b(?:.{0,32}?\bto)?\s+([A-Z][a-z]{1,24})\b", beat["narration"])
        if target:
            cast[target[1]] = None
    people = list(cast)[:32]
    state = {}
    saved_profiles = {str(k).lower(): dict(v) for k, v in (profiles or {}).items() if isinstance(v, dict)}
    from engine.world_state import advance
    world = {}
    location = previous = None
    for i, (beat, match) in enumerate(zip(beats, subjects)):
        text = beat["narration"]
        cue = str(beat.get("visual_hint", ""))
        low = f"{cue} {text}".strip().lower()
        speaker = beat.get("speaker_name", "")
        subject = speaker if dialogue else match[1] if match and match[1] in people else None
        lead_pron = re.match(r"^(she|he|they)\b", low)
        pron_kind = "f" if (lead_pron and lead_pron[1] == "she") else ("m" if (lead_pron and lead_pron[1] == "he") else None)
        if not subject and re.match(r"^(she|he|they|then|still|finally|but|so)\b", low):
            prev_pron = state.get(previous, {}).get("pronoun") if previous else None
            if not (pron_kind and prev_pron and pron_kind != prev_pron):
                subject = previous
        here = next((v for k, v in LOCATIONS.items() if re.search(rf"\b{k}\b", low)), None)
        if here:
            if here != location:
                world = {}
            location = here
        elif not subject and not dialogue:
            location = None
        elif re.search(r"\b(elsewhere|later that year|another day|the next morning)\b", low):
            location = None
        world = advance(world, location, low)
        mood = beat.get("emotion", "NEUTRAL")
        if not mood or mood == "NEUTRAL":
            mood = next((v for v, terms in MOODS.items() if re.search(rf"\b(?:{terms})\b", low)), None)
        role = "setup" if i == 0 else "resolution" if i == len(beats)-1 else "development"
        for key, pattern in (("reversal", "suddenly|instead|however|but"), ("consequence", "so|therefore|as a result"),
                             ("conflict", "argued|refused|failed|against"), ("cause", "because|since")):
            if re.search(rf"\b(?:{pattern})\b", low):
                role = key
                break
        rel_m = re.search(r"\b(?:my|his|her|their)\s+(friend|mentor|teacher|student|partner|rival|brother|sister|boss)\b", low)
        context = {"role": role, "location": location, "world": world, "mood": mood, "dialogue": dialogue,
                   "profiles": saved_profiles}
        if rel_m:
            context["relationship"] = rel_m.group(1)
        if subject:
            record = state.setdefault(subject, {})
            if pron_kind:
                record.setdefault("pronoun", pron_kind)
            elif re.search(r"\b(?:his|him)\b", low):
                record.setdefault("pronoun", "m")
            elif re.search(r"\b(?:hers?)\b", low):
                record.setdefault("pronoun", "f")
            if rel_m:
                record["relationship"] = rel_m.group(1)
            context.update(name=subject, slot=people.index(subject) if subject in people else 0,
                           prior_mood=record.get("mood"), prior_action=record.get("action"),
                           gender=("female" if record.get("pronoun") == "f" else "male" if record.get("pronoun") == "m" else None),
                           relationship=record.get("relationship") or context.get("relationship"))
            if mood:
                record["mood"] = mood
            prop = next((v for k, v in PROPS.items() if re.search(rf"\b{k}\b", low)), None)
            contact = contact_action(low)
            if contact in ("LIFT", "CARRY"):
                record["holding"] = "CRATE"
            if record.get("holding") == "CRATE" and re.search(r"\bcarr(?:ies|ied|ying) it\b", low):
                context["intent"] = "CARRY"
            if prop and PICK.search(low):
                record["holding"] = prop
                context["intent"] = "HOLD_OBJECT"
            if DROP.search(low):
                record.pop("holding", None)
            if TRANSFER.search(text) and (prop or record.get("holding")):
                receiver = next((n for n in people if n != subject and re.search(rf"\b{re.escape(n)}\b", text)), None)
                if dialogue and not receiver and re.search(r"\byou\b", low):
                    receiver = next((n for n in names if n != subject), None)
                if receiver:
                    asset = prop or record.get("holding")
                    context.update(intent="GIVE", receiver=receiver, receiver_slot=people.index(receiver), held=asset)
                    record.pop("holding", None)
                    state.setdefault(receiver, {})["holding"] = asset
            if record.get("holding"):
                context["held"] = record["holding"]
            if dialogue and not context.get("receiver") and re.search(r"\b(you|your|we|us)\b", low):
                other = next((n for n in names if n != subject), None)
                if other:
                    context.update(receiver=other, receiver_slot=people.index(other))
            record["action"] = context.get("intent")
        elif pron_kind:
            context["gender"] = "female" if pron_kind == "f" else "male"
        beat["context"] = context
        previous = subject
    for beat in beats:
        ctx = beat.get("context") or {}
        actor = ctx.get("name")
        if actor and not ctx.get("gender") and state.get(actor, {}).get("pronoun"):
            ctx["gender"] = "female" if state[actor]["pronoun"] == "f" else "male"
    return beats


def stage_context(scene, context):
    """Apply only evidenced constraints before rendering or diversity scoring."""
    if not context:
        return scene
    scene["story_role"] = context["role"]
    if context.get("location"):
        scene["background"] = context["location"]
    from engine.world_state import advance
    scene["world"] = context.get("world") or advance({}, scene.get("background"), scene.get("narration", "").lower())
    hero = scene["characters"][0]
    if context.get("mood"):
        hero["emotion"] = scene["emotion"] = context["mood"]
        if context["mood"] in ("SAD", "FEAR", "EXHAUSTED", "DISAPPOINTED", "NERVOUS"):
            scene["effects"] = [e for e in scene.get("effects", []) if e not in ("WARM", "CONFETTI", "SPARKLES")]
    name = context.get("name")
    if not name:
        if context.get("gender") == "female":
            hero.setdefault("gender", "female")
            hero.setdefault("accessory", "ponytail")
        elif context.get("gender") == "male":
            hero.setdefault("gender", "male")
        return scene
    slot = context["slot"]
    palette = ("#1583BC", "#DB4264", "#7C3AED", "#07856F", "#BE620E")
    saved = context.get("profiles") or {}

    def identity(idx, actor, inferred_gender=None):
        prof = saved.get(actor.lower(), {})
        is_fem = prof.get("gender") == "female" or (context["dialogue"] and idx == 1) or inferred_gender == "female"
        spec = {
            "id": f"actor_{idx}",
            "name": actor,
            "color": prof.get("color") or palette[idx % len(palette)],
            "accessory": prof.get("accessory") or ("ponytail" if is_fem else "none"),
            "gender": prof.get("gender") or ("female" if is_fem else (inferred_gender or "unspecified")),
        }
        if prof.get("outfit"):
            spec["outfit"] = prof["outfit"]
        if prof.get("scale"):
            spec["scale"] = prof["scale"]
        if is_fem:
            spec.update(hair_style="ponytail", has_eyelashes=True, cheek_blush=True)
        return spec

    hero.update(identity(slot, name, context.get("gender")))
    if context.get("relationship"):
        hero["relationship"] = context["relationship"]
    hero["speaking"] = context["dialogue"] or bool(hero.get("speech"))
    if context.get("prior_mood"):
        hero["prior_emotion"] = context["prior_mood"]
    if context.get("intent"):
        hero["action"] = scene["action"] = context["intent"]
        scene["_explicit_action"] = True
        scene["characters"] = [hero]
        scene["objects"] = []
        if context["intent"] == "CARRY":
            hero.update(start_x=.18, end_x=.62, facing="right")
            scene["contact_action"] = True
    if context.get("held"):
        hero["held_object"] = context["held"]
        scene["objects"] = [o for o in scene["objects"] if o.get("asset") != context["held"]]
    receiver = context.get("receiver")
    if receiver:
        other_slot = context["receiver_slot"]
        partner = identity(other_slot, receiver)
        giving = context.get("intent") == "GIVE"
        left = slot < other_slot
        hero.update(start_x=.27 if left else .73, end_x=.34 if left else .66, facing="right" if left else "left")
        partner.update(action="RECEIVE" if giving else "THINK", speaking=False, emotion="NEUTRAL",
                       start_x=.73 if left else .27, end_x=.66 if left else .34, y=.62,
                       scale=hero.get("scale", 1.4), facing="left" if left else "right")
        scene["characters"] = [hero, partner]
        scene["layout_archetype"] = "STAGE_INTERACTION"
        scene["continuous_action"] = True
    elif context.get("held"):
        scene["layout_archetype"] = "STAGE_STANDARD"
    return scene


def link_board(board):
    """Keep continuity independent of the optional diversity pass."""
    previous = {}
    for shot in board:
        stage = shot.get("stage", shot)
        if not shot.get("locked") and stage.get("characters"):
            continue_stage(previous, stage)
        previous = stage
    return board


def continue_stage(previous, scene):
    """Bridge matching actors on the same set after candidate selection of the prior shot."""
    if previous.get("background") != scene.get("background") or (scene.get("continuous_action") and not scene.get("_linked")):
        return
    old_cast = {c["name"]: c for c in previous.get("characters", []) if c.get("name")}
    for actor in scene.get("characters", []):
        prior = old_cast.get(actor.get("name"))
        if not prior:
            continue
        if (prior.get("action"), actor.get("action")) in (("LIFT", "CARRY"), ("SIT_DOWN", "STAND_UP"), ("FALL", "RECOVER")):
            actor.update(start_x=prior["end_x"], facing=prior.get("facing", "right"))
            if actor["action"] != "CARRY":
                actor["end_x"] = prior["end_x"]
        actor["previous_action"] = prior.get("action", "STAND")
        actor["previous_time"] = previous.get("duration", 3.)
        actor["previous_speed"] = prior.get("motion_speed", 1.)
        actor["previous_span"] = abs(prior.get("start_x", .5) - prior.get("end_x", .5))
        actor.setdefault("prior_emotion", prior.get("emotion", "NEUTRAL"))
        if (len(scene["characters"]) == 1
                and all(obj.get("asset") in ("DOODLE_ARROW", "SPARKLES") for obj in scene.get("objects", []))
                and actor["action"] in ("STAND", "THINK", "WAVE", "CRY", "LAUGH", "HOLD_OBJECT")):
            x = prior.get("end_x", .5)
            scene["objects"] = []
            if prior.get("scale"):
                actor["scale"] = prior["scale"]
            actor.update(start_x=x, end_x=x, facing=prior.get("facing", "right"))
            scene["continuous_action"] = scene["_linked"] = True
