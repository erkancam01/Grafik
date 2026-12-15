using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Threading;

namespace SwAnaliz.Eklenti;

/// <summary>
/// SOLIDWORKS'SUZ SINAMA: eklentinin saf dosyalari (Donusum, AgKutle, Metin,
/// JsonYazici, PaketYazici, Model) analitik sonuclara karsi sinanir, sonra
/// ornek bir paket yazilir (dogrula.py onu Python okuyucusuyla acar).
/// </summary>
/// <remarks>
/// Kultur bilerek tr-TR yapilir: sayilar "0,5" yazilirsa ya da "I" -> "ı"
/// donusumu bir seyi bozarsa burada yakalanir.
/// </remarks>
internal static class Program
{
    private static int _hata;

    /// <summary>Aktarici.Zemin ile ayni (Aktarici SOLIDWORKS bildigi icin burada derlenmez).</summary>
    private const string Aktarici_Zemin = "ZEMIN";

    private static int Main(string[] args)
    {
        try
        {
            var tr = new CultureInfo("tr-TR");
            Thread.CurrentThread.CurrentCulture = tr;
            Thread.CurrentThread.CurrentUICulture = tr;
            Console.WriteLine("  kultur        : tr-TR (0.5 -> \"" + 0.5.ToString(CultureInfo.CurrentCulture) + "\")");
        }
#pragma warning disable CA1031
        catch (CultureNotFoundException)
#pragma warning restore CA1031
        {
            Console.WriteLine("  kultur        : tr-TR YOK (ICU yok?), degismez kultur ile devam");
        }

        string hedef = args.Length > 0 ? args[0] : Path.Combine(Path.GetTempPath(), "swanaliz-deneme.swanaliz");

        DonusumSina();
        AgKutleSina();
        MetinSina();
        JsonSina();

        PaketModeli m = OrnekModel();
        string yazilan = PaketYazici.Yaz(m, hedef);
        Bak(yazilan == hedef, "paket hedefe yazilmadi: " + yazilan);
        Bak(!File.Exists(hedef + ".yaziliyor"), "gecici dosya kaldi");
        Console.WriteLine("  paket         : " + yazilan);

        // Ikinci yazim ayni yere: uzerine yazmali (eklenti her seferinde ayni ada yazar)
        string ikinci = PaketYazici.Yaz(m, hedef);
        Bak(ikinci == hedef, "uzerine yazilamadi: " + ikinci);

        Console.WriteLine(_hata == 0 ? "  C# SINAMALARI : TAMAM" : "  C# SINAMALARI : " + _hata + " HATA");
        return _hata == 0 ? 0 : 1;
    }

    // ------------------------------------------------------------------ yardim

    private static void Bak(bool kosul, string ne)
    {
        if (!kosul)
        {
            _hata++;
            Console.WriteLine("  HATA: " + ne);
        }
    }

    private static bool Yakin(double a, double b, double tol) => Math.Abs(a - b) <= tol;

    /// <summary>Eksenlere paralel kutu, disa bakan ucgenler (12 ucgen).</summary>
    private static void Kutu(List<float> u, V3 merkez, double a, double b, double c)
    {
        double[] xs = { merkez.X - (a / 2), merkez.X + (a / 2) };
        double[] ys = { merkez.Y - (b / 2), merkez.Y + (b / 2) };
        double[] zs = { merkez.Z - (c / 2), merkez.Z + (c / 2) };
        V3 K(int i, int j, int k) => new V3(xs[i], ys[j], zs[k]);

        // her yuz: 4 kose (sirasi onemsiz, yon asagida duzeltilir) + disa normal
        var yuzler = new (V3 a, V3 b, V3 c, V3 d, V3 n)[]
        {
            (K(0, 0, 0), K(0, 1, 0), K(0, 1, 1), K(0, 0, 1), new V3(-1, 0, 0)),
            (K(1, 0, 0), K(1, 1, 0), K(1, 1, 1), K(1, 0, 1), new V3(1, 0, 0)),
            (K(0, 0, 0), K(1, 0, 0), K(1, 0, 1), K(0, 0, 1), new V3(0, -1, 0)),
            (K(0, 1, 0), K(1, 1, 0), K(1, 1, 1), K(0, 1, 1), new V3(0, 1, 0)),
            (K(0, 0, 0), K(1, 0, 0), K(1, 1, 0), K(0, 1, 0), new V3(0, 0, -1)),
            (K(0, 0, 1), K(1, 0, 1), K(1, 1, 1), K(0, 1, 1), new V3(0, 0, 1)),
        };
        foreach (var y in yuzler)
        {
            Ucgen(u, y.a, y.b, y.c, y.n);
            Ucgen(u, y.a, y.c, y.d, y.n);
        }
    }

    private static void Ucgen(List<float> u, V3 a, V3 b, V3 c, V3 disa)
    {
        if (V3.Nokta(V3.Capraz(b - a, c - a), disa) < 0)
        {
            (b, c) = (c, b);
        }

        foreach (V3 p in new[] { a, b, c })
        {
            u.Add((float)p.X);
            u.Add((float)p.Y);
            u.Add((float)p.Z);
        }
    }

    // ------------------------------------------------------------------ sinamalar

    private static void DonusumSina()
    {
        double aci = 30 * Math.PI / 180;
        var x = new V3(Math.Cos(aci), Math.Sin(aci), 0);
        var y = new V3(-Math.Sin(aci), Math.Cos(aci), 0);
        var z = new V3(0, 0, 1);
        var t = new V3(0.1, 0.2, 0.3);
        Donusum d = Donusum.Sutunlardan(x, y, z, t);

        V3 p = d.Nokta(new V3(1, 0, 0));
        Bak(V3.Uzaklik(p, x + t) < 1e-12, "Donusum.Nokta: yerel X dunyada sutun 0 + t olmali");

        double[] s = d.Satir16();
        Bak(s.Length == 16, "Satir16 uzunlugu");
        V3[] sutunlar = { x, y, z };
        for (int j = 0; j < 3; j++)
        {
            Bak(Yakin(s[j], sutunlar[j].X, 1e-15) && Yakin(s[4 + j], sutunlar[j].Y, 1e-15) && Yakin(s[8 + j], sutunlar[j].Z, 1e-15),
                "Satir16: yerel eksen " + j + " sutun " + j + "'de olmali (satir oncelikli, sutun vektoru)");
        }
        Bak(Yakin(s[3], 0.1, 1e-15) && Yakin(s[7], 0.2, 1e-15) && Yakin(s[11], 0.3, 1e-15),
            "Satir16: oteleme 3, 7, 11'de olmali");
        Bak(s[12] == 0 && s[13] == 0 && s[14] == 0 && s[15] == 1, "Satir16: son satir 0 0 0 1");

        Bak(d.Ters().Carp(d).BirimeYakin(1e-12), "Ters * d = birim olmali");
        Bak(d.Carp(d.Ters()).BirimeYakin(1e-12), "d * Ters = birim olmali");

        // Olcekli (SOLIDWORKS bilesen donusumu olcek tasiyabilir): genel ters
        Donusum o = Donusum.Sutunlardan(x * 2, y * 2, z * 2, t);
        Bak(o.Ters().Carp(o).BirimeYakin(1e-12), "olcekli donusumun tersi");

        // Carp sirasi: a.Carp(b) once b sonra a
        Donusum otele = Donusum.Sutunlardan(new V3(1, 0, 0), new V3(0, 1, 0), new V3(0, 0, 1), new V3(1, 0, 0));
        V3 q = d.Carp(otele).Nokta(V3.Sifir);
        Bak(V3.Uzaklik(q, d.Nokta(new V3(1, 0, 0))) < 1e-12, "Carp sirasi");
    }

    private static void AgKutleSina()
    {
        // L bicimi: iki kutu. Analitik: her kutunun kendi carpim terimleri sifir,
        // bilesik cisimde tensor Ixy = -sum m_i dx_i dy_i (paralel eksen).
        var u = new List<float>();
        var kutular = new (V3 c, double a, double b, double cc)[]
        {
            (new V3(0, 0, 0), 0.2, 0.02, 0.02),
            (new V3(0.09, 0.05, 0), 0.02, 0.08, 0.02),
        };
        foreach (var k in kutular)
        {
            Kutu(u, k.c, k.a, k.b, k.cc);
        }

        double M = 0;
        V3 ms = V3.Sifir;
        foreach (var k in kutular)
        {
            double mk = k.a * k.b * k.cc;
            M += mk;
            ms = ms + (k.c * mk);
        }

        V3 com = ms * (1 / M);
        double ixx = 0, iyy = 0, izz = 0, ixy = 0, ixz = 0, iyz = 0;
        foreach (var k in kutular)
        {
            double mk = k.a * k.b * k.cc;
            V3 d = k.c - com;
            ixx += (mk * ((k.b * k.b) + (k.cc * k.cc)) / 12) + (mk * ((d.Y * d.Y) + (d.Z * d.Z)));
            iyy += (mk * ((k.a * k.a) + (k.cc * k.cc)) / 12) + (mk * ((d.X * d.X) + (d.Z * d.Z)));
            izz += (mk * ((k.a * k.a) + (k.b * k.b)) / 12) + (mk * ((d.X * d.X) + (d.Y * d.Y)));
            ixy -= mk * d.X * d.Y;
            ixz -= mk * d.X * d.Z;
            iyz -= mk * d.Y * d.Z;
        }

        AgKutle? h = AgKutle.Hesapla(u);
        Bak(h is not null, "AgKutle null");
        if (h is null)
        {
            return;
        }

        double olcek = M * 0.01;   // kg*m^2 mertebesi
        Bak(Yakin(h.Hacim, M, M * 1e-5), "hacim: " + h.Hacim + " beklenen " + M);
        Bak(V3.Uzaklik(h.Merkez, com) < 1e-6, "kutle merkezi");
        double[] beklenen = { ixx, iyy, izz, ixy, ixz, iyz };
        string[] adlar = { "Ixx", "Iyy", "Izz", "Ixy", "Ixz", "Iyz" };
        for (int i = 0; i < 6; i++)
        {
            Bak(Yakin(h.Tensor[i], beklenen[i], olcek * 1e-4),
                adlar[i] + ": " + h.Tensor[i].ToString("R", CultureInfo.InvariantCulture)
                + " beklenen " + beklenen[i].ToString("R", CultureInfo.InvariantCulture));
        }

        Bak(ixy < 0 && h.Tensor[3] < 0, "L bicimi icin tensor Ixy negatif olmali (TENSOR gelenegi)");

        // Ters yonlu ag (icine bakan): hacim yine pozitif olmali
        var ters = new List<float>(u.Count);
        for (int i = 0; i < u.Count; i += 9)
        {
            ters.AddRange(new[] { u[i], u[i + 1], u[i + 2], u[i + 6], u[i + 7], u[i + 8], u[i + 3], u[i + 4], u[i + 5] });
        }

        AgKutle? h2 = AgKutle.Hesapla(ters);
        Bak(h2 is not null && Yakin(h2.Hacim, M, M * 1e-5), "ters yonlu agda hacim pozitif olmali");
        Bak(h2 is not null && Yakin(h2.Tensor[0], ixx, olcek * 1e-4), "ters yonlu agda Ixx pozitif olmali");
    }

    private static void MetinSina()
    {
        Bak(Metin.GuvenliAd("Çark Dişli-1") == "Cark_Disli-1", "GuvenliAd Turkce: " + Metin.GuvenliAd("Çark Dişli-1"));
        Bak(Metin.GuvenliAd("Varsayılan") == "Varsayilan", "GuvenliAd Varsayılan");
        Bak(Metin.GuvenliAd("ĞÜŞİÖÇğüşıöç") == "GUSIOCgusioc", "GuvenliAd tum Turkce harfler: " + Metin.GuvenliAd("ĞÜŞİÖÇğüşıöç"));
        Bak(Metin.GuvenliAd("") == "adsiz" && Metin.GuvenliAd(null) == "adsiz", "GuvenliAd bos");
        Bak(Metin.GuvenliAd(new string('a', 200)).Length == 80, "GuvenliAd 80 sinir");

        Bak(Metin.YayAdiMi("BASKI YAYI-1"), "YayAdiMi BASKI YAYI");
        Bak(Metin.YayAdiMi("SPRING-2"), "YayAdiMi SPRING (tr-TR'de ToLower 'sprıng' olur)");
        Bak(Metin.YayAdiMi("Basma Yayı"), "YayAdiMi Yayı");
        Bak(Metin.YayAdiMi("torsion_spring"), "YayAdiMi torsion_spring");
        Bak(!Metin.YayAdiMi("Kayış-1"), "YayAdiMi Kayış yanlis pozitif");
        Bak(!Metin.YayAdiMi("Pim-1"), "YayAdiMi Pim");

        Bak(Metin.DosyaAdi("A/B:C*?") == "A_B_C__" || Path.DirectorySeparatorChar == '/', "DosyaAdi");
        Bak(Metin.SonParca("Alt-1/Pim-1") == "Pim-1", "SonParca");
    }

    private static void JsonSina()
    {
        var y = new JsonYazici();
        y.NesneBasla();
        y.Alan("a", 0.1);
        y.Alan("b", 1e-300);
        y.Alan("c", double.NaN);
        y.Alan("d", "tırnak \" ters\\ \n satır \u2028 İ");
        y.NesneBitir();
        string s = y.ToString();
        Bak(s.Contains("\"a\": 0.1", StringComparison.Ordinal), "JSON sayi nokta ile, 'R': " + s);
        Bak(s.Contains("1E-300", StringComparison.Ordinal), "JSON kucuk sayi");
        Bak(s.Contains("\"c\": null", StringComparison.Ordinal), "JSON NaN -> null");
        Bak(s.Contains("\\\"", StringComparison.Ordinal) && s.Contains("\\\\", StringComparison.Ordinal)
            && s.Contains("\\n", StringComparison.Ordinal) && s.Contains("\\u2028", StringComparison.Ordinal),
            "JSON kacis");
    }

    // ------------------------------------------------------------------ ornek paket

    /// <summary>
    /// Kucuk bir mekanizma: sabit govde, donen krank, iki ornegi olan pim
    /// (tek STL paylasir), rijit alt montajdan iki parca (ayni grup), ipuclu yay.
    /// </summary>
    private static PaketModeli OrnekModel()
    {
        var m = new PaketModeli
        {
            MontajAdi = "Deneme Mekanizması.SLDASM",
            MontajYolu = @"C:\Projeler\Deneme Mekanizması.SLDASM",
            SolidWorksSurumu = "30.1.0",
            Aktarici = "SwAnaliz.Eklenti 1.0.0 (dogrulama)",
        };

        var govde = new ParcaVerisi { AgYolu = "meshes/Govde__Varsayilan.stl", Kutle = 4.68, KutleMerkezi = new double[] { 0, 0, 0 } };
        Kutu(govde.Ucgenler, V3.Sifir, 0.3, 0.02, 0.1);
        govde.Atalet = new double[] { 0.0039, 0.039, 0.0352, 0, 0, 0 };
        govde.Malzeme = new Malzeme { Ad = "AISI 1020", Yogunluk = 7900, E = 2e11, Nu = 0.29 };

        var krank = new ParcaVerisi { AgYolu = "meshes/Krank__Varsayilan.stl" };
        Kutu(krank.Ucgenler, new V3(0.04, 0, 0), 0.1, 0.01, 0.01);

        var pim = new ParcaVerisi { AgYolu = "meshes/Pim__Kisa.stl", Renk = new double[] { 0.9, 0.7, 0.1 } };
        Kutu(pim.Ucgenler, V3.Sifir, 0.004, 0.004, 0.02);

        var yay = new ParcaVerisi { AgYolu = "meshes/Basma_Yayi__Varsayilan.stl" };
        Kutu(yay.Ucgenler, new V3(0, 0.015, 0), 0.008, 0.03, 0.008);
        yay.Helis = new Helis { Cap = 0.008, Adim = 0.003, Tur = 10, EksenNoktasi = V3.Sifir, EksenYonu = new V3(0, 1, 0) };
        var yol = new SupurmeYolu { ProfilSekli = "circle", Cap = 0.001 };
        for (int i = 0; i <= 2000; i++)
        {
            double a = i * 10 * 2 * Math.PI / 2000;
            yol.Noktalar.Add(new V3(0.004 * Math.Cos(a), 0.03 * i / 2000, 0.004 * Math.Sin(a)));
        }

        yay.SupurmeYollari.Add(yol);

        var sac = new ParcaVerisi { AgYolu = "meshes/Braket__Varsayilan.stl", SacKalinligi = 0.0015 };
        Kutu(sac.Ucgenler, V3.Sifir, 0.03, 0.0015, 0.02);
        var serit = new SupurmeYolu { ProfilSekli = "rect", Genislik = 0.004, Yukseklik = 0.0015 };
        serit.Noktalar.Add(new V3(-0.015, 0, 0));
        serit.Noktalar.Add(new V3(0.015, 0, 0));
        sac.SupurmeYollari.Add(serit);

        double aci = 0.3;
        Donusum donuk = Donusum.Sutunlardan(
            new V3(Math.Cos(aci), Math.Sin(aci), 0), new V3(-Math.Sin(aci), Math.Cos(aci), 0), new V3(0, 0, 1), new V3(0, 0.02, 0.06));

        m.Parcalar.Add(new ParcaKaydi { Id = "c1", Ad = "Gövde-1", Dosya = "Gövde.SLDPRT", Yapilandirma = "Varsayılan", Sabit = true, Anahtar = Aktarici_Zemin, Veri = govde });
        m.Parcalar.Add(new ParcaKaydi { Id = "c2", Ad = "Krank-1", Dosya = "Krank.SLDPRT", Yapilandirma = "Varsayılan", Dunya = donuk, Veri = krank });
        m.Parcalar.Add(new ParcaKaydi { Id = "c3", Ad = "Pim-1", Dosya = "Pim.SLDPRT", Yapilandirma = "Kısa", Veri = pim, Renk = pim.Renk! });
        m.Parcalar.Add(new ParcaKaydi
        {
            Id = "c4", Ad = "Pim-2", Dosya = "Pim.SLDPRT", Yapilandirma = "Kısa", Veri = pim, Gizli = true,
            Dunya = Donusum.Sutunlardan(new V3(1, 0, 0), new V3(0, 1, 0), new V3(0, 0, 1), new V3(0.08, 0.02, 0.06)),
        });
        m.Parcalar.Add(new ParcaKaydi { Id = "c5", Ad = "Alt-1/Braket-1", Dosya = "Braket.SLDPRT", Yapilandirma = "Varsayılan", Grup = "g1", Veri = sac });
        m.Parcalar.Add(new ParcaKaydi { Id = "c6", Ad = "Alt-1/Basma Yayı-1", Dosya = "Basma Yayı.SLDPRT", Yapilandirma = "Varsayılan", Grup = "g1", AdYaySoyler = true, Veri = yay });

        m.Iliskiler.Add(new IliskiKaydi
        {
            Id = "m1", Ad = "Eş Merkezli1", Tur = "concentric", SwTur = 1, Hizalama = "anti_aligned",
            Varliklar =
            {
                new VarlikKaydi { Parca = "c1", Cins = "cylinder", Nokta = new V3(0, 0.02, 0.06), Yon = new V3(0, 0, 1), Yaricap = 0.002 },
                new VarlikKaydi { Parca = "c2", Cins = "cylinder", Nokta = new V3(0, 0.02, 0.06), Yon = new V3(0, 0, -1), Yaricap = 0.002 },
            },
        });
        m.Iliskiler.Add(new IliskiKaydi
        {
            Id = "m2", Ad = "Açı1", Tur = "angle", SwTur = 6, Hizalama = "aligned", Deger = 0.3, Min = -0.5, Max = 1.2,
            Varliklar =
            {
                new VarlikKaydi { Parca = null, Cins = "plane", Nokta = V3.Sifir, Yon = new V3(1, 0, 0) },
                new VarlikKaydi { Parca = "c2", Cins = "plane", Nokta = new V3(0, 0.02, 0.06), Yon = new V3(Math.Cos(aci), Math.Sin(aci), 0) },
            },
        });
        m.Iliskiler.Add(new IliskiKaydi
        {
            Id = "m3", Ad = "Dişli1", Tur = "gear", SwTur = 10, Bastirilmis = true, Oran = -2.5,
            Varliklar =
            {
                new VarlikKaydi { Parca = "c3", Cins = "circle", Nokta = new V3(0, 0, 0), Yon = new V3(0, 0, 1), Yaricap = 0.002 },
                new VarlikKaydi { Parca = "c4", Cins = "other", Nokta = new V3(0.08, 0.02, 0.06) },
            },
        });
        m.Iliskiler.Add(new IliskiKaydi
        {
            Id = "m4", Ad = "Teğet1", Tur = "tangent", SwTur = 4, Hizalama = null,
            Varliklar =
            {
                new VarlikKaydi { Parca = "c5", Cins = "cone", Nokta = new V3(0.01, 0, 0), Yon = new V3(0, 1, 0), Yaricap = 0.003, Yaricap2 = 0.001 },
                new VarlikKaydi { Parca = "c6", Cins = "sphere", Nokta = new V3(0.01, 0.004, 0), Yaricap = 0.002 },
            },
        });

        m.Uyarilar.Add("Deneme uyarısı: \"tırnak\" ve ters\\bölü");
        return m;
    }
}
