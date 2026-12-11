@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul || (echo Python is missing. Install it with:  winget install Python.Python.3.13 & echo and run this file again. & pause & exit /b)
echo Checking packages (only the first run takes a while) ...
py -m pip install --quiet --disable-pip-version-check hidapi pyaudiowpatch numpy pillow
py -m pip install --quiet --disable-pip-version-check winrt-runtime winrt-Windows.Media.Control winrt-Windows.Storage.Streams winrt-Windows.Foundation || echo (Album cover not available: needs Python 3.11 or newer. Everything else works.)
py strike7_visualizer.py %*
pause
