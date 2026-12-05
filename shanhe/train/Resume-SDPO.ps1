param([int]$WaitForProcess)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
Set-Location -LiteralPath $root
$runtime = Join-Path $root 'shanhe\runtime'
$out = Join-Path $runtime 'sdpo-final'
$null = New-Item -ItemType Directory -Force -Path $out
$env:PYTHONUTF8 = '1'
$env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache'
$env:UV_HTTP_TIMEOUT = '90'
$bootstrap = Join-Path $root 'work\local-vlm\training\venv\Scripts\python.exe'
$python = Join-Path $runtime 'sdpo-venv\Scripts\python.exe'
$uv = (Get-Command uv -CommandType Application | Select-Object -First 1).Source
$wheel = Join-Path $out 'torch-2.8.0+cu128-cp313-cp313-win_amd64.whl'
$env:SHANHE_SDPO_WHEEL = $wheel

@'
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import os, re, urllib.request
spec = spec_from_file_location('local_transfer', Path('work/local-vlm/fetch_qwen.py'))
transfer = module_from_spec(spec)
spec.loader.exec_module(transfer)
transfer.BLOCK = 160 * 1024**2
name = 'torch-2.8.0%2Bcu128-cp313-cp313-win_amd64.whl'
host = 'https://download.pytorch.org/whl/cu128/'
with urllib.request.urlopen(host + 'torch/', timeout=15) as response:
    index = response.read().decode('utf-8')
entries = re.findall(r'href="([^"]+)', index)
matches = [value for value in entries if name.lower() in value.lower()]
checksum = matches[0].split('#sha256=')[1] if matches and '#sha256=' in matches[0] else None
transfer.transfer(host + name, Path(os.environ['SHANHE_SDPO_WHEEL']), 3461390892, checksum, workers=4)
'@ | & $bootstrap -u -B -
if ($LASTEXITCODE) { throw 'PyTorch CUDA wheel acquisition failed.' }

$vision = 'https://download.pytorch.org/whl/cu128/torchvision-0.23.0%2Bcu128-cp313-cp313-win_amd64.whl'
& $uv pip install --python $python $wheel $vision 'trl==1.19.0' 'transformers==5.20.2' 'peft==0.21.2' 'bitsandbytes==0.48.2' 'accelerate==1.15.0' rasterio pyproj pillow
if ($LASTEXITCODE) { throw 'Installing the pinned SDPO runtime failed.' }

if ($WaitForProcess) {
    $prior = Get-Process -Id $WaitForProcess -ErrorAction SilentlyContinue
    if ($prior) { $prior | Wait-Process -Timeout 1800 }
}
$env:HF_HUB_OFFLINE = '1'
try {
    $body = @{model='qwen3.5:9b-q4_K_M';keep_alive=0} | ConvertTo-Json -Compress
    $null = Invoke-RestMethod 'http://127.0.0.1:11435/api/generate' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 25
} catch { Write-Warning $_.Exception.Message }
& $python -u -B -m shanhe.train.sdpo --tasks (Join-Path $runtime 'batch01\dali-raster-tasks.jsonl') `
    --adapter (Join-Path $runtime 'first-qlo-ra\checkpoint-000015') --output $out --variant qwen35 --steps 4
exit $LASTEXITCODE
