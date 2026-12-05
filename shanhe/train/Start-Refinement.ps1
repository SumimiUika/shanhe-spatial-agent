param(
    [string]$Directory = 'shanhe/runtime/batch01',
    [Parameter(Mandatory)][string]$Adapter,
    [Parameter(Mandatory)][string]$Output,
    [ValidateSet('qwen35', 'qwen3vl')][string]$Variant = 'qwen35',
    [string]$Ollama = 'http://127.0.0.1:11435',
    [string]$Model = 'qwen3.5:9b-q4_K_M',
    [int]$GepaBudget = 24,
    [switch]$IncludeVision,
    [switch]$RunSdpo,
    [switch]$Detach
)

$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$dataPath = (Resolve-Path -LiteralPath $Directory).Path
$adapterPath = (Resolve-Path -LiteralPath $Adapter).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
[System.IO.Directory]::CreateDirectory($out) | Out-Null

if ($Detach) {
    $shell = (Get-Process -Id $PID).Path
    $arguments = @('-NoProfile', '-File', ('"' + $PSCommandPath + '"'), '-Directory', ('"' + $dataPath + '"'),
        '-Adapter', ('"' + $adapterPath + '"'), '-Output', ('"' + $out + '"'), '-Variant', $Variant,
        '-Ollama', ('"' + $Ollama + '"'), '-Model', ('"' + $Model + '"'), '-GepaBudget', $GepaBudget)
    if ($IncludeVision) { $arguments += '-IncludeVision' }
    if ($RunSdpo) { $arguments += '-RunSdpo' }
    $process = Start-Process -FilePath $shell -ArgumentList $arguments -WorkingDirectory $workspace -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $out 'queue.out.log') -RedirectStandardError (Join-Path $out 'queue.err.log') -PassThru
    Set-Content -LiteralPath (Join-Path $out 'queue.pid') -Value $process.Id -Encoding utf8
    Write-Output "Refinement queue PID $($process.Id) at $out"
    return
}

$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_PROGRESS_BARS = '1'
$env:PYTORCH_CUDA_ALLOC_CONF = 'garbage_collection_threshold:0.8,max_split_size_mb:128'
$trainingPython = Join-Path $workspace 'work\local-vlm\training\venv\Scripts\python.exe'
$refinementPython = Join-Path $workspace 'shanhe\runtime\refinement-venv\Scripts\python.exe'
Set-Location -LiteralPath $workspace

function Write-Stage([string]$Name, [string]$Status, [int]$ExitCode = 0) {
    $entry = [ordered]@{ stage = $Name; status = $Status; exit_code = $ExitCode; date = (Get-Date).ToString('o') }
    Add-Content -LiteralPath (Join-Path $out 'stages.jsonl') -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8
}

function Release-OllamaModel {
    try {
        $running = Invoke-RestMethod -Uri "$Ollama/api/ps" -TimeoutSec 3
        if ($running.models | Where-Object name -eq $Model) {
            $request = @{ model = $Model; keep_alive = 0 } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri "$Ollama/api/generate" -Method Post -ContentType 'application/json' -Body $request -TimeoutSec 30 | Out-Null
        }
    } catch {
        Write-Warning "Ollama residency probe: $($_.Exception.Message)"
    }
}

Release-OllamaModel
$dpoArgs = @('-B', '-m', 'shanhe.train.dpo', '--data', (Join-Path $dataPath 'verified-frozen.jsonl'),
    '--adapter', $adapterPath, '--output', (Join-Path $out 'dpo'), '--variant', $Variant)
if ($IncludeVision) { $dpoArgs += '--include-vision' }
Write-Stage 'dpo' 'started'
& $trainingPython @dpoArgs
$code = $LASTEXITCODE
Write-Stage 'dpo' $(if ($code -eq 0) { 'completed' } else { 'failed' }) $code

Write-Stage 'gepa' 'started'
& $refinementPython -B -m shanhe.train.gepa --train (Join-Path $dataPath 'tasks-train.jsonl') `
    --development (Join-Path $dataPath 'tasks-development.jsonl') --test (Join-Path $dataPath 'tasks-test.jsonl') `
    --output (Join-Path $out 'gepa-spatial') --family spatial --budget $GepaBudget --train-limit 8 --eval-limit 5 `
    --host $Ollama --model $Model
$code = $LASTEXITCODE
Write-Stage 'gepa' $(if ($code -eq 0) { 'completed' } else { 'failed' }) $code
Release-OllamaModel

if ($RunSdpo) {
    Write-Stage 'sdpo' 'started'
    & $refinementPython -B -m shanhe.train.sdpo --tasks (Join-Path $dataPath 'dali-raster-tasks.jsonl') `
        --adapter $adapterPath --output (Join-Path $out 'sdpo') --variant $Variant --steps 4
    $code = $LASTEXITCODE
    Write-Stage 'sdpo' $(if ($code -eq 0) { 'completed' } else { 'failed' }) $code
}
