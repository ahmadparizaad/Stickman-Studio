# Created by Atharv Hatwar
"""
project_store.py - Atomic Project Persistence, Version History, Templates & Recovery.
===================================================================================
Uses atomic_write_json from utils.security_utils so unexpected exits never leave
half-written projects or crash-recovery files. Preserves v1 project_*.json format.
"""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any, Optional

from engine.scene_graph import create_scene_graph, migrate_legacy_project, to_legacy_scenes
from utils.security_utils import atomic_write_json

AUTOSAVE_FILENAME = "autosave_active.json"
TEMPLATES_FILENAME = "reusable_templates.json"
CHARACTERS_FILENAME = "character_presets.json"
ASSETS_FILENAME = "reusable_assets.json"
DEFAULT_PROJECT_EXT = ".stickproj"


def _sync_state_with_graph(state: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Ensure scene_graph and preplanned_scenes stay mutually synchronized."""
    raw_graph = state.get("scene_graph")
    if isinstance(raw_graph, dict) and isinstance(raw_graph.get("scenes"), list):
        graph = migrate_legacy_project({
            **state,
            "scene_graph": raw_graph,
        })["scene_graph"]
        scenes = state.get("preplanned_scenes")
        if not scenes:
            scenes = to_legacy_scenes(graph)
        else:
            graph = create_scene_graph(
                scenes,
                script=str(state.get("script", graph.get("script", ""))),
                topic=str(state.get("topic", graph.get("topic", ""))),
                style=str(state.get("style", graph.get("style", "s1_rsa_whiteboard"))),
                style_variant=str(state.get("style_variant", graph.get("style_variant", ""))),
                format=str(state.get("format", graph.get("format", "9:16"))),
                duration=float(state.get("duration", graph.get("duration", 30)) or 30),
                seed=int(state.get("seed", graph.get("seed", 17)) or 17),
                voice_id=str(state.get("voice_id", graph.get("voice_id", ""))),
                output_path=str(state.get("output_path", graph.get("output_path", ""))),
                assets_registry=raw_graph.get("assets_registry"),
                characters_registry=raw_graph.get("characters_registry"),
                ai_edit_history=state.get("ai_edit_history") or raw_graph.get("ai_edit_history"),
                branches=state.get("branches") or raw_graph.get("branches"),
            )
            scenes = to_legacy_scenes(graph)
    else:
        scenes_in = copy.deepcopy(state.get("preplanned_scenes") or [])
        graph = create_scene_graph(
            scenes_in,
            script=str(state.get("script", "")),
            topic=str(state.get("topic", "")),
            style=str(state.get("style", "s1_rsa_whiteboard")),
            style_variant=str(state.get("style_variant", "")),
            format=str(state.get("format", "9:16")),
            duration=float(state.get("duration", 30) or 30),
            seed=int(state.get("seed", 17) or 17),
            voice_id=str(state.get("voice_id", "")),
            output_path=str(state.get("output_path", "")),
            ai_edit_history=state.get("ai_edit_history"),
            branches=state.get("branches"),
        )
        scenes = to_legacy_scenes(graph) if scenes_in else []
    return graph, scenes


def save_project(
    projects_dir: str | Path,
    state: dict[str, Any],
    *,
    project_path: Optional[str | Path] = None,
    snapshot_label: str = "Saved version",
    max_history: int = 10,
) -> Path:
    """Save project JSON atomically, preserving bounded version snapshots."""
    pdir = Path(projects_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    target = Path(project_path) if project_path else (pdir / f"project_{stamp}{DEFAULT_PROJECT_EXT}")

    history: list[dict[str, Any]] = []
    if target.is_file():
        try:
            existing = load_project(target)
            if isinstance(existing.get("version_history"), list):
                history = list(existing["version_history"])
        except Exception:
            history = []

    graph, scenes = _sync_state_with_graph(state)
    payload = {
        "version": 3,
        "schema_version": 3,
        "timestamp": stamp,
        "topic": str(state.get("topic", "")),
        "script": str(state.get("script", "")),
        "duration": int(round(float(state.get("duration", 30) or 30))),
        "style": str(state.get("style", "s1_rsa_whiteboard")),
        "style_variant": str(state.get("style_variant", "")),
        "format": str(state.get("format", "9:16")),
        "voice_id": str(state.get("voice_id", "")),
        "output_path": str(state.get("output_path", "")),
        "seed": int(state.get("seed", graph.get("seed", 17)) or 17),
        "scene_graph": graph,
        "preplanned_scenes": scenes,
    }
    history.append({
        "timestamp": stamp,
        "label": str(snapshot_label or "Snapshot")[:64],
        "scene_count": len(scenes),
        "script": payload["script"],
        "scene_graph": copy.deepcopy(graph),
        "preplanned_scenes": copy.deepcopy(scenes),
    })
    payload["version_history"] = history[-max(1, int(max_history)):]
    atomic_write_json(target, payload)
    try:
        atomic_write_json(Path(f"{target}.bak"), payload)
    except Exception:
        pass
    return target


def load_project(path: str | Path) -> dict[str, Any]:
    """Read and migrate v1/v2 `project_*.json` or v3 `.stickproj` with `.bak` recovery."""
    p = Path(path)
    bak = Path(f"{p}.bak")
    last_exc: Optional[Exception] = None
    for cand in (p, bak):
        if not cand.is_file():
            continue
        try:
            with open(cand, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("Invalid project format: root must be JSON object.")
            return migrate_legacy_project(data)
        except Exception as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    raise FileNotFoundError(f"Project file not found: {p}")


def restore_version(project_path: str | Path, version_index: int) -> dict[str, Any]:
    """Restore a specific snapshot from *project_path*'s version_history cleanly."""
    data = load_project(project_path)
    hist = data.get("version_history") or []
    if not isinstance(hist, list) or not (0 <= version_index < len(hist)):
        raise IndexError(f"Version index {version_index} out of range (len={len(hist)}).")
    snap = hist[version_index]
    restored = copy.deepcopy(data)
    restored["script"] = snap.get("script", data.get("script", ""))
    restored["preplanned_scenes"] = copy.deepcopy(snap.get("preplanned_scenes") or [])
    if isinstance(snap.get("scene_graph"), dict):
        restored["scene_graph"] = copy.deepcopy(snap["scene_graph"])
    else:
        restored.pop("scene_graph", None)
    return migrate_legacy_project(restored)


def write_autosave(projects_dir: str | Path, state: dict[str, Any], *, dirty: bool = True) -> Path:
    """Persist active session state atomically for crash recovery."""
    pdir = Path(projects_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    target = pdir / AUTOSAVE_FILENAME
    graph, scenes = _sync_state_with_graph(state)
    payload = {
        "version": 3,
        "schema_version": 3,
        "timestamp": int(time.time()),
        "clean_shutdown": not dirty,
        "topic": str(state.get("topic", "")),
        "script": str(state.get("script", "")),
        "duration": int(round(float(state.get("duration", 30) or 30))),
        "style": str(state.get("style", "s1_rsa_whiteboard")),
        "style_variant": str(state.get("style_variant", "")),
        "format": str(state.get("format", "9:16")),
        "voice_id": str(state.get("voice_id", "")),
        "scene_graph": graph,
        "preplanned_scenes": scenes,
    }
    atomic_write_json(target, payload)
    return target


def mark_clean_shutdown(projects_dir: str | Path) -> None:
    """Flag autosave as cleanly closed so next startup does not falsely offer crash recovery."""
    target = Path(projects_dir) / AUTOSAVE_FILENAME
    if not target.is_file():
        return
    try:
        data = load_project(target)
        data["clean_shutdown"] = True
        data["timestamp"] = int(time.time())
        atomic_write_json(target, data)
    except Exception:
        pass


def check_crash_recovery(projects_dir: str | Path) -> Optional[dict[str, Any]]:
    """Return un-closed autosave state ONLY if previous session terminated uncleanly with work."""
    target = Path(projects_dir) / AUTOSAVE_FILENAME
    if not target.is_file():
        return None
    try:
        data = load_project(target)
    except Exception:
        return None
    if data.get("clean_shutdown", True):
        return None
    has_content = bool(str(data.get("script", "")).strip() or str(data.get("topic", "")).strip() or data.get("preplanned_scenes"))
    return data if has_content else None


def save_reusable_template(projects_dir: str | Path, name: str, scene: dict[str, Any]) -> list[dict[str, Any]]:
    """Store a reusable scene composition atomically."""
    pdir = Path(projects_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    target = pdir / TEMPLATES_FILENAME
    items = load_reusable_templates(pdir)
    clean_name = (name or "Custom Template").strip()[:48]
    entry = {
        "name": clean_name,
        "saved_at": int(time.time()),
        "scene": copy.deepcopy(scene),
    }
    items = [it for it in items if it.get("name") != clean_name]
    items.insert(0, entry)
    items = items[:24]
    atomic_write_json(target, items)
    return items


def load_reusable_templates(projects_dir: str | Path) -> list[dict[str, Any]]:
    """Load saved reusable scene compositions."""
    target = Path(projects_dir) / TEMPLATES_FILENAME
    if not target.is_file():
        return []
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return [d for d in data if isinstance(d, dict) and isinstance(d.get("scene"), dict)] if isinstance(data, list) else []
    except Exception:
        return []


def save_character_preset(projects_dir: str | Path, name: str, profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Save a custom stickman character preset (color, gender, accessory, scale)."""
    pdir = Path(projects_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    target = pdir / CHARACTERS_FILENAME
    items = load_character_presets(pdir)
    clean_name = (name or "Character").strip()[:32]
    entry = {"name": clean_name, "profile": copy.deepcopy(profile)}
    items = [it for it in items if it.get("name") != clean_name]
    items.insert(0, entry)
    items = items[:24]
    atomic_write_json(target, items)
    return items


def load_character_presets(projects_dir: str | Path) -> list[dict[str, Any]]:
    """Load custom character profiles."""
    target = Path(projects_dir) / CHARACTERS_FILENAME
    if not target.is_file():
        return []
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return [d for d in data if isinstance(d, dict) and isinstance(d.get("profile"), dict)] if isinstance(data, list) else []
    except Exception:
        return []


def save_reusable_asset(projects_dir: str | Path, asset_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Persist a reusable dynamically generated vector object cleanly across sessions."""
    pdir = Path(projects_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    target = pdir / ASSETS_FILENAME
    reg = load_reusable_assets(pdir)
    key = str(asset_id or spec.get("id") or "asset").strip()[:64]
    item = copy.deepcopy(spec)
    item.setdefault("id", key)
    item["saved_at"] = int(time.time())
    reg[key] = item
    # Keep newest 96 generated assets bounded cleanly
    if len(reg) > 96:
        ordered = sorted(reg.items(), key=lambda kv: int(kv[1].get("saved_at", 0) or 0), reverse=True)[:96]
        reg = dict(ordered)
    atomic_write_json(target, reg)
    return reg


def load_reusable_assets(projects_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Load persisted reusable vector asset library."""
    target = Path(projects_dir) / ASSETS_FILENAME
    if not target.is_file():
        return {}
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {}
        return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        return {}
