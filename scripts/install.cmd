@echo off
rem Thin wrapper for managed clients that block .ps1 files: find Python 3.13+ and run install.py.
setlocal
for %%P in ("py -3.14" "py -3.13" "python3" "python") do (
  %%~P -c "import sys; sys.exit(sys.version_info < (3, 13))" >nul 2>nul
  if not errorlevel 1 (
    %%~P "%~dp0install.py" %*
    exit /b %errorlevel%
  )
)
echo install.cmd: Python 3.13 or newer not found. Install it from https://www.python.org/downloads/ 1>&2
exit /b 2
