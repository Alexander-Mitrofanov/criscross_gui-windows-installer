param(
  [string]$CriscrossWheelPath = "",
  [string]$OutDir = "",
  [string]$PythonVersion = "3.11"
)

$ErrorActionPreference = "Stop"
$installerRoot = $PSScriptRoot
$repoRoot = Split-Path -Parent $installerRoot

if (-not $OutDir) {
  $OutDir = $installerRoot
}

if (-not (Get-Command conda -ErrorAction SilentlyContinue)) {
  throw "conda not found on PATH"
}

if (-not $CriscrossWheelPath) {
  $dist = Join-Path $repoRoot "criscross\dist"
  $wheel = Get-ChildItem -Path $dist -Filter "criscross-*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($null -eq $wheel) {
    throw "criscross wheel not found under $dist — build it first: cd criscross && python -m build --wheel"
  }
  $CriscrossWheelPath = $wheel.FullName
} elseif (-not (Test-Path $CriscrossWheelPath)) {
  throw "criscross wheel not found: $CriscrossWheelPath"
}

$wheelPath = (Resolve-Path $CriscrossWheelPath).Path
# hatchling builds criscross as a pure-Python wheel, so the expected tag is
# py3-none-any; a cp3XX tag would mean something unexpected produced it.
if ($wheelPath -notmatch "py3-none-any" -and $wheelPath -notmatch "cp3\d+") {
  Write-Warning "criscross wheel tag not recognized: $wheelPath"
}

# Do not use "pkgs" — constructor reserves that name for its conda package cache.
$wheelhouse = Join-Path $installerRoot "wheelhouse"
if (Test-Path $wheelhouse) {
  Remove-Item -Recurse -Force $wheelhouse
}
New-Item -ItemType Directory -Force -Path $wheelhouse | Out-Null

$pipDl = @(
  "-m", "pip", "download",
  "--dest", $wheelhouse,
  "--platform", "win_amd64",
  "--python-version", $PythonVersion,
  "--only-binary", ":all:",
  "--extra-index-url", "https://pypi.org/simple"
)

Write-Host "Downloading PyTorch CPU wheels (py$PythonVersion win_amd64)..."
& python -m pip download "torch==2.3.1" `
  --dest $wheelhouse `
  --platform win_amd64 `
  --python-version $PythonVersion `
  --only-binary :all: `
  --index-url https://download.pytorch.org/whl/cpu `
  --extra-index-url https://pypi.org/simple
if ($LASTEXITCODE -ne 0) { throw "pip download torch failed" }

Write-Host "Downloading pyfaidx..."
& python @pipDl "pyfaidx>=0.7"
if ($LASTEXITCODE -ne 0) { throw "pip download pyfaidx failed" }

Write-Host "Copying criscross wheel..."
Copy-Item -Force $wheelPath (Join-Path $wheelhouse (Split-Path -Leaf $wheelPath))

$wheels = Get-ChildItem -Path $wheelhouse -Filter "*.whl"
if ($wheels.Count -lt 2) {
  throw "wheelhouse too small ($($wheels.Count) wheels); expected torch + deps + pyfaidx + criscross"
}
$torchWheel = $wheels | Where-Object { $_.Name -match "^torch-" } | Select-Object -First 1
if ($null -eq $torchWheel) {
  throw "no torch-*.whl in wheelhouse; got: $($wheels.Name -join ', ')"
}
Write-Host "Wheelhouse ($($wheels.Count) files): $($wheels.Name -join ', ')"

$pipZip = Join-Path $installerRoot "pip_payload.zip"
if (Test-Path $pipZip) { Remove-Item -Force $pipZip }
& python -c @"
import pathlib, zipfile
root = pathlib.Path(r'$wheelhouse')
out = pathlib.Path(r'$pipZip')
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
    for whl in sorted(root.glob('*.whl')):
        zf.write(whl, whl.name)
print('Packed', len(list(root.glob('*.whl'))), 'wheels into', out)
"@
if ($LASTEXITCODE -ne 0) { throw "failed to pack pip_payload.zip" }
if (-not (Test-Path $pipZip)) { throw "pip_payload.zip missing after pack" }

Write-Host "Installing constructor + NSIS (log build)..."
conda install -y -n base -c conda-forge "constructor>=3.6" "nsis=*=*log*"
if ($LASTEXITCODE -ne 0) { throw "conda install constructor/nsis failed" }
$env:NSIS_USING_LOG_BUILD = "1"

$condaBase = (conda info --base).Trim()
$constructor = Join-Path $condaBase "Scripts\constructor.exe"
if (-not (Test-Path $constructor)) {
  throw "constructor.exe not found at $constructor"
}

Push-Location $installerRoot
try {
  Write-Host "Running constructor (directory: $installerRoot)..."
  & $constructor --platform win-64 .
  if ($LASTEXITCODE -ne 0) { throw "constructor failed" }

  $built = Get-ChildItem -Path $installerRoot -Filter "*Windows*x86_64*.exe" | Select-Object -First 1
  if ($null -eq $built) {
    throw "constructor finished but no Windows x86_64 installer .exe was found in $installerRoot"
  }

  if ($OutDir -ne $installerRoot) {
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    $dest = Join-Path $OutDir $built.Name
    Copy-Item -Force $built.FullName $dest
    Write-Host "Wrote installer: $dest ($([math]::Round($built.Length/1MB, 1)) MB)"
  } else {
    Write-Host "Wrote installer: $($built.FullName) ($([math]::Round($built.Length/1MB, 1)) MB)"
  }
} finally {
  Pop-Location
}
