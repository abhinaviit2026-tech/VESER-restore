[CmdletBinding()]
param(
    [switch]$CloneServiceRepos,
    [switch]$InstallWorkerPackages
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'jarvis_env\Scripts\python.exe'
$automationRoot = Join-Path $root '.automation'

if (-not (Test-Path -LiteralPath $python)) { throw "VESPER interpreter not found: $python" }
New-Item -ItemType Directory -Force -Path $automationRoot | Out-Null

Write-Host 'Installing VESPER-compatible local automation libraries...'
& $python -m pip install --upgrade langgraph qdrant-client langfuse litellm temporalio pywinauto
if ($LASTEXITCODE -ne 0) { throw 'Core library installation failed.' }

if ($InstallWorkerPackages) {
    # Keep the two fast-moving agent stacks out of jarvis_env: their latest
    # dependencies can conflict with the stable Gemini/vision environment.
    $workers = @(
        @{ Name = 'browser-use'; Package = 'browser-use' },
        @{ Name = 'gpt-researcher'; Package = 'gpt-researcher' }
    )
    foreach ($worker in $workers) {
        $envPath = Join-Path $automationRoot "$($worker.Name)-env"
        if (-not (Test-Path -LiteralPath $envPath)) { & uv venv $envPath --python 3.12 }
        $workerPython = Join-Path $envPath 'Scripts\python.exe'
        & uv pip install --python $workerPython $worker.Package
        if ($LASTEXITCODE -ne 0) { throw "Failed to install $($worker.Package) in its isolated worker environment." }
    }
}

if ($CloneServiceRepos) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git is required to clone service repositories.' }
    $repos = @(
        @{ Name = 'activepieces'; Url = 'https://github.com/activepieces/activepieces.git' },
        @{ Name = 'openhands'; Url = 'https://github.com/OpenHands/OpenHands.git' }
    )
    foreach ($repo in $repos) {
        $target = Join-Path $automationRoot $repo.Name
        if (-not (Test-Path -LiteralPath $target)) {
            Write-Host "Cloning $($repo.Name) into $target..."
            & git clone --depth 1 $repo.Url $target
            if ($LASTEXITCODE -ne 0) { throw "Could not clone $($repo.Name)." }
        }
    }
}

Push-Location $root
try { & $python scripts\automation_health.py }
finally { Pop-Location }

Write-Host "`nSetup complete. launch.bat now checks and starts every locally configured automation service."
