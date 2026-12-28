@echo off
REM ============================================================
REM  launch_emu_with_official_adb.bat          (2026-09-19)
REM
REM  One-click launcher for Emu-Script. It does three things:
REM    1) make sure the adb SERVER is the official 37.0.1
REM    2) wait until emulator-5554 is online (max 60s)
REM    3) start the newest Emu-Script-*-portable.exe in DIST
REM
REM  Why (measured 2026-09-19): the adb server is first-come-first-served.
REM  LDPlayer's dnplayer.exe polls device state with its own bundled adb
REM  (34.0.4); both builds speak adb protocol 41, so an official client
REM  will REUSE that server instead of replacing it. Running this launcher
REM  once after a reboot guarantees the official server owns port 5037.
REM
REM  Safety: if Emu-Script is already running it exits WITHOUT touching
REM  the adb server (killing the server would interrupt its screenshots).
REM
REM  Rollback: repoint the desktop shortcut back to the .exe directly.
REM ============================================================
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1
if not defined ADB for /f "delims=" %%a in ('where adb 2^>nul') do if not defined ADB set "ADB=%%a"
if not defined ADB set "ADB=adb"
if not defined DIST set "DIST=%~dp0"
if "%DIST:~-1%"=="\" set "DIST=%DIST:~0,-1%"
for %%I in ("%ADB%") do set "ADBDIR=%%~dpI"
set "LOG=%DIST%\runner\out\launcher.log"
REM Use absolute paths for these: with Git-Bash/MSYS on PATH, "find" would
REM resolve to MSYS find and the already-running guard would fail OPEN.
set "FIND=%SystemRoot%\System32\find.exe"
set "FINDSTR=%SystemRoot%\System32\findstr.exe"
set "PING=%SystemRoot%\System32\ping.exe"
set "TASKLIST=%SystemRoot%\System32\tasklist.exe"

if not exist "%DIST%\runner\out" mkdir "%DIST%\runner\out" >nul 2>&1
call :log "---- launcher start ----"

if not exist "%ADB%" (
  call :log "ERROR: adb not found: %ADB%"
  call :popup "adb not found: %ADB%  (delete package\dist\adb_path.txt to fall back to LDPlayer's adb)"
  exit /b 1
)

REM ---- 0) Emu-Script already running? then never touch the server ----
"%TASKLIST%" /NH | "%FIND%" /I "Emu-Script" >nul
if not errorlevel 1 (
  call :log "Emu-Script already running - exit without touching adb"
  exit /b 0
)

REM ---- 1) if anything but the official adb owns adb.exe, force a switch ----
powershell -NoProfile -Command "if (Get-Process adb -ErrorAction SilentlyContinue | Where-Object { $_.Path -notlike '%ADBDIR%*' }) { exit 1 }"
if errorlevel 1 (
  call :log "non-official adb process detected - kill-server"
  "%ADB%" kill-server >nul 2>&1
) else (
  call :log "adb already official (or not running) - no kill needed"
)
"%ADB%" start-server >nul 2>&1
call :log "server ensured (official 37.0.1)"

REM ---- 2) wait for the device: 30 x 2s = 60s ----
set /a tries=0
:waitdev
"%ADB%" devices | "%FINDSTR%" /R /C:"emulator-5554.*device" >nul
if not errorlevel 1 goto ready
set /a tries+=1
if !tries! GEQ 30 (
  call :log "WARN: emulator-5554 not ready after 60s - launching GUI anyway"
  goto launch
)
"%PING%" -n 3 127.0.0.1 >nul
goto waitdev

:ready
call :log "device ready (waited !tries! x 2s)"

REM ---- 3) launch the newest portable exe ----
:launch
set "EXE="
for /f "delims=" %%f in ('dir /b /o-d "%DIST%\Emu-Script-*-portable.exe" 2^>nul') do (
  if not defined EXE set "EXE=%DIST%\%%f"
)
if not defined EXE (
  call :log "ERROR: no Emu-Script-*-portable.exe under %DIST%"
  call :popup "No Emu-Script-*-portable.exe found under: %DIST%"
  exit /b 1
)
call :log "starting: !EXE!"
start "" /D "%DIST%" "!EXE!"
call :log "---- launcher done ----"
exit /b 0

:log
>>"%LOG%" echo [%DATE% %TIME%] %~1
exit /b 0

:popup
powershell -NoProfile -Command "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show('%~1','Emu-Script launcher')" >nul 2>&1
exit /b 0
