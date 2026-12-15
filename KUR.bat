@echo off
setlocal enabledelayedexpansion
chcp 1254 > nul
title SW Analiz - kurulum

rem ============================================================
rem  SW ANALIZ - KURULUM (tek seferlik)
rem
rem  NE YAPAR:
rem    1. Indirme damgasini kaldirir (zip tarayicidan indiyse).
rem    2. Miniforge (ucretsiz Python dagitimi) kurar. Yonetici GEREKMEZ.
rem    3. Project Chrono (fizik motoru) ve gerekli paketlerle "swanaliz"
rem       ortamini kurar. Ilk kurulum ~2 GB indirir, 10-20 dakika surer.
rem    4. Kayit defterine klasor yolunu yazar. SOLIDWORKS eklentisi
rem       uygulamayi bu yoldan acar.
rem    5. Kurulumu sinar ve masaustune kisayol koyar.
rem
rem  Her sey KURULUM-LOG.txt'ye de yazilir. Tekrar calistirmak zararsizdir:
rem  kurulu olani gunceller.
rem ============================================================

set "KOK=%~dp0"
set "KOK_YOK=%KOK:~0,-1%"
set "VERI=%LOCALAPPDATA%\SwAnaliz"
set "MF=%VERI%\miniforge"
if not "%MF%"=="%MF: =%" set "MF=%SystemDrive%\SwAnaliz\miniforge"
set "ENV=%MF%\envs\swanaliz"
set "LOG=%KOK%KURULUM-LOG.txt"
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "KURUCU=%TEMP%\Miniforge3-Windows-x86_64.exe"

> "%LOG%" echo SW Analiz kurulumu - %DATE% %TIME%
>>"%LOG%" echo kok: %KOK%
>>"%LOG%" echo miniforge: %MF%

call :yaz "============================================"
call :yaz "  SW ANALIZ - KURULUM"
call :yaz "============================================"
call :yaz ""

if not exist "%KOK%uygulama\swanaliz\__main__.py" (
  call :yaz " ! Uygulama dosyalari burada degil."
  call :yaz "   Bu dosya 'uygulama' klasoru ile AYNI yerde durmali."
  call :yaz "   Simdiki yer: %KOK%"
  goto :son
)

rem ---------- 1 ----------
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%KOK_YOK%' -Recurse -File | Unblock-File" >> "%LOG%" 2>&1
call :yaz " [1/5] indirme damgasi : kaldirildi"

rem ---------- 2 ----------
if exist "%MF%\Scripts\conda.exe" (
  call :yaz " [2/5] miniforge       : zaten kurulu"
) else (
  call :yaz " [2/5] miniforge       : indiriliyor..."
  "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Windows-x86_64.exe' -OutFile '%KURUCU%'" >> "%LOG%" 2>&1
  if not exist "%KURUCU%" (
    call :yaz " ! Miniforge indirilemedi. Internet baglantisini kontrol edin."
    call :yaz "   Elle indirme: https://github.com/conda-forge/miniforge/releases"
    goto :son
  )
  call :yaz "                         kuruluyor (1-2 dk)..."
  start /wait "" "%KURUCU%" /InstallationType=JustMe /RegisterPython=0 /AddToPath=0 /NoRegistry=1 /NoShortcuts=1 /S /D=%MF%
  if not exist "%MF%\Scripts\conda.exe" (
    call :yaz " ! Miniforge kurulamadi: %MF%"
    goto :son
  )
  del "%KURUCU%" > nul 2>&1
  call :yaz "                         tamam"
)

rem ---------- 3 ----------
if exist "%ENV%\python.exe" (
  call :yaz " [3/5] ortam           : guncelleniyor (birkac dakika)..."
  call "%MF%\condabin\conda.bat" env update -p "%ENV%" -f "%KOK%uygulama\ortam.yml" >> "%LOG%" 2>&1
) else (
  call :yaz " [3/5] ortam           : kuruluyor. ILK KURULUM ~2 GB INDIRIR, 10-20 DK SUREBILIR."
  call :yaz "                         Pencereyi kapatmayin. Ilerleme: KURULUM-LOG.txt"
  call "%MF%\condabin\conda.bat" env create -p "%ENV%" -f "%KOK%uygulama\ortam.yml" >> "%LOG%" 2>&1
)
if not exist "%ENV%\python.exe" (
  call :yaz " ! Ortam kurulamadi. Ayrinti: KURULUM-LOG.txt"
  goto :son
)
call :yaz "                         tamam"

rem ---------- 4 ----------
reg add "HKCU\Software\SwAnaliz" /v KlasorYolu /t REG_SZ /d "%KOK_YOK%" /f > nul
reg add "HKCU\Software\SwAnaliz" /v PythonYolu /t REG_SZ /d "%ENV%\python.exe" /f > nul
call :yaz " [4/5] kayit defteri   : HKCU\Software\SwAnaliz yazildi"

rem ---------- 5 ----------
set "PYTHONPATH=%KOK%uygulama"
rem conda "activate" yerine: ortamin DLL klasorleri PATH'e (SDL2/MKL bulunsun)
set "PATH=%ENV%;%ENV%\Library\mingw-w64\bin;%ENV%\Library\usr\bin;%ENV%\Library\bin;%ENV%\Scripts;%PATH%"
rem swanaliz once: kullanilmayan pychrono modullerini (Irrlicht/SDL penceresi) kapatir
"%ENV%\python.exe" -c "import swanaliz.fizik, aiohttp, trimesh, numpy; print('sinama tamam')" >> "%LOG%" 2>&1
if errorlevel 1 (
  call :yaz " ! Sinama basarisiz. Ayrinti: KURULUM-LOG.txt"
  goto :son
)
"%ENV%\python.exe" -c "import webview" > nul 2>&1
if errorlevel 1 (
  call :yaz "   (pywebview yok: uygulama Edge/Chrome penceresinde acilacak)"
)
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\SW Analiz.lnk'); $s.TargetPath='%KOK%SW-ANALIZ.bat'; $s.WorkingDirectory='%KOK_YOK%'; $s.WindowStyle=7; $s.Save()" >> "%LOG%" 2>&1
call :yaz " [5/5] sinama          : tamam, masaustune 'SW Analiz' kisayolu kondu"
call :yaz ""
call :yaz " KURULUM BITTI."
call :yaz ""
call :yaz " Siradaki adim: SOLIDWORKS eklentisi icin EKLENTI-KUR.bat"
call :yaz " (sag tik, Yonetici olarak calistir). Eklentisiz de olur:"
call :yaz " SW-ANALIZ.bat ile acip 'Ornek' mekanizmayi deneyin."

:son
call :yaz ""
pause
exit /b 0

:yaz
echo(%~1
>>"%LOG%" echo(%~1
exit /b 0
