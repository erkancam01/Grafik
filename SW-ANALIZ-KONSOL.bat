@echo off
setlocal
rem SW Analiz'i konsol penceresiyle acar (hata ayiklama icin).
set "KOK=%~dp0"
set "PY="
for /f "tokens=2,*" %%a in ('reg query "HKCU\Software\SwAnaliz" /v PythonYolu 2^>nul ^| find /i "PythonYolu"') do set "PY=%%b"
if not defined PY set "PY=%LOCALAPPDATA%\SwAnaliz\miniforge\envs\swanaliz\python.exe"
set "PYTHONPATH=%KOK%uygulama"
set "SWANALIZ_DEBUG=1"
"%PY%" -m swanaliz %*
pause
