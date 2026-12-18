"""
llm_manager.py - Embedded Native llama.cpp GGUF Runtime (Zero External Servers).
==================================================================================
Runs quantized GGUF language models strictly in-process using llama-cpp-python:
  - Zero Ollama / LM Studio / localhost HTTP server dependency
  - Automatic GPU offload detection & dynamic n_gpu_layers allocation (4 GB VRAM safe)
  - Clean CPU fallback + Ryzen 5 physical-core thread sizing
  - Memory-mapped model loading (use_mmap=True) & explicit VRAM/RAM unloading
  - GBNF grammar-constrained structured JSON decoding & bounded repair retries
  - Streaming inference, threading.Event cancellation, and KV prefix reuse
  - GGUF magic header & SHA-256 integrity verification

Created by Atharv Hatwar.
"""

from __future__ import annotations

import gc
import importlib.util
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from utils.app_paths import get_llm_dir, get_llm_search_dirs
from utils.security_utils import compute_sha256, verify_downloaded_file
from utils.system_info import get_available_ram_mb, get_nvidia_free_vram_mb, get_nvidia_vram_mb

logger = logging.getLogger(__name__)

# Curated Apache-2.0 / MIT quantized GGUF catalog sized for 8 GB RAM / 4 GB VRAM
GGUF_MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "qwen3-1.7b-q4": {
        "id": "qwen3-1.7b-q4",
        "name": "Qwen3 1.7B Instruct (Q4_K_M GGUF)",
        "filename": "Qwen3-1.7B-Q4_K_M.gguf",
        "size_est": "~1.03 GB",
        "size_bytes": 1107409472,
        "sha256": "B139949C5BD74937AD8ED8C8CF3D9FFB1E99C866C823204DC42C0D91FA181897",
        "min_ram_mb": 2200,
        "vram_est_mb": 1450,
        "license": "Apache-2.0",
        "url": "https://huggingface.co/unsloth/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf",
        "description": "Recommended default for 4 GB VRAM / 8 GB RAM (fast + reliable JSON)",
    },
    "qwen3-4b-q4": {
        "id": "qwen3-4b-q4",
        "name": "Qwen3 4B Instruct (Q4_K_M GGUF)",
        "filename": "Qwen3-4B-Q4_K_M.gguf",
        "size_est": "~2.33 GB",
        "size_bytes": 2497280256,
        "sha256": "7485FE6F11AF29433BC51CAB58009521F205840F5B4AE3A32FA7F92E8534FDF5",
        "min_ram_mb": 3800,
        "vram_est_mb": 2950,
        "license": "Apache-2.0",
        "url": "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf",
        "description": "Higher-reasoning GGUF for rich multi-character scripts & Copilot edits",
    },
    "qwen2.5-0.5b-q4": {
        "id": "qwen2.5-0.5b-q4",
        "name": "Qwen2.5 0.5B Instruct (Q4_K_M GGUF)",
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "size_est": "~469 MB",
        "size_bytes": 491400032,
        "sha256": "74A4DA8C9FDBCD15BD1F6D01D621410D31C6FC00986F5EB687824E7B93D7A9DB",
        "min_ram_mb": 1200,
        "vram_est_mb": 700,
        "license": "Apache-2.0",
        "url": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "description": "Ultra-light fallback for low-RAM or CPU-only laptops",
    },
}

RECOMMENDED_MODELS: dict[str, str] = {
    "ultra_fast": "qwen2.5-0.5b-q4",
    "fast": "qwen3-1.7b-q4",
    "balanced": "qwen3-1.7b-q4",
    "quality": "qwen3-4b-q4",
}

MODEL_SIZE_ESTIMATES: dict[str, str] = {
    k: str(v["size_est"]) for k, v in GGUF_MODEL_CATALOG.items()
}

_GGUF_MAGIC = b"GGUF"


def verify_gguf_file(file_path: str | Path, expected_sha256: str = "") -> tuple[bool, str]:
    """Validate GGUF binary magic bytes, minimum file size, and optional SHA-256."""
    p = Path(file_path)
    if not p.is_file():
        return False, "Model file does not exist"
    size = p.stat().st_size
    if size < 1_048_576:
        return False, f"File too small to be a valid GGUF model ({size} bytes)"
    try:
        with open(p, "rb") as fh:
            header = fh.read(4)
        if header != _GGUF_MAGIC:
            return False, f"Invalid GGUF header ({header!r})"
    except OSError as exc:
        return False, f"Could not inspect model header: {exc}"
    if expected_sha256:
        ok, msg = verify_downloaded_file(p, expected_sha256=expected_sha256, min_bytes=1_048_576)
        if not ok:
            return False, msg
    return True, "ok"


class LLMManager:
    """
    Embedded native inference engine powered by llama.cpp (llama-cpp-python) and GGUF models.
    Operates strictly offline in-process with zero external AI server dependencies.
    """

    def __init__(
        self,
        models_dir: Optional[str | Path] = None,
        base_url: Optional[str] = None,  # deprecated legacy arg ignored safely
    ) -> None:
        if isinstance(models_dir, str) and models_dir.strip().lower().startswith(("http://", "https://")):
            models_dir = None
        self.models_dir: Path = Path(models_dir) if models_dir else get_llm_dir()
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.default_model: Optional[str] = None
        self.default_temperature: float = 0.45
        self.context_window: int = 2048
        self.gpu_layers_pref: int = -1  # -1 = auto, 0 = force CPU, >0 = explicit layers
        self.use_mmap: bool = True

        self._llm: Any = None
        self._loaded_path: Optional[Path] = None
        self._loaded_gpu_layers: int = 0
        self._loaded_ctx: int = 0
        self._last_used_model: Optional[str] = None
        self._last_benchmark: dict[str, Any] = {}
        self.last_pull_error: str = ""
        self._prefix_cache_key: Optional[str] = None
        self._prefix_state: Any = None
        self._lock = threading.RLock()

    @staticmethod
    def is_runtime_installed() -> bool:
        """Return True when llama_cpp native bindings are importable."""
        return importlib.util.find_spec("llama_cpp") is not None

    @staticmethod
    def supports_gpu_offload() -> bool:
        """Return True if installed llama.cpp wheel was compiled with GPU offload."""
        try:
            import llama_cpp
            fn = getattr(llama_cpp, "llama_supports_gpu_offload", None)
            return bool(fn()) if callable(fn) else False
        except Exception:
            return False

    def check_vram_available(self) -> int:
        """Return free NVIDIA VRAM in MB (0 on CPU-only machines)."""
        return int(get_nvidia_free_vram_mb())

    def check_ram_available(self) -> int:
        """Return available system RAM in MB."""
        avail = get_available_ram_mb()
        return int(avail) if avail > 0 else 4096

    @staticmethod
    def compute_optimal_threads() -> int:
        """Select physical-core friendly CPU thread count (ideal for Ryzen 5 4600H)."""
        logical = os.cpu_count() or 4
        return max(2, min(6, max(2, logical // 2)))

    def compute_optimal_gpu_layers(self, model_path: Optional[Path] = None) -> int:
        """Dynamically choose GGUF layers offloaded to VRAM without exceeding 4 GB budget."""
        if self.gpu_layers_pref == 0:
            return 0
        if not self.supports_gpu_offload():
            return 0
        total_vram = int(get_nvidia_vram_mb())
        free_vram = int(get_nvidia_free_vram_mb())
        if total_vram <= 0 or free_vram < 700:
            return 0
        if self.gpu_layers_pref > 0:
            return int(self.gpu_layers_pref)
        file_mb = int(model_path.stat().st_size // (1024 * 1024)) if model_path and model_path.is_file() else 1200
        usable_mb = max(0, free_vram - 450)
        if usable_mb >= int(file_mb * 1.25):
            return -1
        ratio = max(0.0, min(0.9, usable_mb / max(512.0, float(file_mb * 1.3))))
        return max(0, int(round(ratio * 28)))

    def get_model_run_location(self) -> str:
        """Report actual compute backend of loaded or available model."""
        if self._llm is not None:
            if self._loaded_gpu_layers == -1:
                return "GPU (llama.cpp)"
            if self._loaded_gpu_layers > 0:
                return f"Mixed GPU+CPU ({self._loaded_gpu_layers} layers)"
            return "CPU (llama.cpp mmap)"
        return "GPU Ready" if self.supports_gpu_offload() else "CPU (llama.cpp)"

    def _search_dirs(self) -> list[Path]:
        dirs = [self.models_dir] + get_llm_search_dirs(self.models_dir.parent)
        unique: list[Path] = []
        seen: set[str] = set()
        for d in dirs:
            k = os.path.normcase(os.path.abspath(str(d)))
            if k not in seen:
                seen.add(k)
                unique.append(d)
        return unique

    def get_installed_models(self) -> list[dict[str, Any]]:
        """Discover validated *.gguf models across app/user storage directories."""
        found: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        catalog_by_fname = {v["filename"].lower(): (cid, v) for cid, v in GGUF_MODEL_CATALOG.items()}

        for folder in self._search_dirs():
            if not folder.is_dir():
                continue
            for cand in sorted(folder.glob("*.gguf")):
                key = os.path.normcase(os.path.abspath(str(cand)))
                if key in seen_paths:
                    continue
                ok, _ = verify_gguf_file(cand)
                if not ok:
                    continue
                seen_paths.add(key)
                cid_meta = catalog_by_fname.get(cand.name.lower())
                size_bytes = cand.stat().st_size
                found.append({
                    "id": cid_meta[0] if cid_meta else cand.stem,
                    "name": cid_meta[1]["name"] if cid_meta else cand.stem,
                    "filename": cand.name,
                    "path": str(cand),
                    "size": size_bytes,
                    "size_mb": round(size_bytes / (1024 * 1024), 1),
                    "license": cid_meta[1]["license"] if cid_meta else "Local GGUF",
                })
        return found

    def resolve_model_path(self, model_id_or_path: Optional[str] = None) -> Optional[Path]:
        """Resolve a catalog ID, filename, or explicit filesystem path to a valid .gguf file."""
        target = (model_id_or_path or self.default_model or "").strip()
        if target and Path(target).is_file():
            ok, _ = verify_gguf_file(target)
            return Path(target) if ok else None

        installed = self.get_installed_models()
        if not installed:
            return None
        if not target or target == "auto":
            pref_order = ("qwen3-1.7b-q4", "qwen3-4b-q4", "qwen2.5-0.5b-q4")
            for pid in pref_order:
                for m in installed:
                    if m["id"] == pid:
                        return Path(m["path"])
            return Path(installed[0]["path"])

        t_low = target.lower()
        for m in installed:
            if t_low in (m["id"].lower(), m["filename"].lower(), Path(m["path"]).stem.lower()):
                return Path(m["path"])
        return None

    def is_model_downloaded(self, model_name: str) -> bool:
        return self.resolve_model_path(model_name) is not None

    def get_model_size_estimate(self, model_name: str) -> str:
        if model_name in MODEL_SIZE_ESTIMATES:
            return MODEL_SIZE_ESTIMATES[model_name]
        meta = GGUF_MODEL_CATALOG.get(model_name)
        return str(meta["size_est"]) if meta else "Custom GGUF"

    def get_recommended_model(self) -> str:
        """Select optimal GGUF model based on installed weights, RAM, and GTX 1650 VRAM."""
        installed = self.get_installed_models()
        installed_ids = {m["id"] for m in installed}
        for cid in ("qwen3-1.7b-q4", "qwen2.5-0.5b-q4", "qwen3-4b-q4"):
            if cid in installed_ids:
                return cid
        if installed:
            return installed[0]["id"]
        avail_ram = self.check_ram_available()
        vram_mb = self.check_vram_available()
        if avail_ram < 2200:
            return RECOMMENDED_MODELS["ultra_fast"]
        if avail_ram >= 4800 and vram_mb >= 3200:
            return RECOMMENDED_MODELS["quality"]
        return RECOMMENDED_MODELS["balanced"]

    def is_available(self) -> bool:
        """True only when embedded llama_cpp runtime AND at least one valid GGUF model exist locally."""
        if self._llm is not None:
            return True
        return self.is_runtime_installed() and bool(self.resolve_model_path(self.default_model))

    def check_ollama_running(self, force_refresh: bool = False) -> bool:
        """Deprecated compatibility shim — returns embedded GGUF readiness cleanly (zero HTTP/Ollama)."""
        return self.is_available()

    def load_model(
        self,
        model: Optional[str] = None,
        n_ctx: Optional[int] = None,
        n_gpu_layers: Optional[int] = None,
    ) -> bool:
        """Load GGUF model in-process via memory-mapped llama.cpp with CPU fallback."""
        if not self.is_runtime_installed():
            logger.warning("llama_cpp runtime is not available in this Python environment.")
            return False

        model_path = self.resolve_model_path(model)
        if model_path is None:
            logger.debug("No verified local GGUF model found for '%s'.", model or "auto")
            return False

        req_ctx = max(512, min(8192, int(n_ctx or self.context_window or 2048)))
        with self._lock:
            if (
                self._llm is not None
                and self._loaded_path == model_path
                and self._loaded_ctx >= req_ctx
            ):
                return True

            self.unload()
            import llama_cpp

            eff_layers = (
                int(n_gpu_layers)
                if n_gpu_layers is not None
                else self.compute_optimal_gpu_layers(model_path)
            )
            threads = self.compute_optimal_threads()

            for attempt_layers in ([eff_layers, 0] if eff_layers != 0 else [0]):
                try:
                    t0 = time.perf_counter()
                    self._llm = llama_cpp.Llama(
                        model_path=str(model_path),
                        n_ctx=req_ctx,
                        n_batch=256,
                        n_threads=threads,
                        n_threads_batch=threads,
                        n_gpu_layers=attempt_layers,
                        use_mmap=self.use_mmap,
                        use_mlock=False,
                        verbose=False,
                    )
                    self._loaded_path = model_path
                    self._loaded_ctx = req_ctx
                    self._loaded_gpu_layers = attempt_layers
                    self._last_used_model = model_path.stem
                    dt_ms = int((time.perf_counter() - t0) * 1000)
                    logger.info(
                        "Loaded embedded GGUF '%s' (%d ms, ctx=%d, gpu_layers=%d, mmap=%s)",
                        model_path.name, dt_ms, req_ctx, attempt_layers, self.use_mmap,
                    )
                    return True
                except Exception as exc:
                    logger.warning(
                        "Failed loading GGUF '%s' with gpu_layers=%d: %s",
                        model_path.name, attempt_layers, exc,
                    )
                    self._llm = None
            return False

    def unload_model(self, _model_name: str = "") -> None:
        self.unload()

    def unload(self) -> None:
        """Free loaded GGUF weights, KV prefix states, and VRAM/RAM safely."""
        with self._lock:
            self._prefix_state = None
            self._prefix_cache_key = None
            if self._llm is not None:
                try:
                    close_fn = getattr(self._llm, "close", None)
                    if callable(close_fn):
                        close_fn()
                except Exception:
                    pass
                self._llm = None
            self._loaded_path = None
            self._loaded_ctx = 0
            self._loaded_gpu_layers = 0
            gc.collect()

    @staticmethod
    def _build_grammar(
        json_schema: Optional[dict[str, Any]] = None,
        gbnf_grammar: Optional[str] = None,
    ) -> Any:
        try:
            import llama_cpp
            if gbnf_grammar:
                return llama_cpp.LlamaGrammar.from_string(gbnf_grammar, verbose=False)
            if json_schema is not None:
                schema_str = json.dumps(json_schema) if isinstance(json_schema, dict) else str(json_schema)
                return llama_cpp.LlamaGrammar.from_json_schema(schema_str, verbose=False)
        except Exception as exc:
            logger.debug("LlamaGrammar construction skipped: %s", exc)
        return None

    def _build_stopping_criteria(self, cancel_event: Optional[threading.Event]) -> Any:
        if cancel_event is None:
            return None
        try:
            import llama_cpp
            def _should_stop(_input_ids, _logits) -> bool:
                return bool(cancel_event.is_set())
            return llama_cpp.StoppingCriteriaList([_should_stop])
        except Exception:
            return None

    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        max_tokens: int = 1024,
        temperature: Optional[float] = None,
        num_ctx: Optional[int] = None,
        json_schema: Optional[dict[str, Any]] = None,
        gbnf_grammar: Optional[str] = None,
        cancel_event: Optional[threading.Event] = None,
        prefix_key: Optional[str] = None,
    ) -> str:
        """
        Run local embedded llama.cpp inference with optional GBNF JSON grammar & cancellation.
        Returns empty string cleanly when no GGUF model is loaded or on error/cancellation.
        """
        if cancel_event is not None and cancel_event.is_set():
            return ""
        if not self.load_model(model=model, n_ctx=num_ctx):
            return ""

        eff_temp = max(0.0, min(1.5, float(self.default_temperature if temperature is None else temperature)))
        grammar = self._build_grammar(json_schema=json_schema, gbnf_grammar=gbnf_grammar)
        stop_crit = self._build_stopping_criteria(cancel_event)

        with self._lock:
            try:
                if prefix_key and prefix_key == self._prefix_cache_key and self._prefix_state is not None:
                    try:
                        self._llm.load_state(self._prefix_state)
                    except Exception:
                        pass
                kwargs: dict[str, Any] = {
                    "prompt": prompt,
                    "max_tokens": max(32, int(max_tokens)),
                    "temperature": eff_temp,
                    "top_p": 0.92,
                    "repeat_penalty": 1.08,
                    "echo": False,
                    "stream": False,
                }
                if grammar is not None:
                    kwargs["grammar"] = grammar
                if stop_crit is not None:
                    kwargs["stopping_criteria"] = stop_crit

                res = self._llm.create_completion(**kwargs)
                if cancel_event is not None and cancel_event.is_set():
                    return ""
                choices = (res or {}).get("choices") or []
                text = str(choices[0].get("text", "") if choices else "").strip()

                if prefix_key and text:
                    try:
                        self._prefix_state = self._llm.save_state()
                        self._prefix_cache_key = prefix_key
                    except Exception:
                        pass
                return text
            except Exception as exc:
                logger.warning("Embedded LLM generate() error: %s", exc)
                try:
                    if hasattr(self._llm, "reset"):
                        self._llm.reset()
                except Exception:
                    pass
                return ""

    def generate_structured_json(
        self,
        prompt: str,
        json_schema: dict[str, Any],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        max_retries: int = 2,
        cancel_event: Optional[threading.Event] = None,
        prefix_key: Optional[str] = None,
    ) -> Optional[Any]:
        """Generate GBNF-constrained JSON with bounded JSON repair + retry recovery."""
        from engine.json_repair import parse_scene_json

        cur_prompt = prompt
        for attempt in range(max(1, int(max_retries) + 1)):
            if cancel_event is not None and cancel_event.is_set():
                return None
            raw = self.generate(
                cur_prompt,
                max_tokens=max_tokens,
                temperature=temperature if attempt == 0 else 0.05,
                json_schema=json_schema,
                cancel_event=cancel_event,
                prefix_key=prefix_key if attempt == 0 else None,
            )
            if not raw:
                break
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
                m = re.search(r"(\{.*\}|\[.*\])", cleaned, re.S)
                if m:
                    try:
                        return json.loads(m.group(1))
                    except json.JSONDecodeError:
                        pass
                repaired = parse_scene_json(cleaned)
                if repaired:
                    return repaired
                cur_prompt = (
                    "Fix and output ONLY valid JSON conforming strictly to the requested schema.\n"
                    f"Broken output:\n{raw[:800]}"
                )
        return None

    def generate_stream(
        self,
        prompt: str,
        model: Optional[str] = None,
        callback: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        max_tokens: int = 1024,
    ) -> Iterator[str]:
        """Stream tokens incrementally from in-process llama.cpp with cancellation support."""
        if cancel_event is not None and cancel_event.is_set():
            return
        if not self.load_model(model=model):
            return

        with self._lock:
            try:
                stream = self._llm.create_completion(
                    prompt=prompt,
                    max_tokens=max(32, int(max_tokens)),
                    temperature=self.default_temperature,
                    stream=True,
                )
                for chunk in stream:
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    choices = (chunk or {}).get("choices") or []
                    token = str(choices[0].get("text", "") if choices else "")
                    if token:
                        if callback is not None:
                            try:
                                callback(token)
                            except Exception:
                                pass
                        yield token
            except Exception as exc:
                logger.warning("Embedded generate_stream() error: %s", exc)

    def benchmark_model(self, model_name: Optional[str] = None) -> dict[str, Any]:
        """Benchmark actual local GGUF load latency, tokens/s, JSON fidelity, and compute mode."""
        target = model_name or self.default_model or self.get_recommended_model()
        result: dict[str, Any] = {
            "model": target,
            "ok": False,
            "startup_ms": 0,
            "total_ms": 0,
            "tokens_per_sec": 0.0,
            "json_valid": False,
            "run_location": "Not loaded",
        }
        m_path = self.resolve_model_path(target)
        if m_path is None:
            result["error"] = "No verified local GGUF model found."
            return result

        t_load = time.perf_counter()
        self.unload()
        if not self.load_model(str(m_path)):
            result["error"] = "Model failed to load."
            return result
        startup_ms = int((time.perf_counter() - t_load) * 1000)

        t_gen = time.perf_counter()
        schema = {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}, "scene": {"type": "string"}},
            "required": ["ok", "scene"],
        }
        out = self.generate_structured_json(
            'Output JSON {"ok": true, "scene": "workshop"}:',
            schema,
            max_tokens=48,
            temperature=0.0,
        )
        gen_sec = max(0.001, time.perf_counter() - t_gen)
        est_tokens = max(8, len(json.dumps(out)) // 4) if out else 8
        result.update({
            "ok": True,
            "model": m_path.name,
            "startup_ms": startup_ms,
            "total_ms": int((time.perf_counter() - t_load) * 1000),
            "tokens_per_sec": round(est_tokens / gen_sec, 1),
            "json_valid": isinstance(out, dict) and bool(out.get("ok")),
            "run_location": self.get_model_run_location(),
            "sha256_prefix": compute_sha256(m_path)[:12],
        })
        self._last_benchmark = result
        return result

    def pull_model(
        self,
        model_id: str,
        progress_callback: Optional[Callable[[str, int], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> bool:
        """Explicit user-confirmed GGUF download using resumable multi-stream verify_gguf_file."""
        self.last_pull_error = ""
        meta = GGUF_MODEL_CATALOG.get(model_id)
        if not meta:
            self.last_pull_error = f"Unknown GGUF model id: {model_id}"
            logger.error("%s", self.last_pull_error)
            return False

        self.models_dir.mkdir(parents=True, exist_ok=True)
        dest = self.models_dir / str(meta["filename"])
        from utils.prereq_manager import download_file_resumable

        def _pcb(done_b: int, tot_b: int, spd: float = 0.0, _eta: float = 0.0) -> None:
            if not progress_callback:
                return
            pct = int(done_b * 100 / tot_b) if tot_b > 0 else -1
            done_mb = done_b / (1024 * 1024)
            tot_mb = tot_b / (1024 * 1024) if tot_b > 0 else 0.0
            spd_mb = spd / (1024 * 1024)
            if tot_mb > 0:
                msg = f"Downloading {meta['filename']}: {done_mb:.0f}/{tot_mb:.0f} MB ({spd_mb:.1f} MB/s)"
            else:
                msg = f"Downloading {meta['filename']}: {done_mb:.0f} MB"
            progress_callback(msg, pct)

        ok, msg = download_file_resumable(
            url=str(meta["url"]),
            dest_path=dest,
            expected_bytes=int(meta.get("size_bytes", 0) or 0),
            expected_sha256=str(meta.get("sha256", "")),
            progress_cb=_pcb,
            cancel_event=cancel_event,
        )
        if not ok:
            self.last_pull_error = str(msg or "Download failed")
            logger.error("GGUF download failed (%s): %s", model_id, self.last_pull_error)
            return False
        g_ok, g_msg = verify_gguf_file(dest, expected_sha256=str(meta.get("sha256", "")))
        if not g_ok:
            self.last_pull_error = str(g_msg or "Downloaded GGUF validation failed")
            logger.error("Downloaded GGUF invalid (%s): %s", dest, self.last_pull_error)
            dest.unlink(missing_ok=True)
            return False
        return True
