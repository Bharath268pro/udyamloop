# Exports every slide of the deck to slides\slide-NN.png at 1920x1080 using PowerPoint.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$deck = Join-Path (Split-Path -Parent $here) "UdyamiSaathi_GHCI27_Round2.pptx"
$out = Join-Path $here "slides"
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue; New-Item -ItemType Directory $out | Out-Null
$pp = New-Object -ComObject PowerPoint.Application
try { $p = $pp.Presentations.Open($deck, $true, $false, $false)
  $i = 0; foreach ($sl in $p.Slides) { $i++; $sl.Export(("{0}\slide-{1:D2}.png" -f $out, $i), "PNG", 1920, 1080) }
  $p.Close(); "exported $i" } finally { $pp.Quit() }
