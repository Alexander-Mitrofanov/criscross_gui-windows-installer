# CRISCross Windows installer

Produces a standard **NSIS GUI installer** (`CRISCross-Windows-x86_64.exe`) using [conda constructor](https://github.com/conda/constructor).

## What it installs

- Python 3.11 + conda base layout under `%USERPROFILE%\criscross` (default)
- Intel CPU OpenCL runtime (for bundled Cas-OFFinder / `offinder`)
- PyTorch CPU + `criscross` CLI (via offline wheels in `post_install.bat`)
- **CRISCross GUI** (`criscross_gui.pyw` + `Scripts\CRISCross-GUI.bat`) for file-picker genome scans
- `criscross` on PATH when the user enables “Add to PATH” (default on)

## Build locally (Windows)

```powershell
cd ..\criscross
python -m pip install build
python -m build --wheel

cd ..\installer
pwsh -File build_installer.ps1
```

Output: `installer/CRISCross-Windows-x86_64.exe`

## CI

See `.github/workflows/windows-installer.yml` — run manually via **Actions → windows-installer**.
