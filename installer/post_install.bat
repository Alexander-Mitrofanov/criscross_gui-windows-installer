@echo off
REM Deliberately NOT EnableDelayedExpansion: install paths may contain '!', which
REM delayed expansion would eat. The ICD block below uses goto labels instead of a
REM parenthesised block so that plain %VAR% expansion is evaluated per line.
setlocal EnableExtensions
if not defined PREFIX (
  echo ERROR: PREFIX is not set
  exit /b 1
)

set "PKGDIR=%PREFIX%\installer_pkgs"
set "PIPZIP=%PREFIX%\pip_payload.zip"
if not exist "%PIPZIP%" (
  echo ERROR: pip_payload.zip not found under %PREFIX%
  exit /b 1
)
if exist "%PKGDIR%" rmdir /s /q "%PKGDIR%"
mkdir "%PKGDIR%"

echo Unpacking offline pip wheels...
"%PREFIX%\python.exe" -c "import zipfile; zipfile.ZipFile(r'%PIPZIP%').extractall(r'%PKGDIR%')"
if errorlevel 1 exit /b 1

echo Wheels in %PKGDIR%:
dir /b "%PKGDIR%\*.whl"
if errorlevel 1 (
  echo ERROR: no .whl files after unpack
  exit /b 1
)

echo Installing PyTorch CPU from bundled wheels...
"%PREFIX%\python.exe" -m pip install --no-index --find-links "%PKGDIR%" "torch==2.3.1"
if errorlevel 1 exit /b 1

"%PREFIX%\python.exe" -m pip install --no-index --find-links "%PKGDIR%" "pyfaidx>=0.7"
if errorlevel 1 exit /b 1

echo Installing CRISCross wheel...
set "WHEEL="
for %%F in ("%PKGDIR%\criscross-*.whl") do set "WHEEL=%%F"
if not defined WHEEL (
  echo ERROR: criscross wheel not found in %PKGDIR%
  exit /b 1
)
"%PREFIX%\python.exe" -m pip install --no-index "%WHEEL%"
if errorlevel 1 exit /b 1

REM Register Intel OpenCL ICD (required on elevated Windows; OCL_ICD_FILENAMES alone is ignored).
REM Each assignment/read is on its own line so parse-time %VAR% expansion is correct;
REM the original code did both inside one if-block, where %INTEL_DLL% resolved to the
REM value from *before* the block.
set "INTEL_DLL=%PREFIX%\Library\bin\intel-ocl-cpu\intelocl64.dll"
if exist "%INTEL_DLL%" goto :icd_found
for /f "delims=" %%F in ('dir /s /b "%PREFIX%\Library\bin\intelocl64.dll" 2^>nul') do set "INTEL_DLL=%%F"

:icd_found
if not exist "%INTEL_DLL%" goto :icd_missing
echo Registering OpenCL ICD: %INTEL_DLL%
reg add "HKCU\SOFTWARE\Khronos\OpenCL\Vendors" /v "%INTEL_DLL%" /t REG_DWORD /d 0 /f
if errorlevel 1 echo WARNING: HKCU OpenCL ICD registration failed.
reg add "HKLM\SOFTWARE\Khronos\OpenCL\Vendors" /v "%INTEL_DLL%" /t REG_DWORD /d 0 /f 2>nul
REM Record the value name so the uninstaller removes exactly what was added.
> "%PREFIX%\.criscross_icd_registered" echo %INTEL_DLL%
goto :icd_done

:icd_missing
echo WARNING: intelocl64.dll not found; offinder may need manual OpenCL setup.

:icd_done

REM Windows GUI launcher (pythonw = no console window)
set "GUI=%PREFIX%\criscross_gui.pyw"
set "LAUNCHER=%PREFIX%\Scripts\CRISCross-GUI.bat"

REM Choose pythonw.exe (silent) or python.exe (console fallback).
set "PYEXE=%PREFIX%\python.exe"
if exist "%PREFIX%\pythonw.exe" set "PYEXE=%PREFIX%\pythonw.exe"

if exist "%GUI%" (
  echo Creating CRISCross GUI launcher using: %PYEXE%
  > "%LAUNCHER%" (
    echo @echo off
    echo start "" "%PYEXE%" "%GUI%"
  )
  echo Launcher written: %LAUNCHER%
  if exist "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" (
    echo Creating Start Menu shortcut...
    "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" ^
      -NoProfile -ExecutionPolicy Bypass ^
      -File "%PREFIX%\create_shortcut.ps1" ^
      -Prefix "%PREFIX%"
    if errorlevel 1 (
      echo WARNING: shortcut creation failed. The CRISCross-GUI.bat launcher still works.
    )
  )
)

REM Reclaim the offline wheel payload: it is carried both compressed and
REM unpacked, on top of the copy pip already installed into site-packages.
echo Cleaning up installer payload...
if exist "%PKGDIR%" rmdir /s /q "%PKGDIR%"
if exist "%PIPZIP%" del /f /q "%PIPZIP%"

echo Post-install complete.
exit /b 0
