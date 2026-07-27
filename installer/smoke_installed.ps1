param(
  [Parameter(Mandatory = $true)]
  [string]$Prefix
)

$ErrorActionPreference = "Stop"

$python = Join-Path $Prefix "python.exe"
$criscross = Join-Path $Prefix "Scripts\criscross.exe"

if (-not (Test-Path $python)) { throw "python not found: $python" }
if (-not (Test-Path $criscross)) { throw "criscross CLI not found: $criscross" }

$env:CONDA_PREFIX = $Prefix
$env:PATH = "$(Join-Path $Prefix 'Scripts');$(Join-Path $Prefix 'Library\bin');$env:PATH"

$preds = Join-Path $env:TEMP "criscross-smoke-preds.csv"
if (Test-Path $preds) { Remove-Item -Force $preds }

Write-Host "Smoke: criscross predict --demo"
& $criscross predict --demo --out $preds
if ($LASTEXITCODE -ne 0) { throw "predict --demo failed (exit $LASTEXITCODE)" }
if (-not (Test-Path $preds)) { throw "preds output missing: $preds" }
Write-Host "OK: wrote $preds"

Write-Host "Smoke: locate bundled cas-offinder binary"
& $python -c @"
from criscross.offinder import locate_cas_offinder
path = locate_cas_offinder()
print('cas-offinder found:', path)
"@
if ($LASTEXITCODE -ne 0) {
  throw "locate_cas_offinder() failed — cas-offinder binary missing from installed wheel"
}
Write-Host "OK: cas-offinder binary found inside installed package."

Write-Host "Smoke: OpenCL via cas-offinder"
$smoke = Join-Path $PSScriptRoot "smoke_opencl.py"
& $python $smoke
$openclAvailable = ($LASTEXITCODE -eq 0)
if (-not $openclAvailable) {
  if ($env:GITHUB_ACTIONS -eq "true") {
    Write-Warning "OpenCL unavailable on GitHub Actions VM (common for Intel CPU OpenCL). predict --demo passed; test offinder on a real Windows PC."
  } else {
    throw "smoke_opencl failed (exit $LASTEXITCODE)"
  }
}

# --- End-to-end genome scan on the bundled sample data ---
# Uses sample_data/genome/ (a real GRCh38 chr22 slice) + sample_guide.fa (sg1).
# This exercises the full find_all_offtargets pipeline. The genome is passed as a
# DIRECTORY: the Windows cas-offinder binary calls opendir() on this path and
# cannot open a single file. The scan needs OpenCL, which is typically absent on
# CI runners, so it is skipped there.
$sampleGenome = Join-Path $PSScriptRoot "..\sample_data\genome"
$sampleGuide = Join-Path $PSScriptRoot "..\sample_data\sample_guide.fa"
if ((Test-Path $sampleGenome) -and (Test-Path $sampleGuide)) {
  if ($openclAvailable) {
    Write-Host "Smoke: end-to-end scan on sample_data (sg1, GRCh38 chr22 slice)"
    $scanOut = Join-Path $env:TEMP "criscross-smoke-scan.csv"
    if (Test-Path $scanOut) { Remove-Item -Force $scanOut }
    $env:CRISCROSS_SMOKE_GENOME = $sampleGenome
    $env:CRISCROSS_SMOKE_GUIDE = $sampleGuide
    $env:CRISCROSS_SMOKE_OUT = $scanOut
    & $python -c @"
import os
from criscross.offinder import find_all_offtargets
df = find_all_offtargets(
    fasta=os.environ['CRISCROSS_SMOKE_GENOME'],
    guides_fasta=os.environ['CRISCROSS_SMOKE_GUIDE'],
    output_csv=os.environ['CRISCROSS_SMOKE_OUT'],
    score=False,
    verbose=True,
)
n = len(df)
print('sample scan rows:', n)
assert n >= 1, 'expected at least one off-target hit in the sample genome'
assert (df['guide'] == 'GGACAGTAAGAAGGAAAAACAGG').any(), 'expected an sg1 hit'
print('OK: sample genome scan returned', n, 'hit(s)')
"@
    if ($LASTEXITCODE -ne 0) { throw "sample genome scan failed (exit $LASTEXITCODE)" }
    if (-not (Test-Path $scanOut)) { throw "sample scan output missing: $scanOut" }
    Write-Host "OK: end-to-end sample genome scan passed."
  } else {
    Write-Warning "Skipping end-to-end sample scan: OpenCL unavailable (expected on CI). Run it on a real Windows PC with the sample_data files."
  }
} else {
  Write-Warning "sample_data not found next to installer scripts; skipping end-to-end scan smoke."
}

# --- GUI artifact checks ---
$guiPyw = Join-Path $Prefix "criscross_gui.pyw"
$guiBat = Join-Path $Prefix "Scripts\CRISCross-GUI.bat"
$pythonw = Join-Path $Prefix "pythonw.exe"
$shortcutScript = Join-Path $Prefix "create_shortcut.ps1"

if (-not (Test-Path $guiPyw)) {
  throw "criscross_gui.pyw is missing from install prefix: $guiPyw"
}
Write-Host "OK: criscross_gui.pyw found."

if (-not (Test-Path $guiBat)) {
  throw "CRISCross-GUI.bat is missing from Scripts: $guiBat"
}
Write-Host "OK: CRISCross-GUI.bat found."

if (-not (Test-Path $shortcutScript)) {
  throw "create_shortcut.ps1 is missing from install prefix: $shortcutScript"
}
Write-Host "OK: create_shortcut.ps1 found."

$iconFile = Join-Path $Prefix "criscross.ico"
if (-not (Test-Path $iconFile)) {
  throw "criscross.ico is missing from install prefix: $iconFile"
}
Write-Host "OK: criscross.ico found."

# Shortcut creation is best-effort in post_install (a headless/service context
# may have no Desktop), so report rather than fail.
$manifest = Join-Path $Prefix ".criscross_shortcuts"
if (Test-Path $manifest) {
  $links = Get-Content $manifest | Where-Object { $_ -and (Test-Path $_) }
  Write-Host "OK: $($links.Count) shortcut(s) created:"
  $links | ForEach-Object { Write-Host "     $_" }
  $desktop = $links | Where-Object { $_ -like "*Desktop*" }
  if (-not $desktop) {
    Write-Warning "No Desktop shortcut recorded (expected on a CI runner with no interactive desktop)."
  }
} else {
  Write-Warning "No shortcut manifest at $manifest - shortcuts were not created."
}

if (-not (Test-Path $pythonw)) {
  Write-Warning "pythonw.exe not found at $pythonw — GUI will open a console window."
} else {
  Write-Host "OK: pythonw.exe found."
}

& $python -m py_compile $guiPyw
if ($LASTEXITCODE -ne 0) {
  throw "criscross_gui.pyw failed syntax check"
}
Write-Host "OK: criscross_gui.pyw syntax valid."

Write-Host "All smoke tests passed."
