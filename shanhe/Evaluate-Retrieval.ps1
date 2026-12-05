param([int]$WaitForProcess)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
$runtime = Join-Path $PSScriptRoot 'runtime'
if ($WaitForProcess) {
    $prior = Get-Process -Id $WaitForProcess -ErrorAction SilentlyContinue
    if ($prior) { $prior | Wait-Process }
}
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:PYTHONPATH = Join-Path $runtime 'retrieval-lib'
$env:OMP_NUM_THREADS = '5'
$python = Join-Path $root 'work\local-vlm\training\venv\Scripts\python.exe'
try {
    $body = @{model='qwen3.5:9b-q4_K_M';keep_alive=0} | ConvertTo-Json -Compress
    $null = Invoke-RestMethod 'http://127.0.0.1:11435/api/generate' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 20
} catch { Write-Warning $_.Exception.Message }
& $python -u -B -m shanhe.retrieval_eval --neural --device cuda
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python -u -B -m shanhe.archive_release --with-source
