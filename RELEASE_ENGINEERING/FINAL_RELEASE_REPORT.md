# Final Release Report — Stickman Studio v2.7.0

**Release Version:** `2.7.0`  
**Windows Setup Executable:** `release/StickmanStudio-Setup-v2.7.0-x64.exe` (`114.44 MB`)  
**SHA-256 Checksum (`release/SHA256SUMS.txt`):** `31cc7ba2ec2b966724e7d83f577c0b2a1fe1d391b1ecddbbfb311672d4d1046a`  
**Repository:** `https://github.com/atharv01h/Stickman-Studio`

---

## 1. Deliverables Summary

| Deliverable | Path | Status |
|---|---|---|
| Native Windows GUI Application (`--onedir`) | `dist/StickmanStudio/StickmanStudio.exe` (`313.1 MB` unpacked) | Built & Verified |
| Windows Setup Installer (`Inno Setup 6`) | `release/StickmanStudio-Setup-v2.7.0-x64.exe` (`114.44 MB`) | Built & Verified |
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
- **Lightweight Online-Capable Installer:** Core setup (`114.44 MB`) downloads FFmpeg 9.1, Kokoro-82M (`int8`/`fp16`), Neural Semantic Brain (`all-MiniLM-L6-v2` quantized), optional Piper voice, and missing VC++ Redistributable on demand with pause/resume, HTTP `Range` `.part` recovery, SHA-256 verification, Authenticode verification for Microsoft VC++, and reuse of existing compatible files.
- **Faster Cold Boot:** Frozen `StickmanStudio.exe --smoke-check` booted in `4,055 ms` vs `5,136 ms` for `python main.py --smoke-check` on the test host.
