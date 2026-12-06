# Build standalone Windows HairGuard package via PyInstaller.
# Run in PowerShell from the repository root:
#   .\build.ps1

$ErrorActionPreference = "Stop"

# Stop any running HairGuard tray instance so dist\HairGuard\HairGuard.exe is not locked
Get-Process -Name "HairGuard" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$Python = ".venv\Scripts\python.exe"
$Pip = ".venv\Scripts\pip.exe"

if (-not (Test-Path $Python)) {
    if (Test-Path ".venv") {
        Write-Host "Removing incompatible/incomplete .venv directory..." -ForegroundColor Yellow
        Remove-Item -Recurse -Force ".venv"
    }
    python -m venv .venv
    if (-not (Test-Path $Python)) {
        throw "Failed to create Windows virtual environment (.venv\Scripts\python.exe not found). Please ensure Python 3.11 (64-bit / x64) is installed and added to PATH."
    }
}

& $Pip install --upgrade pip
& $Pip install -r requirements.txt pyinstaller

# Verify bundled MediaPipe models are present in models\
$RequiredModels = @(
    "models\hand_landmarker.task",
    "models\selfie_multiclass_256x256.tflite"
)
foreach ($Model in $RequiredModels) {
    if (-not (Test-Path $Model)) {
        throw "Missing required MediaPipe model file: $Model"
    }
}

# Generate Windows .ico from resources\AppIcon.svg
& $Python scripts\make_icon.py

$IconArgs = @()
if (Test-Path "resources\AppIcon.ico") {
    $IconArgs = @("--icon", "resources\AppIcon.ico")
}

& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name HairGuard `
    @IconArgs `
    --add-data "models;models" `
    --add-data "resources;resources" `
    --collect-data mediapipe `
    --collect-binaries mediapipe `
    main.py

Write-Host ""
Write-Host "Build complete: dist\HairGuard\HairGuard.exe" -ForegroundColor Green
