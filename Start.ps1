# Start the workbench from a checkout. A model is optional for maps, search and replay.
[CmdletBinding()]
param(
    [string]$Python,
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [string]$DataRoot,
    [string]$OllamaUrl,
    [string]$Model,
    [string]$SmallModel,
    [string]$Adapter,
    [string]$TrainingPython,
    [string]$Base,
    [ValidateSet('qwen35', 'qwen3vl')][string]$Variant = 'qwen35',
    [string]$RetrievalPython,
    [string]$RetrievalModels,
    [switch]$Demo,
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
$Project = $PSScriptRoot
$Settings = @{
    PYTHONUTF8 = '1'
    SHANHE_PORT = [string]$Port
}
if ($Demo) {
    if ($Model -or $SmallModel -or $OllamaUrl -or $Adapter -or $TrainingPython -or $Base -or $RetrievalPython -or $RetrievalModels) {
        throw 'Run -Demo by itself for model-free playback, or omit it to configure models.'
    }
    $Settings.SHANHE_DEMO_ONLY = '1'
}

function Resolve-Python([string]$Value) {
    $Path = Get-Command -Name $Value -CommandType Application -ErrorAction SilentlyContinue
    if (!$Path) { throw "Python executable was not found at '$Value'." }
    return $Path.Source
}

function Find-AppPython {
    $Launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($Launcher) {
        foreach ($Version in '-3.13', '-3.12', '-3.11', '-3') {
            try {
                $Candidate = & $Launcher.Source $Version -c 'import sys; assert sys.version_info >= (3, 11); print(sys.executable)' 2>$null
            }
            catch {
                continue
            }
            if ($LASTEXITCODE -eq 0 -and $Candidate) { return $Candidate }
        }
    }
    $Candidates = Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\WindowsApps\python.exe' }
    foreach ($PathPython in $Candidates) {
        & $PathPython.Source -c 'import sys; sys.exit(sys.version_info < (3, 11))'
        if ($LASTEXITCODE -eq 0) { return $PathPython.Source }
    }
    throw 'Install Python 3.11 or later, add it to PATH and run Start.ps1 again.'
}

function Resolve-Folder([string]$Path, [string]$Purpose) {
    if (!(Test-Path -LiteralPath $Path -PathType Container)) {
        throw "$Purpose directory was not found at '$Path'."
    }
    return (Resolve-Path -LiteralPath $Path).Path
}

function Invoke-PythonCheck([string]$Interpreter, [string]$Code, [string]$Failure) {
    & $Interpreter -B -c $Code
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

Push-Location -LiteralPath $Project
try {
    if (!$DataRoot) { $DataRoot = $env:SHANHE_DATA_ROOT }
    if (!$DataRoot) {
        $DataRoot = 'xuxiake-data'
        if (!(Test-Path -LiteralPath $DataRoot) -and (Test-Path -LiteralPath 'xuxiake-data.zip')) {
            Expand-Archive -LiteralPath 'xuxiake-data.zip' -DestinationPath $Project
        }
    }
    $Settings.SHANHE_DATA_ROOT = Resolve-Folder $DataRoot 'Source data'
    foreach ($Required in 'classmate-selected-places.geojson', 'museum-xuxiake-candidates.geojson', 'playback-index.json', 'museum-text', 'museum-extras', 'classmate-materials') {
        if (!(Test-Path -LiteralPath (Join-Path $Settings.SHANHE_DATA_ROOT $Required))) {
            throw "Source data is incomplete. Restore '$Required' under '$($Settings.SHANHE_DATA_ROOT)'."
        }
    }

    $Managed = !$Python -and !(Test-Path -LiteralPath 'shanhe/runtime/app-venv/Scripts/python.exe')
    $Requirements = 'shanhe/app/requirements.txt'
    if ($Managed) {
        $Python = Join-Path $Project '.venv/Scripts/python.exe'
        if (!(Test-Path -LiteralPath $Python -PathType Leaf)) {
            $SystemPython = Find-AppPython
            & $SystemPython -m venv '.venv'
            if ($LASTEXITCODE -ne 0) { throw 'Could not create the application environment in .venv.' }
        }
        $Stamp = '.venv/.shanhe-app-requirements'
        $Expected = (Get-FileHash -LiteralPath $Requirements -Algorithm SHA256).Hash
        if (!(Test-Path -LiteralPath $Stamp) -or (Get-Content -LiteralPath $Stamp -Raw).Trim() -ne $Expected) {
            & $Python -m pip install -r $Requirements
            if ($LASTEXITCODE -ne 0) { throw 'Application dependencies could not be installed. Check the pip output and retry.' }
            Set-Content -LiteralPath $Stamp -Value $Expected -Encoding Ascii
        }
    } elseif (!$Python) {
        $Python = 'shanhe/runtime/app-venv/Scripts/python.exe'
    }
    $AppPython = Resolve-Python $Python
    Invoke-PythonCheck $AppPython 'import sys; assert sys.version_info >= (3, 11); import fastapi, uvicorn, mcp, rasterio, pyproj; from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver' 'The application interpreter needs Python 3.11+ and the packages from shanhe/app/requirements.txt.'

    if (($Base -or $TrainingPython) -and !$Adapter) { throw 'Use -Base and -TrainingPython with -Adapter.' }
    if ($Adapter) {
        if ($SmallModel) { throw 'Choose either -Adapter or -SmallModel for the small-model route.' }
        if (!$TrainingPython -or !$Base) { throw '-Adapter requires -TrainingPython and -Base for its matching local model.' }
        $Settings.SHANHE_SMALL_ADAPTER = Resolve-Folder $Adapter 'Adapter checkpoint'
        $Settings.SHANHE_SMALL_BASE = Resolve-Folder $Base 'Base model'
        foreach ($Required in 'adapter_config.json', 'adapter_model.safetensors') {
            if (!(Test-Path -LiteralPath (Join-Path $Settings.SHANHE_SMALL_ADAPTER $Required) -PathType Leaf)) {
                throw "Adapter checkpoint is missing '$Required'. Use a complete checkpoint."
            }
        }
        if (!(Test-Path -LiteralPath (Join-Path $Settings.SHANHE_SMALL_BASE 'config.json')) -or !(Get-ChildItem -LiteralPath $Settings.SHANHE_SMALL_BASE -Filter '*.safetensors' -File)) {
            throw 'Base model must contain its local config.json and safetensors weights.'
        }
        $Settings.SHANHE_SMALL_VARIANT = $Variant
        $Settings.SHANHE_SMALL_MODEL = $null
        $Settings.SHANHE_SMALL_PYTHON = Resolve-Python $TrainingPython
        Invoke-PythonCheck $Settings.SHANHE_SMALL_PYTHON 'import torch, peft, bitsandbytes; from transformers import AutoModelForImageTextToText; assert torch.cuda.is_available() and torch.cuda.is_bf16_supported()' 'The adapter interpreter needs its training dependencies and a BF16-capable CUDA device.'
    }
    if ($SmallModel) { $Settings.SHANHE_SMALL_MODEL = $SmallModel }

    if ($RetrievalModels -and !$RetrievalPython) { throw '-RetrievalModels requires -RetrievalPython.' }
    if ($RetrievalPython) {
        if (!$RetrievalModels) {
            $Runtime = if ($env:SHANHE_RUNTIME) { $env:SHANHE_RUNTIME } else { 'shanhe/runtime' }
            $RetrievalModels = if ($env:SHANHE_RETRIEVAL_MODELS) { $env:SHANHE_RETRIEVAL_MODELS } else { Join-Path $Runtime 'retrieval-models' }
        }
        $Settings.SHANHE_RETRIEVAL_PYTHON = Resolve-Python $RetrievalPython
        $Settings.SHANHE_RETRIEVAL_MODELS = Resolve-Folder $RetrievalModels 'Retrieval model'
        foreach ($Name in 'bge-m3', 'bge-reranker-v2-m3', 'Qwen3-VL-Embedding-2B', 'Qwen3-VL-Reranker-2B') {
            if (!(Test-Path -LiteralPath (Join-Path $Settings.SHANHE_RETRIEVAL_MODELS "$Name/config.json"))) {
                throw "Retrieval model '$Name' is missing. Restore the retrieval model pack."
            }
        }
        $LocalLib = if ($env:SHANHE_RETRIEVAL_LIB) { $env:SHANHE_RETRIEVAL_LIB } else { Join-Path (Split-Path $Settings.SHANHE_RETRIEVAL_MODELS) 'retrieval-lib' }
        $PreviousPythonPath = $env:PYTHONPATH
        try {
            if (Test-Path -LiteralPath $LocalLib -PathType Container) {
                $env:PYTHONPATH = (@((Resolve-Path -LiteralPath $LocalLib).Path, $PreviousPythonPath) | Where-Object { $_ }) -join [IO.Path]::PathSeparator
            }
            Invoke-PythonCheck $Settings.SHANHE_RETRIEVAL_PYTHON 'import torch, transformers, sentence_transformers' 'The retrieval interpreter needs PyTorch, Transformers and Sentence Transformers.'
        }
        finally {
            $env:PYTHONPATH = $PreviousPythonPath
        }
    }
    if ($Model -or $SmallModel -or $OllamaUrl -or $Adapter) {
        if (!$Model) { $Model = if ($env:SHANHE_LARGE_MODEL) { $env:SHANHE_LARGE_MODEL } else { 'qwen3.5:9b-q4_K_M' } }
        if (!$OllamaUrl) { $OllamaUrl = if ($env:SHANHE_OLLAMA_URL) { $env:SHANHE_OLLAMA_URL } else { 'http://127.0.0.1:11435' } }
        $Endpoint = $OllamaUrl.TrimEnd('/')
        try { $Tags = Invoke-RestMethod -Uri "$Endpoint/api/tags" -TimeoutSec 5 }
        catch { throw 'Ollama did not respond. Start the chosen Ollama service and check its address.' }
        foreach ($Name in @($Model, $SmallModel) | Where-Object { $_ }) {
            if ($Name -cnotin $Tags.models.name) {
                throw "The Ollama service does not have '$Name'. Restore the model pack or pass the exact installed tag."
            }
        }
        $Settings.SHANHE_OLLAMA_URL = $Endpoint
        $Settings.SHANHE_LARGE_MODEL = $Model
        $Settings.SHANHE_DEMO_ONLY = '0'
        Write-Host "Ollama ready ($Model)."
    }

    if ($Check) {
        Write-Host "Configuration checked for http://127.0.0.1:$Port/"
        return
    }
    Write-Host "Starting the workbench at http://127.0.0.1:$Port/"
    $Previous = @{}
    try {
        foreach ($Key in $Settings.Keys) {
            $Previous[$Key] = [Environment]::GetEnvironmentVariable($Key)
            [Environment]::SetEnvironmentVariable($Key, $Settings[$Key])
        }
        & $AppPython -B -m shanhe.app.server
        if ($LASTEXITCODE -ne 0) { throw "The workbench exited with code $LASTEXITCODE." }
    }
    finally {
        foreach ($Key in $Previous.Keys) { [Environment]::SetEnvironmentVariable($Key, $Previous[$Key]) }
    }
}
finally {
    Pop-Location
}
