using System.Collections.Generic;

namespace SwAnaliz.Eklenti;

// Pakete yazilacak veri. Alan adlari docs/TASARIM.md §1 ile birebir eslesir
// (eslesme PaketYazici'da). Saf veri; SOLIDWORKS bilmez.

/// <summary>Tek bir parca dosyasi + yapilandirma icin bir kez hesaplananlar.</summary>
internal sealed class ParcaVerisi
{
    /// <summary>Paket icindeki yol: "meshes/Pim__Varsayilan.stl".</summary>
    internal string AgYolu = "";

    /// <summary>Ucgenler, parca-yerel metre: her ucgen 9 sayi (3 kose).</summary>
    internal List<float> Ucgenler = new List<float>();

    internal double? Kutle;
    internal double[]? KutleMerkezi;

    /// <summary>[Ixx, Iyy, Izz, Ixy, Ixz, Iyz] COM'da, parca-yerel eksenler, TENSOR bilesenleri.</summary>
    internal double[]? Atalet;

    internal Malzeme? Malzeme;

    /// <summary>Parca belgesinin kendi rengi (bilesende renk yoksa kullanilir).</summary>
    internal double[]? Renk;

    internal List<SupurmeYolu> SupurmeYollari = new List<SupurmeYolu>();
    internal Helis? Helis;
    internal double? SacKalinligi;
}

internal sealed class Malzeme
{
    internal string Ad = "";
    internal double? Yogunluk;
    internal double? E;
    internal double? Nu;
}

internal sealed class SupurmeYolu
{
    internal List<V3> Noktalar = new List<V3>();

    /// <summary>"circle" | "rect" | null.</summary>
    internal string? ProfilSekli;
    internal double? Cap;
    internal double? Genislik;
    internal double? Yukseklik;
}

internal sealed class Helis
{
    internal double? Cap;
    internal double? Adim;
    internal double? Tur;
    internal V3? EksenNoktasi;
    internal V3? EksenYonu;
}

/// <summary>Montajdaki bir parca ornegi.</summary>
internal sealed class ParcaKaydi
{
    internal string Id = "";
    internal string Ad = "";
    internal string Dosya = "";
    internal string Yapilandirma = "";
    internal Donusum Dunya = Donusum.Birim;
    internal bool Sabit;
    internal bool Gizli;
    internal string? Grup;
    internal double[] Renk = { 0.8, 0.8, 0.82 };
    internal bool AdYaySoyler;
    internal ParcaVerisi Veri = new ParcaVerisi();

    /// <summary>Gezinme sirasinda: hangi rijit cisme bagli (null = serbest, "ZEMIN" = zemin).</summary>
    internal string? Anahtar;
}

internal sealed class IliskiKaydi
{
    internal string Id = "";
    internal string Ad = "";
    internal string Tur = "unknown";
    internal int SwTur;
    internal bool Bastirilmis;
    internal string? Hizalama;
    internal double? Deger;
    internal double? Min;
    internal double? Max;
    internal double? Oran;
    internal List<VarlikKaydi> Varliklar = new List<VarlikKaydi>();
}

internal sealed class VarlikKaydi
{
    /// <summary>Parca kimligi; null = zemin (montajin kendi referansi).</summary>
    internal string? Parca;
    internal string Cins = "other";
    internal V3 Nokta;
    internal V3? Yon;
    internal double? Yaricap;
    internal double? Yaricap2;
}

/// <summary>Paketin tamami.</summary>
internal sealed class PaketModeli
{
    internal string MontajAdi = "";
    internal string MontajYolu = "";
    internal string SolidWorksSurumu = "";
    internal string Aktarici = "";
    internal List<ParcaKaydi> Parcalar = new List<ParcaKaydi>();
    internal List<IliskiKaydi> Iliskiler = new List<IliskiKaydi>();
    internal List<string> Uyarilar = new List<string>();
}
