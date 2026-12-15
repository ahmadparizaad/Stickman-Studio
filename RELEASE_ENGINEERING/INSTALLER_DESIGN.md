# Windows Installer Design — Stickman Studio (`Inno Setup 6`)

**Output Installer Filename:** `StickmanStudio-Setup-v2.7.0-x64.exe`  
**Compiler:** Inno Setup 6 (`ISCC.exe` 6.7.3)  
**Install Scope:** `PrivilegesRequired=lowest` with `PrivilegesRequiredOverridesAllowed=dialog` (per-user non-admin default, or All Users with UAC if chosen; installs on ANY drive `C:`, `D:`, `E:`).

---

## 1. Wizard Flow

1. **Welcome Page:** Branded Stickman Studio wizard banner (`banner.png` / logo BMP) and overview.
2. **License Agreement:** Displays `LICENSE` (MIT License, Copyright (c) 2026 Atharv Hatwar).
3. **Hardware & Prerequisite Detection Page (Custom):**
   - Queries Windows version, architecture (`x64`), RAM (`GlobalMemoryStatusEx`), GPU (`nvidia-smi` / `Win32_VideoController`), VC++ 2015–2022 Redistributable x64 registry presence, existing FFmpeg, and existing verified Kokoro / Neural Brain models.
   - Recommends the best compatible profile for the detected hardware.
4. **Installation Directory Page:** User selects ANY target directory/drive (Spaces & Unicode supported).
5. **Model Storage & Profile Selection Page (Custom):**
   - **Profiles:**
     - *Lightweight* (~114 MB download): App + FFmpeg 9.1 + Windows SAPI voices (low RAM / minimal disk).
     - *Recommended* (~252 MB download, Default): App + FFmpeg 9.1 + Kokoro-82M INT8 (54 neural voices) + Neural Semantic Brain (`all-MiniLM-L6-v2` INT8).
     - *Advanced* (~333 MB download): App + FFmpeg 9.1 + Kokoro-82M FP16 + Neural Semantic Brain + Piper `en_US-lessac-medium`.
     - *Core App Only / Offline* (0 MB external download): Installs core application only; repair/download later in-app.
   - **Configurable Model Storage Directory:** Separate folder picker (defaults to `%LOCALAPPDATA%\OfflineStickmanStudio\models`, supports `D:\`, `E:\`).
   - Checks free space on BOTH Install Drive and Model Storage Drive.
6. **Additional Tasks:** Desktop Shortcut, Start Menu Shortcuts (App, Diagnostic Mode, Repair Dependencies), Auto-Launch after install.
7. **Ready to Install Summary:** Shows target paths, selected profile, detected reusable components, and estimated download size.
8. **Core Extraction (`ssInstall`) + Resumable Prerequisite Manager (`ssPostInstall`):**
   - Extracts `StickmanStudio.exe` + `_internal\` + assets + manifests.
   - Writes `storage_paths.json`.
   - Launches `StickmanStudio.exe --setup-sync` (or `--silent` under `/VERYSILENT`) which supports:
     - Existing dependency & model reuse (SHA-256 verified)
     - Byte-range HTTP `Range` resumable `.part` downloads (`installer_cache\`)
     - Pause / Resume, Retry with backoff, Cancel, Speed & ETA, per-item & overall progress
     - SHA-256 verification + VC++ Authenticode verification
     - Safe ZIP extraction for FFmpeg 9.1
9. **Finish Screen:** Option to launch Stickman Studio immediately.

## 2. Uninstaller Design

- Stops running `StickmanStudio.exe` / `ffmpeg.exe` safely prior to removal.
- Removes installed binary directory, shortcuts, and AppData registry registration (`Windows Settings -> Installed Apps`).
- In interactive uninstall, asks user whether to **Keep user settings & projects** and whether to **Keep downloaded AI models & voices** (or remove all app-specific data).
- Never deletes shared OS components (VC++ Redistributable, system FFmpeg).

