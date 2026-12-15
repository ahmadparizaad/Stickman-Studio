# Known Limitations — Windows Packaging & Release

1. **Unsigned Binaries / Windows SmartScreen:**
   - Because no paid EV Authenticode code-signing certificate is configured on the build host, `StickmanStudio.exe` and `StickmanStudio-Setup-v2.7.0-x64.exe` are unsigned. Windows SmartScreen may display an "Unknown publisher" prompt until reputation builds or an Authenticode certificate is supplied via `SIGNING_CERT_PFX`. Users can verify integrity via `SHA256SUMS.txt`.
2. **Optional Heavy AI Extensions (Ollama & LCM DreamShaper):**
   - Optional external `Ollama` (`qwen3.5:0.8b`/`2b`) and optional `LCM_Dreamshaper_v7` (`torch` + `diffusers`, multi-GB) are intentionally excluded from the core installer to keep the base Windows installer compact and CPU-compatible. Stickman Studio's built-in `InbuiltAIDirector`, `SemanticSceneBrain`, and `AIBackgroundEngine` run 100% locally offline without them.
3. **FFmpeg 9.1 License Separation:**
   - FFmpeg & FFprobe (`GyanD/codexffmpeg` 9.1 Essentials) are licensed under GPL-3.0-or-later and downloaded externally during installation rather than compiled into `StickmanStudio.exe`. Notices are included in `THIRD_PARTY_NOTICES.md` and `licenses/ffmpeg/`.
4. **Testing Scope on Single Host Machine:**
   - Automated unit tests, clean-`PATH` frozen execution tests (with Python/FFmpeg stripped from `PATH` and isolated Unicode/spaced `STICKMAN_APPDATA_DIR`), and silent install/uninstall smoke tests are executed on the Windows 11 x64 host; full clean-VM testing across separate physical hardware (e.g. non-NVIDIA Intel/AMD iGPU Windows 10) relies on GitHub Actions `windows-latest` runners and driver fallbacks verified via mock/unit checks.

