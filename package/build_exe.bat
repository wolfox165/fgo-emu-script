@echo off
rem ============================================================================
rem  Emu-Script portable single-file build  (package\build_exe.bat)
rem  NOTE: keep this file ASCII-only. cmd.exe parses .bat using the OEM codepage
rem        (GBK on zh-CN) *before* running chcp, so non-ASCII text here breaks
rem        parsing. Chinese docs live in the release README instead.
rem  Usage: run from anywhere ->  package\build_exe.bat
rem ============================================================================
setlocal enabledelayedexpansion
rem  switch to UTF-8 so paths containing non-ASCII (e.g. the project root) work;
rem  this file itself is pure ASCII, so parsing is unaffected by the codepage.
for /f "tokens=2 delims=:" %%c in ('chcp') do set "OLDCP=%%c"
chcp 65001 >nul
set "HERE=%~dp0"
set "ROOT=%HERE%.."
pushd "%ROOT%"

rem ---- output dir (2026-10-19): artifacts live OUTSIDE the workspace ----
rem  Work\... is a Low-integrity tree (DSH sandbox labels the workspace Low).
rem  A Low-labeled exe starts as Low and fails (PyInstaller bootloader exits 127,
rem  cannot write outside). Runtime dir defaults to %LOCALAPPDATA%\Emu-Script\app.
rem  Override per-run with:  set EMU_DIST=<dir>
set "DIST=%EMU_DIST%"
if "%DIST%"=="" set "DIST=%LOCALAPPDATA%\Emu-Script\app"

rem ---- 0) version (single source: runner\version.py -> package\_version.txt) ----
py -3.10 -X utf8 "%HERE%gen_version_info.py" || goto :err
set "VER="
for /f "usebackq delims=" %%v in ("%HERE%_version.txt") do if not defined VER set "VER=%%v"
if "%VER%"=="" (
  echo *** cannot read version from package\_version.txt *** 1>&2
  goto :err
)
echo [1/6] version = %VER%

rem ---- 1) icon / version resource / asset manifest ----
echo [2/6] generating icon, version info, asset manifest...
py -3.10 -X utf8 "%HERE%make_icon.py" || goto :err
py -3.10 -X utf8 "%HERE%gen_manifest.py" || goto :err

rem ---- 2) build in an ASCII temp dir (avoid non-ASCII --distpath issues) ----
set "BUILD=%TEMP%\emu_build_%RANDOM%"
mkdir "%BUILD%" 2>nul
echo [3/6] building onefile (2-5 min)... dir=%BUILD%
py -3.10 -m PyInstaller --noconfirm --clean --distpath "%BUILD%\dist" --workpath "%BUILD%\build" "%HERE%emu_portable.spec"
if errorlevel 1 goto :err

rem ---- 3) copy artifact to the runtime dir ----
echo [4/6] copying artifact...
if not exist "%DIST%" mkdir "%DIST%"
copy /y "%BUILD%\dist\Emu-Script-v%VER%-portable.exe" "%DIST%\" >nul || goto :err

rem ---- 4) SHA256 + build report ----
echo [5/6] writing SHA256 and build report...
py -3.10 -X utf8 "%HERE%make_build_report.py" "%DIST%\Emu-Script-v%VER%-portable.exe" "%VER%" || goto :err

rem ---- 4.5) refresh the version-independent shortcut icon ----
rem The desktop shortcut's IconLocation points at %DIST%\emu.ico, NOT at a
rem versioned exe: otherwise every build needs a shortcut edit, and deleting
rem an old exe turns the icon into a blank page.
py -3.10 -X utf8 "%HERE%extract_icon.py" "%DIST%\Emu-Script-v%VER%-portable.exe" "%DIST%\emu.ico" || goto :err

rem ---- 5) cleanup ----
echo [6/6] cleaning temp...
rmdir /s /q "%BUILD%" 2>nul
echo.
echo ============================================================
echo  DONE: %DIST%\Emu-Script-v%VER%-portable.exe
echo ============================================================
popd
if defined OLDCP chcp %OLDCP% >nul
endlocal
exit /b 0

:err
echo.
echo *** BUILD FAILED (errorlevel %errorlevel%) *** 1>&2
popd
if defined OLDCP chcp %OLDCP% >nul
endlocal
exit /b 1
