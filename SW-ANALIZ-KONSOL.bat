@echo off
setlocal
rem SW Analiz'i konsol penceresiyle acar (hata ayiklama icin).
set "KOK=%~dp0"
set "PY="
for /f "tokens=2,*" %%a in ('reg query "HKCU\Software\SwAnaliz" /v PythonYolu 2^>nul ^| find /i "PythonYolu"') do set "PY=%%b"
if not defined PY set "PY=%LOCALAPPDATA%\SwAnaliz\miniforge\envs\swanaliz\python.exe"
set "PYTHONPATH=%KOK%uygulama"
for %%i in ("%PY%") do set "ENVD=%%~dpi"
set "PATH=%ENVD%;%ENVD%Library\mingw-w64\bin;%ENVD%Library\usr\bin;%ENVD%Library\bin;%ENVD%Scripts;%PATH%"
set "SWANALIZ_DEBUG=1"
"%PY%" -m swanaliz %*
pause
