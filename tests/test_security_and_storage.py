"""Tests for security utilities, URL validation, image hardening, and ConfigManager persistence."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from utils.config_manager import ConfigManager
from utils.security_utils import (
    KNOWN_MODEL_SHA256,
    atomic_write_bytes,
    atomic_write_json,
    compute_sha256,
    normalize_http_url,
    safe_open_image,
    strip_speaker_prefix,
    verify_downloaded_file,
)


class TestSecurityAndStorage(unittest.TestCase):
    def test_normalize_http_url_maps_loopback_and_rejects_bad_schemes(self) -> None:
        self.assertEqual(normalize_http_url("http://localhost:11434/"), "http://127.0.0.1:11434")
        self.assertEqual(normalize_http_url("http://[::1]:11434"), "http://127.0.0.1:11434")
        self.assertEqual(normalize_http_url("https://example.com:8443/api"), "https://example.com:8443/api")
        with self.assertRaises(ValueError):
            normalize_http_url("file:///etc/passwd")
        with self.assertRaises(ValueError):
            normalize_http_url("http://192.168.1.5:11434", loopback_only=True)

    def test_verify_downloaded_file_size_and_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "kokoro-v1.0.int8.onnx"
            p.write_bytes(b"short")
            ok, reason = verify_downloaded_file(p, min_bytes=100)
            self.assertFalse(ok)
            self.assertIn("small", reason.lower())

            p2 = Path(tmp) / "dummy.bin"
            payload = b"stickman-studio-payload" * 20
            atomic_write_bytes(p2, payload)
            digest = compute_sha256(p2)
            ok2, _ = verify_downloaded_file(p2, expected_sha256=digest, min_bytes=10)
            self.assertTrue(ok2)

            bad_ok, bad_reason = verify_downloaded_file(p2, expected_sha256="0" * 64, min_bytes=10)
            self.assertFalse(bad_ok)
            self.assertIn("mismatch", bad_reason.lower())

        self.assertIn("kokoro-v1.0.int8.onnx", KNOWN_MODEL_SHA256)
        self.assertIn("voices-v1.0.bin", KNOWN_MODEL_SHA256)

    def test_safe_open_image_allows_png_and_blocks_tiff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            png_path = Path(tmp) / "ok.png"
            tiff_path = Path(tmp) / "blocked.tiff"
            Image.new("RGB", (64, 64), (20, 40, 80)).save(png_path, "PNG")
            Image.new("RGB", (64, 64), (20, 40, 80)).save(tiff_path, "TIFF")

            opened = safe_open_image(png_path, max_dim=32)
            self.assertEqual(opened.mode, "RGBA")
            self.assertLessEqual(max(opened.size), 32)

            with self.assertRaises(ValueError):
                safe_open_image(tiff_path)

    def test_strip_speaker_prefix_custom_names(self) -> None:
        self.assertEqual(strip_speaker_prefix("**Sarah:** Wait a second!", name1="Sarah", name2="Liam"), "Wait a second!")
        self.assertEqual(strip_speaker_prefix("[Liam] - Let us begin.", name1="Sarah", name2="Liam"), "Let us begin.")
        self.assertEqual(strip_speaker_prefix("**MALE VOICE:** Focus here.", name1="Alex", name2="Maya"), "Focus here.")

    def test_config_manager_atomic_persistence_and_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigManager(app_data_dir=tmp)
            cfg.set("brand_handle", "@TestStudio")
            cfg.set("dialogue_mode", True)

            reloaded = ConfigManager(app_data_dir=tmp)
            self.assertEqual(reloaded.get("brand_handle"), "@TestStudio")
            self.assertTrue(reloaded.get("dialogue_mode"))

            stale = Path(cfg.get_temp_dir()) / "old.tmp"
            stale.write_bytes(b"12345")
            old_ts = 1000.0
            os.utime(stale, (old_ts, old_ts))
            legacy = Path(tmp) / "style_previews_v4"
            legacy.mkdir(parents=True, exist_ok=True)
            (legacy / "thumb.png").write_bytes(b"abc")

            stats = cfg.prune_temp_and_caches(max_age_days=7)
            self.assertGreaterEqual(stats["removed_files"], 2)
            self.assertFalse(stale.exists())
            self.assertFalse(legacy.exists())
            self.assertTrue(Path(cfg.config_path).exists())
            atomic_write_json(Path(tmp) / "custom.json", {"ok": True})


if __name__ == "__main__":
    unittest.main()

