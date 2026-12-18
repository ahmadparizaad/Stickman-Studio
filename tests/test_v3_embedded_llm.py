"""
Phase 2 unit tests: Embedded in-process llama.cpp GGUF runtime & UI wiring.
Zero Ollama / zero localhost HTTP dependencies.
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from engine.llm_manager import GGUF_MODEL_CATALOG, LLMManager, verify_gguf_file
from utils import prereq_manager
from utils.system_info import recommend_model_for_system


def _write_fake_gguf(path: Path, payload: bytes = b"\x00" * 1_050_000) -> str:
    data = b"GGUF\x03\x00\x00\x00" + payload
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest().upper()


class TestV3EmbeddedLLM(unittest.TestCase):
    def test_zero_http_and_url_compat(self) -> None:
        mgr = LLMManager("http://127.0.0.1:11434")
        self.assertTrue(mgr.models_dir.exists())
        self.assertIn("qwen3-1.7b-q4", GGUF_MODEL_CATALOG)
        self.assertIn("qwen3-4b-q4", GGUF_MODEL_CATALOG)
        self.assertIn("qwen2.5-0.5b-q4", GGUF_MODEL_CATALOG)

    def test_verify_gguf_rejects_corrupt_or_small(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_magic = Path(tmp) / "html_error.gguf"
            bad_magic.write_bytes(b"<!DOCTYPE html>" + b"x" * 2048)
            ok, msg = verify_gguf_file(bad_magic)
            self.assertFalse(ok)
            self.assertIn("GGUF", msg)

            too_small = Path(tmp) / "tiny.gguf"
            too_small.write_bytes(b"GGUF\x03\x00")
            ok_s, _ = verify_gguf_file(too_small)
            self.assertFalse(ok_s)

            good = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            sha = _write_fake_gguf(good)
            ok_g, _ = verify_gguf_file(good, expected_sha256=sha)
            self.assertTrue(ok_g)
            ok_bad_sha, _ = verify_gguf_file(good, expected_sha256="0" * 64)
            self.assertFalse(ok_bad_sha)

            found = prereq_manager._find_existing_verified_file("html_error.gguf", "", [Path(tmp)])
            self.assertIsNone(found)
            found_ok = prereq_manager._find_existing_verified_file("Qwen3-1.7B-Q4_K_M.gguf", sha, [Path(tmp)])
            self.assertEqual(found_ok, good)

    def test_dynamic_gpu_layers_and_hardware_recommend(self) -> None:
        self.assertEqual(recommend_model_for_system(available_ram_mb=5000, free_vram_mb=3500), "qwen3-4b-q4")
        self.assertEqual(recommend_model_for_system(available_ram_mb=3500, free_vram_mb=1800), "qwen3-1.7b-q4")
        self.assertEqual(recommend_model_for_system(available_ram_mb=1500, free_vram_mb=0), "qwen2.5-0.5b-q4")

        with tempfile.TemporaryDirectory() as tmp:
            mgr = LLMManager(models_dir=tmp)
            mgr.gpu_layers_pref = 0
            self.assertEqual(mgr.compute_optimal_gpu_layers(), 0)
            mgr.gpu_layers_pref = -1
            with mock.patch.object(LLMManager, "supports_gpu_offload", return_value=True), mock.patch(
                "engine.llm_manager.get_nvidia_vram_mb", return_value=4096
            ), mock.patch("engine.llm_manager.get_nvidia_free_vram_mb", return_value=3600):
                layers = mgr.compute_optimal_gpu_layers()
                self.assertTrue(layers == -1 or layers > 0)

    def test_cpu_fallback_when_gpu_load_raises(self) -> None:
        calls: list[int] = []

        class _FakeLlama:
            def __init__(self, **kwargs) -> None:
                gl = kwargs["n_gpu_layers"]
                calls.append(gl)
                if gl != 0:
                    raise RuntimeError("CUDA out of VRAM")

            def reset(self) -> None:
                pass

            def close(self) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            gguf = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            _write_fake_gguf(gguf)
            mgr = LLMManager(models_dir=tmp)
            with mock.patch.object(mgr, "compute_optimal_gpu_layers", return_value=24), mock.patch(
                "llama_cpp.Llama", _FakeLlama
            ):
                ok = mgr.load_model("qwen3-1.7b-q4")
                self.assertTrue(ok)
                self.assertEqual(calls, [24, 0])
                self.assertEqual(mgr._loaded_gpu_layers, 0)
                mgr.unload()
                self.assertIsNone(mgr._llm)

    def test_real_gbnf_grammar_and_structured_json_retry_and_cancel(self) -> None:
        grammar = LLMManager._build_grammar(
            json_schema={
                "type": "object",
                "properties": {"scene_id": {"type": "string"}},
                "required": ["scene_id"],
            }
        )
        self.assertIsNotNone(grammar)

        responses = ["not json {{", '{"scene_id": "scene_001"}']
        idx = {"n": 0}

        class _FakeLlama:
            def __init__(self, **kwargs) -> None:
                pass

            def reset(self) -> None:
                pass

            def close(self) -> None:
                pass

            def save_state(self) -> bytes:
                return b"kv-state"

            def load_state(self, _state: bytes) -> None:
                pass

            def create_completion(self, **kwargs):
                text = responses[min(idx["n"], len(responses) - 1)]
                idx["n"] += 1
                return {"choices": [{"text": text}], "usage": {"completion_tokens": 6}}

        with tempfile.TemporaryDirectory() as tmp:
            gguf = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            _write_fake_gguf(gguf)
            mgr = LLMManager(models_dir=tmp)
            with mock.patch("llama_cpp.Llama", _FakeLlama):
                res = mgr.generate_structured_json(
                    "Build scene",
                    {"type": "object", "properties": {"scene_id": {"type": "string"}}},
                    max_retries=2,
                    prefix_key="k1",
                )
                self.assertEqual(res, {"scene_id": "scene_001"})
                self.assertEqual(idx["n"], 2)

                ev = threading.Event()
                ev.set()
                cancelled = mgr.generate_structured_json(
                    "Cancelled",
                    {"type": "object"},
                    cancel_event=ev,
                )
                self.assertIsNone(cancelled)
                mgr.unload()

    def test_settings_dialog_and_manifest_profiles(self) -> None:
        from PySide6.QtWidgets import QApplication
        from ui.settings_dialog import SettingsDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            _write_fake_gguf(Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf")
            mgr = LLMManager(models_dir=tmp)
            dlg = SettingsDialog(llm_manager=mgr)
            try:
                dlg.load_settings({"llm_model": "qwen3-1.7b-q4", "llm_gpu_layers": 16})
                out = dlg.get_settings()
                self.assertEqual(out["llm_model"], "qwen3-1.7b-q4")
                self.assertEqual(out["llm_gpu_layers"], 16)
            finally:
                dlg.close()
                dlg.deleteLater()
                app.processEvents()

        _, models_m = prereq_manager.load_manifests()
        self.assertIn("qwen3_1_7b_gguf", models_m["models"])
        self.assertIn("offline_ai", models_m["profiles"])

    def test_main_smoke_check_startup_and_string_scene_id_bg(self) -> None:
        import os
        import subprocess
        from animation.assets import AssetLibrary

        repo_root = Path(__file__).resolve().parent.parent
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        proc = subprocess.run(
            [sys.executable, str(repo_root / "main.py"), "--smoke-check"],
            cwd=str(repo_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        combined = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, msg=combined)
        self.assertIn("Application started successfully", combined)

        img = AssetLibrary.get_cached_background(
            "OUTDOOR",
            320,
            180,
            {"id": "s1_rsa_whiteboard", "bg": "#FFFFFF"},
            scene={"scene_id": "scene_002"},
        )
        self.assertEqual(img.size, (320, 180))

    def test_pull_model_4arg_progress_callback_and_manifest_sync(self) -> None:
        _, models_m = prereq_manager.load_manifests()
        for cat_id, man_id in (
            ("qwen3-1.7b-q4", "qwen3_1_7b_gguf"),
            ("qwen3-4b-q4", "qwen3_4b_gguf"),
            ("qwen2.5-0.5b-q4", "qwen2_5_0_5b_gguf"),
        ):
            cat_meta = GGUF_MODEL_CATALOG[cat_id]
            man_file = models_m["models"][man_id]["files"][0]
            self.assertEqual(cat_meta["url"], man_file["url"])
            self.assertEqual(cat_meta["sha256"], man_file["sha256"])
            self.assertEqual(cat_meta["size_bytes"], man_file["size_bytes"])

        with tempfile.TemporaryDirectory() as tmp:
            mgr = LLMManager(models_dir=tmp)
            fake_payload = b"P" * 1_050_000
            tmp_gguf = Path(tmp) / "seed.gguf"
            fake_sha = _write_fake_gguf(tmp_gguf, fake_payload)
            fake_bytes = tmp_gguf.read_bytes()
            tmp_gguf.unlink()

            seen_progress: list[tuple[str, int]] = []

            def fake_download(url, dest_path, expected_bytes=0, expected_sha256="", progress_cb=None, cancel_event=None, **_kw):
                self.assertEqual(expected_sha256, fake_sha)
                if progress_cb is not None:
                    # Must accept 4 positional args (done_b, total_b, speed, eta)
                    progress_cb(524_288, 1_048_576, 10_485_760.0, 0.1)
                dest_path.write_bytes(fake_bytes)
                return True, "Verified"

            patched = dict(GGUF_MODEL_CATALOG["qwen2.5-0.5b-q4"])
            patched["sha256"] = fake_sha
            patched["size_bytes"] = len(fake_bytes)
            with mock.patch.dict(GGUF_MODEL_CATALOG, {"qwen2.5-0.5b-q4": patched}), \
                 mock.patch.object(prereq_manager, "download_file_resumable", side_effect=fake_download):
                ok = mgr.pull_model("qwen2.5-0.5b-q4", progress_callback=lambda s, p: seen_progress.append((s, p)))
            self.assertTrue(ok)
            self.assertEqual(seen_progress[0][1], 50)
            self.assertIn("MB/s", seen_progress[0][0])

            # Error detail is surfaced via last_pull_error on failure
            with mock.patch.object(prereq_manager, "download_file_resumable", return_value=(False, "HTTP 503 test")):
                ok_fail = mgr.pull_model("qwen2.5-0.5b-q4")
            self.assertFalse(ok_fail)
            self.assertIn("HTTP 503 test", mgr.last_pull_error)


if __name__ == "__main__":
    unittest.main()

