# Release Engineering Implementation Plan — Stickman Studio

**Target Project:** `d:\Stickman\Stickman-Studio-main`  
**Target Release:** `Stickman Studio v2.7.0` (`StickmanStudio-Setup-v2.7.0-x64.exe`)  
**Publisher:** Atharv Hatwar  
**License:** MIT License  

---

## Milestones

1. **Workspace & Prerequisite Audit** (`DEPENDENCY_AUDIT.md`)
   - Audit `main.py`, `run.bat`, `setup_windows.ps1`, `health_check.bat`, `requirements.txt`, `src/`, `tests/`, `.github/`.
   - Pin exact runtime Python packages (`requirements-lock.txt`), external binaries (`FFmpeg 9.1`), VC++ Redistributable (`vc_redist.x64.exe`), and verified AI models (`Kokoro-82M`, `all-MiniLM-L6-v2`, optional `Piper`).
2. **Core Application Path & Packaging Readiness**
   - Add `src/utils/version.py` (single source of truth `2.7.0`) and `src/utils/app_paths.py` (frozen `--onedir` + source path resolution, custom model storage dir, writable `%LOCALAPPDATA%` & `Videos\Stickman Studio` outputs, CWD independence, space/Unicode path support).
   - Update `main.py`, `config_manager.py`, `semantic_scene_brain.py`, `lcm_image_engine.py`, `tts_manager.py`, `captions/renderer.py`, `cis_manifest_renderer.py`, `cis_pipeline.py`, `cis_scene_illustrator.py`, `timeline_manager.py`, `preview_player.py`, `settings_dialog.py`, `main_window.py` to use unified path/version helpers.
   - Add native single-instance lock (`QLocalServer`), `--diagnostic` mode, `--repair` mode, `--setup-sync` mode, first-launch verification wizard, and safe subprocess shutdown.
3. **Manifests, Hardware Detection, Prerequisite Manager & GitHub Updater**
   - Create `manifests/dependencies.json` and `manifests/models.json` with pinned HTTPS URLs, exact byte sizes, and verified SHA-256 checksums.
   - Create `src/utils/prereq_manager.py` (hardware detection, compatibility & reuse checks, HTTP `Range` resumable `.part` downloads, speed/ETA, pause/resume, retry, SHA-256 + Authenticode checks, safe zip extraction, selective repair).
   - Create `src/ui/setup_repair_dialog.py` (First-Launch, Installer Setup-Sync, and Dependency Repair & Recovery UI) and `src/ui/diagnostics_dialog.py`.
   - Create `src/utils/updater.py` and `src/ui/update_dialog.py` (GitHub Releases semantic version check, SHA-256 verified update download, safe handoff preserving user data & models).
4. **Native Windows EXE Packaging (`PyInstaller --onedir`)**
   - Generate multi-resolution `assets/icons/stickman_studio.ico` and installer branding BMPs from `docs/images/app_icon_*.png` and `banner.png`.
   - Create `packaging/version_info.txt` and `packaging/StickmanStudio.spec` excluding unused heavy packages (`torch`, `diffusers`, `QtWebEngine*`, `QtPdf*`, etc.).
   - Create reproducible `scripts/build_app.ps1` and smoke-test built `dist/StickmanStudio/StickmanStudio.exe` (`--smoke-check`, `--diagnostic`, `--version`, clean `PATH` without global Python/FFmpeg).
5. **Professional Windows Installer (`Inno Setup 6`)**
   - Create `installer/StickmanStudio.iss` generating `release/StickmanStudio-Setup-v2.7.0-x64.exe` with custom Hardware Detection & Profile/Model Storage pages, arbitrary drive (`C:`, `D:`, `E:`) support, non-admin per-user or optional admin install, desktop/Start Menu shortcuts, Windows Installed Apps registration, and intelligent uninstaller (preserving settings/models if requested).
6. **Documentation, GitHub Actions & Release Publishing**
   - Create/update `README.md`, `CHANGELOG.md`, `THIRD_PARTY_NOTICES.md`, `INSTALLATION.md`, `TROUBLESHOOTING.md`, `SECURITY.md`, `.gitignore`.
   - Create `.github/workflows/release.yml` and `scripts/build_installer.ps1`, `scripts/release.ps1`.
   - Run comprehensive clean-environment, edge-case, repair, upgrade, and uninstall tests; record actual results in `TESTING_REPORT.md`.
   - Tag and publish GitHub Release (if publishing access works; otherwise provide exact commands and local release artifacts).

