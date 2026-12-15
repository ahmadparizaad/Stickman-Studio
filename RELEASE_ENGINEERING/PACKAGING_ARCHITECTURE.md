# Packaging Architecture — Stickman Studio

## 1. Runtime Packaging Choice: PyInstaller (`--onedir`)

| Technology | Verdict | Rationale |
|---|---|---|
| **PyInstaller (`--onedir`)** | **Selected** | Native support for `PySide6 6.12` Qt6 plugins (`QtMultimedia`), `onnxruntime`, `tokenizers`, `kokoro-onnx` + `espeakng-loader` (`espeak-ng.dll` + data), `piper-tts`. Instant startup without `%TEMP%` self-extraction penalty or UPX/onefile SmartScreen heuristics. |
| PyInstaller (`--onefile`) | Rejected | Extracts >150 MB of DLLs into `%TEMP%` on every launch (+5–12s startup delay) and elevates false-positive AV alerts. |
| Nuitka | Rejected | Heavy MSVC compilation overhead across Python 3.14 + Rust `tokenizers` + C++ `onnxruntime` + Qt6 bindings with higher CI fragility. |
| cx_Freeze | Rejected | Less complete plugin/data collection hooks for QtMultimedia & `espeakng_loader` compared to PyInstaller 6.22. |
| Raw Embedded Python | Rejected | Requires shipping or executing `pip`/wheel extraction during setup or maintaining brittle custom `.pth` layouts. |

## 2. Installed Directory Layout

```text
<InstallDir>\                          # e.g. %LOCALAPPDATA%\Programs\Stickman Studio or D:\Stickman Studio
├── StickmanStudio.exe                 # Native Windows GUI application (console=False)
├── _internal\                         # Private Python 3.14 runtime + PySide6 + ONNX Runtime + src
├── ffmpeg\                            # Downloaded & SHA-256 verified FFmpeg 9.1 (ffmpeg.exe, ffprobe.exe)
├── assets\
│   ├── fonts\                         # Caveat.ttf, NotoSans.ttf, OFL licenses
│   └── icons\                         # stickman_studio.ico
├── config\                            # Optional portable default storage pointer
├── manifests\                         # dependencies.json, models.json
├── licenses\                          # MIT LICENSE, THIRD_PARTY_NOTICES.md, FFmpeg notices
└── unins000.exe / unins000.dat        # Windows Installed Apps Uninstaller
```

## 3. User-Writable Data & Model Storage Architecture

- **User Settings, Logs, Projects, Caches:** `%LOCALAPPDATA%\OfflineStickmanStudio\`
  - `settings.json`, `storage_paths.json`, `installed_manifest.json`
  - `logs\stickman_studio.log`
  - `projects\`, `temp\`, `cache\`, `installer_cache\`
- **Default Video Output Folder (when frozen):** `%USERPROFILE%\Videos\Stickman Studio` (never inside protected install directories).
- **Configurable AI Models Directory:** Chosen by user during installation (default `%LOCALAPPDATA%\OfflineStickmanStudio\models`, or any custom drive `D:\`, `E:\`) and recorded in `storage_paths.json`.

## 4. Executable Modes (`StickmanStudio.exe`)

- Double-click / default: Native Windows GUI (`console=False`, single-instance lock via `QLocalServer`).
- `--diagnostic`: Launches System Diagnostics & Environment Integrity window (or writes diagnostic report).
- `--repair`: Launches Dependency Repair & Recovery Center (selective SHA-256 verify + re-download of broken files).
- `--setup-sync`: Invoked by Windows Setup Installer to perform resumable, checksum-verified prerequisite & model installation.
- `--batch <queue.json>`: Preserved headless batch CLI rendering mode.
- `--smoke-check`: Automated startup verification flag (opens MainWindow, closes cleanly after 400ms).

