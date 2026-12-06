$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$serverDir = Join-Path $projectRoot 'extensions/gmail-mcp-server'

Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath (Join-Path $serverDir 'package.json') -PathType Leaf)) {
        git submodule update --init -- extensions/gmail-mcp-server
        if ($LASTEXITCODE -ne 0) { throw 'Could not fetch the Gmail MCP submodule.' }
    }
    Push-Location $serverDir
    try {
        npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the Gmail MCP server.' }
    } finally {
        Pop-Location
    }
} finally {
    Pop-Location
}
