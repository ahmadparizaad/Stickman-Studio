# Dependency Audit — Stickman Studio

**Audited Source:** `main.py`, `requirements.txt`, `run.bat`, `setup_windows.ps1`, `health_check.bat`, `src/**/*.py`  
**Audit Date:** 2026-12-15  

---

## 1. Python Runtime & Packages

- **Python Requirement:** Python `>= 3.11` (`main.py:check_python_version()` exits if `< 3.11`; CI uses `3.11`; build host runs `Python 3.14.7`).
- **Required Runtime Packages (`requirements.txt`):**
  1. `PySide6>=6.6.0,<7.0.0` (used modules ONLY: `QtCore`, `QtGui`, `QtWidgets`, `QtMultimedia`, `QtMultimediaWidgets`; `QtWebEngine`/`QtPdf`/`QtQuick` are NOT used and excluded from frozen build).
  2. `Pillow>=10.3.0,<13.0.0` (frame rendering, caption outlines, sprite compositing).
  3. `requests>=2.32.2,<3.0.0` (optional Ollama REST, model downloads, GitHub Releases updater).
  4. `numpy>=1.26.0,<3.0.0` (DSP audio synthesis, Kokoro voice blends/tensors, Semantic Brain cosine similarity).
  5. `tqdm>=4.65.0,<5.0.0` (progress utilities).
  6. `soundfile>=0.12.1,<1.0.0` (+ `_soundfile_data` / `cffi`) (WAV I/O).
  7. `onnxruntime>=1.17.0,<2.0.0` (runs `kokoro-v1.0.int8.onnx` / `fp16` and `all-MiniLM-L6-v2/model_quantized.onnx` CPU/CUDA inference).
  8. `tokenizers>=0.19.0,<1.0.0` (fast Rust BPE/WordPiece tokenizer for `SemanticSceneBrain`).
  9. `kokoro-onnx>=0.3.0,<1.0.0` (+ `espeakng-loader`, `phonemizer-fork`, `segments`, `csvw`, `language-tags`, `attrs`, `dlinfo`) (primary 54-voice neural TTS engine).
  10. `piper-tts>=1.2.0,<2.0.0` (+ `espeakbridge.pyd` + `espeak-ng-data`) (optional local `.onnx` voice TTS engine).
- **Optional Host Packages NOT Required & Excluded from Core Installer:**
  - `torch`, `diffusers`, `transformers`, `accelerate`: Only used optionally by `LCMImageEngine` (`SimianLuo/LCM_Dreamshaper_v7`); `main.py` checks lazily via `importlib.util.find_spec`; `AIBackgroundEngine` procedural vector AI is the default and requires zero PyTorch/Diffusers.
  - Global host packages (`faster-whisper`, `ctranslate2`, `llama_cpp_python`, `weasyprint`, `pymupdf`, `pdfplumber`, `reportlab`) are NOT imported by Stickman Studio and must be excluded from the frozen bundle.

---

## 2. External Binaries & OS Runtimes

| Component | Purpose | Required? | Source & Verification |
|---|---|---|---|
| **Microsoft Visual C++ 2015–2022 Redistributable (x64)** | Runtime DLLs (`vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140.dll`) for Qt 6, ONNX Runtime, `espeak-ng.dll`, Python C extensions | Required on clean Windows | `https://aka.ms/vs/17/release/vc_redist.x64.exe` — detected via Registry (`HKLM\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64`); Authenticode signature verified (`Microsoft Corporation`). |
| **FFmpeg & FFprobe 9.1 Essentials (Win64)** | Video encoding (`libx264` CPU / `h264_nvenc` NVIDIA GPU), audio mixing, TTS pitch shift, preview extraction, duration probing | **Required** | Primary `https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip` + fallback `https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip` (~113.9 MB, SHA-256 `B9BBBB3ACECE000CBEEC994F856649354E52C773807841E78908374B24D658FD`). |
| **Windows SAPI (`System.Speech`)** | Built-in Windows offline speech fallback (`powershell.exe -EncodedCommand`) | Built into Windows 10/11 | Zero download; always available offline. |
| **Ollama Daemon (`127.0.0.1:11434`)** | Optional open-ended script expansion | Optional (NOT required) | Studio runs 100% offline via `InbuiltAIDirector` + `SemanticSceneBrain`. |

---

## 3. AI & Neural Models Discovered

| Model ID | Purpose | Files & Sizes | License | Official Source & SHA-256 |
|---|---|---|---|---|
| **Kokoro-82M (INT8)** *(Recommended)* | 54 neural voices (EN/HI/ES/FR/IT/PT/JA/ZH) | `kokoro-v1.0.int8.onnx` (~88 MiB) + `voices-v1.0.bin` (~27 MiB) | Apache-2.0 (`kokoro-onnx` MIT) | Primary Hugging Face mirrors (`OllmOne/Kokoro-82M-v1.0-ONNX`, `fastrtc/kokoro-onnx`) + fallbacks (`xybrid-ai`, `speaches-ai`, `Arxell`, `rumbleFTW`, `github.com/thewh1teagle/kokoro-onnx`); SHA-256 `6E7421...06CB` & `BCA610...BF7D` |
| **Kokoro-82M (FP16)** *(Advanced)* | Higher-precision Kokoro acoustic weights | `kokoro-v1.0.fp16.onnx` (~169 MiB) + `voices-v1.0.bin` (~27 MiB) | Apache-2.0 | `github.com/thewh1teagle/kokoro-onnx` (`model-files-v1.0`); SHA-256 `F3A290...AC96` & `BCA610...BF7D` |
| **Neural Semantic Brain (`all-MiniLM-L6-v2` INT8)** *(Recommended)* | <15ms in-process metaphor, emotion & pose matching | `model_quantized.onnx` (22,972,370 B) + `tokenizer.json` (711,661 B) | Apache-2.0 | `huggingface.co/Xenova/all-MiniLM-L6-v2`; SHA-256 `AFDB6F...BDB1` & `DA0E79...62A0` |
| **Piper Voice (`en_US-lessac-medium`)** *(Advanced optional)* | Lightweight local Piper neural English voice | `en_US-lessac-medium.onnx` (63,201,294 B) + `.onnx.json` (4,885 B) | MIT (`rhasspy/piper-voices`) | `huggingface.co/rhasspy/piper-voices`; SHA-256 `5EFE09...019F` & `EFE19C...90A0` |

---

## 4. Assets, Subprocesses & Environment Quirks Identified

- **Bundled Fonts:** `assets/fonts/Caveat.ttf`, `assets/fonts/NotoSans.ttf` + OFL license texts.
- **Bundled Icons:** `docs/images/app_icon_256.png`, `512.png`, `1024.png`, `stickman_studio_logo.png`.
- **Legacy Path Bugs Discovered (To Fix in Code):**
  1. `config_manager.py` defaults `output_dir` relative to `__file__/../../output` (unwritable inside `Program Files`).
  2. `lcm_image_engine.py` uses relative `Path("cache") / "lcm_objects"` and `Path("cache") / "lcm_thoughts"` (depends on CWD!).
  3. Multiple modules (`cis_pipeline.py`, `timeline_manager.py`, `captions/renderer.py`, `cis_manifest_renderer.py`, `semantic_scene_brain.py`, `tts_manager.py`, `preview_player.py`, `main.py`) resolve repo root via `Path(__file__).resolve().parent...` without `sys.frozen` / `_MEIPASS` / configurable model directory support.
  4. `main.py`, `config_manager.py`, and `settings_dialog.py` still display `"1.0.0"` instead of `"2.7.0"`.

