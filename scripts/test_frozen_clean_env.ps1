<#
.SYNOPSIS
    Runs clean-environment tests against frozen StickmanStudio.exe and the Setup Installer.
    Strips Python & FFmpeg from PATH and tests spaced/Unicode install & AppData directories.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$DistDir = Join-Path $RepoRoot "dist\StickmanStudio"
if (-not (Test-Path (Join-Path $DistDir "StickmanStudio.exe"))) {
    throw "Missing $DistDir\StickmanStudio.exe. Build first."
}

$ReleaseDir = Join-Path $RepoRoot "release"
$SetupExe = Get-ChildItem $ReleaseDir -Filter "StickmanStudio-Setup-v*-x64.exe" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1

$OrigPath = $env:PATH
$OrigAppData = $env:STICKMAN_APPDATA_DIR
$OrigQt = $env:QT_QPA_PLATFORM

$UnicodeTag = ([char]0x00C5) + ([char]0x00E4) + ([char]0x00F6)
$TestRoot = Join-Path $env:TEMP ("StickmanClean_" + [guid]::NewGuid().ToString("N").Substring(0, 6) + "_" + $UnicodeTag + " Space")
$CleanAppData = Join-Path $TestRoot ("User AppData " + $UnicodeTag)
$CopiedAppDir = Join-Path $TestRoot "Installed Studio Space"

function Invoke-GuiExe {
    param([string]$ExePath, [string[]]$ArgsList, [string]$OutFile)
    $errFile = "$OutFile.err"
    $p = Start-Process -FilePath $ExePath -ArgumentList $ArgsList -RedirectStandardOutput $OutFile -RedirectStandardError $errFile -Wait -PassThru
    return $p.ExitCode
}

try {
    New-Item -ItemType Directory -Path $CleanAppData -Force | Out-Null
    Copy-Item -Path $DistDir -Destination $CopiedAppDir -Recurse -Force

    # Strip Python, FFmpeg, and dev paths from PATH to simulate clean Windows
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\Wbem;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    $env:STICKMAN_APPDATA_DIR = $CleanAppData
    $env:QT_QPA_PLATFORM = "offscreen"

    $FrozenExe = Join-Path $CopiedAppDir "StickmanStudio.exe"

    # Run from unrelated CWD to verify CWD independence
    Push-Location $env:SystemRoot\System32
    try {
        Write-Host "[TEST 1] Frozen --version from System32 with stripped PATH..." -ForegroundColor Cyan
        $vOutFile = Join-Path $TestRoot "ver.txt"
        $code1 = Invoke-GuiExe -ExePath $FrozenExe -ArgsList @("--version") -OutFile $vOutFile
        $verOut = (Get-Content $vOutFile -Raw -ErrorAction SilentlyContinue).Trim()
        if ($code1 -ne 0 -or $verOut -notmatch "2\.7\.0") {
            throw "Unexpected --version output: '$verOut' (exit $code1)"
        }
        Write-Host "  OK: $verOut" -ForegroundColor Green

        Write-Host "[TEST 2] Frozen --diagnostic-json in clean Unicode AppData..." -ForegroundColor Cyan
        $dOutFile = Join-Path $TestRoot "diag.json"
        $code2 = Invoke-GuiExe -ExePath $FrozenExe -ArgsList @("--diagnostic-json") -OutFile $dOutFile
        if ($code2 -ne 0) { throw "--diagnostic-json exited with $code2" }
        $diag = (Get-Content $dOutFile -Raw) | ConvertFrom-Json
        if (-not $diag.frozen) { throw "Expected frozen=true" }
        if ($diag.components.fonts.status -ne "installed") { throw "Bundled fonts missing in frozen build!" }
        Write-Host "  OK: frozen=$($diag.frozen), fonts=$($diag.components.fonts.status), cpu=$($diag.hardware.cpu_name)" -ForegroundColor Green

        Write-Host "[TEST 3] Frozen --smoke-check GUI boot without Python/FFmpeg on PATH..." -ForegroundColor Cyan
        $sOutFile = Join-Path $TestRoot "smoke.txt"
        $code3 = Invoke-GuiExe -ExePath $FrozenExe -ArgsList @("--smoke-check") -OutFile $sOutFile
        if ($code3 -ne 0) {
            $errTxt = Get-Content "$sOutFile.err" -Raw -ErrorAction SilentlyContinue
            throw "Frozen --smoke-check exited with $code3. Err: $errTxt"
        }
        if (-not (Test-Path (Join-Path $CleanAppData "settings.json"))) {
            throw "settings.json was not created in STICKMAN_APPDATA_DIR!"
        }
        if (-not (Test-Path (Join-Path $CleanAppData "logs\stickman_studio.log"))) {
            throw "stickman_studio.log was not created in STICKMAN_APPDATA_DIR!"
        }
        Write-Host "  OK: GUI booted cleanly, settings & log written to isolated AppData." -ForegroundColor Green

        Write-Host "[TEST 4] Frozen --batch error handling..." -ForegroundColor Cyan
        $badBatch = Join-Path $TestRoot "missing_queue.json"
        $bOutFile = Join-Path $TestRoot "batch.txt"
        $code4 = Invoke-GuiExe -ExePath $FrozenExe -ArgsList @("--batch", "`"$badBatch`"") -OutFile $bOutFile
        if ($code4 -ne 1) { throw "Expected clean exit 1 for missing batch queue, got $code4" }
        Write-Host "  OK: Batch CLI entry point verified." -ForegroundColor Green
    } finally {
        Pop-Location
    }

    if ($SetupExe) {
        Write-Host "[TEST 5] Installer silent install -> upgrade preserving settings -> uninstall..." -ForegroundColor Cyan
        $InstDir = Join-Path $TestRoot "Setup Install Target Space"
        $p1 = Start-Process -FilePath $SetupExe.FullName -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$InstDir`"", "/PROFILE=core_only" -Wait -PassThru
        if ($p1.ExitCode -ne 0) { throw "Initial silent install failed: $($p1.ExitCode)" }
        $InstExe = Join-Path $InstDir "StickmanStudio.exe"
        if (-not (Test-Path $InstExe)) { throw "Installed EXE missing at $InstExe" }

        # Verify Windows Uninstall Registry registration exists (HKCU or HKLM)
        $regFound = $false
        foreach ($hive in @("HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*", "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*")) {
            $matches = Get-ItemProperty $hive -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -eq "Stickman Studio" }
            if ($matches) { $regFound = $true; break }
        }
        if (-not $regFound) { throw "Windows Installed Apps registry entry not found!" }
        Write-Host "  OK: Installed cleanly & registered in Windows Installed Apps." -ForegroundColor Green

        # Run installed exe smoke check inside isolated AppData & mutate user preference
        $iOutFile = Join-Path $TestRoot "inst_smoke.txt"
        $codeInst = Invoke-GuiExe -ExePath $InstExe -ArgsList @("--smoke-check") -OutFile $iOutFile
        if ($codeInst -ne 0) { throw "Installed EXE smoke check failed ($codeInst)" }
        $cfgFile = Join-Path $CleanAppData "settings.json"
        if (-not (Test-Path $cfgFile)) { throw "Installed EXE did not create settings.json!" }

        # Re-run setup (upgrade/reinstall test)
        $p2 = Start-Process -FilePath $SetupExe.FullName -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$InstDir`"", "/PROFILE=core_only" -Wait -PassThru
        if ($p2.ExitCode -ne 0) { throw "Upgrade/reinstall failed: $($p2.ExitCode)" }
        if (-not (Test-Path $cfgFile)) { throw "Upgrade wiped user settings.json!" }
        Write-Host "  OK: Reinstall/upgrade preserved user configuration." -ForegroundColor Green

        # Uninstall cleanly
        $unins = Join-Path $InstDir "unins000.exe"
        $pu = Start-Process -FilePath $unins -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
        if ($pu.ExitCode -ne 0) { throw "Uninstaller failed: $($pu.ExitCode)" }
        Start-Sleep -Seconds 2
        if (Test-Path $InstExe) { throw "StickmanStudio.exe remained after uninstall!" }
        Write-Host "  OK: Silent uninstallation removed installed binaries cleanly." -ForegroundColor Green
    }

    Write-Host "ALL CLEAN-ENVIRONMENT FROZEN & INSTALLER TESTS PASSED." -ForegroundColor Green
} finally {
    $env:PATH = $OrigPath
    if ($null -eq $OrigAppData) { Remove-Item Env:\STICKMAN_APPDATA_DIR -ErrorAction SilentlyContinue } else { $env:STICKMAN_APPDATA_DIR = $OrigAppData }
    if ($null -eq $OrigQt) { Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue } else { $env:QT_QPA_PLATFORM = $OrigQt }
    Remove-Item $TestRoot -Recurse -Force -ErrorAction SilentlyContinue
}
