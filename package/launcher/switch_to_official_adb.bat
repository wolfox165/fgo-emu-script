@echo off
REM ============================================================
REM  switch_to_official_adb.bat   (2026-09-19)
REM  Purpose: make the official platform-tools 37.0.1 the ONE
REM           adb server on this machine.
REM  When:    run ONCE after a reboot (or after LDPlayer started),
REM           and BEFORE you start Emu-Script.
REM  Why:     the adb server is "first come, first served". LDPlayer's
REM           dnplayer.exe polls device state with its own bundled adb
REM           (34.0.4). Both builds speak adb protocol 41, so an
REM           official client will happily REUSE LDPlayer's server
REM           instead of replacing it (verified 2026-09-19).
REM  Note:    do NOT run this while Emu-Script is mid-run - killing the
REM           server interrupts its screenshots.
REM ============================================================
setlocal
REM  ADB 优先取 -- 环境变量 ADB > PATH 上的 adb > 常见雷电自带 adb
if not defined ADB for /f "delims=" %%a in ('where adb 2^>nul') do if not defined ADB set "ADB=%%a"
if not defined ADB (
  echo [ERROR] adb not found in PATH. Set ADB to your platform-tools\adb.exe and retry.
  pause
  exit /b 1
)

if not exist "%ADB%" (
  echo [ERROR] not found: %ADB%
  echo         delete package\dist\adb_path.txt to fall back to LDPlayer's adb.
  pause
  exit /b 1
)

echo [1/3] kill-server (drop whatever server is running)...
"%ADB%" kill-server

echo [2/3] start-server (official 37.0.1)...
"%ADB%" start-server

echo [3/3] verify - every adb.exe below must be %ADB%
tasklist /FI "IMAGENAME eq adb.exe"
powershell -NoProfile -Command "Get-Process adb -ErrorAction SilentlyContinue | Format-Table Id,Path -AutoSize"

echo === devices ===
"%ADB%" devices
echo.
echo Expect: exactly one adb.exe, path = %ADB%
echo         emulator-5554  device
echo.
pause
