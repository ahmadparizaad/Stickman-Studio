<#
.SYNOPSIS
    Builds the Windows Inno Setup installer, optional Authenticode signature, SHA256SUMS, and release notes.
#>
[CmdletBinding()]
param(
    [switch]$SmokeTestInstaller
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$BuiltExe = Join-Path $RepoRoot "dist\StickmanStudio\StickmanStudio.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "dist\StickmanStudio\StickmanStudio.exe not found. Run scripts\build_app.ps1 first."
}

# Locate Inno Setup 6 ISCC.exe
$isccCandidates = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$IsccExe = $isccCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $IsccExe) {
    throw "Inno Setup 6 (ISCC.exe) not found. Install via: winget install -e --id JRSoftware.InnoSetup"
}

$ReleaseDir = Join-Path $RepoRoot "release"
if (-not (Test-Path $ReleaseDir)) { New-Item -ItemType Directory -Path $ReleaseDir -Force | Out-Null }

# Optional Authenticode signing of app exe before packaging
if ($env:SIGNING_CERT_PFX -and (Test-Path $env:SIGNING_CERT_PFX)) {
    $signtool = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin" -Filter "signtool.exe" -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match "x64" } | Select-Object -First 1 -ExpandProperty FullName
    if ($signtool) {
        Write-Host "Signing StickmanStudio.exe..." -ForegroundColor Cyan
        & $signtool sign /f $env:SIGNING_CERT_PFX /p $env:SIGNING_CERT_PASSWORD /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $BuiltExe
    }
}

Write-Host "Compiling Windows installer with $IsccExe..." -ForegroundColor Cyan
& $IsccExe (Join-Path $RepoRoot "installer\StickmanStudio.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }

$SetupExe = Get-ChildItem $ReleaseDir -Filter "StickmanStudio-Setup-v*-x64.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $SetupExe) { throw "Compiled setup executable not found in $ReleaseDir" }

# Optional Authenticode signing of setup exe
if ($env:SIGNING_CERT_PFX -and (Test-Path $env:SIGNING_CERT_PFX) -and $signtool) {
    Write-Host "Signing $($SetupExe.Name)..." -ForegroundColor Cyan
    & $signtool sign /f $env:SIGNING_CERT_PFX /p $env:SIGNING_CERT_PASSWORD /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $SetupExe.FullName
}

# Generate SHA256SUMS.txt
$hash = (Get-FileHash -Path $SetupExe.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
$sumFile = Join-Path $ReleaseDir "SHA256SUMS.txt"
"$hash  $($SetupExe.Name)" | Out-File -FilePath $sumFile -Encoding ascii -NoNewline
"`n" | Out-File -FilePath $sumFile -Encoding ascii -Append -NoNewline

# Generate release notes file (UTF-8 without BOM; single-quoted template avoids PowerShell backtick/bell escapes)
$SetupMB = [math]::Round($SetupExe.Length / 1MB, 2)
$TemplateNotes = @'
# Stickman Studio v2.7.0 (Windows x64)

A complete, 100% offline local AI video production suite for Windows 10/11 (64-bit) - no Python setup, terminal commands, or paid cloud APIs required.

## Downloads
- **Windows Setup Installer (`__SETUP_NAME__`, __SETUP_MB__ MB):** Lightweight online-capable installer with hardware detection, arbitrary drive selection, resumable SHA-256 verified downloads, and clean uninstallation.
- **Checksum (`SHA256SUMS.txt`):**
  ```text
  __HASH__  __SETUP_NAME__
  ```

## System Requirements
- **OS:** Windows 10 or Windows 11 (64-bit x64)
- **RAM:** 8 GB minimum (4 GB minimum for Lightweight profile)
- **GPU:** Integrated Graphics (CPU mode) or NVIDIA GPU with NVENC hardware encoding
- **Disk Space:** ~300 MB (Core + FFmpeg) to ~650 MB (with Kokoro-82M neural voices + Neural Semantic Brain)

## External Prerequisites Downloaded Automatically (Verified by SHA-256)
- **FFmpeg & FFprobe 9.1 Essentials** (~113.9 MB, GPL-3.0-or-later)
- **Kokoro-82M Neural Voices** (~115 MB INT8 / ~196 MB FP16, Apache-2.0)
- **In-Process Neural Semantic Brain** (`all-MiniLM-L6-v2` quantized, ~22.6 MB, Apache-2.0)
- **Microsoft Visual C++ 2015-2022 Redistributable (x64)** (~24.4 MB, installed only if missing)

## Security & SmartScreen Notice
This open-source release is not signed with a paid EV Authenticode certificate. If Windows Defender SmartScreen shows a prompt, verify the SHA-256 checksum above and select **More info -> Run anyway**.
'@
$ReleaseNotes = $TemplateNotes.Replace("__SETUP_NAME__", $SetupExe.Name).Replace("__SETUP_MB__", "$SetupMB").Replace("__HASH__", $hash)
$NotesFile = Join-Path $ReleaseDir "RELEASE_NOTES.md"
[System.IO.File]::WriteAllText($NotesFile, $ReleaseNotes, [System.Text.UTF8Encoding]::new($false))

Write-Host "Installer built: $($SetupExe.FullName) ($SetupMB MB)" -ForegroundColor Green
Write-Host "SHA-256: $hash" -ForegroundColor Green

if ($SmokeTestInstaller) {
    Write-Host "Running silent installer smoke test (core_only profile)..." -ForegroundColor Cyan
    $testDir = Join-Path $env:TEMP ("StickmanInstallTest_" + [guid]::NewGuid().ToString("N").Substring(0, 6))
    $testApp = Join-Path $env:TEMP ("StickmanAppSmoke_" + [guid]::NewGuid().ToString("N").Substring(0, 6))
    $origAppEnv = $env:STICKMAN_APPDATA_DIR
    $env:STICKMAN_APPDATA_DIR = $testApp
    try {
        $p = Start-Process -FilePath $SetupExe.FullName -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$testDir`"", "/PROFILE=core_only" -Wait -PassThru
        if ($p.ExitCode -ne 0) { throw "Silent installer exited with $($p.ExitCode)" }
        $installedExe = Join-Path $testDir "StickmanStudio.exe"
        if (-not (Test-Path $installedExe)) { throw "Installed exe missing at $installedExe" }
        $vp = Start-Process -FilePath $installedExe -ArgumentList "--version" -Wait -PassThru
        if ($vp.ExitCode -ne 0) { throw "Installed exe --version failed ($($vp.ExitCode))" }
        $unins = Join-Path $testDir "unins000.exe"
        $u = Start-Process -FilePath $unins -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
        if ($u.ExitCode -ne 0) { throw "Silent uninstaller exited with $($u.ExitCode)" }
        Start-Sleep -Seconds 2
        Write-Host "Silent install/uninstall smoke test PASSED." -ForegroundColor Green
    } finally {
        if ($null -eq $origAppEnv) { Remove-Item Env:\STICKMAN_APPDATA_DIR -ErrorAction SilentlyContinue } else { $env:STICKMAN_APPDATA_DIR = $origAppEnv }
        if (Test-Path $testDir) { Remove-Item $testDir -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-Path $testApp) { Remove-Item $testApp -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

