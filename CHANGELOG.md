# Changelog — Stickman Studio

All notable changes to Stickman Studio are documented in this file.

## [2.7.0] — 2026-12-15

### Added (Windows Desktop Distribution, Installer & Maintenance Suite)
- **Native Windows Executable (`StickmanStudio.exe`)**: Packaged via PyInstaller `--onedir` with embedded multi-size icon, Windows `VSVersionInfo` metadata, single-instance activation guard (`QLocalServer`), and console-free GUI launch.
- **Professional Windows Installer (`StickmanStudio-Setup-v2.7.0-x64.exe`)**: Inno Setup 6 online-capable installer with hardware detection, arbitrary drive selection (`C:`, `D:`, `E:`), non-admin per-user or all-users install, Desktop & Start Menu shortcuts (including Diagnostic Mode and Dependency Repair), and clean Windows Settings uninstaller with optional settings/model preservation.
- **Intelligent Prerequisite & Resumable Model Downloader (`src/utils/prereq_manager.py`, `src/ui/setup_repair_dialog.py`)**: Detects and reuses existing VC++ Redistributable x64, FFmpeg/FFprobe, Kokoro-82M INT8/FP16, and Neural Semantic Brain (`all-MiniLM-L6-v2` INT8); supports multi-mirror fallback (Hugging Face CDN & `www.gyan.dev` primary mirrors), 6-stream parallel HTTP `Range` `.part`/`.chunks.json` pause/resume, download speed/ETA, retries, SHA-256 verification, and Authenticode verification for VC++ Redistributable.
- **First-Launch Experience, System Diagnostics & Selective Repair (`src/ui/diagnostics_dialog.py`)**: Automatic first-launch hardware profiling, `--diagnostic` mode, and selective integrity repair without overwriting user settings or intact models.
- **GitHub Releases Software Updater (`src/utils/updater.py`, `src/ui/update_dialog.py`)**: Semantic version check against GitHub Releases with release-notes preview, mandatory SHA-256 verification before launching update setup, and full preservation of user data and downloaded AI models.
- **Release Automation & Manifests**: Added `manifests/dependencies.json`, `manifests/models.json`, `requirements-lock.txt`, `scripts/build_app.ps1`, `scripts/build_installer.ps1`, `scripts/release.ps1`, and `.github/workflows/release.yml`.
- **Documentation**: Added `INSTALLATION.md`, `TROUBLESHOOTING.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `CHANGELOG.md`, and `RELEASE_ENGINEERING/`.

### Core Engine & Creator Tools (v2.7)
- Pure-Python animated multi-sprite compositor (`src/engine/cis_manifest_renderer.py`) with zero Node.js dependency.
- Interactive pre-render Storyboard Editor (`src/ui/storyboard_dialog.py`), Creator Brand Kit (`src/ui/brand_kit_dialog.py`), and non-blocking Batch Render Queue (`--batch`).
- RMS speech-envelope lip-sync, companion `.srt`/`.vtt` export, and preview Safe-Zone HUD.
- SHA-256 download integrity checks (`src/utils/security_utils.py`), atomic config persistence in `%LOCALAPPDATA%\OfflineStickmanStudio\`, and 7-day temp cache pruning.

