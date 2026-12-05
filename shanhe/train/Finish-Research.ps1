param([int]$WaitForProcess)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
Set-Location -LiteralPath $root
$runtime = Join-Path $root 'shanhe\runtime'
if ($WaitForProcess) {
    $prior = Get-Process -Id $WaitForProcess -ErrorAction SilentlyContinue
    if ($prior) { $prior | Wait-Process }
}

$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$sdpo = Join-Path $runtime 'sdpo-venv\Scripts\python.exe'
$adapter = Join-Path $runtime 'first-qlo-ra\checkpoint-000015'
$url = 'http://127.0.0.1:11435'
try {
    $body = @{model='qwen3.5:9b-q4_K_M';keep_alive=0} | ConvertTo-Json -Compress
    $null = Invoke-RestMethod "$url/api/generate" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 25
} catch { Write-Warning $_.Exception.Message }

& $sdpo -u -B -m shanhe.train.sdpo --tasks (Join-Path $runtime 'batch01\dali-raster-tasks.jsonl') `
    --adapter $adapter --output (Join-Path $runtime 'sdpo-verified') --variant qwen35 --steps 4
if ($LASTEXITCODE) { Write-Warning "SDPO ended with exit code $LASTEXITCODE; see sdpo-verified/metrics.jsonl." }

& (Join-Path $root 'shanhe\Continue-Research.ps1') -CasesOnly
