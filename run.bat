@echo off
rem ---------------------------------------------------------------------------
rem Manga Kindle Toolkit launcher
rem Runs MangaKindleToolkit.py and keeps the window open when it fails.
rem ---------------------------------------------------------------------------
setlocal EnableExtensions
cd /d "%~dp0"

rem Make console output/input UTF-8 (safe for folder names with accents).
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

rem Find a Python 3 interpreter: py launcher, then python, then python3.
set "PY_CMD="
py -3 --version >nul 2>nul && set "PY_CMD=py -3"
if not defined PY_CMD (
    python -c "import sys; sys.exit(0 if sys.version_info[0] == 3 else 1)" >nul 2>nul && set "PY_CMD=python"
)
if not defined PY_CMD (
    python3 -c "import sys; sys.exit(0 if sys.version_info[0] == 3 else 1)" >nul 2>nul && set "PY_CMD=python3"
)

if not defined PY_CMD (
    echo.
    echo Python 3 was not found on this computer.
    echo Install it from https://www.python.org/downloads/ and make sure
    echo "Add Python to PATH" is enabled during the installation.
    echo.
    pause
    exit /b 1
)

%PY_CMD% "%~dp0MangaKindleToolkit.py" %*
set "EXITCODE=%errorlevel%"

if not "%EXITCODE%"=="0" (
    echo.
    echo The script stopped with exit code %EXITCODE%.
    pause
)

endlocal & exit /b %EXITCODE%
