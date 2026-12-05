# Build standalone Windows HairGuard package via PyInstaller.
# Run in PowerShell from the repository root:
#   .\build.ps1

$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

$Python = ".venv\Scripts\python.exe"
$Pip = ".venv\Scripts\pip.exe"

& $Pip install --upgrade pip
& $Pip install -r requirements.txt pyinstaller

# Ensure MediaPipe models are downloaded before bundling
& $Python scripts\download_models.py

# Generate Windows .ico from resources\AppIcon.svg if Pillow/Qt is available (optional)
& $Python -c @"
from pathlib import Path
from PySide6.QtGui import QGuiApplication, QIcon
import sys
app = QGuiApplication(sys.argv)
svg = Path('resources/AppIcon.svg')
ico = Path('resources/AppIcon.ico')
if svg.is_file():
    pm = QIcon(str(svg)).pixmap(256, 256)
    pm.save(str(ico), 'ICO')
"@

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
    hairguard\app.py

Write-Host ""
Write-Host "Build complete: dist\HairGuard\HairGuard.exe" -ForegroundColor Green
