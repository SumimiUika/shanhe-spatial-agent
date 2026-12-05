param(
    [ValidateSet('qwen35','qwen3vl')][string]$Variant = 'qwen35',
    [int]$StudentLimit = 84,
    [int]$Target = 60,
    [string]$TrainingInterpreter,
    [string]$GeographyInterpreter,
    [string]$BatchName = 'batch01',
    [string]$RunName = 'first-qlo-ra',
    [string]$InitialAdapter,
    [switch]$WaitForStudent
)

$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
$runtime = Join-Path $PSScriptRoot 'runtime'
$batch = Join-Path $runtime $BatchName
$trainPython = if ($TrainingInterpreter) { $TrainingInterpreter } else { Join-Path $workspace 'work\local-vlm\training\venv\Scripts\python.exe' }
$geoPython = if ($GeographyInterpreter) { $GeographyInterpreter } else { (Get-Command python -CommandType Application | Select-Object -First 1).Source }
$ollama = Join-Path $workspace 'work\local-vlm\runtime\ollama.exe'
$run = Join-Path $runtime $RunName
$null = New-Item -ItemType Directory -Path $batch -Force
$PID | Set-Content -LiteralPath (Join-Path $batch 'pipeline.pid')
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:OLLAMA_HOST = '127.0.0.1:11435'
$env:OLLAMA_MODELS = Join-Path $workspace 'models-ready\ollama'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NOPRUNE = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_FLASH_ATTENTION = '1'
$env:OLLAMA_KV_CACHE_TYPE = 'q8_0'
$env:OLLAMA_CONTEXT_LENGTH = '4096'
$endpoint = 'http://127.0.0.1:11435'
$model = 'qwen3.5:9b-q4_K_M'

function Run-Python([string]$program, [string[]]$options) {
    & $program -u -B @options
    if ($LASTEXITCODE -ne 0) { throw "Python stage failed: $($options -join ' ') ($LASTEXITCODE)" }
}

function Get-RowCount([string]$path) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { return 0 }
    return @([System.IO.File]::ReadAllLines($path)).Count
}

function Ping-Ollama {
    try { return (Invoke-RestMethod "$endpoint/api/version" -TimeoutSec 2).version } catch { return $null }
}

if (!(Test-Path -LiteralPath (Join-Path $batch 'tasks-train.jsonl'))) {
    Run-Python $geoPython @('-m','shanhe.trajectories','prepare','--directory',$batch)
}
if (!(Test-Path -LiteralPath (Join-Path $batch 'eval-test.jsonl'))) {
    Run-Python $geoPython @('-m','shanhe.trajectories','evalset','--directory',$batch)
}

$students = Join-Path $batch 'student.jsonl'
if ($WaitForStudent) {
    $deadline = [DateTime]::UtcNow.AddMinutes(35)
    while ((Get-RowCount $students) -lt $StudentLimit) {
        if ([DateTime]::UtcNow -gt $deadline) { throw "Student stages did not yield $StudentLimit rows. See student.log." }
        Start-Sleep -Seconds 5
    }
    Start-Sleep -Seconds 3
} else {
    $studentOptions = @('-m','shanhe.trajectories','student','--directory',$batch,'--variant',$Variant,'--limit',"$StudentLimit")
    if ($InitialAdapter) { $studentOptions += @('--student-adapter', $InitialAdapter) }
    Run-Python $trainPython $studentOptions
}

$verified = Join-Path $batch 'verified.jsonl'
if ((Get-RowCount $verified) -lt $Target) {
    if (!(Ping-Ollama)) {
        $null = Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden -WorkingDirectory $workspace `
            -RedirectStandardOutput (Join-Path $batch 'teacher.ollama.out.log') -RedirectStandardError (Join-Path $batch 'teacher.ollama.err.log') -PassThru
        for ($attempt = 0; $attempt -lt 24 -and !(Ping-Ollama); $attempt++) { Start-Sleep -Milliseconds 500 }
    }
    if (!(Ping-Ollama)) { throw 'Local Ollama health check failed.' }
    try {
        Run-Python $geoPython @('-m','shanhe.trajectories','teacher','--directory',$batch,'--limit',"$StudentLimit",'--target',"$Target",'--model',$model)
    } finally {
        $body = @{model=$model; keep_alive=0} | ConvertTo-Json -Compress
        $null = Invoke-RestMethod "$endpoint/api/generate" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 30
    }
}

if ((Get-RowCount $verified) -lt $Target) { throw "Verified batch is too small. Inspect $batch." }
$frozen = Join-Path $batch 'verified-frozen.jsonl'
if (!(Test-Path -LiteralPath $frozen)) { Copy-Item -LiteralPath $verified -Destination $frozen }
$arguments = @('-m','shanhe.train.train','train','--variant',$Variant,'--data',$frozen,'--output',$run,
    '--minimum-rows',"$Target",'--epochs','1','--accumulate','4','--checkpoint-every','3')
if ($InitialAdapter) { $arguments += @('--adapter', $InitialAdapter) }
if (Test-Path -LiteralPath (Join-Path $run 'config.json')) { $arguments += '--resume' }
Run-Python $trainPython $arguments
