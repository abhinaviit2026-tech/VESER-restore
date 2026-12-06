[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'jarvis_env\Scripts\python.exe'
$dist = Join-Path $root 'dist'

if (-not (Test-Path -LiteralPath $python)) { throw "VESPER interpreter not found: $python" }

& $python -m pip install --upgrade pyinstaller
if ($LASTEXITCODE -ne 0) { throw 'Could not install PyInstaller.' }

Push-Location $root
try {
    # Do not collect all of ``vesper_os``: DesignForge can pull in large optional
    # model stacks that are unrelated to voice automation and make the build hang.
    & $python -m PyInstaller --noconfirm --clean --name VESPER-Voice-Automation `
        --collect-submodules vesper_os.connectors `
        --collect-submodules vesper_os.core `
        --collect-submodules vesper_os.workflows `
        --hidden-import vesper_os.app --hidden-import vesper_os.bridge.legacy `
        --exclude-module vesper --exclude-module torch --exclude-module mediapipe `
        --paths $root vesper_voice_cli.py
    if ($LASTEXITCODE -ne 0) { throw 'EXE build failed.' }
}
finally { Pop-Location }

Write-Host "Built: $(Join-Path $dist 'VESPER-Voice-Automation\VESPER-Voice-Automation.exe')"
Write-Warning 'The EXE is the lightweight VESPER OS runner. Use start_voice_automation.bat for the full microphone/UI runtime. Both still require valid account credentials for cloud services and a running OpenHands/Temporal server where applicable.'
