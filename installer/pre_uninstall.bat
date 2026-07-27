@echo off
REM Runs before uninstall (constructor's `pre_uninstall` hook; Windows EXE/MSI only).
REM Undoes the machine-visible changes post_install.bat made outside %PREFIX%.
REM Without this the OpenCL ICD registry value survives uninstall and points at a
REM DLL that no longer exists -- every other OpenCL consumer on the machine
REM (PyOpenCL, Blender, another conda env) then tries to load a missing DLL.
REM No EnableDelayedExpansion: install paths may contain '!'. Structured with goto
REM labels so plain %VAR% expansion is evaluated per line.
setlocal EnableExtensions

set "MARKER=%PREFIX%\.criscross_icd_registered"
if not exist "%MARKER%" goto :no_marker

for /f "usebackq delims=" %%D in ("%MARKER%") do call :unregister "%%D"
del /f /q "%MARKER%" >nul 2>&1
goto :shortcuts

:no_marker
REM Fall back to the default install-time location.
set "INTEL_DLL=%PREFIX%\Library\bin\intel-ocl-cpu\intelocl64.dll"
call :unregister "%INTEL_DLL%"

:shortcuts

REM Shortcuts live outside the install prefix, so they are not removed by the
REM uninstaller's directory delete. create_shortcut.ps1 records the paths it
REM actually used -- Desktop can be redirected by OneDrive, so guessing is wrong.
set "SHORTCUTS=%PREFIX%\.criscross_shortcuts"
if not exist "%SHORTCUTS%" goto :no_manifest

for /f "usebackq delims=" %%L in ("%SHORTCUTS%") do call :remove_lnk "%%L"
del /f /q "%SHORTCUTS%" >nul 2>&1
goto :done

:no_manifest
REM Fall back to the conventional locations.
call :remove_lnk "%APPDATA%\Microsoft\Windows\Start Menu\Programs\CRISCross.lnk"
call :remove_lnk "%ProgramData%\Microsoft\Windows\Start Menu\Programs\CRISCross.lnk"
call :remove_lnk "%USERPROFILE%\Desktop\CRISCross.lnk"

:done

echo Pre-uninstall cleanup complete.
exit /b 0

:unregister
if "%~1"=="" exit /b 0
echo Removing OpenCL ICD registration: %~1
reg delete "HKCU\SOFTWARE\Khronos\OpenCL\Vendors" /v "%~1" /f >nul 2>&1
reg delete "HKLM\SOFTWARE\Khronos\OpenCL\Vendors" /v "%~1" /f >nul 2>&1
exit /b 0

:remove_lnk
if "%~1"=="" exit /b 0
if not exist "%~1" exit /b 0
echo Removing shortcut: %~1
del /f /q "%~1" >nul 2>&1
exit /b 0
