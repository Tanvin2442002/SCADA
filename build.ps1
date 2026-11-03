# build.ps1 - build the Wind Turbine SCADA exe AND the one-file installer.
#
# Run this on a WINDOWS build machine that has:
#   * Python + this project's venv (with requirements installed)
#   * PyInstaller            ->  pip install pyinstaller
#   * Inno Setup 6 (free)    ->  https://jrsoftware.org/isdl.php
#
# Usage (from the project folder, with the venv active):
#   .\build.ps1
#
# Output:
#   dist\WindTurbineSCADA\...            the standalone app folder
#   Output\WindTurbineSCADA-Setup.exe    <-- the single installer to hand out

$ErrorActionPreference = "Stop"

Write-Host "[1/3] Cleaning previous build output..." -ForegroundColor Cyan
Remove-Item -Recurse -Force build, dist, Output -ErrorAction SilentlyContinue

Write-Host "[2/3] Building the exe with PyInstaller..." -ForegroundColor Cyan
pyinstaller --noconfirm --windowed --name "WindTurbineSCADA" main.py
if (-not (Test-Path "dist\WindTurbineSCADA\WindTurbineSCADA.exe")) {
    throw "PyInstaller did not produce the exe. See the output above."
}

Write-Host "[3/3] Compiling the installer with Inno Setup..." -ForegroundColor Cyan
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = "$env:ProgramFiles\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $iscc)) {
    throw "Inno Setup not found. Install it from https://jrsoftware.org/isdl.php"
}
& $iscc "installer\installer.iss"

Write-Host ""
Write-Host "DONE. Give this single file to any machine:" -ForegroundColor Green
Write-Host "   Output\WindTurbineSCADA-Setup.exe" -ForegroundColor Green
