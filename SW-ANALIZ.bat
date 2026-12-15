@echo off
setlocal
rem ============================================================
rem  SW ANALIZ - BASLAT
rem    SW-ANALIZ.bat                      bos acar
rem    SW-ANALIZ.bat "C:\...\x.swanaliz"  paketi acar
rem    SW-ANALIZ.bat --ornek              ornek mekanizmayi acar
rem  SOLIDWORKS eklentisi de bu dosyayi cagirir.
rem  Hata olursa: %LOCALAPPDATA%\SwAnaliz\swanaliz.log
rem ============================================================
set "KOK=%~dp0"
set "PY="
for /f "tokens=2,*" %%a in ('reg query "HKCU\Software\SwAnaliz" /v PythonYolu 2^>nul ^| find /i "PythonYolu"') do set "PY=%%b"
if not defined PY set "PY=%LOCALAPPDATA%\SwAnaliz\miniforge\envs\swanaliz\python.exe"
if not exist "%PY%" (
  echo SW Analiz kurulu degil. Once KUR.bat dosyasini calistirin.
  pause
  exit /b 1
)
for %%i in ("%PY%") do set "PYW=%%~dpipythonw.exe"
if not exist "%PYW%" set "PYW=%PY%"
set "PYTHONPATH=%KOK%uygulama"
rem conda "activate" yerine: ortamin DLL klasorleri PATH'e
for %%i in ("%PY%") do set "ENVD=%%~dpi"
set "PATH=%ENVD%;%ENVD%Library\mingw-w64\bin;%ENVD%Library\usr\bin;%ENVD%Library\bin;%ENVD%Scripts;%PATH%"
start "SW Analiz" "%PYW%" -m swanaliz %*
exit /b 0
