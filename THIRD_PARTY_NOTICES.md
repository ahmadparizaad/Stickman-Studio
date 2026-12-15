# Third-Party Notices — Stickman Studio

Stickman Studio is licensed under the **MIT License** (see `LICENSE`, Copyright (c) 2026 Atharv Hatwar).
This distribution interacts with or includes the following third-party open-source components and models, whose respective licenses apply:

---

## 1. Core Python Libraries (Bundled in Application Runtime)

- **PySide6 / Qt 6** — LGPL-3.0 / GPL-3.0 (Qt Company Ltd.)
- **Pillow (PIL)** — HPND License
- **NumPy** — BSD-3-Clause License
- **Requests / urllib3 / certifi / idna / charset-normalizer** — Apache-2.0 / MIT / MPL-2.0
- **ONNX Runtime** (`onnxruntime`) — MIT License (Microsoft Corporation)
- **Hugging Face Tokenizers** (`tokenizers`) — Apache-2.0 License
- **SoundFile** (`soundfile`) — BSD-3-Clause License (libsndfile under LGPL-2.1)
- **Kokoro-ONNX** (`kokoro-onnx`) — MIT License
- **eSpeak NG Loader & eSpeak NG** (`espeakng-loader`) — GPL-3.0-or-later / MIT wrapper
- **Piper TTS** (`piper-tts`) — MIT License
- **tqdm** — MPL-2.0 / MIT License

## 2. Bundled Fonts (`assets/fonts/`)

- **Caveat** (`Caveat.ttf`) — SIL Open Font License 1.1 (`assets/fonts/OFL-Caveat.txt`)
- **Noto Sans** (`NotoSans.ttf`) — SIL Open Font License 1.1 (`assets/fonts/OFL-NotoSans.txt`)

## 3. External Prerequisites & AI Models (Downloaded Separately on Demand)

- **FFmpeg & FFprobe 9.1 Essentials** (`GyanD/codexffmpeg`) — **GPL-3.0-or-later** (`https://github.com/GyanD/codexffmpeg/releases/tag/9.1`). Downloaded separately as an external standalone tool and executed as a subprocess.
- **Microsoft Visual C++ Redistributable (x64)** — Microsoft Software License Terms. Downloaded from Microsoft (`https://aka.ms/vs/17/release/vc_redist.x64.exe`) only if missing.
- **Kokoro-82M Neural Voice Model** (`kokoro-v1.0.int8.onnx` / `kokoro-v1.0.fp16.onnx` + `voices-v1.0.bin`) — **Apache-2.0 License** (`https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0`).
- **all-MiniLM-L6-v2 Quantized ONNX** (`Xenova/all-MiniLM-L6-v2`) — **Apache-2.0 License** (`https://huggingface.co/Xenova/all-MiniLM-L6-v2`).
- **Piper Voices** (`en_US-lessac-medium`, optional) — **MIT License** (`https://huggingface.co/rhasspy/piper-voices`).

