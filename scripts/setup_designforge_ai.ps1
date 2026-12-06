param(
  [string]$Python = "py -3.11",
  [string]$Environment = "tools/designforge-ai-env"
)
$ErrorActionPreference = "Stop"
Write-Host "Creating isolated DesignForge AI environment..."
Invoke-Expression "$Python -m venv `"$Environment`""
$pip = Join-Path $Environment "Scripts/pip.exe"
& $pip install --upgrade pip wheel setuptools
& $pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
& $pip install -r "tools/Hunyuan3D-2/requirements.txt"
Write-Host "AI environment installed. Model weights download on first provider run."
Write-Host "Set DESIGNFORGE_AI_PYTHON=$Environment/Scripts/python.exe after accepting the upstream Hunyuan license."
