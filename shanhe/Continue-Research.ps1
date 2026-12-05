param([switch]$RefinementOnly, [switch]$CasesOnly, [int]$WaitForProcess)

$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
$runtime = Join-Path $PSScriptRoot 'runtime'
$appPython = Join-Path $runtime 'app-venv\Scripts\python.exe'
$evidencePython = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$adapter = Join-Path $runtime 'first-qlo-ra\checkpoint-000015'
$env:PYTHONUTF8 = '1'
$env:SHANHE_SMALL_ADAPTER = $adapter
$env:SHANHE_SMALL_PYTHON = Join-Path $workspace 'work\local-vlm\training\venv\Scripts\python.exe'
$env:SHANHE_SMALL_VARIANT = 'qwen35'
if ($WaitForProcess) {
    $prior = Get-Process -Id $WaitForProcess -ErrorAction SilentlyContinue
    if ($prior) { $prior | Wait-Process -Timeout 1800 }
}

if (!$RefinementOnly) {
    $pidPath = Join-Path $runtime 'workbench.pid'
    if (Test-Path -LiteralPath $pidPath) {
        $oldId = [int](Get-Content -LiteralPath $pidPath)
        $old = Get-CimInstance Win32_Process -Filter "ProcessId=$oldId"
        if ($old.CommandLine -match '-m shanhe\.app\.server') { Stop-Process -Id $oldId -ErrorAction SilentlyContinue }
    }
    $appProcess = Start-Process -FilePath $appPython -ArgumentList @('-u','-B','-m','shanhe.app.server') -WindowStyle Hidden `
        -WorkingDirectory $workspace -RedirectStandardOutput (Join-Path $runtime 'workbench.restart.out.log') `
        -RedirectStandardError (Join-Path $runtime 'workbench.restart.err.log') -PassThru
    $appProcess.Id | Set-Content -LiteralPath $pidPath
    $healthy = $false
    for ($attempt = 0; $attempt -lt 16; $attempt++) {
        try {
            $null = Invoke-RestMethod 'http://127.0.0.1:8765/api/health' -TimeoutSec 3
            $healthy = $true
            break
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if ($healthy) {
        & $evidencePython -u -B -m shanhe.live_demo
        & $evidencePython -u -B -m shanhe.demo_assets
    } else {
        Write-Warning 'Workbench health check failed. See workbench.restart.err.log.'
    }
}

if (!$CasesOnly) {
    & (Join-Path $PSScriptRoot 'train\Start-Refinement.ps1') -Adapter $adapter -Output (Join-Path $runtime 'refinement-first') -IncludeVision -RunSdpo
}
& $evidencePython -u -B -m shanhe.archive_release --with-source
