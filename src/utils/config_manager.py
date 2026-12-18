"""
Config Manager - Persistent settings storage for Stickman Studio.
Stores settings in JSON, loads on startup, saves on change/exit.
"""
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from .app_paths import (
    get_app_data_dir,
    get_default_output_dir,
    get_models_base_dir,
    get_semantic_dir as _resolve_semantic_dir,
    is_frozen,
)
from .security_utils import atomic_write_json
from .version import APP_VERSION


class ConfigManager:
    """Manages application settings and project history."""

    DEFAULT_SETTINGS = {
        "version": APP_VERSION,
        "first_launch_completed": False,
        "hardware_auto_configured": False,
        "check_updates_on_startup": False,
        "last_update_check_ts": 0,
        # Embedded GGUF LLM settings (llama.cpp in-process; zero Ollama)
        "llm_model": "auto",
        "llm_context_window": 2048,
        "llm_temperature": 0.7,
        "llm_gpu_layers": -1,
        "llm_use_mmap": True,
        "unload_llm_after_planning": True,
        # TTS settings
        "default_voice": "af_heart",
        "default_speed": 1.0,
        "default_pitch": 0.0,
        "default_tts_volume": 100,
        # Video settings
        "default_duration": 30,
        "default_format": "9:16",
        "default_resolution": "1080p",
        "default_fps": 24,
        "default_style": "auto",
        "default_style_variant": "",
        "use_hardware_encoding": True,
        # Audio settings
        "default_music_style": "calm",
        "default_music_volume": 30,
        "default_sfx_volume": 70,
        "default_voice_volume": 100,
        "audio_fade_in_ds": 5,
        "audio_fade_out_ds": 5,
        "script_mode": "use_as_is",
        # Dual-voice & speech defaults
        "dialogue_mode": False,
        "speaker1": "Alex",
        "speaker2": "Maya",
        "address_by_name": True,
        "voice_speaker2": "am_michael",
        "voice2_speed": 1.0,
        "voice2_pitch": 0.0,
        "voice2_volume": 100,
        "acoustic_mastering": True,
        # Story Engine (CIS) settings
        "cis_scene_density": "balanced",
        "cis_illustration_mode": True,
        # Caption & export settings
        "default_caption_style": "bold_social",
        "caption_font_name": "Arial Bold",
        "caption_font_size": 38,
        "caption_position": "auto",
        "caption_color": "#FFFFFF",
        "caption_highlight_color": "",
        "auto_export_srt": True,
        "enable_editor_badge": False,
        # Creator Brand Kit settings
        "brand_handle": "",
        "brand_watermark_enabled": False,
        "brand_watermark_opacity": 0.65,
        "brand_primary_color": "#7C3AED",
        "brand_accent_color": "#F59E0B",
        "brand_kit_preset": "Default",
        # Output settings
        "output_dir": str(get_default_output_dir()),
        # Performance settings
        "max_render_ram_gb": 3,
        "frame_batch_size": 48,
        # UI settings
        "window_width": 1200,
        "window_height": 850,
        "window_x": -1,
        "window_y": -1,
        # Recent data
        "recent_topics": [],
        "recent_scripts": [],
        "recent_projects": [],
        "custom_brand_kits": {},
        "last_topic": "",
        "last_script": "",
    }

    def __init__(self, app_data_dir: str = None):
        self._custom_app_data = app_data_dir is not None
        if app_data_dir is None:
            app_data_dir = str(get_app_data_dir())
        self.app_data_dir = Path(app_data_dir)
        self.config_path = self.app_data_dir / "settings.json"
        self._settings: dict = {}
        self._load()

    def _load(self):
        """Load settings from disk, merging with defaults."""
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                self._settings = {**self.DEFAULT_SETTINGS, **saved}
                return
            except Exception as e:
                print(f"[Config] Failed to load settings: {e}. Using defaults.")
        self._settings = dict(self.DEFAULT_SETTINGS)
        self._save()

    def _save(self):
        """Persist settings atomically to disk."""
        try:
            self.app_data_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.config_path, self._settings)
        except Exception as e:
            print(f"[Config] Failed to save settings: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default if default is not None else self.DEFAULT_SETTINGS.get(key))

    def set(self, key: str, value: Any, save: bool = True):
        self._settings[key] = value
        if save:
            self._save()

    def get_all(self) -> dict:
        return dict(self._settings)

    def update(self, updates: dict, save: bool = True):
        self._settings.update(updates)
        if save:
            self._save()

    def save(self):
        self._save()

    def add_recent_topic(self, topic: str):
        recents = self._settings.get("recent_topics", [])
        if topic in recents:
            recents.remove(topic)
        recents.insert(0, topic)
        self._settings["recent_topics"] = recents[:10]
        self._settings["last_topic"] = topic
        self._save()

    def add_recent_script(self, script: str):
        # Only store first 200 chars as preview
        preview = script[:200]
        recents = self._settings.get("recent_scripts", [])
        if preview not in recents:
            recents.insert(0, preview)
        self._settings["recent_scripts"] = recents[:5]
        self._settings["last_script"] = script
        self._save()

    def get_models_dir(self) -> str:
        if self._custom_app_data:
            d = self.app_data_dir / "models"
        else:
            d = get_models_base_dir(self.app_data_dir)
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def get_voices_dir(self) -> str:
        if self._custom_app_data:
            d = self.app_data_dir / "voices"
        else:
            # Prefer configured models_dir when Kokoro/Piper models reside there, else app_data_dir/voices
            models_base = get_models_base_dir(self.app_data_dir)
            if (models_base / "kokoro").is_dir() or (models_base / "piper").is_dir():
                d = models_base
            else:
                d = self.app_data_dir / "voices"
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def get_temp_dir(self) -> str:
        d = self.app_data_dir / "temp"
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def get_projects_dir(self) -> str:
        d = self.app_data_dir / "projects"
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def get_semantic_dir(self) -> str:
        if self._custom_app_data:
            d = self.app_data_dir / "models" / "semantic"
        else:
            d = _resolve_semantic_dir(self.app_data_dir)
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def get_lcm_cache_dir(self) -> str:
        d = self.app_data_dir / "cache" / "lcm_backgrounds"
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def get_brand_kits_path(self) -> str:
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        return str(self.app_data_dir / "brand_kits.json")

    def get_batch_queue_path(self) -> str:
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        return str(self.app_data_dir / "batch_queue.json")

    def add_recent_project(self, project_path: str):
        """Track recently opened/saved .stickman project files."""
        recents = list(self._settings.get("recent_projects", []))
        if project_path in recents:
            recents.remove(project_path)
        recents.insert(0, project_path)
        self._settings["recent_projects"] = recents[:10]
        self._save()

    def prune_temp_and_caches(self, max_age_days: int = 7) -> dict[str, int]:
        """Remove stale temp artifacts (> max_age_days) and legacy style_previews_v3..v5 dirs."""
        removed_files = 0
        freed_bytes = 0
        cutoff = time.time() - max(0, max_age_days) * 86400

        temp_dir = self.app_data_dir / "temp"
        if temp_dir.is_dir():
            for root, _dirs, files in os.walk(temp_dir):
                for fname in files:
                    fpath = Path(root) / fname
                    try:
                        st = fpath.stat()
                        if max_age_days <= 0 or st.st_mtime < cutoff:
                            freed_bytes += st.st_size
                            fpath.unlink()
                            removed_files += 1
                    except OSError:
                        pass

        # Clean up legacy style preview versions that are no longer referenced
        for legacy in ("style_previews_v3", "style_previews_v4", "style_previews_v5"):
            legacy_dir = self.app_data_dir / legacy
            if legacy_dir.is_dir():
                for item in legacy_dir.rglob("*"):
                    if item.is_file():
                        try:
                            freed_bytes += item.stat().st_size
                            removed_files += 1
                        except OSError:
                            pass
                shutil.rmtree(legacy_dir, ignore_errors=True)

        return {"removed_files": removed_files, "freed_bytes": freed_bytes}

    def get_output_dir(self) -> str:
        fallback = (
            Path.home() / "Videos" / "Stickman Studio"
            if is_frozen()
            else get_default_output_dir()
        )
        configured = self._settings.get("output_dir") or str(fallback)
        d = Path(configured)
        try:
            d.mkdir(parents=True, exist_ok=True)
            # Quick write check in case folder is protected by Windows Controlled Folder Access or Program Files ACL
            probe = d / ".write_test"
            probe.touch(exist_ok=True)
            probe.unlink(missing_ok=True)
            return str(d)
        except OSError as e:
            alt = self.app_data_dir / "output"
            target_fb = fallback if fallback != d else alt
            try:
                target_fb.mkdir(parents=True, exist_ok=True)
            except OSError:
                target_fb = alt
                target_fb.mkdir(parents=True, exist_ok=True)
            print(f"[Config] Output directory '{d}' not writable ({e}); falling back to '{target_fb}'.")
            self._settings["output_dir"] = str(target_fb)
            self._save()
            return str(target_fb)

