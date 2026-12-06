param(
  [string]$Environment = "tools/triposr-env",
  [string]$Python = "py -3.12",
  [switch]$CpuOnly
)

$ErrorActionPreference = "Stop"
function Invoke-Pip {
  param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
  & $venvPython -m pip @Arguments
  if ($LASTEXITCODE -ne 0) { throw "pip failed: $($Arguments -join ' ')" }
}
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$triposr = Join-Path $root "tools/TripoSR"
$environmentPath = if ([System.IO.Path]::IsPathRooted($Environment)) { $Environment } else { Join-Path $root $Environment }
if (-not (Test-Path (Join-Path $triposr "run.py"))) {
  throw "TripoSR checkout is missing at $triposr. Clone the official TripoSR repository there first."
}

Write-Host "Creating isolated TripoSR environment at $environmentPath"
Invoke-Expression "$Python -m venv `"$environmentPath`""
$venvPython = Join-Path $environmentPath "Scripts/python.exe"
Invoke-Pip install --upgrade pip wheel setuptools

if ($CpuOnly) {
  Invoke-Pip install --retries 5 --timeout 120 torch torchvision
} else {
  # CUDA 12.1 wheels work with current NVIDIA drivers and leave enough headroom
  # for TripoSR's low-memory retries on an RTX 3050 4GB.
  Invoke-Pip install --retries 5 --timeout 120 torch torchvision --index-url https://download.pytorch.org/whl/cu121
}

Invoke-Pip install rembg onnxruntime pillow einops omegaconf trimesh xatlas pymcubes
Invoke-Pip install -r (Join-Path $triposr "requirements.txt")

Write-Host "TripoSR setup complete. Add these lines to .env:"
Write-Host "TRIPOSR_ROOT=tools/TripoSR"
Write-Host "TRIPOSR_PYTHON=$Environment/Scripts/python.exe"
Write-Host "DESIGNFORGE_PROVIDER=auto"
Write-Host "The TripoSR checkpoint downloads from its official source on the first generation."
