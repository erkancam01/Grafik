#!/usr/bin/env bash
#
# SW ANALIZ EKLENTISI - SOLIDWORKS'SUZ DOGRULAMA (Linux; .NET 8 SDK yeter)
#
#   bash eklenti/dogrulama/dogrula.sh
#
# 1. DERLEME: eklentinin TUM kaynaklari csc ile, gercek .NET Framework 4.8
#    referans derlemelerine ve GERCEK SOLIDWORKS arayuz DLL'lerine karsi
#    derlenir (-link = EmbedInteropTypes, -warnaserror, nullable acik).
#    Microsoft.CSharp BILEREK verilmez: arayuzlerin "dynamic" donen bir
#    uyesi yanlislikla dogrudan kullanilirsa (cast, metoda arguman) CS0656
#    ile burada patlar - Windows'ta degil.
#    El yazimi taslak (stub) yerine gercek arayuz DLL'leri kullanilir:
#    uye imzalari ve enum degerleri birebir dogru olsun diye. Depoya
#    KOPYALANMAZ; yol disaridan verilir:
#        SWREF=<SolidWorks.Interop.*.dll klasoru>   (yoksa adim ATLANIR)
#        NET48REF=<net48 referans derlemeleri>       (yoksa NuGet onbellegi)
# 2. GERCEK PROJE: SwAnaliz.Eklenti.csproj dotnet build ile (projenin gecici
#    bir kopyasi derlenir; depoda bin/obj birakmaz). Yalniz SWREF varsa.
# 3. PAKET: SOLIDWORKS bilmeyen dosyalar (Model, Donusum, AgKutle, Metin,
#    JsonYazici, PaketYazici) .NET 8'de analitik sonuclara karsi sinanir,
#    ornek .swanaliz yazilir (PaketDeneme, tr-TR kulturunde).
# 4. SOZLESME: dogrula.py paketi TASARIM.md §1'e gore denetler ve
#    uygulamanin kendi okuyucusuyla (uygulama/swanaliz/paket.py) acar.
#
# SOLIDWORKS'U CALISTIRMAZ: API'nin calisma anindaki davranisi (donusum
# uzaylari, iliski varliklari...) burada SINANAMAZ; o, gercek montajla
# EKLENTI-KUR.bat sonrasi elle denenir. Gercek bir aktarimi denetlemek icin:
#   python3 eklenti/dogrulama/dogrula.py "%LOCALAPPDATA%\SwAnaliz\Aktarimlar\X.swanaliz"

set -uo pipefail

BURASI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EKLENTI="$(cd "$BURASI/../SwAnaliz.Eklenti" && pwd)"
KOK="$(cd "$BURASI/../.." && pwd)"
GECICI="$(mktemp -d "${TMPDIR:-/tmp}/swanaliz-dogrula.XXXXXX")"
trap 'rm -rf "$GECICI"' EXIT

SONUC=0
kirik() { echo "   KIRIK: $*"; SONUC=1; }

if ! command -v dotnet > /dev/null 2>&1; then
  echo "dotnet yok: .NET 8 SDK kurun (ornek: apt-get install dotnet-sdk-8.0)."
  exit 2
fi

# ---------------------------------------------------------------- yollar
ilk_var() { for y in "$@"; do if [ -n "$y" ] && [ -f "$y/$DOSYA" ]; then echo "$y"; return; fi; done; }

DOSYA=mscorlib.dll
NET48REF="$(ilk_var "${NET48REF:-}" \
  "$KOK/../refkeep/araclar/net48ref" \
  "$HOME/.nuget/packages/microsoft.netframework.referenceassemblies.net48/1.0.3/build/.NETFramework/v4.8" \
  /usr/lib/mono/4.8-api)"
DOSYA=SolidWorks.Interop.sldworks.dll
SWREF="$(ilk_var "${SWREF:-}" "$KOK/../refkeep/araclar/swref")"

DOTNET_KOK="$(dirname "$(readlink -f "$(command -v dotnet)")")"
CSC="$(ls -d "$DOTNET_KOK"/sdk/*/Roslyn/bincore/csc.dll 2> /dev/null | sort -V | tail -1)"

# ---------------------------------------------------------------- 1
echo "== 1. csc: tum kaynaklar, net48 + gercek SOLIDWORKS arayuzu =="
if [ -z "$SWREF" ]; then
  echo "   ATLANDI: SOLIDWORKS arayuz DLL'leri yok (SWREF=<klasor> verin)."
elif [ -z "$NET48REF" ]; then
  echo "   ATLANDI: net48 referans derlemeleri yok (NET48REF=<klasor> verin"
  echo "   ya da once 2. adimi calistirip NuGet onbellegini doldurun)."
elif [ -z "$CSC" ]; then
  kirik "csc.dll bulunamadi ($DOTNET_KOK/sdk/*/Roslyn/bincore)"
else
  echo "   net48 : $NET48REF"
  echo "   swref : $SWREF"
  REFS=()
  for r in mscorlib System System.Core System.Drawing System.Windows.Forms System.Xml System.IO.Compression; do
    REFS+=("-r:$NET48REF/$r.dll")
  done
  LINKS=()
  for l in sldworks swconst swpublished; do
    LINKS+=("-link:$SWREF/SolidWorks.Interop.$l.dll")
  done
  if dotnet "$CSC" -nologo -noconfig -nostdlib -target:library -platform:x64 -langversion:latest \
       -nullable:enable -warnaserror -nowarn:1701,1702 -out:"$GECICI/SwAnaliz.Eklenti.dll" \
       "${REFS[@]}" "${LINKS[@]}" "$EKLENTI"/*.cs > "$GECICI/csc.txt" 2>&1; then
    echo "   TAMAM ($(ls "$EKLENTI"/*.cs | wc -l) dosya, 0 uyari)"
  else
    grep -E "error|warning" "$GECICI/csc.txt" | sort -u | head -40
    kirik "csc derlemesi"
  fi
fi

# ---------------------------------------------------------------- 2
echo "== 2. dotnet build: gercek SwAnaliz.Eklenti.csproj =="
if [ -z "$SWREF" ]; then
  echo "   ATLANDI: SWREF yok."
elif mkdir -p "$GECICI/eklenti" && cp "$EKLENTI"/*.cs "$EKLENTI"/*.csproj "$GECICI/eklenti/" \
     && dotnet build "$GECICI/eklenti/SwAnaliz.Eklenti.csproj" -c Release --nologo -warnaserror \
       "-p:SwAnalizSolidWorksYolu=$SWREF" > "$GECICI/build.txt" 2>&1; then
  echo "   TAMAM"
else
  grep -E "error|warning" "$GECICI/build.txt" | sort -u | head -40
  kirik "dotnet build"
fi

# ---------------------------------------------------------------- 3
echo "== 3. PaketDeneme: saf dosyalar + ornek paket (.NET 8, tr-TR) =="
PAKET="$GECICI/Deneme Mekanizmasi.swanaliz"
if dotnet build "$BURASI/PaketDeneme/PaketDeneme.csproj" -c Release --nologo \
     "-p:BaseOutputPath=$GECICI/deneme-bin/" "-p:BaseIntermediateOutputPath=$GECICI/deneme-obj/" \
     > "$GECICI/deneme-build.txt" 2>&1; then
  if ! dotnet "$GECICI/deneme-bin/Release/net8.0/PaketDeneme.dll" "$PAKET"; then
    kirik "PaketDeneme sinamalari"
  fi
else
  grep -E "error|warning" "$GECICI/deneme-build.txt" | sort -u | head -40
  kirik "PaketDeneme derlemesi"
fi

# ---------------------------------------------------------------- 4
echo "== 4. dogrula.py: TASARIM.md §1 sozlesmesi + uygulamanin okuyucusu =="
if [ ! -f "$PAKET" ]; then
  kirik "paket yazilmamis"
elif ! command -v python3 > /dev/null 2>&1; then
  echo "   ATLANDI: python3 yok."
elif ! python3 "$BURASI/dogrula.py" "$PAKET" --ornek; then
  kirik "paket sozlesmesi"
fi

echo
if [ "$SONUC" -eq 0 ]; then echo "== DOGRULAMA TEMIZ =="; else echo "== DOGRULAMA KIRIK =="; fi
exit "$SONUC"
