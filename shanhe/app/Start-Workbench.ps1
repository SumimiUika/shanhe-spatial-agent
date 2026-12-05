param(
    [string]$Python = 'shanhe/runtime/app-venv/Scripts/python.exe',
    [string]$Adapter,
    [string]$TrainingPython = 'work/local-vlm/training/venv/Scripts/python.exe',
    [ValidateSet('qwen35','qwen3vl')][string]$Variant = 'qwen35',
    [switch]$NeuralRetrieval
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
Push-Location -LiteralPath $ProjectRoot
try {
    $AppPython = (Resolve-Path -LiteralPath $Python).Path
    $env:PYTHONUTF8 = '1'
    if ($Adapter) {
        $env:SHANHE_SMALL_ADAPTER = (Resolve-Path -LiteralPath $Adapter).Path
        $env:SHANHE_SMALL_PYTHON = (Resolve-Path -LiteralPath $TrainingPython).Path
        $env:SHANHE_SMALL_VARIANT = $Variant
    }
    if ($NeuralRetrieval) {
        $env:SHANHE_RETRIEVAL_PYTHON = (Resolve-Path -LiteralPath $TrainingPython).Path
    }
    & $AppPython -B -m shanhe.app.server
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
