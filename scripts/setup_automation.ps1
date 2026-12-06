[CmdletBinding()]
param(
    [switch]$InstallBrowserUse,
    [switch]$InstallResearcher
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'jarvis_env\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    throw "VESPER interpreter not found: $python"
}

Write-Host "Installing the compatible VESPER orchestration extras..."
& $python -m pip install --upgrade langgraph qdrant-client langfuse litellm temporalio
if ($LASTEXITCODE -ne 0) { throw 'Core automation dependency installation failed.' }

if ($InstallBrowserUse) {
    Write-Warning 'browser-use has a large, fast-changing dependency tree. Install it only when you have a valid OpenAI or Gemini key and want autonomous browser tasks.'
    & $python -m pip install --upgrade browser-use
    if ($LASTEXITCODE -ne 0) { throw 'browser-use installation failed.' }
}

if ($InstallResearcher) {
    & $python -m pip install --upgrade gpt-researcher
    if ($LASTEXITCODE -ne 0) { throw 'GPT Researcher installation failed.' }
}

Write-Host "`nCurrent automation health:"
Push-Location $root
try {
    & $python -m vesper_os --health --no-monolith
    if ($LASTEXITCODE -ne 0) { throw 'VESPER health check failed.' }
}
finally { Pop-Location }

Write-Host "`nReady. Launch start_voice_automation.bat, then speak normally in the VESER UI."
