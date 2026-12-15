@echo off
setlocal
chcp 65001 > nul
title SW Analiz - SOLIDWORKS eklentisini kaldir

rem ============================================================
rem  SW ANALIZ - SOLIDWORKS EKLENTISINI KALDIRIR
rem
rem  SAG TIK, "Yonetici olarak calistir". SOLIDWORKS KAPALI olmali.
rem  Kaydi NEREDEN kurulmus olursa olsun siler: kayit defterindeki
rem  gercek DLL yolunu (CodeBase) bulup onu kaydindan cikarir.
rem  Dosyalara ve %LOCALAPPDATA%\SwAnaliz altindaki aktarimlara
rem  dokunmaz. Fizik uygulamasinin kendisi bundan etkilenmez.
rem ============================================================

set "KOK=%~dp0"
set "KIMLIK={69D014D5-D678-4821-80D0-28579A56B2BB}"
set "DLL=%KOK%eklenti\SwAnaliz.Eklenti\bin\Release\net48\SwAnaliz.Eklenti.dll"
set "REGASM=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\RegAsm.exe"
set "REGASM32=%SystemRoot%\Microsoft.NET\Framework\v4.0.30319\RegAsm.exe"
set "KAYITDOSYA=%TEMP%\swanaliz-eklenti-codebase.txt"

echo ============================================
echo   SW ANALIZ - EKLENTIYI KALDIR
echo ============================================
echo(

net session > nul 2>&1
if errorlevel 1 goto :yonetici_degil

tasklist /fi "imagename eq SLDWORKS.exe" 2>nul | find /i "SLDWORKS.exe" > nul
if not errorlevel 1 goto :sw_acik

rem  Kayitli DLL yolu: "file:///C:/.../SwAnaliz.Eklenti.dll"
set "ESKI="
reg query "HKCR\CLSID\%KIMLIK%\InprocServer32" /v CodeBase > "%KAYITDOSYA%" 2>nul
for /f "usebackq tokens=2,*" %%A in ("%KAYITDOSYA%") do if /i "%%A"=="REG_SZ" set "ESKI=%%B"
del /q "%KAYITDOSYA%" > nul 2>&1

if not defined ESKI goto :kayit_yok
echo  Kayitli yol: %ESKI%
set "ESKIDOSYA=%ESKI:file:///=%"
set "ESKIDOSYA=%ESKIDOSYA:/=\%"
if not exist "%ESKIDOSYA%" goto :kayit_yok
if exist "%REGASM%" "%REGASM%" /unregister "%ESKIDOSYA%" > nul 2>&1
if exist "%REGASM32%" "%REGASM32%" /unregister "%ESKIDOSYA%" > nul 2>&1
goto :anahtarlar

:kayit_yok
if not defined ESKI echo  Kayit defterinde eklenti DLL yolu yok.
if exist "%DLL%" "%REGASM%" /unregister "%DLL%" > nul 2>&1

:anahtarlar
rem  regasm atlamis ya da DLL silinmis olsa bile kalan her anahtar:
reg delete "HKLM\SOFTWARE\SolidWorks\Addins\%KIMLIK%" /f > nul 2>&1
reg delete "HKLM\SOFTWARE\WOW6432Node\SolidWorks\Addins\%KIMLIK%" /f > nul 2>&1
reg delete "HKCU\SOFTWARE\SolidWorks\AddInsStartup\%KIMLIK%" /f > nul 2>&1
reg delete "HKCR\CLSID\%KIMLIK%" /f > nul 2>&1
reg delete "HKCR\Wow6432Node\CLSID\%KIMLIK%" /f > nul 2>&1
reg delete "HKLM\SOFTWARE\Classes\CLSID\%KIMLIK%" /f > nul 2>&1
reg delete "HKLM\SOFTWARE\Classes\Wow6432Node\CLSID\%KIMLIK%" /f > nul 2>&1
reg delete "HKCR\SwAnaliz.Eklenti" /f > nul 2>&1

echo(
echo  TAMAM. SOLIDWORKS artik "SW Analiz" eklentisini yuklemeyecek.
echo  Dosyalar duruyor; istersen klasoru elle silebilirsin.
echo  Disa aktarilan paketler: %LOCALAPPDATA%\SwAnaliz\Aktarimlar
goto :son

:yonetici_degil
echo  ! YONETICI DEGIL.
echo(
echo    Bu dosyaya SAG TIK, 'Yonetici olarak calistir'.
goto :son

:sw_acik
echo  ! SOLIDWORKS ACIK. Once kapatin, sonra tekrar calistirin.
goto :son

:son
echo(
pause
exit /b
