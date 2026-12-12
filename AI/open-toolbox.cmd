@echo off
setlocal
where python >nul 2>nul
if errorlevel 1 goto no_python
python -B "%~dp0tools\build_catalog.py" --open
if errorlevel 1 goto failed
exit /b 0
:no_python
where py >nul 2>nul
if errorlevel 1 goto missing
py -3 -B "%~dp0tools\build_catalog.py" --open
if errorlevel 1 goto failed
exit /b 0
:missing
echo Python 3 was not found. Install Python or add it to PATH.
:failed
echo AI Toolbox could not be opened. See the error above.
pause
exit /b 1
