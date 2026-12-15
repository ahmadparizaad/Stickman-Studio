# Build Instructions — Stickman Studio

## Prerequisites (Build Machine)
- Windows 10 or Windows 11 (64-bit x64)
- Python 3.12 – 3.14 (`python` on PATH)
- Inno Setup 6 (`winget install -e --id JRSoftware.InnoSetup`)

## 1. Build Application Executable (`StickmanStudio.exe`)

Using the active Python environment:
```powershell
.\scripts\build_app.ps1
```

Using a fresh isolated virtual environment (recommended for release parity):
```powershell
.\scripts\build_app.ps1 -CleanVenv
```

This runs:
1. `scripts/prepare_assets.py` (`.ico` and `.bmp` installer images)
2. `python -m compileall -q src main.py tests`
3. `python -m unittest discover -s tests -v` (`QT_QPA_PLATFORM=offscreen`)
4. `python -m PyInstaller --clean --noconfirm packaging/StickmanStudio.spec`
5. Smoke test: `dist\StickmanStudio\StickmanStudio.exe --smoke-check`

## 2. Build Windows Installer (`StickmanStudio-Setup-v2.7.0-x64.exe`)

```powershell
.\scripts\build_installer.ps1 -SmokeTestInstaller
```

Outputs in `release\`:
- `StickmanStudio-Setup-v2.7.0-x64.exe`
- `SHA256SUMS.txt`
- `RELEASE_NOTES.md`

Optional Authenticode signing (if a legitimate code-signing PFX is available):
```powershell
$env:SIGNING_CERT_PFX = "C:\path\to\cert.pfx"
$env:SIGNING_CERT_PASSWORD = "<password>"
.\scripts\build_installer.ps1
```

## 3. Publish GitHub Release

Push a semantic tag (`v2.7.0`) to trigger `.github/workflows/release.yml`, or publish locally via `gh`:
```powershell
.\scripts\release.ps1 -Tag v2.7.0
```

