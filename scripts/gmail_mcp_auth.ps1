$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$oauthPath = Join-Path $projectRoot 'vesper_os/runtime/tokens/gmail_client_secret.json'
$credentialsPath = Join-Path $projectRoot 'vesper_os/runtime/tokens/gmail_mcp_credentials.json'
$serverDir = Join-Path $projectRoot 'extensions/gmail-mcp-server'
$serverPath = Join-Path $serverDir 'dist/index.js'

if (-not (Test-Path -LiteralPath $oauthPath -PathType Leaf)) {
    throw "Gmail OAuth client JSON was not found at $oauthPath"
}
if (-not (Test-Path -LiteralPath $serverPath -PathType Leaf)) {
    throw "Gmail MCP server is not built. Run npm ci in $serverDir"
}

$env:GMAIL_OAUTH_PATH = $oauthPath
$env:GMAIL_CREDENTIALS_PATH = $credentialsPath
Push-Location $serverDir
try {
    node $serverPath auth
    if ($LASTEXITCODE -ne 0) { throw "Gmail authorization failed (exit $LASTEXITCODE)." }
} finally {
    Pop-Location
}
