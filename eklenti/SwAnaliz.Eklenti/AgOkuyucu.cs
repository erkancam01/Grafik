using System;
using System.Collections.Generic;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace SwAnaliz.Eklenti;

/// <summary>
/// BILESENIN KATI GOVDELERINI UCGENLERE BOLER - PARCA-YEREL, METRE.
/// </summary>
/// <remarks>
/// Once ITessellation denenir (ince ayar: kiris toleransi ~0.01 mm, aci 5°);
/// tutmazsa yuzlerin ekran ag'i (IFace2.GetTessTriangles) alinir.
///
/// HANGI UZAY? IComponent2.GetBodies3'un verdigi govdelerin geometrisi
/// beklenen durumda PARCA uzayindadir. Bundan emin olmak icin ag'in sinir
/// kutusu bilesenin montaj uzayindaki kutusuyla (IComponent2.GetBox)
/// karsilastirilir: ham ag "yerel" varsayilip donusturulunce mi, yoksa
/// oldugu gibi mi kutuya oturuyor? Montaj uzayinda ciktiysa bilesen
/// donusumunun TERSIYLE parca-yerele cekilir. Karar veremezse uyari yazar.
///
/// Ucgen yonu: kose normalleriyle (varsa) disa baktirilir; sonunda her
/// govdenin isaretli hacmi negatifse o govdenin butun ucgenleri cevrilir.
/// </remarks>
internal static class AgOkuyucu
{
    private const double AciToleransi = 5.0 * Math.PI / 180.0;

    internal static List<float> Oku(IComponent2 bilesen, Donusum dunya, string ad, List<string> uyarilar)
    {
        var sonuc = new List<float>();
        List<IBody2> govdeler = Govdeler(bilesen);
        if (govdeler.Count == 0)
        {
            return sonuc;
        }

        int yedek = 0;
        foreach (IBody2 govde in govdeler)
        {
            var ucgen = new List<float>();
            bool tamam = false;
            try
            {
                tamam = Tessellation(govde, ucgen);
            }
#pragma warning disable CA1031 // yedek yol denenir
            catch (Exception)
#pragma warning restore CA1031
            {
                tamam = false;
            }

            if (!tamam || ucgen.Count == 0)
            {
                ucgen.Clear();
                YuzAglari(govde, ucgen);
                yedek++;
            }

            HacimIsaretiniDuzelt(ucgen);
            sonuc.AddRange(ucgen);
        }

        if (yedek > 0)
        {
            uyarilar.Add(ad + ": ince bölme yapılamadı, ekran ağı kullanıldı (" + yedek + " gövde).");
        }

        UzayiDuzelt(bilesen, dunya, sonuc, ad, uyarilar);
        return sonuc;
    }

    /// <summary>Bilesenin kati govdeleri (swSolidBody = 0).</summary>
    internal static List<IBody2> Govdeler(IComponent2 bilesen)
    {
        object ham = bilesen.GetBodies3((int)swBodyType_e.swSolidBody, out object _);
        return SwYardim.Liste<IBody2>(ham);
    }

    private static double KirisToleransi(IBody2 govde)
    {
        try
        {
            object ham = govde.GetBodyBox();
            double[]? k = SwYardim.Sayilar(ham);
            if (k is not null && k.Length >= 6)
            {
                double kosegen = V3.Uzaklik(new V3(k[0], k[1], k[2]), new V3(k[3], k[4], k[5]));

                // 0.01 mm; cok buyuk parcalarda en fazla 0.2 mm (ag sismesin).
                return Math.Max(1e-5, Math.Min(2e-4, kosegen * 2e-4));
            }
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
        }

        return 1e-5;
    }

    private static bool Tessellation(IBody2 govde, List<float> cikti)
    {
        object ham = govde.GetTessellation(null);
        if (ham is not ITessellation t)
        {
            return false;
        }

        double tol = KirisToleransi(govde);
        t.NeedFaceFacetMap = true;
        t.NeedVertexNormal = true;
        t.NeedVertexParams = false;
        t.ImprovedQuality = true;
        t.MatchType = (int)swTesselationMatchType_e.swTesselationMatchFacetTopology;   // 0
        t.CurveChordTolerance = tol;
        t.CurveChordAngleTolerance = AciToleransi;
        t.SurfacePlaneTolerance = tol;
        t.SurfacePlaneAngleTolerance = AciToleransi;
        if (!t.Tessellate())
        {
            return false;
        }

        var noktalar = new Dictionary<int, V3>();
        var normaller = new Dictionary<int, V3?>();

        V3 Nokta(int k)
        {
            if (!noktalar.TryGetValue(k, out V3 p))
            {
                object o = t.GetVertexPoint(k);
                p = V3.Dizi(SwYardim.Sayilar(o)) ?? V3.Sifir;
                noktalar[k] = p;
            }

            return p;
        }

        V3? Normal(int k)
        {
            if (!normaller.TryGetValue(k, out V3? n))
            {
                object o = t.GetVertexNormal(k);
                n = V3.Dizi(SwYardim.Sayilar(o));
                normaller[k] = n;
            }

            return n;
        }

        void Yuzey(int yuzey)
        {
            object finHam = t.GetFacetFins(yuzey);
            int[]? finler = SwYardim.Tamsayilar(finHam);
            if (finler is null || finler.Length < 3)
            {
                return;
            }

            var koseler = new int[finler.Length];
            for (int i = 0; i < finler.Length; i++)
            {
                object vHam = t.GetFinVertices(finler[i]);
                int[]? v = SwYardim.Tamsayilar(vHam);
                if (v is null || v.Length < 1)
                {
                    return;
                }

                koseler[i] = v[0];
            }

            // Cokgen gelirse yelpaze ile ucgenlenir (normalde hep ucgen).
            for (int i = 1; i + 1 < koseler.Length; i++)
            {
                int a = koseler[0], b = koseler[i], c = koseler[i + 1];
                V3 n = V3.Sifir;
                V3? na = Normal(a), nb = Normal(b), nc = Normal(c);
                if (na.HasValue)
                {
                    n += na.Value;
                }

                if (nb.HasValue)
                {
                    n += nb.Value;
                }

                if (nc.HasValue)
                {
                    n += nc.Value;
                }

                UcgenEkle(cikti, Nokta(a), Nokta(b), Nokta(c), n);
            }
        }

        int once = cikti.Count;
        object yuzlerHam = govde.GetFaces();
        foreach (object yuz in SwYardim.Nesneler(yuzlerHam))
        {
            object facetHam = t.GetFaceFacets(yuz);
            int[]? yuzeyler = SwYardim.Tamsayilar(facetHam);
            if (yuzeyler is null)
            {
                continue;
            }

            foreach (int y in yuzeyler)
            {
                Yuzey(y);
            }
        }

        if (cikti.Count == once)
        {
            // Yuz-yuzey esleme gelmediyse butun yuzeyler sirayla.
            int sayi = t.GetFacetCount();
            for (int y = 0; y < sayi; y++)
            {
                Yuzey(y);
            }
        }

        return cikti.Count > once;
    }

    private static void YuzAglari(IBody2 govde, List<float> cikti)
    {
        object yuzlerHam = govde.GetFaces();
        foreach (IFace2 yuz in SwYardim.Liste<IFace2>(yuzlerHam))
        {
            object ucgenHam = yuz.GetTessTriangles(true);
            float[]? u = SwYardim.Kesirler(ucgenHam);
            if (u is null || u.Length < 9)
            {
                continue;
            }

            object normalHam = yuz.GetTessNorms();
            float[]? n = SwYardim.Kesirler(normalHam);
            bool normalVar = n is not null && n.Length == u.Length;
            for (int k = 0; k + 8 < u.Length; k += 9)
            {
                V3 yon = V3.Sifir;
                if (normalVar)
                {
                    yon = new V3(n![k] + n[k + 3] + n[k + 6], n[k + 1] + n[k + 4] + n[k + 7], n[k + 2] + n[k + 5] + n[k + 8]);
                }

                UcgenEkle(
                    cikti,
                    new V3(u[k], u[k + 1], u[k + 2]),
                    new V3(u[k + 3], u[k + 4], u[k + 5]),
                    new V3(u[k + 6], u[k + 7], u[k + 8]),
                    yon);
            }
        }
    }

    /// <summary>Ucgeni ekler; normal verilmisse ucgeni ona gore yonlendirir.</summary>
    private static void UcgenEkle(List<float> cikti, V3 a, V3 b, V3 c, V3 normal)
    {
        V3 capraz = V3.Capraz(b - a, c - a);
        if (capraz.Uzunluk < 1e-20)
        {
            return;   // dejenere
        }

        if (V3.Nokta(capraz, normal) < 0)
        {
            V3 g = b;
            b = c;
            c = g;
        }

        cikti.Add((float)a.X);
        cikti.Add((float)a.Y);
        cikti.Add((float)a.Z);
        cikti.Add((float)b.X);
        cikti.Add((float)b.Y);
        cikti.Add((float)b.Z);
        cikti.Add((float)c.X);
        cikti.Add((float)c.Y);
        cikti.Add((float)c.Z);
    }

    private static void HacimIsaretiniDuzelt(List<float> u)
    {
        double hacim = 0;
        for (int k = 0; k + 8 < u.Count; k += 9)
        {
            var a = new V3(u[k], u[k + 1], u[k + 2]);
            var b = new V3(u[k + 3], u[k + 4], u[k + 5]);
            var c = new V3(u[k + 6], u[k + 7], u[k + 8]);
            hacim += V3.Nokta(a, V3.Capraz(b, c));
        }

        if (hacim >= 0)
        {
            return;
        }

        for (int k = 0; k + 8 < u.Count; k += 9)
        {
            for (int j = 0; j < 3; j++)
            {
                float g = u[k + 3 + j];
                u[k + 3 + j] = u[k + 6 + j];
                u[k + 6 + j] = g;
            }
        }
    }

    /// <summary>Ag montaj uzayinda geldiyse parca-yerele ceker (bkz. sinif aciklamasi).</summary>
    private static void UzayiDuzelt(IComponent2 bilesen, Donusum dunya, List<float> u, string ad, List<string> uyarilar)
    {
        if (u.Count < 9 || dunya.BirimeYakin(1e-9))
        {
            return;   // donusum birimse iki varsayim ayni sonucu verir
        }

        double[]? kutu;
        try
        {
            object ham = bilesen.GetBox(false, false);
            kutu = SwYardim.Sayilar(ham);
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
            kutu = null;
        }

        if (kutu is null || kutu.Length < 6)
        {
            return;
        }

        var hamKutu = new SinirKutusu();
        var yerelKutu = new SinirKutusu();
        for (int k = 0; k + 2 < u.Count; k += 3)
        {
            var p = new V3(u[k], u[k + 1], u[k + 2]);
            hamKutu.Ekle(p);
            yerelKutu.Ekle(dunya.Nokta(p));
        }

        var bilesenKutusu = new SinirKutusu();
        bilesenKutusu.Ekle(new V3(kutu[0], kutu[1], kutu[2]));
        bilesenKutusu.Ekle(new V3(kutu[3], kutu[4], kutu[5]));
        double olcek = Math.Max(bilesenKutusu.Kosegen, 1e-6);

        double hataYerel = yerelKutu.Fark(bilesenKutusu) / olcek;   // "ham ag yerel" varsayimi
        double hataDunya = hamKutu.Fark(bilesenKutusu) / olcek;     // "ham ag montaj uzayinda" varsayimi

        if (hataDunya < 0.5 * hataYerel && hataDunya < 0.2)
        {
            Donusum ters = dunya.Ters();
            for (int k = 0; k + 2 < u.Count; k += 3)
            {
                V3 p = ters.Nokta(new V3(u[k], u[k + 1], u[k + 2]));
                u[k] = (float)p.X;
                u[k + 1] = (float)p.Y;
                u[k + 2] = (float)p.Z;
            }

            // Tersi yansima icermez (det > 0) - ucgen yonu korunur.
            uyarilar.Add(ad + ": gövde geometrisi montaj uzayında geldi, parça-yerel uzaya çevrildi.");
        }
        else if (hataYerel > 0.2 && hataDunya > 0.2)
        {
            uyarilar.Add(ad + ": ağın konumu bileşen kutusuyla doğrulanamadı (fark %"
                         + Metin.Sayi(100 * Math.Min(hataYerel, hataDunya)) + ").");
        }
    }

    private sealed class SinirKutusu
    {
        private double _x0 = double.MaxValue, _y0 = double.MaxValue, _z0 = double.MaxValue;
        private double _x1 = double.MinValue, _y1 = double.MinValue, _z1 = double.MinValue;

        internal double Kosegen => V3.Uzaklik(new V3(_x0, _y0, _z0), new V3(_x1, _y1, _z1));

        internal void Ekle(V3 p)
        {
            _x0 = Math.Min(_x0, p.X);
            _y0 = Math.Min(_y0, p.Y);
            _z0 = Math.Min(_z0, p.Z);
            _x1 = Math.Max(_x1, p.X);
            _y1 = Math.Max(_y1, p.Y);
            _z1 = Math.Max(_z1, p.Z);
        }

        internal double Fark(SinirKutusu o) =>
            Math.Abs(_x0 - o._x0) + Math.Abs(_y0 - o._y0) + Math.Abs(_z0 - o._z0)
            + Math.Abs(_x1 - o._x1) + Math.Abs(_y1 - o._y1) + Math.Abs(_z1 - o._z1);
    }
}
