# Troubleshooting Guide — Stickman Studio

## 1. SmartScreen Shows "Windows protected your PC"
Open-source releases are distributed without a paid Authenticode certificate. Always verify `StickmanStudio-Setup-v2.7.0-x64.exe` against the official `SHA256SUMS.txt` from GitHub Releases, then click **More info → Run anyway**.

## 2. Missing or Corrupted FFmpeg / AI Models
If a download was interrupted or a model file was moved or corrupted:
1. Open **Stickman Studio**, click **🛠 Repair / Update → Repair / Verify Dependencies & Models** (or launch **Repair & Verify Dependencies** from the Start Menu).
2. Click **Download / Repair Missing**.
   - Previously verified models are preserved and reused automatically.
   - Partial `.part` downloads in `%LOCALAPPDATA%\OfflineStickmanStudio\installer_cache\` resume via HTTP `Range` requests without restarting from 0%.

## 3. Diagnostic Report & Log Files
Run **Stickman Studio (Diagnostic Mode)** from the Start Menu, or run:
```powershell
StickmanStudio.exe --diagnostic
```
Log files live at:
```text
%LOCALAPPDATA%\OfflineStickmanStudio\logs\stickman_studio.log
```

## 4. Video Export Fails or Slow Encoding
- Check **System Diagnostics** to verify `FFmpeg` and `FFprobe` are green (`INSTALLED` or `REUSABLE`).
- If NVIDIA GPU NVENC fails due to an older driver, open **Settings → Output** and uncheck **Use NVIDIA Hardware Encoding (NVENC)** to switch to universal CPU `libx264` encoding.

## 5. Kokoro Voices Not Showing Up
- Verify `%LOCALAPPDATA%\OfflineStickmanStudio\models\kokoro` (or your custom Model Storage Folder) contains both `kokoro-v1.0.int8.onnx` (or `fp16`) and `voices-v1.0.bin`.
- Windows built-in SAPI voices remain available immediately even without Kokoro weights.

## 6. Resetting Corrupted Configuration
Close Stickman Studio and rename or remove `%LOCALAPPDATA%\OfflineStickmanStudio\settings.json`. On the next launch, Stickman Studio recreates clean defaults without touching your output videos or downloaded models.

