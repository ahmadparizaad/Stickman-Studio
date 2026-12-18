# Security Policy — Stickman Studio

## Supported Versions
| Version | Security Updates |
|---|---|
| 3.0.x | Supported |
| < 3.0 | Unsupported — upgrade to latest release |

## Distribution Integrity & Hardening
- **HTTPS-Only Trusted Downloads:** External prerequisites and AI models are fetched strictly over HTTPS from allowlisted official hosts (`github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `huggingface.co`, `hf.co`, `aka.ms`, `download.visualstudio.microsoft.com`).
- **Cryptographic Verification:** All FFmpeg archives, Kokoro-82M weights, MiniLM-L6 Semantic Brain weights, Piper voice files, embedded GGUF LLM weights, and GitHub Release self-updates are verified with pinned **SHA-256** checksums before activation.
- **Authenticode Verification:** Microsoft Visual C++ Redistributable downloads are verified via `Get-AuthenticodeSignature` against `Microsoft Corporation` prior to execution.
- **Safe Extraction, SVG Sanitization & Atomic Writes:** Archive extraction prevents Zip Slip path traversal; procedural/SVG vector assets are parsed and sanitized safely with `defusedxml` without executing model-generated code; configuration and model files use temp-file staging with atomic replacement.
- **No Embedded Credentials:** Zero API keys, personal access tokens, or telemetry keys are compiled into the executable or installer.
- **100% Offline Runtime:** Once installed, Stickman Studio never requires network access except when the user explicitly requests dependency repair, model download, or a GitHub Releases update check.

## Reporting a Vulnerability
Please report security issues privately via GitHub Security Advisories on `https://github.com/atharv01h/Stickman-Studio/security/advisories/new` or open a minimal issue without publishing exploit payloads publicly.

