$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root 'runtime'
$locks = Join-Path $PSScriptRoot 'clean-install'

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE." }
}

function Install-Tool {
    param([string]$Command, [string]$Package)
    if (Get-Command $Command -ErrorAction SilentlyContinue) { return }
    if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw "Install $Package and rerun launch.bat. Windows Package Manager is unavailable."
    }
    Invoke-Checked 'winget.exe' @('install', '--id', $Package, '--exact', '--source', 'winget', '--accept-package-agreements', '--accept-source-agreements')
    $paths = @(
        [Environment]::GetEnvironmentVariable('Path', 'Machine')
        [Environment]::GetEnvironmentVariable('Path', 'User')
        (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links')
        (Join-Path $env:ProgramFiles 'nodejs')
        (Join-Path $env:ProgramFiles 'Git\cmd')
    )
    $env:Path = "$env:Path;" + ($paths -join ';')
    if (!(Get-Command $Command -ErrorAction SilentlyContinue)) {
        throw "$Package is installed. Reopen launch.bat to refresh Windows PATH."
    }
}

function Restore-Upstream {
    param([string]$RelativePath, [string]$Repository, [string]$Revision, [string]$EntryFile)
    $destination = Join-Path $root $RelativePath
    if (Test-Path -LiteralPath (Join-Path $destination $EntryFile)) { return }
    New-Item -ItemType Directory -Force -Path $destination | Out-Null
    if (!(Test-Path -LiteralPath (Join-Path $destination '.git'))) {
        Invoke-Checked 'git.exe' @('-C', $destination, 'init', '--quiet')
    }
    Write-Host "[SETUP] Restoring $RelativePath"
    Invoke-Checked 'git.exe' @('-C', $destination, 'fetch', '--depth', '1', $Repository, $Revision)
    Invoke-Checked 'git.exe' @('-C', $destination, '-c', 'advice.detachedHead=false', 'checkout', '--quiet', '--detach', 'FETCH_HEAD')
}

function Install-PythonEnvironment {
    param([string]$Name, [string]$RelativePath, [string]$PythonVersion = "3.12")
    $lock = Join-Path $locks "$Name.txt"
    $environment = Join-Path $root $RelativePath
    $python = Join-Path $environment 'Scripts\python.exe'
    $stamp = Join-Path $environment '.vesper-dependencies'
    $version = (Get-FileHash -LiteralPath $lock).Hash
    if ((Test-Path $python) -and (Test-Path $stamp) -and ((Get-Content -LiteralPath $stamp -Raw).Trim() -eq $version)) { return }

    Write-Host "[SETUP] Python dependencies for $Name"
    if (!(Test-Path $python)) {
        Invoke-Checked 'uv.exe' @('venv', '--python', $PythonVersion, '--seed', $environment)
    }

    # Reproduce the machine's package versions, including its CUDA wheels.
    # The original main environment contains overlapping optional OCR stacks.
    $arguments = @('pip', 'install', '--python', $python, '--no-deps', '-r', $lock)
    if ($Name -eq 'main') {
        $arguments += @('--extra-index-url', 'https://download.pytorch.org/whl/cu128', '--index-strategy', 'unsafe-best-match')
    }
    Invoke-Checked 'uv.exe' $arguments
    Set-Content -LiteralPath $stamp -Value $version -Encoding Ascii
}

function Install-NodeProject {
    param([string]$RelativePath)
    $project = Join-Path $root $RelativePath
    $lock = Join-Path $project 'package-lock.json'
    $stamp = Join-Path $project 'node_modules\.vesper-dependencies'
    $version = (Get-FileHash -LiteralPath $lock).Hash
    if ((Test-Path $stamp) -and ((Get-Content -LiteralPath $stamp -Raw).Trim() -eq $version)) { return }
    Write-Host "[SETUP] Node dependencies for $RelativePath"
    Push-Location -LiteralPath $project
    try { Invoke-Checked 'npm.cmd' @('ci', '--no-audit', '--no-fund') }
    finally { Pop-Location }
    Set-Content -LiteralPath $stamp -Value $version -Encoding Ascii
}

New-Item -ItemType Directory -Force -Path $runtime | Out-Null
try {
    $setupLock = [IO.File]::Open((Join-Path $runtime 'dependency-setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
} catch [IO.IOException] {
    throw 'Dependency setup is already running in another launcher window.'
}
try {
    $sharedAssets = Get-Content -LiteralPath (Join-Path $locks 'shared-assets.json') -Raw | ConvertFrom-Json
    foreach ($asset in $sharedAssets.PSObject.Properties) {
        $source = Join-Path $root $asset.Value
        $destination = Join-Path $root $asset.Name
        if (!(Test-Path -LiteralPath $destination)) {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
            Copy-Item -LiteralPath $source -Destination $destination
        }
    }
    Install-Tool 'node.exe' 'OpenJS.NodeJS.LTS'
    Install-Tool 'git.exe' 'Git.Git'
    Install-Tool 'uv.exe' 'astral-sh.uv'
    Restore-Upstream '.automation\activepieces' 'https://github.com/activepieces/activepieces.git' '501677becacfcc6dccd967553735c30738ba4d45' 'docker-compose.yml'
    Restore-Upstream '.automation\openhands' 'https://github.com/OpenHands/OpenHands.git' '7eb410802717996cf568deb67faee224863219ec' 'package-lock.json'
    Install-PythonEnvironment 'main' 'jarvis_env'
    Install-PythonEnvironment 'browser-use' '.automation\browser-use-env'
    Install-PythonEnvironment 'researcher' '.automation\gpt-researcher-env'
    Install-PythonEnvironment 'gateway' 'gateway\.venv'
    Install-PythonEnvironment 'saarthi' 'SAARTHI_Repair\.venv' '3.14'

    foreach ($project in @('cursor', 'v', 'Vesper UI', 'extensions\gmail-mcp-server', '.automation\openhands')) {
        Install-NodeProject $project
    }

    $browserStamp = Join-Path $root 'jarvis_env\.vesper-playwright'
    $browserVersion = (Select-String -LiteralPath (Join-Path $locks 'main.txt') -Pattern '^playwright==').Line
    if (!(Test-Path $browserStamp) -or ((Get-Content -LiteralPath $browserStamp -Raw).Trim() -ne $browserVersion)) {
        Invoke-Checked (Join-Path $root 'jarvis_env\Scripts\python.exe') @('-m', 'playwright', 'install', 'chromium')
        Set-Content -LiteralPath $browserStamp -Value $browserVersion -Encoding Ascii
    }
    $tokenPath = Join-Path $runtime 'jarvis-token'
    if (!(Test-Path -LiteralPath $tokenPath)) {
        $python = Join-Path $root 'jarvis_env\Scripts\python.exe'
        $token = & $python -c 'import secrets;print(secrets.token_urlsafe(32))'
        if ($LASTEXITCODE -ne 0 -or !$token) { throw 'Could not create the local phone pairing token.' }
        Set-Content -LiteralPath $tokenPath -Value $token -Encoding Ascii
    }
    Write-Host '[OK] VESER dependencies are ready.'
} finally {
    $setupLock.Dispose()
}
