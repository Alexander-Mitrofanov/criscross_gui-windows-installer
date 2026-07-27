param(
  [Parameter(Mandatory=$true)][string]$Prefix
)
$ErrorActionPreference = "Stop"

$gui    = Join-Path $Prefix "criscross_gui.pyw"
$pyexe  = if (Test-Path (Join-Path $Prefix "pythonw.exe")) {
              Join-Path $Prefix "pythonw.exe"
          } else {
              Join-Path $Prefix "python.exe"
          }
$icon   = Join-Path $Prefix "criscross.ico"

if (-not (Test-Path $gui)) {
    Write-Warning "criscross_gui.pyw not found at $gui - skipping shortcut creation."
    exit 0
}

# Records every .lnk actually written, so the uninstaller removes exactly those
# (they live outside the install prefix and survive the directory delete).
$manifest = Join-Path $Prefix ".criscross_shortcuts"
if (Test-Path $manifest) { Remove-Item -Force $manifest }

function New-CriscrossShortcut {
    param([string]$LnkPath, [string]$Label)

    try {
        $shell = New-Object -ComObject WScript.Shell
        $s = $shell.CreateShortcut($LnkPath)
        $s.TargetPath       = $pyexe
        $s.Arguments        = "`"$gui`""
        $s.WorkingDirectory = $Prefix
        $s.Description      = "CRISCross genome off-target scan"
        if (Test-Path $icon) {
            $s.IconLocation = "$icon,0"
        }
        $s.Save()
        Add-Content -Path $manifest -Value $LnkPath -Encoding UTF8
        Write-Host "$Label shortcut created: $LnkPath"
    } catch {
        # Non-fatal: the .bat launcher in Scripts\ still works.
        Write-Warning "Could not create $Label shortcut: $_"
    }
}

# --- Start Menu ---
$programsFolder = [Environment]::GetFolderPath('Programs')
if (-not $programsFolder) {
    $programsFolder = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
}
if ($programsFolder) {
    New-CriscrossShortcut -LnkPath (Join-Path $programsFolder "CRISCross.lnk") -Label "Start Menu"
}

# --- Desktop ---
# DesktopDirectory is the real per-user Desktop path; it is redirected under
# OneDrive Known Folder Move, which a hardcoded %USERPROFILE%\Desktop misses.
$desktopFolder = [Environment]::GetFolderPath('DesktopDirectory')
if (-not $desktopFolder -or -not (Test-Path $desktopFolder)) {
    $desktopFolder = Join-Path $env:USERPROFILE "Desktop"
}
if (Test-Path $desktopFolder) {
    New-CriscrossShortcut -LnkPath (Join-Path $desktopFolder "CRISCross.lnk") -Label "Desktop"
} else {
    Write-Warning "Desktop folder not found ($desktopFolder) - skipping desktop shortcut."
}

exit 0
