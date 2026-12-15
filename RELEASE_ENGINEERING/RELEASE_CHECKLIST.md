# Release Checklist — Stickman Studio v2.7.0

- [x] Single source of truth version (`APP_VERSION = "2.7.0"`) in `src/utils/version.py`
- [x] Unified frozen & source path resolution (`src/utils/app_paths.py`), zero hardcoded dev machine paths
- [x] Dependency & model manifests with verified HTTPS URLs, byte sizes, and SHA-256 checksums (`manifests/`)
- [x] Resumable HTTPS prerequisite manager with Pause/Resume, Retry, SHA-256, and Authenticode verification
- [x] Native Windows GUI executable (`StickmanStudio.exe`) with icon, version metadata, single-instance guard, diagnostic mode, and repair mode
- [x] Inno Setup 6 installer (`StickmanStudio-Setup-v2.7.0-x64.exe`) supporting arbitrary drives, profile selection, configurable model directory, and uninstallation options
- [x] All 26 unit & integration tests passing after final code edit (`ACTUAL_EXIT=0`)
- [x] PyInstaller `--onedir` build verified in clean stripped-`PATH` / Unicode / spaced-path environment (`--version`, `--diagnostic-json`, `--smoke-check`, `--batch` E2E render)
- [x] Silent install/upgrade/uninstall smoke tests & Windows Installed Apps registry verification passed
- [x] `SHA256SUMS.txt` generated and verified (`31cc7ba2ec2b966724e7d83f577c0b2a1fe1d391b1ecddbbfb311672d4d1046a`)
- [x] Documentation updated (`README.md`, `CHANGELOG.md`, `INSTALLATION.md`, `TROUBLESHOOTING.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`)
- [x] Clean git status verified (no cached models, `.venv`, `dist/`, `release/`, or secrets tracked)
- [x] GitHub Release tag & publication (`v2.7.0` — `https://github.com/atharv01h/Stickman-Studio/releases/tag/v2.7.0`)
