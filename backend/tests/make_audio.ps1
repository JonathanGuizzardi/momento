# Makes tests/audio/<id>.wav for each phrase in phrases.json using Windows text-to-speech.
# Format: 16 kHz, mono, 16-bit (same as the real device).
# Run from the backend/ folder:  powershell -File tests\make_audio.ps1
# You can replace any file with a real DJI recording of you saying the phrase.

Add-Type -AssemblyName System.Speech

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$outDir = Join-Path $here "audio"
New-Item -ItemType Directory -Force $outDir | Out-Null

$data = Get-Content (Join-Path $here "phrases.json") -Raw | ConvertFrom-Json
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)

foreach ($phrase in $data.phrases) {
    $path = Join-Path $outDir "$($phrase.id).wav"
    $voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $voice.SetOutputToWaveFile($path, $format)
    $voice.Speak($phrase.text)
    $voice.Dispose()
    Write-Output "Wrote $path"
}
