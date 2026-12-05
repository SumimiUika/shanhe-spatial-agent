param(
    [string]$Python = '3.11',
    [switch]$GepaOnly
)

$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$runtime = Join-Path $workspace 'shanhe\runtime'
$venv = Join-Path $runtime 'refinement-venv'
$pythonExe = Join-Path $venv 'Scripts\python.exe'
$env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'

if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) {
    & uv venv --python $Python $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated refinement environment.' }
}
& $pythonExe -c 'import sys; assert sys.version_info >= (3, 11), sys.version'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 or newer is needed for this refinement environment.' }
& uv pip install --python $pythonExe 'dspy==3.2.1' 'pyproj>=3.6,<4' 'rasterio>=1.4,<2' 'Pillow==12.3.0'
if ($LASTEXITCODE -ne 0) { throw 'Could not install DSPy and the geographic evaluation dependencies.' }

if (-not $GepaOnly) {
    & uv pip install --python $pythonExe --index-url https://download.pytorch.org/whl/cu128 'torch==2.8.0+cu128' 'torchvision==0.23.0+cu128'
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the isolated CUDA PyTorch wheel.' }
    & uv pip install --python $pythonExe 'trl==1.19.0' 'transformers==5.20.2' 'peft==0.21.2' `
        'accelerate==1.15.0' 'bitsandbytes==0.48.2' 'safetensors==0.8.0'
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the pinned SDPO dependencies.' }
    & $pythonExe -c 'from trl.experimental.sdpo import SDPOConfig, SDPOTrainer; import torch; print(torch.__version__)'
    if ($LASTEXITCODE -ne 0) { throw 'The installed SDPO stack failed to import.' }
}
& uv pip freeze --python $pythonExe | Set-Content -LiteralPath (Join-Path $runtime 'refinement-installed.txt') -Encoding utf8
