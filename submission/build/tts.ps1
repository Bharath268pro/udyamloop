# Speaks each line of narration.txt (one scene per line) into audio\scene-NN.wav with a Windows voice.
param([string]$Voice = "Microsoft Zira Desktop", [int]$Rate = 0)
Add-Type -AssemblyName System.Speech
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$dir = Join-Path $here "audio"
New-Item -ItemType Directory -Force $dir | Out-Null
$lines = Get-Content (Join-Path $here "narration.txt") -Encoding UTF8
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice($Voice); $s.Rate = $Rate
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
for ($i = 0; $i -lt $lines.Count; $i++) {
  $s.SetOutputToWaveFile((Join-Path $dir ("scene-{0:D2}.wav" -f ($i + 1))), $fmt)
  $s.Speak($lines[$i])
}
$s.SetOutputToNull(); $s.Dispose()
"spoke $($lines.Count) scenes"
