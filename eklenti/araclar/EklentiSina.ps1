<#
    SW ANALIZ EKLENTISINI SOLIDWORKS ACMADAN SINAR. EKLENTI-KUR.bat cagirir.

      1 yukleme   : DLL .NET Framework'e yukleniyor mu, Eklenti sinifi var mi
      2 com kaydi : SOLIDWORKS'un kullandigi yol (ProgID -> CLSID -> CodeBase)
                    calisiyor mu; nesne uretiliyor mu
      3 solidworks: HKLM ...\SolidWorks\Addins\{GUID} ve
                    HKCU ...\SolidWorks\AddInsStartup\{GUID} yazilmis mi

    Hepsi gecerse son satir "HER SEY CALISIYOR" olur (bat bunu arar).
    64 bit PowerShell'de calismali (eklenti x64).
#>

param([Parameter(Mandatory = $true)][string]$Dll)

$ErrorActionPreference = 'Stop'
$kimlik = '{69D014D5-D678-4821-80D0-28579A56B2BB}'
$progId = 'SwAnaliz.Eklenti'

function Satir([string]$ad, [string]$deger) { ('   {0,-12}: {1}' -f $ad, $deger) }
function Kok([Exception]$e) { while ($e.InnerException) { $e = $e.InnerException }; return $e }

Satir 'dosya' $Dll
Satir 'powershell' ($(if ([Environment]::Is64BitProcess) { '64 bit' } else { '32 bit (!)' }))

# --- 1. YUKLEME ---
try {
    $asm = [Reflection.Assembly]::LoadFrom($Dll)
    $tur = $asm.GetType('SwAnaliz.Eklenti.Eklenti', $true)
    $arayuzler = ($tur.GetInterfaces() | ForEach-Object { $_.Name }) -join ','
    if ($arayuzler -notmatch 'ISwAddin') { throw "ISwAddin uygulanmiyor ($arayuzler)" }
    Satir '1 yukleme' ('TAMAM  ' + $asm.GetName().Version)
}
catch {
    $k = Kok $_.Exception
    Satir '1 yukleme' ('HATA  ' + $k.GetType().Name + '  ' + $k.Message)
    Satir 'SONUC' 'DLL YUKLENEMIYOR'
    exit 1
}

# --- 2. COM KAYDI ---
try {
    $comTur = [Type]::GetTypeFromProgID($progId)
    if (-not $comTur) { throw "ProgID kayitli degil: $progId" }
    if (('{' + $comTur.GUID.ToString().ToUpperInvariant() + '}') -ne $kimlik) {
        throw ('ProgID baska bir CLSID gosteriyor: ' + $comTur.GUID)
    }
    $kod = (Get-ItemProperty -Path "Registry::HKEY_CLASSES_ROOT\CLSID\$kimlik\InprocServer32").CodeBase
    if (-not $kod) { throw 'CodeBase yok (regasm /codebase calismamis)' }
    $nesne = [Activator]::CreateInstance($comTur)
    if (-not $nesne) { throw 'nesne uretilemedi' }
    Satir '2 com kaydi' 'TAMAM'
    Satir 'CodeBase' $kod
}
catch {
    $k = Kok $_.Exception
    Satir '2 com kaydi' ('HATA  ' + $k.GetType().Name + '  ' + $k.Message)
    Satir 'SONUC' 'COM KAYDI CALISMIYOR'
    exit 1
}

# --- 3. SOLIDWORKS ANAHTARLARI ---
$eksik = @()
if (-not (Test-Path "HKLM:\SOFTWARE\SolidWorks\Addins\$kimlik")) { $eksik += 'HKLM Addins' }
if (-not (Test-Path "HKCU:\SOFTWARE\SolidWorks\AddInsStartup\$kimlik")) { $eksik += 'HKCU AddInsStartup' }
if ($eksik.Count -gt 0) {
    Satir '3 solidworks' ('HATA  eksik: ' + ($eksik -join ', '))
    Satir 'SONUC' 'SOLIDWORKS ANAHTARLARI EKSIK'
    exit 1
}
Satir '3 solidworks' 'TAMAM'

# --- uygulama kaydi (KUR.bat) - yalniz bilgi, eklentiyi engellemez ---
$klasor = $null
try { $klasor = (Get-ItemProperty -Path 'HKCU:\Software\SwAnaliz').KlasorYolu } catch { }
if ($klasor -and (Test-Path -LiteralPath (Join-Path $klasor 'SW-ANALIZ.bat'))) {
    Satir 'uygulama' ('kurulu: ' + $klasor)
} else {
    Satir 'uygulama' 'KURULU DEGIL - once KUR.bat (eklenti yine calisir, paketi kaydeder)'
}

Satir 'SONUC' 'HER SEY CALISIYOR'
exit 0
