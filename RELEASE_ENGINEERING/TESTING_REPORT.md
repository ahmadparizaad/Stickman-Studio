# Testing Report — Stickman Studio v2.7.0 Windows Distribution

**Test Date:** 2026-12-15  
**Host Environment:** Windows 11 x64 (`10.0.26300`), AMD Ryzen 5 4600H (12 threads), 8 GB RAM (`7,549 MB`), NVIDIA GeForce GTX 1650 (`4,096 MB VRAM`)  
**Installer Artifact Tested:** `release\StickmanStudio-Setup-v2.7.0-x64.exe` (`114.44 MB`, SHA-256 `31cc7ba2ec2b966724e7d83f577c0b2a1fe1d391b1ecddbbfb311672d4d1046a`)  
**Application Artifact Tested:** `dist\StickmanStudio\StickmanStudio.exe` (`313.1 MB` uncompressed `--onedir`)

---

## 1. Summary of Executed Tests

| # | Test Scenario | Execution Method | Result | Evidence |
|---|---|---|---|---|
| 1 | Static syntax & bytecode compile | `python -m compileall -q src main.py tests` | **PASS** | Exit `0`, zero syntax errors |
| 2 | Automated unit & integration suite (26 tests) | `QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v` | **PASS** | `Ran 26 tests in ~24s — OK` (`ACTUAL_EXIT=0`) |
| 3 | Frozen `--version` without Python/FFmpeg on `PATH` from `System32` CWD & Unicode/spaced path | `scripts\test_frozen_clean_env.ps1` (`TEST 1`) | **PASS** | `Stickman Studio 2.7.0` |
| 4 | Frozen `--diagnostic-json` with isolated Unicode AppData (`STICKMAN_APPDATA_DIR`) | `scripts\test_frozen_clean_env.ps1` (`TEST 2`) | **PASS** | `frozen=True`, `fonts=installed`, hardware & components JSON emitted |
| 5 | Frozen GUI `--smoke-check` with stripped `PATH` | `scripts\test_frozen_clean_env.ps1` (`TEST 3`) | **PASS** | Exit `0`; created `settings.json` & `stickman_studio.log` in isolated AppData |
| 6 | Frozen `--batch` CLI error handling | `scripts\test_frozen_clean_env.ps1` (`TEST 4`) | **PASS** | Exit `1` cleanly for missing queue JSON |
| 7 | Frozen End-to-End Mode 1 & Mode 2 video rendering (`--batch`) with stripped `PATH` | `StickmanStudio.exe --batch queue.json` (bundled local `ffmpeg/`) | **PASS** | `FROZEN_E2E_FINAL_EXIT=0`, `ERR_LEN=0` |
| 8 | Silent installation to spaced path (`/VERYSILENT /PROFILE=core_only`) | `scripts\build_installer.ps1 -SmokeTestInstaller` & `test_frozen_clean_env.ps1` (`TEST 5`) | **PASS** | Installed binaries present, `--version` exit `0` |
| 9 | Windows Installed Apps registry registration check | `test_frozen_clean_env.ps1` (`HKCU`/`HKLM Uninstall`) | **PASS** | `DisplayName = Stickman Studio` registered |
| 10 | Upgrade / Reinstall preserving user settings | `test_frozen_clean_env.ps1` (`TEST 5`) | **PASS** | `settings.json` preserved across re-install |
| 11 | Silent uninstallation cleanup | `unins000.exe /VERYSILENT` | **PASS** | `StickmanStudio.exe` removed cleanly |
| 12 | Resumable HTTP `Range` `.part` resume & corrupted SHA-256 rejection | `test_packaging_and_installer.py` (mocked HTTP 206 & bad hash) | **PASS** | Resumed from byte offset, rejected mismatch & deleted bad file |
| 13 | Zip Slip archive traversal prevention & install plan component reuse | `test_packaging_and_installer.py` | **PASS** | Rejected `../../pwned.exe`; skipped existing verified components |
| 14 | Semantic version updater comparison & HTTPS allowlist | `test_packaging_and_installer.py` | **PASS** | Verified `2.7.1 > 2.7.0 > 2.7.0-rc.1`; blocked HTTP & untrusted hosts |
| 15 | Maintenance UI dialogs (`SetupRepairDialog`, `DiagnosticsDialog`, `UpdateDialog`) | `test_packaging_and_installer.py` (`offscreen`) | **PASS** | Instantiated & populated without exceptions |
| 16 | Startup latency comparison (`python` vs frozen `StickmanStudio.exe`) | `Measure-Command` with `--smoke-check` | **MEASURED** | Source `python`: `5,136 ms` vs Frozen `StickmanStudio.exe`: `4,055 ms` |
| 17 | Clean `windows-latest` GitHub Actions release build, tests, frozen `--smoke-check` & silent install/uninstall | Workflow `release.yml` (`49601772146`, Python 3.12 + Inno Setup 6) | **PASS** | `completed / success`; uploaded `110,505,980` B setup & verified `SHA256SUMS.txt` |

---

## 2. Scenarios Not Directly Executed on Clean Separate VM

The following scenarios were verified via automated mocks/unit tests or stripped-`PATH` isolation on the Windows 11 development host rather than a separate clean physical Windows 10 VM:
- **Missing VC++ 2015–2022 Redistributable installation flow:** Host already has VC++ `v14.51.36247.00` installed; detection logic (`HasVCRedistX64`, `check_vc_redist_installed`) passed, while downloading & executing `vc_redist.x64.exe` on a machine lacking VC++ was not triggered live.
- **CPU-only / non-NVIDIA GPU host execution:** Host has an NVIDIA GTX 1650; CPU fallback paths (`libx264`, `CPUExecutionProvider`) are exercised in `unittest` (`test_cis_mode2_and_pipeline`), while non-NVIDIA GPU detection (`Win32_VideoController` fallback) was not run on an Intel/AMD-iGPU-only machine.
- **Interactive GUI wizard clicks & interactive uninstaller prompts:** Installer was tested end-to-end via `/VERYSILENT`, while manual mouse clicks through custom Inno pages and interactive `Keep settings / Keep models` dialog prompts were verified by Inno compiler syntax + Pascal `[Code]` inspection rather than interactive mouse automation.
- **Live GitHub self-update download end-to-end:** Updater API parsing, semver comparison, and HTTPS/SHA-256 verification passed in unit tests with mocks; live end-to-end self-update from an older installed version to a newer GitHub Release requires two published releases.

