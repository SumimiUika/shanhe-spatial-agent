param(
    [Parameter(Mandatory = $true)][string]$Plan,
    [Parameter(Mandatory = $true)][string]$Output
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$bridge = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetGenericArguments().Count -eq 1 -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
if (!$bridge) { throw 'Windows speech async bridge is unavailable.' }
$awaitSpeech = $bridge.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
$voices = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
$voice = $voices | Where-Object { $_.Language -eq 'zh-CN' -and $_.Id -match 'Huihui' } | Select-Object -First 1
if (!$voice) { $voice = $voices | Where-Object { $_.Language -eq 'zh-CN' } | Select-Object -First 1 }
if (!$voice) { throw 'No installed zh-CN speech voice is available.' }
$speaker = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::new()
try {
    $speaker.Voice = $voice
    $null = New-Item -ItemType Directory -Path $Output -Force
    $items = Get-Content -LiteralPath $Plan -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($item in $items) {
        if ($item.key -notmatch '^[a-z0-9-]+$') { throw 'Invalid speech clip identifier.' }
        $operation = $speaker.SynthesizeTextToStreamAsync($item.text)
        $task = $awaitSpeech.Invoke($null, @($operation))
        $task.Wait()
        $projected = $task.Result
        $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($projected)
        $file = [System.IO.File]::Create((Join-Path $Output ($item.key + '.wav')))
        try { $stream.CopyTo($file) } finally { $file.Dispose(); $stream.Dispose(); $projected.Dispose() }
    }
    Write-Output $voice.DisplayName
}
finally { $speaker.Dispose() }
