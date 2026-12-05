param([int]$WaitForProcess)

$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
Set-Location -LiteralPath $workspace
$runtime = Join-Path $workspace 'shanhe\runtime'
$output = Join-Path $runtime 'refinement-retry'
$null = New-Item -ItemType Directory -Force -Path $output
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_PROGRESS_BARS = '1'
$env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache'
$env:UV_HTTP_TIMEOUT = '180'
$refinement = Join-Path $runtime 'refinement-venv\Scripts\python.exe'
$sdpoRoot = Join-Path $runtime 'sdpo-venv'
$sdpo = Join-Path $sdpoRoot 'Scripts\python.exe'
$python313 = (& $refinement -c 'import sys; print(sys._base_executable)').Trim()
$uv = (Get-Command uv -CommandType Application | Select-Object -First 1).Source
$torchWheel = 'https://download-r2.pytorch.org/whl/cu128/torch-2.8.0%2Bcu128-cp313-cp313-win_amd64.whl'
$visionWheel = 'https://download-r2.pytorch.org/whl/cu128/torchvision-0.23.0%2Bcu128-cp313-cp313-win_amd64.whl'

if (!(Test-Path -LiteralPath $sdpo)) {
    & $uv venv --python $python313 $sdpoRoot
    if ($LASTEXITCODE) { throw 'Cannot create the separate SDPO environment.' }
}
$sdpoSetup = Start-Process -FilePath $uv -ArgumentList @('pip','install','--python',('"'+$sdpo+'"'),
    $torchWheel,$visionWheel,'trl==1.19.0','transformers==5.20.2','peft==0.21.2','bitsandbytes==0.48.2',
    'accelerate==1.15.0','rasterio','pyproj','pillow') -WindowStyle Hidden -WorkingDirectory $workspace `
    -RedirectStandardOutput (Join-Path $output 'sdpo-install.out.log') `
    -RedirectStandardError (Join-Path $output 'sdpo-install.err.log') -PassThru

if ($WaitForProcess) {
    $prior = Get-Process -Id $WaitForProcess -ErrorAction SilentlyContinue
    if ($prior) { $prior | Wait-Process -Timeout 1800 }
}
$data = Join-Path $runtime 'batch01'
$adapter = Join-Path $runtime 'first-qlo-ra\checkpoint-000015'

function Stage([string]$Name, [string]$Status, [int]$Code=0) {
    @{stage=$Name;status=$Status;exit_code=$Code;date=(Get-Date).ToString('o')} | ConvertTo-Json -Compress |
        Add-Content -LiteralPath (Join-Path $output 'stages.jsonl') -Encoding utf8
}

Stage 'gepa' 'started'
& $refinement -B -m shanhe.train.gepa --train (Join-Path $data 'tasks-train.jsonl') `
    --development (Join-Path $data 'tasks-development.jsonl') --test (Join-Path $data 'tasks-test.jsonl') `
    --output (Join-Path $output 'gepa-spatial') --family spatial --budget 24 --train-limit 8 --eval-limit 5 `
    --host http://127.0.0.1:11435 --model qwen3.5:9b-q4_K_M
$code = $LASTEXITCODE
Stage 'gepa' $(if ($code -eq 0) { 'completed' } else { 'failed' }) $code

try {
    $body = @{model='qwen3.5:9b-q4_K_M';keep_alive=0} | ConvertTo-Json -Compress
    $null = Invoke-RestMethod 'http://127.0.0.1:11435/api/generate' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 30
} catch { Write-Warning $_.Exception.Message }

Stage 'sdpo_dependency' 'waiting'
$sdpoSetup | Wait-Process -Timeout 1800
$sdpoSetup.Refresh()
if ($sdpoSetup.ExitCode -ne 0) {
    Stage 'sdpo_dependency' 'failed' $sdpoSetup.ExitCode
    exit $sdpoSetup.ExitCode
}
Stage 'sdpo' 'started'
& $sdpo -B -m shanhe.train.sdpo --tasks (Join-Path $data 'dali-raster-tasks.jsonl') --adapter $adapter `
    --output (Join-Path $output 'sdpo') --variant qwen35 --steps 4
$code = $LASTEXITCODE
Stage 'sdpo' $(if ($code -eq 0) { 'completed' } else { 'failed' }) $code
