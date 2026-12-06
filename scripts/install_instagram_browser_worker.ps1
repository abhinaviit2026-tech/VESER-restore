$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$workerPython = Join-Path $root '.automation\browser-use-env\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $workerPython)) {
    uv venv (Join-Path $root '.automation\browser-use-env') --python 3.12
}
uv pip install --python $workerPython 'git+https://github.com/browser-use/browser-use.git@753d629d76eb2b670f4cf467f3355bbe750f6845c'
& $workerPython -c "import browser_use; print('Upstream Browser Use installed')"
