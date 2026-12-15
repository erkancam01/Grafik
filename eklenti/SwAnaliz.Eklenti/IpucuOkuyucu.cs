using System;
using System.Collections.Generic;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace SwAnaliz.Eklenti;

/// <summary>
/// PARCA IPUCLARI: supurme (sweep) yolu, helis, sac kalinligi.
/// Hepsi PARCA belgesinin kendi ozellik agacindan, PARCA-YEREL metre.
/// </summary>
/// <remarks>
/// Her sey "bulabildigini yaz" ilkesiyle: tek bir ozellik okunamazsa uyari
/// yazilir, gerisi devam eder.
///
/// KROKI UZAYI: 2B krokide ISketchPoint koordinatlari KROKI uzayindadir;
/// ISketch.ModelToSketchTransform'un tersiyle modele cevrilir. 3B krokide
/// kroki uzayi = model uzayi. Kroki parcasinin ICurve'u hangi uzayda
/// donuyor belgelerden kesin degil: egri ile kroki noktasini karsilastirip
/// (GetClosestPointOn) hangi uzayda oldugu calisma aninda secilir.
///
/// ORNEKLEME: yol boyunca en fazla 0.2 mm aralik (kucuk yaricaplarda kiris
/// sapmasi 1 µm'yi gecmeyecek kadar sik), yol basina en fazla 20000 nokta.
/// </remarks>
internal sealed class IpucuOkuyucu
{
    private const double Aralik = 2e-4;          // 0.2 mm
    private const double KirisToleransi = 1e-6;  // 1 µm
    private const int EnFazlaNokta = 20000;
    private const double UcToleransi = 2e-5;     // zincirlemede uc uca esleme: 0.02 mm

    private readonly IMathUtility? _mu;
    private readonly List<string> _uyarilar;

    internal IpucuOkuyucu(IMathUtility? mu, List<string> uyarilar)
    {
        _mu = mu;
        _uyarilar = uyarilar;
    }

    internal void Oku(IModelDoc2 belge, string yapilandirma, ParcaVerisi v, string ad)
    {
        foreach (IFeature ozellik in SwYardim.Ozellikler(belge))
        {
            string tur = SwYardim.TurAdi(ozellik);
            bool ilgili = tur == "SheetMetal" || tur == "Helix" || SupurmeMu(tur);
            if (!ilgili)
            {
                continue;
            }

            string ozellikAdi = "?";
            try
            {
                ozellikAdi = ozellik.Name;
                if (SwYardim.Bastirilmis(ozellik, yapilandirma))
                {
                    continue;
                }

                if (tur == "SheetMetal")
                {
                    object sacHam = ozellik.GetDefinition();
                    if (v.SacKalinligi is null && sacHam is ISheetMetalFeatureData sac)
                    {
                        double k = sac.Thickness;
                        if (k > 0)
                        {
                            v.SacKalinligi = k;
                        }
                    }
                }
                else if (tur == "Helix")
                {
                    if (v.Helis is null)
                    {
                        v.Helis = HelisOku(ozellik);
                    }
                }
                else
                {
                    SupurmeOku(belge, ozellik, v, ad);
                }
            }
#pragma warning disable CA1031 // tek ozellik butun parcayi dusurmez
            catch (Exception hata)
#pragma warning restore CA1031
            {
                _uyarilar.Add(ad + ": '" + ozellikAdi + "' (" + tur + ") okunamadı: " + hata.Message);
            }
        }
    }

    /// <summary>Kati supurme: "Sweep" (ve ince/varyant adlari); kesme ve yuzey supurme degil.</summary>
    private static bool SupurmeMu(string tur) =>
        tur.IndexOf("Sweep", StringComparison.Ordinal) >= 0
        && tur.IndexOf("Cut", StringComparison.Ordinal) < 0
        && tur.IndexOf("Surface", StringComparison.Ordinal) < 0;

    // ------------------------------------------------------------------ supurme

    private void SupurmeOku(IModelDoc2 belge, IFeature ozellik, ParcaVerisi v, string ad)
    {
        object tanimHam = ozellik.GetDefinition();
        if (tanimHam is not ISweepFeatureData veri)
        {
            return;
        }

        List<List<V3>> parcalar = new List<List<V3>>();
        string? profilSekli = null;
        double? cap = null, genislik = null, yukseklik = null;

        bool erisim = false;
        try
        {
            // Path / Profile secime bagli ozellikler: once secimlere erisim.
            erisim = veri.AccessSelections(belge, null);

            if (veri.CircularProfile)
            {
                double d = veri.CircularProfileDiameter;
                if (d > 0)
                {
                    profilSekli = "circle";
                    cap = d;
                }
            }

            object yolHam = veri.Path;
            YolParcalari(yolHam, parcalar);

            if (profilSekli is null)
            {
                object profilHam = veri.Profile;
                ISketch? profilKroki = KrokiBul(profilHam);
                if (profilKroki is not null)
                {
                    ProfilOku(profilKroki, ref profilSekli, ref cap, ref genislik, ref yukseklik);
                }
            }
        }
        finally
        {
            if (erisim)
            {
                veri.ReleaseSelectionAccess();
            }
        }

        if (parcalar.Count == 0)
        {
            // Yol secimden okunamadiysa: supurmenin ebeveynleri (kroki / helis / bilesik egri).
            EbeveyndenYol(ozellik, parcalar, ref profilSekli, ref cap, ref genislik, ref yukseklik);
        }

        if (parcalar.Count == 0)
        {
            _uyarilar.Add(ad + ": '" + ozellik.Name + "' süpürme yolu okunamadı.");
            return;
        }

        List<List<V3>> zincirler = Zincirle(parcalar);
        zincirler.Sort((a, b) => Uzunluk(b).CompareTo(Uzunluk(a)));
        int eklenen = 0;
        foreach (List<V3> z in zincirler)
        {
            if (z.Count < 2 || eklenen >= 8)
            {
                continue;
            }

            v.SupurmeYollari.Add(new SupurmeYolu
            {
                Noktalar = z,
                ProfilSekli = profilSekli,
                Cap = cap,
                Genislik = genislik,
                Yukseklik = yukseklik,
            });
            eklenen++;
        }
    }

    private void EbeveyndenYol(IFeature ozellik, List<List<V3>> parcalar,
        ref string? profilSekli, ref double? cap, ref double? genislik, ref double? yukseklik)
    {
        object ebeveynHam = ozellik.GetParents();
        List<List<V3>>? enIyi = null;
        double enUzun = -1;
        foreach (IFeature e in SwYardim.Liste<IFeature>(ebeveynHam))
        {
            var aday = new List<List<V3>>();
            YolParcalari(e, aday);
            if (aday.Count == 0)
            {
                continue;
            }

            List<List<V3>> z = Zincirle(aday);
            bool kapali = z.Count == 1 && z[0].Count > 2 && V3.Uzaklik(z[0][0], z[0][z[0].Count - 1]) < UcToleransi;
            if (kapali && profilSekli is null)
            {
                // Kapali tek dongu buyuk olasilikla PROFIL.
                ISketch? k = KrokiBul(e);
                if (k is not null)
                {
                    ProfilOku(k, ref profilSekli, ref cap, ref genislik, ref yukseklik);
                }

                continue;
            }

            double u = 0;
            foreach (List<V3> p in z)
            {
                u += Uzunluk(p);
            }

            if (u > enUzun)
            {
                enUzun = u;
                enIyi = aday;
            }
        }

        if (enIyi is not null)
        {
            parcalar.AddRange(enIyi);
        }
    }

    /// <summary>Yol nesnesi (kroki, helis, bilesik egri, kenar, dizi) -> model uzayinda cokgen parcalari.</summary>
    private void YolParcalari(object? yol, List<List<V3>> cikti)
    {
        if (yol is null)
        {
            return;
        }

        if (yol is object[] dizi)
        {
            foreach (object e in dizi)
            {
                YolParcalari(e, cikti);
            }

            return;
        }

        if (yol is IFeature f)
        {
            object ozel = f.GetSpecificFeature2();
            if (ozel is ISketch k)
            {
                KrokiParcalari(k, cikti);
            }
            else if (ozel is IReferenceCurve rc)
            {
                ReferansEgriParcalari(rc, cikti);
            }

            return;
        }

        if (yol is ISketch kroki)
        {
            KrokiParcalari(kroki, cikti);
            return;
        }

        if (yol is IReferenceCurve egri)
        {
            ReferansEgriParcalari(egri, cikti);
            return;
        }

        if (yol is IEdge kenar)
        {
            List<V3>? p = KenarNoktalari(kenar);
            if (p is not null)
            {
                cikti.Add(p);
            }

            return;
        }

        if (yol is ISketchSegment parca)
        {
            Sketch? sahibi = parca.GetSketch();
            if (sahibi is not null)
            {
                Donusum d = KrokidenModele(sahibi, out bool ucBoyutlu);
                List<V3>? p = ParcaNoktalari(parca, d, ucBoyutlu);
                if (p is not null)
                {
                    cikti.Add(p);
                }
            }
        }
    }

    private static ISketch? KrokiBul(object? nesne)
    {
        if (nesne is ISketch k)
        {
            return k;
        }

        if (nesne is IFeature f)
        {
            object ozel = f.GetSpecificFeature2();
            return ozel as ISketch;
        }

        if (nesne is object[] dizi)
        {
            foreach (object e in dizi)
            {
                ISketch? s = KrokiBul(e);
                if (s is not null)
                {
                    return s;
                }
            }
        }

        return null;
    }

    private Donusum KrokidenModele(ISketch kroki, out bool ucBoyutlu)
    {
        ucBoyutlu = kroki.Is3D();
        if (ucBoyutlu)
        {
            return Donusum.Birim;
        }

        // ModelToSketchTransform: model -> kroki. Bize tersi lazim.
        return SwYardim.Donusum(_mu, kroki.ModelToSketchTransform).Ters();
    }

    private void KrokiParcalari(ISketch kroki, List<List<V3>> cikti)
    {
        Donusum d = KrokidenModele(kroki, out bool ucBoyutlu);
        object parcalarHam = kroki.GetSketchSegments();
        foreach (ISketchSegment s in SwYardim.Liste<ISketchSegment>(parcalarHam))
        {
            if (s.ConstructionGeometry)
            {
                continue;
            }

            List<V3>? p = ParcaNoktalari(s, d, ucBoyutlu);
            if (p is not null && p.Count >= 2)
            {
                cikti.Add(p);
            }
        }
    }

    private void ReferansEgriParcalari(IReferenceCurve rc, List<List<V3>> cikti)
    {
        int sayi = Math.Max(1, rc.GetSegmentCount());
        object ilk = rc.GetFirstSegment();
        object? simdiki = ilk;
        for (int i = 0; i < sayi + 1 && simdiki is not null; i++)
        {
            if (simdiki is IEdge kenar)
            {
                List<V3>? p = KenarNoktalari(kenar);
                if (p is not null)
                {
                    cikti.Add(p);
                }
            }

            object sonraki = rc.GetNextSegment();
            simdiki = sonraki;
        }
    }

    /// <summary>Kenar egrisi: parca belgesinde model (= parca-yerel) uzayindadir.</summary>
    private List<V3>? KenarNoktalari(IEdge kenar)
    {
        object egriHam = kenar.GetCurve();
        if (egriHam is not ICurve egri)
        {
            return null;
        }

        CurveParamData? p = kenar.GetCurveParams3();
        if (p is null)
        {
            return null;
        }

        object basHam = p.StartPoint;
        object sonHam = p.EndPoint;
        V3? bas = V3.Dizi(SwYardim.Sayilar(basHam));
        V3? son = V3.Dizi(SwYardim.Sayilar(sonHam));
        if (bas is null || son is null)
        {
            return null;
        }

        return EgriNoktalari(egri, bas.Value, son.Value);
    }

    /// <summary>Kroki parcasini model uzayinda cokgene cevirir.</summary>
    private List<V3>? ParcaNoktalari(ISketchSegment s, Donusum krokidenModele, bool ucBoyutlu)
    {
        // DIKKAT: ISketchSegment.GetType() parca turunu (swSketchSegments_e) int olarak doner.
        int tip = s.GetType();
        if (tip == (int)swSketchSegments_e.swSketchLINE)   // 0
        {
            if (s is not ISketchLine cizgi)
            {
                return null;
            }

            object aHam = cizgi.GetStartPoint2();
            object bHam = cizgi.GetEndPoint2();
            V3? a = KrokiNoktasi(aHam);
            V3? b = KrokiNoktasi(bHam);
            if (a is null || b is null)
            {
                return null;
            }

            return new List<V3> { krokidenModele.Nokta(a.Value), krokidenModele.Nokta(b.Value) };
        }

        if (tip == (int)swSketchSegments_e.swSketchARC)   // 1
        {
            List<V3>? yay = YayNoktalari(s, ucBoyutlu);
            if (yay is null)
            {
                return null;
            }

            for (int i = 0; i < yay.Count; i++)
            {
                yay[i] = krokidenModele.Nokta(yay[i]);
            }

            return yay;
        }

        if (tip == (int)swSketchSegments_e.swSketchTEXT)   // 4
        {
            return null;
        }

        // Elips (2), spline (3), parabol (5): egri uzerinden.
        V3? bas = null, son = null;
        if (s is ISketchSpline spline)
        {
            object nHam = spline.GetPoints2();
            object[] noktalar = SwYardim.Nesneler(nHam);
            if (noktalar.Length >= 2)
            {
                bas = KrokiNoktasi(noktalar[0]);
                son = KrokiNoktasi(noktalar[noktalar.Length - 1]);
            }
        }
        else if (s is ISketchEllipse elips)
        {
            object eBas = elips.GetStartPoint2();
            object eSon = elips.GetEndPoint2();
            bas = KrokiNoktasi(eBas);
            son = KrokiNoktasi(eSon);
        }
        else if (s is ISketchParabola parabol)
        {
            object pBas = parabol.GetStartPoint2();
            object pSon = parabol.GetEndPoint2();
            bas = KrokiNoktasi(pBas);
            son = KrokiNoktasi(pSon);
        }

        object egriHam = s.GetCurve();
        if (bas is null || son is null || egriHam is not ICurve egri)
        {
            return null;
        }

        // Egri hangi uzayda? Model uzayindaki baslangic noktasi egrinin uzerindeyse model.
        V3 basModel = krokidenModele.Nokta(bas.Value);
        V3 sonModel = krokidenModele.Nokta(son.Value);
        if (ucBoyutlu || EgriUzerinde(egri, basModel))
        {
            return EgriNoktalari(egri, basModel, sonModel);
        }

        List<V3> krokide = EgriNoktalari(egri, bas.Value, son.Value);
        for (int i = 0; i < krokide.Count; i++)
        {
            krokide[i] = krokidenModele.Nokta(krokide[i]);
        }

        return krokide;
    }

    /// <summary>
    /// Yayi KROKI uzayinda ornekler. Yon: ISketchArc.GetRotationDir (1 saat yonu
    /// tersi, -1 saat yonu) normal etrafinda; sonucta yay boyu ISketchSegment.GetLength
    /// ile karsilastirilir, tutmazsa tumleyen yay alinir (yon gelenegi yanilmasin).
    /// </summary>
    private static List<V3>? YayNoktalari(ISketchSegment s, bool ucBoyutlu)
    {
        if (s is not ISketchArc yay)
        {
            return null;
        }

        object cHam = yay.GetCenterPoint2();
        object aHam = yay.GetStartPoint2();
        object bHam = yay.GetEndPoint2();
        V3? c = KrokiNoktasi(cHam);
        V3? a = KrokiNoktasi(aHam);
        V3? b = KrokiNoktasi(bHam);
        if (c is null || a is null || b is null)
        {
            return null;
        }

        V3 n = new V3(0, 0, 1);
        if (ucBoyutlu)
        {
            object nHam = yay.GetNormalVector();
            V3? nn = V3.Dizi(SwYardim.Sayilar(nHam))?.Birim();
            if (nn is not null)
            {
                n = nn.Value;
            }
        }

        if (yay.GetRotationDir() < 0)
        {
            n = -n;
        }

        V3 u = a.Value - c.Value;
        V3 w = b.Value - c.Value;
        double r = u.Uzunluk;
        if (r < 1e-12)
        {
            return null;
        }

        bool daire = yay.IsCircle() != 0 || V3.Uzaklik(a.Value, b.Value) < 1e-12;
        double teta = daire ? 2 * Math.PI : Math.Atan2(V3.Nokta(n, V3.Capraz(u, w)), V3.Nokta(u, w));
        if (teta <= 1e-12)
        {
            teta += 2 * Math.PI;
        }

        if (!daire)
        {
            double boy = s.GetLength();
            if (boy > 0 && Math.Abs((r * teta) - boy) > Math.Abs((r * ((2 * Math.PI) - teta)) - boy))
            {
                n = -n;
                teta = (2 * Math.PI) - teta;
            }
        }

        double adim = Math.Min(Aralik / r, Math.Min(2 * Math.Sqrt(2 * KirisToleransi / r), 2 * Math.PI / 64));
        int sayi = (int)Math.Min(EnFazlaNokta, Math.Max(2, Math.Ceiling(teta / adim)));
        var sonuc = new List<V3>(sayi + 1);
        for (int i = 0; i <= sayi; i++)
        {
            double fi = teta * i / sayi;
            sonuc.Add(c.Value + Dondur(u, n, fi));
        }

        if (!daire)
        {
            sonuc[sonuc.Count - 1] = b.Value;   // uc tam otursun (zincirleme icin)
        }

        return sonuc;
    }

    /// <summary>Rodrigues: v'yi birim n ekseni etrafinda fi kadar dondurur.</summary>
    private static V3 Dondur(V3 v, V3 n, double fi)
    {
        double cs = Math.Cos(fi), sn = Math.Sin(fi);
        return (v * cs) + (V3.Capraz(n, v) * sn) + (n * (V3.Nokta(n, v) * (1 - cs)));
    }

    private static V3? KrokiNoktasi(object? o)
    {
        if (o is ISketchPoint p)
        {
            return new V3(p.X, p.Y, p.Z);
        }

        return null;
    }

    private static bool EgriUzerinde(ICurve egri, V3 p)
    {
        try
        {
            object ham = egri.GetClosestPointOn(p.X, p.Y, p.Z);
            V3? q = V3.Dizi(SwYardim.Sayilar(ham));
            return q is not null && V3.Uzaklik(p, q.Value) < 1e-6;
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
            return false;
        }
    }

    /// <summary>
    /// Egriyi bas -> son arasinda ornekler (egrinin KENDI uzayinda): once
    /// ICurve.GetTessPts, sonra 0.2 mm'den uzun araliklara ara nokta
    /// (dogrusal ara nokta egriye GetClosestPointOn ile izdusurulur).
    /// </summary>
    private static List<V3> EgriNoktalari(ICurve egri, V3 bas, V3 son)
    {
        var noktalar = new List<V3>();
        try
        {
            object ham = egri.GetTessPts(KirisToleransi, Aralik, bas.Dizi(), son.Dizi());
            double[]? d = SwYardim.Sayilar(ham);
            if (d is not null)
            {
                for (int i = 0; i + 2 < d.Length; i += 3)
                {
                    noktalar.Add(new V3(d[i], d[i + 1], d[i + 2]));
                }
            }
        }
#pragma warning disable CA1031 // asagida en azindan uclar kalir
        catch (Exception)
#pragma warning restore CA1031
        {
        }

        if (noktalar.Count < 2)
        {
            noktalar.Clear();
            noktalar.Add(bas);
            noktalar.Add(son);
        }

        bool dogru = false;
        try
        {
            dogru = egri.IsLine();
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
        }

        if (dogru)
        {
            return new List<V3> { noktalar[0], noktalar[noktalar.Count - 1] };
        }

        // Cok uzun telde (> EnFazlaNokta * 0.2 mm = 4 m) aralik buyutulur; yol
        // KESILMEZ, yalniz seyreklesir.
        double toplam = 0;
        for (int i = 1; i < noktalar.Count; i++)
        {
            toplam += V3.Uzaklik(noktalar[i - 1], noktalar[i]);
        }

        double aralik = Math.Max(Aralik, toplam / EnFazlaNokta);
        var sik = new List<V3>(noktalar.Count * 2) { noktalar[0] };
        for (int i = 1; i < noktalar.Count; i++)
        {
            V3 p0 = noktalar[i - 1], p1 = noktalar[i];
            double u = V3.Uzaklik(p0, p1);
            int ara = (int)Math.Min(EnFazlaNokta, Math.Ceiling(u / aralik)) - 1;
            for (int k = 1; k <= ara; k++)
            {
                V3 q = p0 + ((p1 - p0) * ((double)k / (ara + 1)));
                try
                {
                    object yakin = egri.GetClosestPointOn(q.X, q.Y, q.Z);
                    V3? qq = V3.Dizi(SwYardim.Sayilar(yakin));
                    if (qq is not null && V3.Uzaklik(qq.Value, q) < u)
                    {
                        q = qq.Value;
                    }
                }
#pragma warning disable CA1031
                catch (Exception)
#pragma warning restore CA1031
                {
                }

                sik.Add(q);
            }

            sik.Add(p1);
        }

        return sik;
    }

    // ------------------------------------------------------------------ profil

    private static void ProfilOku(ISketch kroki, ref string? sekil, ref double? cap, ref double? genislik, ref double? yukseklik)
    {
        object parcalarHam = kroki.GetSketchSegments();
        var cizgiBoylari = new List<double>();
        int diger = 0;
        foreach (ISketchSegment s in SwYardim.Liste<ISketchSegment>(parcalarHam))
        {
            if (s.ConstructionGeometry)
            {
                continue;
            }

            int tip = s.GetType();
            if (tip == (int)swSketchSegments_e.swSketchARC && s is ISketchArc yay && yay.IsCircle() != 0)
            {
                sekil = "circle";
                cap = 2 * yay.GetRadius();
                return;
            }

            if (tip == (int)swSketchSegments_e.swSketchLINE)
            {
                cizgiBoylari.Add(s.GetLength());
            }
            else
            {
                diger++;
            }
        }

        if (diger == 0 && cizgiBoylari.Count == 4)
        {
            cizgiBoylari.Sort();
            sekil = "rect";
            genislik = (cizgiBoylari[2] + cizgiBoylari[3]) / 2;
            yukseklik = (cizgiBoylari[0] + cizgiBoylari[1]) / 2;
        }
    }

    // ------------------------------------------------------------------ helis

    private Helis? HelisOku(IFeature ozellik)
    {
        object tanimHam = ozellik.GetDefinition();
        if (tanimHam is not IHelixFeatureData veri)
        {
            return null;
        }

        int tanim = veri.DefinedBy;
        if (tanim == (int)swHelixDefinedBy_e.swHelixDefinedBySpiral)   // 3: duzlemsel spiral, helis degil
        {
            return null;
        }

        var h = new Helis();
        double adim = veri.Pitch, tur = veri.Revolution, boy = veri.Height;
        switch (tanim)
        {
            case (int)swHelixDefinedBy_e.swHelixDefinedByPitchAndRevolution:   // 0
                h.Adim = adim;
                h.Tur = tur;
                break;
            case (int)swHelixDefinedBy_e.swHelixDefinedByHeightAndRevolution:  // 1
                h.Tur = tur;
                h.Adim = tur > 0 ? boy / tur : (double?)null;
                break;
            case (int)swHelixDefinedBy_e.swHelixDefinedByHeightAndPitch:       // 2
                h.Adim = adim;
                h.Tur = adim > 0 ? boy / adim : (double?)null;
                break;
        }

        // Taban dairesi: helisin (emilmis) krokisi; yoksa ebeveynlerde.
        ISketch? kroki = null;
        foreach (IFeature alt in SwYardim.AltOzellikler(ozellik))
        {
            kroki = KrokiBul(alt);
            if (kroki is not null)
            {
                break;
            }
        }

        if (kroki is null)
        {
            object ebeveynHam = ozellik.GetParents();
            kroki = KrokiBul(ebeveynHam);
        }

        V3? eksen = null;
        if (kroki is not null)
        {
            Donusum d = KrokidenModele(kroki, out bool _);
            object parcalarHam = kroki.GetSketchSegments();
            foreach (ISketchSegment s in SwYardim.Liste<ISketchSegment>(parcalarHam))
            {
                if (s is ISketchArc yay && yay.IsCircle() != 0)
                {
                    object mHam = yay.GetCenterPoint2();
                    V3? merkez = KrokiNoktasi(mHam);
                    if (merkez is not null)
                    {
                        h.EksenNoktasi = d.Nokta(merkez.Value);
                    }

                    h.Cap = 2 * yay.GetRadius();
                    eksen = d.Yon(new V3(0, 0, 1)).Birim();
                    break;
                }
            }
        }

        // Eksenin isareti: helis egrisinin basindan sonuna gidis yonu.
        if (eksen is not null)
        {
            var egri = new List<List<V3>>();
            object ozelHam = ozellik.GetSpecificFeature2();
            if (ozelHam is IReferenceCurve rc)
            {
                ReferansEgriParcalari(rc, egri);
            }

            if (egri.Count > 0)
            {
                List<V3> ilk = egri[0];
                List<V3> son = egri[egri.Count - 1];
                double yon = V3.Nokta(son[son.Count - 1] - ilk[0], eksen.Value);
                if (yon < 0)
                {
                    eksen = -eksen.Value;
                }
            }
            else if (veri.ReverseDirection)
            {
                eksen = -eksen.Value;
            }

            h.EksenYonu = eksen;
        }

        if (veri.VariablePitch)
        {
            _uyarilar.Add("'" + ozellik.Name + "' değişken adımlı helis: adım yaklaşık.");
        }

        return h;
    }

    // ------------------------------------------------------------------ zincir

    /// <summary>Uc uca degen parcalari sirali tek cokgenlerde birlestirir.</summary>
    internal static List<List<V3>> Zincirle(List<List<V3>> parcalar)
    {
        var kalan = new List<List<V3>>();
        foreach (List<V3> p in parcalar)
        {
            if (p.Count >= 2)
            {
                kalan.Add(new List<V3>(p));
            }
        }

        var zincirler = new List<List<V3>>();
        while (kalan.Count > 0)
        {
            List<V3> z = kalan[0];
            kalan.RemoveAt(0);
            bool uzadi = true;
            while (uzadi)
            {
                uzadi = false;
                for (int i = 0; i < kalan.Count; i++)
                {
                    List<V3> p = kalan[i];
                    V3 zBas = z[0], zSon = z[z.Count - 1];
                    V3 pBas = p[0], pSon = p[p.Count - 1];
                    if (V3.Uzaklik(zSon, pBas) < UcToleransi)
                    {
                        z.AddRange(p.GetRange(1, p.Count - 1));
                    }
                    else if (V3.Uzaklik(zSon, pSon) < UcToleransi)
                    {
                        p.Reverse();
                        z.AddRange(p.GetRange(1, p.Count - 1));
                    }
                    else if (V3.Uzaklik(zBas, pSon) < UcToleransi)
                    {
                        p.RemoveAt(p.Count - 1);
                        p.AddRange(z);
                        z = p;
                    }
                    else if (V3.Uzaklik(zBas, pBas) < UcToleransi)
                    {
                        p.Reverse();
                        p.RemoveAt(p.Count - 1);
                        p.AddRange(z);
                        z = p;
                    }
                    else
                    {
                        continue;
                    }

                    kalan.RemoveAt(i);
                    uzadi = true;
                    break;
                }
            }

            zincirler.Add(z);
        }

        return zincirler;
    }

    private static double Uzunluk(List<V3> p)
    {
        double u = 0;
        for (int i = 1; i < p.Count; i++)
        {
            u += V3.Uzaklik(p[i - 1], p[i]);
        }

        return u;
    }
}
