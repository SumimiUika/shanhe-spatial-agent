param([int]$WaitForProcess)

$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
$env:PYTHONUTF8 = '1'
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$runtime = Join-Path $PSScriptRoot 'runtime'
$batch = Join-Path $runtime 'batch02'
if (!(Test-Path -LiteralPath (Join-Path $batch 'tasks-train.jsonl'))) {
    & $python -u -B -m shanhe.trajectories prepare-extended --directory $batch
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
$count = @([System.IO.File]::ReadAllLines((Join-Path $batch 'tasks-train.jsonl'))).Count
if ($WaitForProcess) {
    $prior = Get-Process -Id $WaitForProcess -ErrorAction SilentlyContinue
    if ($prior) { $prior | Wait-Process }
}
$initial = Join-Path $runtime 'first-qlo-ra\checkpoint-000015'
& (Join-Path $PSScriptRoot 'Run-FirstBatch.ps1') -BatchName 'batch02' -RunName 'second-qlo-ra' `
    -StudentLimit $count -Target 120 -InitialAdapter $initial
