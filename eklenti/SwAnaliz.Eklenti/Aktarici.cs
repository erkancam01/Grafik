using System;
using System.Collections.Generic;
using System.IO;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace SwAnaliz.Eklenti;

/// <summary>
/// ACIK MONTAJI PAKET MODELINE CEVIRIR (yazmaz; yazan PaketYazici).
/// </summary>
/// <remarks>
/// AGAC: ust montajin kok bileseninden ozyinelemeli. Bastirilmis ve zarf
/// (envelope) bilesenler atlanir; kati govdesi olmayan parca atlanir (ama
/// iliskilerde zemine/gruba cozulebilsin diye kaydi tutulur). Alt montajlar
/// DUZLESTIRILIR.
///
/// RIJIT CISIMLER ("anahtar"):
///   * "ZEMIN": zemine kilitli (ust montajda sabit; ya da sabit bir alt
///     montajin icinde sabit).
///   * RIJIT alt montaj (Solving = rijit): butun parcalari TEK anahtar ->
///     pakette ayni "group". Alt montaj sabitse anahtar ustteki cerceve.
///     Ic iliskileri yazilmaz (zaten kilitli).
///   * ESNEK alt montaj: iliskileri yazilir. Icinde "sabit" isaretli parcalar
///     alt montajin CERCEVESINE kilitlidir: alt montaj sabitse bu zemin,
///     degilse yeni bir anahtar (iki ya da daha fazla parca varsa grup).
///   * Diger parcalar serbest (group = null).
///
/// DONUSUM: IComponent2.Transform2 - ust montajdan alinan bilesende UST
/// MONTAJA gore (alt montaj icindekilerde de). GetTotalTransform'un
/// parametresi patlatma (sunum) donusumunu ekler; o istenmiyor.
/// </remarks>
internal sealed class Aktarici
{
    internal const string Zemin = "ZEMIN";

    private readonly ISldWorks _sw;
    private readonly IMathUtility? _mu;
    private readonly PaketModeli _model = new PaketModeli();
    private readonly Dictionary<string, BilesenKaydi> _bilesenler = new Dictionary<string, BilesenKaydi>(StringComparer.OrdinalIgnoreCase);
    private readonly List<(ParcaKaydi Parca, IComponent2 Bilesen)> _parcalar = new List<(ParcaKaydi, IComponent2)>();
    private readonly List<IliskiBaglami> _esnekler = new List<IliskiBaglami>();
    private readonly Dictionary<string, string> _temsilci = new Dictionary<string, string>(StringComparer.Ordinal);
    private int _anahtarSayaci;

    internal Aktarici(ISldWorks sw)
    {
        _sw = sw;
        object muHam = sw.GetMathUtility();
        _mu = muHam as IMathUtility;
    }

    private List<string> Uyarilar => _model.Uyarilar;

    internal PaketModeli Aktar(IModelDoc2 belge, Action<int, int, string>? ilerleme)
    {
        string yol = belge.GetPathName() ?? "";
        _model.MontajYolu = yol;
        _model.MontajAdi = yol.Length > 0 ? Path.GetFileName(yol) : (belge.GetTitle() ?? "Montaj");
        Kalkan.Sessiz("sürüm", () => _model.SolidWorksSurumu = _sw.RevisionNumber() ?? "");
        _model.Aktarici = "SwAnaliz.Eklenti " + Eklenti.Surum;

        if (_mu is null)
        {
            Uyarilar.Add("MathUtility alınamadı; dönüşümler ham diziden okundu.");
        }

        // Hafif (lightweight) bilesenlerin govdesi ve belgesi yok: once coz.
        if (belge is IAssemblyDoc montaj)
        {
            Kalkan.Sessiz("hafif bileşenleri çözme", () => montaj.ResolveAllLightWeightComponents(false));
        }

        Component2? kok = belge.ConfigurationManager?.ActiveConfiguration?.GetRootComponent3(true);
        if (kok is null)
        {
            throw new InvalidOperationException("Montajın kök bileşeni okunamadı.");
        }

        ilerleme?.Invoke(0, 1, "Montaj ağacı okunuyor…");
        Gez(kok, new Baglam { Cerceve = Zemin });
        Gruplari();

        // Parca verisi: her (dosya, yapilandirma) bir kez.
        var malzemeler = new MalzemeVeritabani(MalzemeKlasorleri());
        var okuyucu = new ParcaOkuyucu(_mu, malzemeler, Uyarilar);
        var onbellek = new Dictionary<string, ParcaVerisi>(StringComparer.OrdinalIgnoreCase);
        var agAdlari = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        int toplam = _parcalar.Count + _esnekler.Count + 1;
        int adim = 0;
        foreach ((ParcaKaydi p, IComponent2 c) in _parcalar)
        {
            ilerleme?.Invoke(++adim, toplam, p.Ad);
            string anahtar = p.Dosya + "|" + p.Yapilandirma;
            string tamYol = "";
            Kalkan.Sessiz("yol " + p.Ad, () => tamYol = c.GetPathName() ?? "");
            if (tamYol.Length > 0)
            {
                anahtar = tamYol + "|" + p.Yapilandirma;
            }

            if (!onbellek.TryGetValue(anahtar, out ParcaVerisi? veri))
            {
                string agYolu = AgYolu(p, agAdlari);
                veri = okuyucu.Oku(c, p.Dunya, p.Ad, p.Dosya, p.Yapilandirma, agYolu);
                onbellek[anahtar] = veri;
            }

            p.Veri = veri;
            p.Renk = ParcaOkuyucu.BilesenRengi(c, p.Yapilandirma) ?? veri.Renk ?? p.Renk;
            if (veri.Ucgenler.Count == 0)
            {
                Uyarilar.Add(p.Ad + ": ağ boş çıktı.");
            }
        }

        if (okuyucu.KutlesiOkunamayan.Count > 0)
        {
            Uyarilar.Add("Kütle özellikleri okunamadı (parçanın etkin yapılandırması montajdakinden farklı; "
                         + "çekirdek ağ + malzeme yoğunluğundan hesaplar): "
                         + string.Join(", ", okuyucu.KutlesiOkunamayan));
        }

        // Iliskiler: ust montaj + esnek alt montajlar.
        var iliskiler = new IliskiOkuyucu(_mu, Coz, Uyarilar);
        ilerleme?.Invoke(++adim, toplam, "İlişkiler");
        Kalkan.Sessiz("üst montaj ilişkileri", () => iliskiler.Oku(new IliskiBaglami { Belge = belge }, _model.Iliskiler));
        foreach (IliskiBaglami b in _esnekler)
        {
            ilerleme?.Invoke(++adim, toplam, "İlişkiler: " + b.Onek.TrimEnd('/'));
            if (!Kalkan.Sessiz("alt montaj ilişkileri " + b.Onek, () => iliskiler.Oku(b, _model.Iliskiler)))
            {
                Uyarilar.Add("'" + b.Onek.TrimEnd('/') + "' alt montajının ilişkileri okunamadı.");
            }
        }

        for (int i = 0; i < _model.Iliskiler.Count; i++)
        {
            _model.Iliskiler[i].Id = "m" + (i + 1);
        }

        foreach ((ParcaKaydi p, IComponent2 _) in _parcalar)
        {
            _model.Parcalar.Add(p);
        }

        if (_model.Parcalar.Count == 0)
        {
            Uyarilar.Add("Montajda aktarılacak katı gövdeli parça bulunamadı.");
        }

        return _model;
    }

    // ------------------------------------------------------------------ agac

    private sealed class Baglam
    {
        internal string Cerceve = Zemin;
        internal string? RijitGrup;
        internal bool Gizli;
    }

    private sealed class BilesenKaydi
    {
        internal string? ParcaId;
        internal string? Anahtar;
        internal Donusum Dunya = Donusum.Birim;
    }

    private string YeniAnahtar() => "k" + (++_anahtarSayaci);

    private void Gez(IComponent2 ust, Baglam b)
    {
        object cocukHam = ust.GetChildren();
        foreach (IComponent2 c in SwYardim.Liste<IComponent2>(cocukHam))
        {
            string ad = "?";
            try
            {
                ad = c.Name2 ?? "?";
                BilesenIsle(c, ad, b);
            }
#pragma warning disable CA1031 // tek bilesen butun aktarimi dusurmez
            catch (Exception hata)
#pragma warning restore CA1031
            {
                Uyarilar.Add(ad + ": bileşen okunamadı, atlandı: " + hata.Message);
            }
        }
    }

    private void BilesenIsle(IComponent2 c, string ad, Baglam b)
    {
        if (c.IsSuppressed())
        {
            return;
        }

        if (c.IsEnvelope())
        {
            Uyarilar.Add(ad + ": zarf (envelope) bileşen, atlandı.");
            return;
        }

        bool gizli = b.Gizli;
        Kalkan.Sessiz("görünürlük " + ad, () => gizli = gizli || c.IsHidden(false));
        Donusum dunya = SwYardim.Donusum(_mu, c.Transform2);
        string yol = c.GetPathName() ?? "";
        object belgeHam = c.GetModelDoc2();
        var belge = belgeHam as IModelDoc2;
        bool altMontaj = belge is not null
            ? SwYardim.MontajMi(belge)
            : yol.EndsWith(".sldasm", StringComparison.OrdinalIgnoreCase);

        bool sabit = false;
        Kalkan.Sessiz("sabit " + ad, () => sabit = c.IsFixed());

        if (altMontaj)
        {
            AltMontajIsle(c, ad, b, gizli, sabit, dunya, belge);
            return;
        }

        string? anahtar = b.RijitGrup ?? (sabit ? b.Cerceve : null);
        if (AgOkuyucu.Govdeler(c).Count == 0)
        {
            // Iskelet / referans parcasi: pakette yok ama iliskileri cozulebilsin.
            _bilesenler[ad] = new BilesenKaydi { Anahtar = anahtar, Dunya = dunya };
            Uyarilar.Add(ad + ": katı gövdesi yok, atlandı.");
            return;
        }

        string dosya = yol.Length > 0 ? Path.GetFileName(yol) : Metin.SonParca(ad);
        var p = new ParcaKaydi
        {
            Id = "c" + (_parcalar.Count + 1),
            Ad = ad,
            Dosya = dosya,
            Yapilandirma = c.ReferencedConfiguration ?? "",
            Dunya = dunya,
            Gizli = gizli,
            Anahtar = anahtar,
            AdYaySoyler = Metin.YayAdiMi(dosya) || Metin.YayAdiMi(Metin.SonParca(ad)),
        };
        _parcalar.Add((p, c));
        _bilesenler[ad] = new BilesenKaydi { ParcaId = p.Id, Anahtar = anahtar, Dunya = dunya };
    }

    private void AltMontajIsle(IComponent2 c, string ad, Baglam b, bool gizli, bool sabit, Donusum dunya, IModelDoc2? belge)
    {
        var yeni = new Baglam { Cerceve = b.Cerceve, RijitGrup = b.RijitGrup, Gizli = gizli };
        string anahtar;
        if (b.RijitGrup is not null)
        {
            // Rijit bir alt montajin icinde: her sey o grupta.
            anahtar = b.RijitGrup;
        }
        else if (Cozum(c, ad) == (int)swComponentSolvingOption_e.swComponentRigidSolving)   // 0
        {
            anahtar = sabit ? b.Cerceve : YeniAnahtar();
            yeni.RijitGrup = anahtar;
        }
        else
        {
            // swComponentFlexibleSolving = 1
            anahtar = sabit ? b.Cerceve : YeniAnahtar();
            yeni.Cerceve = anahtar;
            if (belge is not null)
            {
                _esnekler.Add(new IliskiBaglami
                {
                    Belge = belge,
                    Onek = ad + "/",
                    Yapilandirma = c.ReferencedConfiguration,
                    AltDunya = dunya,
                    KendiCozumu = null,   // Gruplari()'nda doldurulur
                });
            }
            else
            {
                Uyarilar.Add(ad + ": esnek alt montajın belgesi açık değil; iç ilişkileri okunamadı.");
            }
        }

        _bilesenler[ad] = new BilesenKaydi { Anahtar = anahtar, Dunya = dunya };
        Gez(c, yeni);
    }

    /// <summary>Alt montajin cozum bicimi; okunamazsa SOLIDWORKS varsayilani (rijit).</summary>
    private int Cozum(IComponent2 c, string ad)
    {
        int cozum = (int)swComponentSolvingOption_e.swComponentRigidSolving;   // 0
        if (!Kalkan.Sessiz("çözüm biçimi " + ad, () => cozum = c.Solving))
        {
            Uyarilar.Add(ad + ": alt montajın rijit/esnek durumu okunamadı, rijit sayıldı.");
        }

        return cozum;
    }

    /// <summary>Anahtarlari pakete cevirir: ZEMIN -> fixed, 2+ uyeli -> group "g1"...</summary>
    private void Gruplari()
    {
        var sayilar = new Dictionary<string, int>(StringComparer.Ordinal);
        foreach ((ParcaKaydi p, IComponent2 _) in _parcalar)
        {
            if (p.Anahtar is null)
            {
                continue;
            }

            sayilar.TryGetValue(p.Anahtar, out int n);
            sayilar[p.Anahtar] = n + 1;
            if (!_temsilci.ContainsKey(p.Anahtar))
            {
                _temsilci[p.Anahtar] = p.Id;
            }
        }

        var grupAdlari = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach ((ParcaKaydi p, IComponent2 _) in _parcalar)
        {
            p.Sabit = p.Anahtar == Zemin;
            p.Grup = null;
            if (p.Anahtar is null || p.Sabit || sayilar[p.Anahtar] < 2)
            {
                continue;
            }

            if (!grupAdlari.TryGetValue(p.Anahtar, out string? g))
            {
                g = "g" + (grupAdlari.Count + 1);
                grupAdlari[p.Anahtar] = g;
            }

            p.Grup = g;
        }

        foreach (IliskiBaglami b in _esnekler)
        {
            string ad = b.Onek.TrimEnd('/');
            if (_bilesenler.TryGetValue(ad, out BilesenKaydi? k))
            {
                b.KendiCozumu = AnahtarCoz(k.Anahtar, k.Dunya);
            }
        }
    }

    /// <summary>Iliski varliginin bileseni (tam adla) -> paketteki parca / zemin.</summary>
    private VarlikCozumu? Coz(string tamAd)
    {
        if (!_bilesenler.TryGetValue(tamAd, out BilesenKaydi? k))
        {
            return null;
        }

        if (k.ParcaId is not null)
        {
            return new VarlikCozumu { Parca = k.ParcaId, Dunya = k.Dunya };
        }

        return AnahtarCoz(k.Anahtar, k.Dunya);
    }

    private VarlikCozumu? AnahtarCoz(string? anahtar, Donusum dunya)
    {
        if (anahtar == Zemin)
        {
            return new VarlikCozumu { Parca = null, Dunya = dunya };
        }

        if (anahtar is not null && _temsilci.TryGetValue(anahtar, out string? id))
        {
            // Rijit grubun / cercevenin herhangi bir uyesi: hepsi birlikte hareket eder.
            return new VarlikCozumu { Parca = id, Dunya = dunya };
        }

        return null;
    }

    // ------------------------------------------------------------------ yardimcilar

    private static string AgYolu(ParcaKaydi p, HashSet<string> kullanilan)
    {
        string kok = Metin.GuvenliAd(Path.GetFileNameWithoutExtension(p.Dosya)) + "__" + Metin.GuvenliAd(p.Yapilandirma);
        string ad = "meshes/" + kok + ".stl";
        for (int i = 2; !kullanilan.Add(ad); i++)
        {
            ad = "meshes/" + kok + "_" + i + ".stl";
        }

        return ad;
    }

    /// <summary>Malzeme veritabani klasorleri: SOLIDWORKS dosya konumlari + kurulumdaki varsayilan.</summary>
    private List<string> MalzemeKlasorleri()
    {
        var k = new List<string>();
        Kalkan.Sessiz("malzeme klasörleri", () =>
        {
            string tercih = _sw.GetUserPreferenceStringValue(
                (int)swUserPreferenceStringValue_e.swFileLocationsMaterialDatabases) ?? "";   // 28
            k.AddRange(tercih.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries));
        });
        Kalkan.Sessiz("kurulum klasörü", () =>
        {
            string exe = _sw.GetExecutablePath() ?? "";
            if (exe.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
            {
                exe = Path.GetDirectoryName(exe) ?? "";
            }

            if (exe.Length == 0)
            {
                return;
            }

            string dil = (_sw.GetCurrentLanguage() ?? "english").Trim();
            k.Add(Path.Combine(exe, "lang", dil, "sldmat"));
            k.Add(Path.Combine(exe, "lang", "english", "sldmat"));
        });
        return k;
    }
}
