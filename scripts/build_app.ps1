<#
.SYNOPSIS
    Reproducible Windows build script for Stickman Studio executable (--onedir).
#>
[CmdletBinding()]
param(
    [switch]$CleanVenv,
    [switch]$SkipTests,
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "=== Stickman Studio Build Pipeline ===" -ForegroundColor Cyan

if ($CleanVenv) {
    $venvDir = Join-Path $RepoRoot ".build_venv"
    if (Test-Path $venvDir) { Remove-Item $venvDir -Recurse -Force }
    & $PythonExe -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed ($LASTEXITCODE)." }
    $PythonExe = Join-Path $venvDir "Scripts\python.exe"
    & $PythonExe -m pip install --upgrade pip
    & $PythonExe -m pip install -r (Join-Path $RepoRoot "requirements-lock.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install requirements-lock.txt failed ($LASTEXITCODE)." }
    & $PythonExe -m pip install "pyinstaller==6.22.3"
    if ($LASTEXITCODE -ne 0) { throw "pip install pyinstaller failed ($LASTEXITCODE)." }
}

Write-Host "[1/5] Generating application icon and wizard branding..." -ForegroundColor Cyan
& $PythonExe (Join-Path $RepoRoot "scripts\prepare_assets.py")
if ($LASTEXITCODE -ne 0) { throw "Asset preparation failed ($LASTEXITCODE)." }

Write-Host "[2/5] Running Python syntax compilation check..." -ForegroundColor Cyan
& $PythonExe -m compileall -q src main.py tests
if ($LASTEXITCODE -ne 0) { throw "compileall failed ($LASTEXITCODE)." }

if (-not $SkipTests) {
    Write-Host "[3/5] Running automated unit & integration tests..." -ForegroundColor Cyan
    $env:QT_QPA_PLATFORM = "offscreen"
    & $PythonExe -m unittest discover -s tests -v
    $testExit = $LASTEXITCODE
    if ($testExit -ne 0) { throw "Unit tests failed with exit code $testExit." }
} else {
    Write-Host "[3/5] Tests skipped by -SkipTests flag." -ForegroundColor Yellow
}

Write-Host "[4/5] Packaging StickmanStudio.exe via PyInstaller (--onedir)..." -ForegroundColor Cyan
& $PythonExe -m PyInstaller --clean --noconfirm (Join-Path $RepoRoot "packaging\StickmanStudio.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed ($LASTEXITCODE)." }

$BuiltExe = Join-Path $RepoRoot "dist\StickmanStudio\StickmanStudio.exe"
if (-not (Test-Path $BuiltExe)) { throw "Missing built executable: $BuiltExe" }

Write-Host "[5/5] Smoke-testing frozen StickmanStudio.exe..." -ForegroundColor Cyan
$env:QT_QPA_PLATFORM = "offscreen"
$smokeTemp = Join-Path $env:TEMP ("stickman_smoke_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$env:STICKMAN_APPDATA_DIR = $smokeTemp
try {
    $p = Start-Process -FilePath $BuiltExe -ArgumentList "--smoke-check" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Built executable smoke-check exited with $($p.ExitCode)." }
} finally {
    Remove-Item Env:\STICKMAN_APPDATA_DIR -ErrorAction SilentlyContinue
    Remove-Item $smokeTemp -Recurse -Force -ErrorAction SilentlyContinue
}

$DirSizeMB = [math]::Round(((Get-ChildItem (Join-Path $RepoRoot "dist\StickmanStudio") -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host "Build completed successfully: $BuiltExe ($DirSizeMB MB uncompressed)" -ForegroundColor Green
