@echo off
setlocal
chcp 65001 > nul
title SW Analiz - SOLIDWORKS eklentisi kurulumu

rem ============================================================
rem  SW ANALIZ - SOLIDWORKS EKLENTISI KURULUMU
rem
rem  SAG TIK, "Yonetici olarak calistir". SOLIDWORKS KAPALI olmali.
rem
rem  NE YAPAR:
rem    1. Yonetici mi, SOLIDWORKS kapali mi, derleyici var mi bakar.
rem    2. Indirme damgasini kaldirir (zip tarayicidan indiyse Windows
rem       DLL'i baska surece yuklerken sessizce reddeder).
rem    3. SOLIDWORKS kurulum klasorunu kayit defterinden bulur
rem       (eklenti\araclar\SolidWorksBul.ps1). Bulamazsa klasor sordurur.
rem    4. bin ve obj klasorlerini silip eklentiyi SIFIRDAN derler
rem       (dotnet; yoksa Visual Studio MSBuild).
rem    5. Eski kayitlari siler, 64 bit regasm /codebase ile kaydeder,
rem       SOLIDWORKS acilisinda yuklensin diye AddInsStartup'i yazar.
rem    6. SOLIDWORKS'u acmadan sinar: yukleme, COM kaydi, anahtarlar.
rem
rem  Her sey EKLENTI-KURULUM-LOG.txt'ye de yazilir. Tekrar calistirmak
rem  zararsizdir. Fizik uygulamasinin kendisi icin KUR.bat ayrica gerekir.
rem ============================================================

set "KOK=%~dp0"
set "KIMLIK={69D014D5-D678-4821-80D0-28579A56B2BB}"
set "EKDIR=%KOK%eklenti\SwAnaliz.Eklenti"
set "PROJE=%EKDIR%\SwAnaliz.Eklenti.csproj"
set "DLL=%EKDIR%\bin\Release\net48\SwAnaliz.Eklenti.dll"
set "ARAC=%KOK%eklenti\araclar"
set "LOG=%KOK%EKLENTI-KURULUM-LOG.txt"
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe" set "PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
set "REGASM=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\RegAsm.exe"
set "REGASM32=%SystemRoot%\Microsoft.NET\Framework\v4.0.30319\RegAsm.exe"
set "YOLDOSYA=%TEMP%\swanaliz-solidworks-yolu.txt"
set "MSBDOSYA=%TEMP%\swanaliz-msbuild-yolu.txt"
set "RAPOR=%TEMP%\swanaliz-eklenti-sinama.txt"

> "%LOG%" echo SW Analiz eklenti kurulumu - %DATE% %TIME%
>>"%LOG%" echo kok: %KOK%

call :yaz "============================================"
call :yaz "  SW ANALIZ - SOLIDWORKS EKLENTISI KURULUMU"
call :yaz "============================================"
call :yaz ""

rem ---------- 1: on kosullar ----------
net session > nul 2>&1
if errorlevel 1 goto :yonetici_degil

if not exist "%PROJE%" goto :kaynak_yok

tasklist /fi "imagename eq SLDWORKS.exe" 2>nul | find /i "SLDWORKS.exe" > nul
if not errorlevel 1 goto :sw_acik

if not exist "%REGASM%" goto :regasm_yok

set "DERLEYICI="
set "MSB="
where dotnet > nul 2>&1
if not errorlevel 1 set "DERLEYICI=dotnet"
if not defined DERLEYICI call :msbuild_bul
if not defined DERLEYICI goto :derleyici_yok
call :yaz " [1/6] on kosullar     : yonetici, SOLIDWORKS kapali, derleyici: %DERLEYICI%"

rem ---------- 2: indirme damgasi ----------
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%KOK%eklenti' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >> "%LOG%" 2>&1
call :yaz " [2/6] indirme damgasi : kaldirildi"

rem ---------- 3: SOLIDWORKS klasoru ----------
set "SWYOL="
if exist "%YOLDOSYA%" del /q "%YOLDOSYA%" > nul 2>&1
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%ARAC%\SolidWorksBul.ps1" -Cikti "%YOLDOSYA%" >> "%LOG%" 2>&1
if exist "%YOLDOSYA%" set /p SWYOL=<"%YOLDOSYA%"
if defined SWYOL goto :sw_bulundu

call :yaz " [3/6] SOLIDWORKS      : otomatik bulunamadi, klasor secme penceresi aciliyor..."
call :yaz "                         SLDWORKS.exe olan klasoru secin."
"%PS%" -NoProfile -ExecutionPolicy Bypass -STA -File "%ARAC%\SolidWorksBul.ps1" -Sec -Cikti "%YOLDOSYA%"
if exist "%YOLDOSYA%" set /p SWYOL=<"%YOLDOSYA%"
if not defined SWYOL goto :sw_yok

:sw_bulundu
del /q "%YOLDOSYA%" > nul 2>&1
>>"%LOG%" echo SOLIDWORKS: %SWYOL%
call :yaz " [3/6] SOLIDWORKS      : %SWYOL%"

rem ---------- 4: temiz derleme ----------
call :yaz " [4/6] temiz derleme   : derleniyor, bir dakika surebilir..."
if exist "%EKDIR%\bin" rmdir /s /q "%EKDIR%\bin"
if exist "%EKDIR%\obj" rmdir /s /q "%EKDIR%\obj"
pushd "%KOK%"
if "%DERLEYICI%"=="dotnet" goto :derle_dotnet
"%MSB%" "%PROJE%" -restore -nologo -p:Configuration=Release "-p:SwAnalizSolidWorksYolu=%SWYOL%" >> "%LOG%" 2>&1
goto :derleme_bitti
:derle_dotnet
dotnet build "%PROJE%" -c Release --nologo "-p:SwAnalizSolidWorksYolu=%SWYOL%" >> "%LOG%" 2>&1
:derleme_bitti
set "DERLEME=%errorlevel%"
popd
if not "%DERLEME%"=="0" goto :derleme_hatasi
if not exist "%DLL%" goto :derleme_hatasi
for %%F in ("%DLL%") do call :yaz "                         %%~tF   %%~zF bayt"

rem ---------- 5: kayit ----------
rem  Eski kayitlar: 32 ve 64 bit kollarindan, baska klasorden kurulmus olsa da.
if exist "%REGASM32%" "%REGASM32%" /unregister "%DLL%" >> "%LOG%" 2>&1
"%REGASM%" /unregister "%DLL%" >> "%LOG%" 2>&1
reg delete "HKCR\CLSID\%KIMLIK%" /f >> "%LOG%" 2>&1
reg delete "HKCR\Wow6432Node\CLSID\%KIMLIK%" /f >> "%LOG%" 2>&1
reg delete "HKLM\SOFTWARE\Classes\CLSID\%KIMLIK%" /f >> "%LOG%" 2>&1
reg delete "HKLM\SOFTWARE\Classes\Wow6432Node\CLSID\%KIMLIK%" /f >> "%LOG%" 2>&1
reg delete "HKLM\SOFTWARE\SolidWorks\Addins\%KIMLIK%" /f >> "%LOG%" 2>&1
reg delete "HKLM\SOFTWARE\WOW6432Node\SolidWorks\Addins\%KIMLIK%" /f >> "%LOG%" 2>&1
reg delete "HKCU\SOFTWARE\SolidWorks\AddInsStartup\%KIMLIK%" /f >> "%LOG%" 2>&1

rem  /codebase: DLL GAC'a girmez, bulundugu yerden yuklenir. Imzasiz
rem  derleme icin regasm uyari (RA0000) verir; zararsiz.
"%REGASM%" /codebase "%DLL%" >> "%LOG%" 2>&1
if errorlevel 1 goto :kayit_hatasi
rem  Eklentinin [ComRegisterFunction]'i Addins ve AddInsStartup'i zaten yazar;
rem  burada ikisi de bir daha yazilir (regasm sessizce atlamissa diye).
reg add "HKLM\SOFTWARE\SolidWorks\Addins\%KIMLIK%" /ve /t REG_DWORD /d 1 /f >> "%LOG%" 2>&1
reg add "HKLM\SOFTWARE\SolidWorks\Addins\%KIMLIK%" /v Title /t REG_SZ /d "SW Analiz" /f >> "%LOG%" 2>&1
reg add "HKLM\SOFTWARE\SolidWorks\Addins\%KIMLIK%" /v Description /t REG_SZ /d "Acik montaji SW Analiz fizik uygulamasina gonderir." /f >> "%LOG%" 2>&1
reg add "HKCU\SOFTWARE\SolidWorks\AddInsStartup\%KIMLIK%" /ve /t REG_DWORD /d 1 /f >> "%LOG%" 2>&1
call :yaz " [5/6] 64 bit kayit    : yapildi"

rem ---------- 6: sinama ----------
call :yaz " [6/6] sinama          : SOLIDWORKS acmadan"
call :yaz ""
call :yaz "--------------------------------------------"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%ARAC%\EklentiSina.ps1" -Dll "%DLL%" > "%RAPOR%" 2>&1
type "%RAPOR%"
type "%RAPOR%" >> "%LOG%"
call :yaz "--------------------------------------------"
call :yaz ""

find "HER SEY CALISIYOR" "%RAPOR%" > nul
if errorlevel 1 goto :sinama_hatasi

call :yaz " EKLENTI HAZIR."
call :yaz ""
call :yaz " SOLIDWORKS'u acin, bir montaj acin. Komut yoneticisinde"
call :yaz " 'SW Analiz' sekmesi ve 'SW Analiz'e Gonder' dugmesi olacak;"
call :yaz " menu cubugunda da 'SW Analiz' menusu olur. Gorunmezse:"
call :yaz " Araclar, Eklentiler, 'SW Analiz' kutularini isaretleyin."
call :yaz ""
call :yaz " DIKKAT: bu klasoru silmeyin, tasimayin, adini degistirmeyin."
call :yaz " Kayit DLL'i bulundugu yerden gosteriyor. Tasirsaniz bu dosyayi"
call :yaz " tekrar calistirin."
goto :son

rem ============================================================
:msbuild_bul
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" exit /b
if exist "%MSBDOSYA%" del /q "%MSBDOSYA%" > nul 2>&1
"%VSWHERE%" -latest -prerelease -products * -requires Microsoft.Component.MSBuild -find MSBuild\**\Bin\MSBuild.exe > "%MSBDOSYA%" 2>nul
if exist "%MSBDOSYA%" set /p MSB=<"%MSBDOSYA%"
del /q "%MSBDOSYA%" > nul 2>&1
if not defined MSB exit /b
if exist "%MSB%" set "DERLEYICI=msbuild"
exit /b

:yonetici_degil
call :yaz " ! YONETICI DEGIL."
call :yaz ""
call :yaz "   Bu dosyaya SAG TIK, 'Yonetici olarak calistir'."
goto :son

:kaynak_yok
call :yaz " ! Eklenti kaynaklari burada degil:"
call :yaz "   %PROJE%"
call :yaz "   Bu dosya 'eklenti' klasoru ile AYNI yerde durmali."
goto :son

:sw_acik
call :yaz " ! SOLIDWORKS ACIK. Kapatin ve bu dosyayi tekrar calistirin."
call :yaz "   Acikken eklenti DLL'i kilitli kalir, degistirilemez."
goto :son

:regasm_yok
call :yaz " ! 64 bit regasm yok: %REGASM%"
call :yaz "   .NET Framework 4.8 kurulu olmali (Windows 10/11'de hazir gelir)."
goto :son

:derleyici_yok
call :yaz " ! Derleyici bulunamadi: ne dotnet ne Visual Studio MSBuild var."
call :yaz ""
call :yaz "   .NET SDK'yi kurun (ucretsiz, 8 veya ustu):"
call :yaz "   https://dotnet.microsoft.com/download"
call :yaz "   Sonra bu dosyayi tekrar calistirin."
goto :son

:sw_yok
call :yaz " ! SOLIDWORKS kurulum klasoru bulunamadi."
call :yaz "   Eklenti, SOLIDWORKS'un arayuz DLL'lerine karsi derlenir;"
call :yaz "   SOLIDWORKS kurulu makinede calistirin. Bakilan yerler:"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%ARAC%\SolidWorksBul.ps1" -Rapor
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%ARAC%\SolidWorksBul.ps1" -Rapor >> "%LOG%" 2>&1
goto :son

:derleme_hatasi
call :yaz ""
call :yaz " ! DERLEME BASARISIZ. Hicbir kayit degistirilmedi."
call :yaz ""
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Select-String -LiteralPath '%LOG%' -Pattern ' error |: error|hata' | Select-Object -First 8 | ForEach-Object { '   ' + $_.Line.Trim() }"
call :yaz ""
call :yaz "   Tamami: EKLENTI-KURULUM-LOG.txt"
call :yaz "   Ilk derlemede internet gerekebilir (.NET 4.8 referans paketi)."
goto :son

:kayit_hatasi
call :yaz ""
call :yaz " ! regasm kaydi basarisiz. Sebebi EKLENTI-KURULUM-LOG.txt icinde."
goto :son

:sinama_hatasi
call :yaz " EKLENTI CALISMIYOR."
call :yaz ""
call :yaz " Yukaridaki kutuyu OLDUGU GIBI gonderin: hangi adimda durdugu"
call :yaz " ve sebebi orada yaziyor."
find "80131515" "%RAPOR%" > nul
if errorlevel 1 goto :son
call :yaz ""
call :yaz " NOT: 80131515 indirme damgasi demektir. Klasor OneDrive, ag"
call :yaz " surucusu ya da zip'in ICINDEN calisiyor olabilir. Klasoru C:"
call :yaz " altinda duz bir yere kopyalayip bu dosyayi tekrar calistirin."
goto :son

:son
call :yaz ""
call :yaz " Kayit dosyasi: %LOG%"
echo(
pause
exit /b

:yaz
echo(%~1
>> "%LOG%" echo(%~1
exit /b
