<#
    SOLIDWORKS KURULUM KLASORUNU BULUR (icinde SolidWorks.Interop.sldworks.dll
    olan klasor; eklenti bu arayuz DLL'lerine karsi derlenir).

    Ciktisi : klasorun tam yolu (tek satir) ya da hicbir sey.
    -Rapor  : nereye baktigini ve ne buldugunu ayrintisiyla yazar.
    -Sec    : klasor secme penceresi acar, secimi saklar.
    -Cikti X: yolu ekrana degil X dosyasina yazar (BOM'suz). EKLENTI-KUR.bat
              bunu kullanir: "chcp 65001" altinda PowerShell'in ekran ciktisi
              basina BOM ekleyebiliyor, yol bozuluyordu.

    Neden PowerShell: SOLIDWORKS kurulum klasorunu surume gore
    "HKLM\SOFTWARE\SolidWorks\SOLIDWORKS 2022\Setup" altina yazar ve
    "reg query" ciktisini .bat icinde ayristirmak sessizce yanlis sonuc
    verebiliyor. PowerShell kayit defterini ayristirmadan okur.

    Elle secilen klasor %LOCALAPPDATA%\SwAnaliz\solidworks-yolu.txt icinde
    saklanir (depoyu kirletmemek icin).
#>

[CmdletBinding()]
param([switch]$Rapor, [switch]$Sec, [string]$Cikti)

$ErrorActionPreference = 'SilentlyContinue'
$arayuz = 'SolidWorks.Interop.sldworks.dll'

function Ver([string]$yol) {
    if ($Cikti) {
        [System.IO.File]::WriteAllText($Cikti, $yol, (New-Object System.Text.UTF8Encoding $false))
    } else {
        $yol
    }
}

$veri = Join-Path $env:LOCALAPPDATA 'SwAnaliz'
$hatirlanan = Join-Path $veri 'solidworks-yolu.txt'

# --- ELLE SECIM ---
if ($Sec) {
    Add-Type -AssemblyName System.Windows.Forms
    $d = New-Object System.Windows.Forms.FolderBrowserDialog
    $d.Description = 'SOLIDWORKS kurulum klasorunu secin (icinde SLDWORKS.exe olan klasor)'
    $d.ShowNewFolderButton = $false
    if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        $secilen = $d.SelectedPath.TrimEnd('\')
        if (Test-Path (Join-Path $secilen $arayuz)) {
            New-Item -ItemType Directory -Force -Path $veri | Out-Null
            Set-Content -LiteralPath $hatirlanan -Value $secilen -Encoding UTF8
            Ver $secilen
        } else {
            Write-Host ''
            Write-Host "  ! Secilen klasorde $arayuz YOK:"
            Write-Host "    $secilen"
            Write-Host '    SLDWORKS.exe ile ayni klasoru secin.'
            Write-Host ''
        }
    }
    return
}

# Daha once elle secilmis ve hala gecerliyse onu kullan
if (-not $Rapor -and (Test-Path -LiteralPath $hatirlanan)) {
    $eski = (Get-Content -LiteralPath $hatirlanan -Raw).Trim().TrimStart([char]0xFEFF)
    if ($eski -and (Test-Path (Join-Path $eski $arayuz))) {
        Ver (Get-Item -LiteralPath $eski).FullName
        return
    }
}

$adaylar = New-Object System.Collections.Generic.List[object]

function Ekle($kaynak, $yol) {
    if ([string]::IsNullOrWhiteSpace($yol)) { return }
    $yol = $yol.Trim().Trim('"').TrimEnd('\')
    $adaylar.Add([pscustomobject]@{ Kaynak = $kaynak; Yol = $yol })
}

# 1 - Kayit defteri: surumsuz ve SURUME GORE anahtarlar (en yeni surum once)
foreach ($dal in @('HKLM:\SOFTWARE\SolidWorks', 'HKLM:\SOFTWARE\WOW6432Node\SolidWorks')) {
    $altlar = Get-ChildItem -Path $dal | Where-Object { $_.PSChildName -like 'SOLIDWORKS 20*' } |
              Sort-Object -Property PSChildName -Descending
    foreach ($alt in $altlar) {
        $k = Join-Path $alt.PSPath 'Setup'
        Ekle $alt.PSChildName (Get-ItemProperty -Path $k -Name 'SolidWorks Folder').'SolidWorks Folder'
    }
    Ekle "$dal\Setup" (Get-ItemProperty -Path "$dal\Setup" -Name 'SolidWorks Folder').'SolidWorks Folder'
}

# 2 - COM kaydi: SldWorks.Application -> CLSID -> LocalServer32 -> exe
$clsid = (Get-ItemProperty -Path 'Registry::HKEY_CLASSES_ROOT\SldWorks.Application\CLSID').'(default)'
if ($clsid) {
    $exe = (Get-ItemProperty -Path "Registry::HKEY_CLASSES_ROOT\CLSID\$clsid\LocalServer32").'(default)'
    if ($exe) {
        $exe = ($exe -replace '"', '') -replace '\s+/.*$', ''
        Ekle 'COM kaydi' (Split-Path -Parent $exe)
    }
}

# 3 - Uygulama yolu kaydi
$ap = (Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\SLDWORKS.exe').'(default)'
if ($ap) { Ekle 'App Paths' (Split-Path -Parent ($ap -replace '"', '')) }

# 4 - Bilinen klasorler
foreach ($kok in @($env:ProgramW6432, ${env:ProgramFiles}, 'C:\Program Files', 'D:\Program Files', 'E:\Program Files')) {
    if ($kok) { Ekle 'bilinen klasor' (Join-Path $kok 'SOLIDWORKS Corp\SOLIDWORKS') }
}

# 5 - Son care: sabit disklerde SINIRLI arama
$bulunmusMu = $adaylar | Where-Object { Test-Path (Join-Path $_.Yol $arayuz) }
if (-not $bulunmusMu) {
    foreach ($s in (Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free -ne $null })) {
        $tara = Join-Path $s.Root 'Program Files'
        if (-not (Test-Path $tara)) { continue }
        Get-ChildItem -Path $tara -Filter $arayuz -Recurse -Depth 3 |
            ForEach-Object { Ekle "arama ($($s.Name):)" $_.DirectoryName }
    }
}

$gecerli = @($adaylar | Where-Object { Test-Path (Join-Path $_.Yol $arayuz) })

if ($Rapor) {
    Write-Host ''
    Write-Host '  --- SOLIDWORKS ARAMA RAPORU ---'
    if ($adaylar.Count -eq 0) { Write-Host '   hicbir aday bulunamadi' }
    foreach ($a in $adaylar) {
        $v = if (Test-Path (Join-Path $a.Yol $arayuz)) { 'ARAYUZ VAR' }
             elseif (Test-Path $a.Yol) { 'klasor var, arayuz YOK' }
             else { 'klasor yok' }
        Write-Host ("   [{0,-22}] {1,-22} {2}" -f $a.Kaynak, $v, $a.Yol)
    }
    Write-Host ''
    return
}

if ($gecerli.Count -gt 0) {
    # 8.3 kisa ad degil, tam yol ("App Paths" kimi makinede kisa ad donduruyor)
    Ver (Get-Item -LiteralPath $gecerli[0].Yol).FullName
}
