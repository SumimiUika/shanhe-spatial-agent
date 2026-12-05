param(
    [Parameter(Mandatory)][string]$Data,
    [Parameter(Mandatory)][string]$Output,
    [ValidateSet('qwen35', 'qwen3vl')][string]$Variant = 'qwen35',
    [switch]$Resume
)

$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$dataPath = (Resolve-Path -LiteralPath $Data).Path
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
$python = Join-Path $workspace 'work\local-vlm\training\venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'The local CUDA training environment is missing.'
}

[System.IO.Directory]::CreateDirectory($outputPath) | Out-Null
$timestamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fff')
$stdout = Join-Path $outputPath "train-$timestamp.out.log"
$stderr = Join-Path $outputPath "train-$timestamp.err.log"
$arguments = @('-B', '-m', 'shanhe.train.train', 'train', '--variant', $Variant,
    '--data', ('"' + $dataPath + '"'), '--output', ('"' + $outputPath + '"'))
if ($Resume) {
    $arguments += '--resume'
}
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_PROGRESS_BARS = '1'
$env:PYTORCH_CUDA_ALLOC_CONF = 'garbage_collection_threshold:0.8,max_split_size_mb:128'
$process = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $workspace `
    -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
$run = [ordered]@{
    pid = $process.Id
    started = (Get-Date).ToString('o')
    variant = $Variant
    data = $dataPath
    output = $outputPath
    stdout = $stdout
    stderr = $stderr
}
$run | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputPath "process-$timestamp.json") -Encoding utf8
$run | ConvertTo-Json
