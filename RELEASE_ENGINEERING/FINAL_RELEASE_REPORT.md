# Final Release Report — Stickman Studio v2.7.0

**Release Version:** `2.7.0`  
**Local Windows Setup Executable (Python 3.14 host):** `release/StickmanStudio-Setup-v2.7.0-x64.exe` (`114.45 MB`, SHA-256 `2714a8ef1774f1fdfe038cac0417d8142ba48735ef7ec21929d0aa3e43750f76`)  
**Published GitHub Release Asset (Clean `windows-latest` CI Python 3.12 build, Run `49601772146`):** `StickmanStudio-Setup-v2.7.0-x64.exe` (`105.39 MB` / `110,505,980` bytes, SHA-256 `28562691e098a58c5360165f4675fe09af3cfb6a9778484e88153f7678eec621`)  
**GitHub Release URL:** `https://github.com/atharv01h/Stickman-Studio/releases/tag/v2.7.0`  
**Repository:** `https://github.com/atharv01h/Stickman-Studio`

---

## 1. Deliverables Summary

| Deliverable | Path | Status |
|---|---|---|
| Native Windows GUI Application (`--onedir`) | `dist/StickmanStudio/StickmanStudio.exe` (`313.1 MB` unpacked) | Built & Verified |
| Windows Setup Installer (`Inno Setup 6`) | `release/StickmanStudio-Setup-v2.7.0-x64.exe` (`114.45 MB`) | Built & Verified |
| SHA-256 Checksum File & Release Notes | `release/SHA256SUMS.txt`, `release/RELEASE_NOTES.md` | Generated |
| Unified Path, Version & Single-Instance Guard | `src/utils/version.py`, `src/utils/app_paths.py`, `main.py` | Implemented & Tested |
| Dependency & AI Model Manifests | `manifests/dependencies.json`, `manifests/models.json` | Implemented with Pinned SHA-256 |
| Prerequisite, Hardware, Resumable & Repair Engine | `src/utils/prereq_manager.py`, `src/ui/setup_repair_dialog.py`, `src/ui/diagnostics_dialog.py` | Implemented & Tested |
| GitHub Releases Software Updater | `src/utils/updater.py`, `src/ui/update_dialog.py` | Implemented & Tested |
| Reproducible Build & Release Automation | `packaging/StickmanStudio.spec`, `installer/StickmanStudio.iss`, `scripts/*.ps1`, `.github/workflows/release.yml` | Implemented & Verified |
| Documentation | `README.md`, `CHANGELOG.md`, `INSTALLATION.md`, `TROUBLESHOOTING.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `RELEASE_ENGINEERING/*` | Completed |

---

## 2. Key Engineering Outcomes

- **Zero Terminal / Python Requirement for End Users:** Double-clicking `StickmanStudio-Setup-v2.7.0-x64.exe` installs a self-contained private Python 3.14 + Qt 6 + ONNX Runtime distribution with Desktop/Start Menu shortcuts and clean Windows Installed Apps uninstallation.
- **Arbitrary Drive & Writable Storage:** Users can install to `C:`, `D:`, `E:`, or paths with spaces/Unicode (`%LOCALAPPDATA%\Programs` per-user default without UAC elevation, or All Users when chosen) and pick a separate drive for AI models, while outputs default safely to `%USERPROFILE%\Videos\Stickman Studio` when frozen.
- **Lightweight Online-Capable Installer:** Core setup (`114.45 MB`) downloads FFmpeg 9.1 (`www.gyan.dev` primary + GitHub fallback), Kokoro-82M (`int8`/`fp16` with fast Hugging Face CDN mirrors), Neural Semantic Brain (`all-MiniLM-L6-v2` quantized), optional Piper voice, and missing VC++ Redistributable using 6-stream parallel HTTP `Range` chunks (`.chunks.json`/`.part` pause/resume), SHA-256 verification, Authenticode verification for Microsoft VC++, and reuse of existing compatible files.
- **Faster Cold Boot:** Frozen `StickmanStudio.exe --smoke-check` booted in `4,055 ms` vs `5,136 ms` for `python main.py --smoke-check` on the test host.

