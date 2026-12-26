@echo off
rem Builds dist\hatch\hatch.exe (folder build, no console) with PyInstaller.
rem A folder build is flagged far less often by antivirus than a one-file exe.
rem Messages are in English on purpose: cmd.exe often garbles Arabic in .bat files.
setlocal
rem Runs from the repository root (this file lives in packaging\).
cd /d "%~dp0.."
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"

where py >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python launcher "py" not found. Install Python 3.10+ from python.org
    goto :fail
)
set "PY=py -3"
%PY% -c "import sys; print('Python', sys.version.split()[0]); sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    goto :fail
)

echo.
echo [1/4] Checking dependencies...
%PY% -c "import meross_iot, keyring, pystray, PIL, PyInstaller, pytest, webview, av" >nul 2>nul
if errorlevel 1 (
    echo Installing missing packages from requirements.txt ...
    %PY% -m pip install -r requirements.txt
    if errorlevel 1 goto :fail
)
%PY% -c "import importlib.metadata as m, sys; v = m.version('meross_iot'); print('meross_iot', v); sys.exit(0 if v == '0.4.10.4' else 1)"
if errorlevel 1 (
    echo [ERROR] meross_iot must be 0.4.10.4. Run: py -m pip install meross_iot==0.4.10.4
    goto :fail
)

echo.
echo [2/4] Running tests (mock device, nothing is sent to the door)...
%PY% -m pytest -q -p no:cacheprovider tests > tests.log 2>&1
if errorlevel 1 (
    type tests.log
    echo.
    echo [WARNING] Some tests failed. Full output saved in tests.log - please send it.
    echo The tests use a fake device only. The real door is never touched.
    choice /C YN /M "Build hatch.exe anyway"
    if errorlevel 2 goto :fail
) else (
    echo All tests passed.
)

echo.
echo [3/4] Icon (always regenerated, so an old hatch.ico is never reused)...
%PY% src\make_icon.py
if errorlevel 1 goto :fail

echo.
echo [4/4] Building hatch.exe (takes 1-3 minutes)...
rem An old hatch.exe still running in the tray blocks the new build and keeps
rem showing the old window (only one copy may run), so close it first.
taskkill /IM hatch.exe /F >nul 2>nul && echo Closed the running hatch.exe so the new version can replace it.
%PY% -m PyInstaller --noconfirm --clean --onedir --noconsole ^
    --name hatch --version-file packaging\version_info.txt --icon src\hatch.ico --add-data "src\hatch.ico;." --add-data "src\webui;webui" ^
    --hidden-import pystray._win32 ^
    --hidden-import webview.platforms.edgechromium --hidden-import clr ^
    --collect-all webview ^
    --collect-all av ^
    --hidden-import keyring.backends.Windows ^
    --collect-submodules meross_iot ^
    --collect-submodules pytapo ^
    src\main.py
if errorlevel 1 goto :fail
if not exist dist\hatch\hatch.exe goto :fail

rem The window needs Microsoft Edge WebView2 (built into Windows 10/11).
rem Windows caches exe icons by path: refresh so the new icon shows right away.
ie4uinit.exe -show >nul 2>nul

echo.
echo ============================================
echo  Done: %CD%\dist\hatch\hatch.exe
echo  Installer: makensis /INPUTCHARSET UTF8 packaging\installer.nsi  (NSIS 3)
echo ============================================
pause
exit /b 0

:fail
echo.
echo BUILD FAILED. Take a screenshot of this window (and send tests.log if it exists).
pause
exit /b 1
