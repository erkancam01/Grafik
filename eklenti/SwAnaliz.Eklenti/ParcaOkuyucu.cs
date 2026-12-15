using System;
using System.Collections.Generic;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace SwAnaliz.Eklenti;

/// <summary>
/// TEK PARCA DOSYASI + YAPILANDIRMA icin: ag, kutle ozellikleri, malzeme,
/// renk ve ipuclari. Her benzersiz (dosya, yapilandirma) icin BIR KEZ.
/// </summary>
/// <remarks>
/// KUTLE OZELLIKLERI parca belgesinin kendisinden (IModelDocExtension.
/// CreateMassProperty) - PARCA-YEREL, SI. Belgenin etkin yapilandirmasi
/// bilesenin kullandigindan FARKLIYSA okunmaz (null): yapilandirmayi
/// degistirmek kullanicinin belgesine dokunmak olurdu. Cekirdek o zaman
/// ag + malzeme yogunlugundan hesaplar.
///
/// CARPIM ATALET ISARETI: GetMomentOfInertia(0) 3x3 matris verir. SOLIDWORKS'un
/// carpim terimlerini (Lxy...) hangi gelenekle verdigi belgelerden kesin
/// degil (inanilan: pozitif integral, Lxy = +∫xy dm). Bu yuzden agdan
/// hesaplanan tensorle karsilastirilir ve pakete her zaman TENSOR
/// bilesenleri yazilir: Ixy = -∫xy dm (Chrono'nun bekledigi).
/// </remarks>
internal sealed class ParcaOkuyucu
{
    private readonly IMathUtility? _mu;
    private readonly MalzemeVeritabani _malzemeler;
    private readonly List<string> _uyarilar;
    private readonly IpucuOkuyucu _ipuclari;

    internal ParcaOkuyucu(IMathUtility? mu, MalzemeVeritabani malzemeler, List<string> uyarilar)
    {
        _mu = mu;
        _malzemeler = malzemeler;
        _uyarilar = uyarilar;
        _ipuclari = new IpucuOkuyucu(mu, uyarilar);
    }

    /// <summary>Etkin yapilandirmasi uymadigi icin kutlesi okunamayan parcalar.</summary>
    internal List<string> KutlesiOkunamayan { get; } = new List<string>();

    internal ParcaVerisi Oku(IComponent2 bilesen, Donusum dunya, string ad, string dosya, string yapilandirma, string agYolu)
    {
        var v = new ParcaVerisi { AgYolu = agYolu };

        Kalkan.Sessiz("ağ " + ad, () => v.Ucgenler = AgOkuyucu.Oku(bilesen, dunya, ad, _uyarilar));

        object belgeHam = bilesen.GetModelDoc2();
        var belge = belgeHam as IModelDoc2;
        if (belge is null || SwYardim.BelgeTuru(belge) != (int)swDocumentTypes_e.swDocPART)   // 1
        {
            _uyarilar.Add(ad + ": parça belgesi okunamadı; kütle, malzeme ve ipuçları yok.");
            return v;
        }

        bool ayniYapilandirma = EtkinYapilandirma(belge) is string etkin
                                && string.Equals(etkin, yapilandirma, StringComparison.OrdinalIgnoreCase);

        if (!Kalkan.Sessiz("malzeme " + ad, () => MalzemeOku(belge, yapilandirma, v)))
        {
            _uyarilar.Add(ad + ": malzeme okunamadı.");
        }

        if (ayniYapilandirma)
        {
            if (!Kalkan.Sessiz("kütle " + ad, () => KutleOku(belge, v, ad)))
            {
                _uyarilar.Add(ad + ": kütle özellikleri okunamadı.");
            }
        }
        else
        {
            KutlesiOkunamayan.Add(dosya + " [" + yapilandirma + "]");
        }

        Kalkan.Sessiz("renk " + ad, () =>
        {
            object renkHam = belge.MaterialPropertyValues;
            v.Renk = Renk(renkHam);
        });

        if (!ayniYapilandirma)
        {
            _uyarilar.Add(ad + ": parçanın etkin yapılandırması '" + yapilandirma
                          + "' değil; ipuçları (süpürme/helis) etkin yapılandırmadan okundu.");
        }

        if (!Kalkan.Sessiz("ipuçları " + ad, () => _ipuclari.Oku(belge, yapilandirma, v, ad)))
        {
            _uyarilar.Add(ad + ": ipuçları okunamadı.");
        }

        return v;
    }

    /// <summary>Bilesenin kendi rengi (bilesen duzeyi gorunum), yoksa parcanin, yoksa null.</summary>
    internal static double[]? BilesenRengi(IComponent2 bilesen, string yapilandirma)
    {
        try
        {
            if (bilesen.HasMaterialPropertyValues())
            {
                object ham = bilesen.MaterialPropertyValues;
                double[]? r = Renk(ham);
                if (r is not null)
                {
                    return r;
                }
            }

            object model = bilesen.GetModelMaterialPropertyValues(yapilandirma);
            return Renk(model);
        }
#pragma warning disable CA1031 // renk yoksa gri
        catch (Exception)
#pragma warning restore CA1031
        {
            return null;
        }
    }

    /// <summary>MaterialPropertyValues: [R, G, B, ortam, yayinim, yansima, parlaklik, saydamlik, isima], 0..1.</summary>
    internal static double[]? Renk(object? ham)
    {
        double[]? d = SwYardim.Sayilar(ham);
        if (d is null || d.Length < 3)
        {
            return null;
        }

        for (int i = 0; i < 3; i++)
        {
            if (d[i] < 0 || d[i] > 1 || double.IsNaN(d[i]))
            {
                return null;
            }
        }

        return new[] { d[0], d[1], d[2] };
    }

    private static string? EtkinYapilandirma(IModelDoc2 belge)
    {
        try
        {
            return belge.ConfigurationManager?.ActiveConfiguration?.Name;
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
            return null;
        }
    }

    private void MalzemeOku(IModelDoc2 belge, string yapilandirma, ParcaVerisi v)
    {
        if (belge is not IPartDoc parca)
        {
            return;
        }

        string ad = parca.GetMaterialPropertyName2(yapilandirma, out string veritabani) ?? "";
        if (ad.Trim().Length == 0)
        {
            return;
        }

        var m = new Malzeme { Ad = ad.Trim() };
        _malzemeler.Doldur(veritabani ?? "", m);
        v.Malzeme = m;
    }

    private void KutleOku(IModelDoc2 belge, ParcaVerisi v, string ad)
    {
        MassProperty? mp = belge.Extension?.CreateMassProperty();
        if (mp is null)
        {
            return;
        }

        mp.UseSystemUnits = true;
        double kutle = mp.Mass;
        if (!(kutle > 0) || double.IsInfinity(kutle))
        {
            return;
        }

        object merkezHam = mp.CenterOfMass;
        object ataletHam = mp.GetMomentOfInertia((int)swMassPropertyMoment_e.swMassPropertyMomentAboutCenterOfMass);   // 0
        double[]? c = SwYardim.Sayilar(merkezHam);
        double[]? l = SwYardim.Sayilar(ataletHam);

        v.Kutle = kutle;
        if (c is not null && c.Length >= 3)
        {
            v.KutleMerkezi = new[] { c[0], c[1], c[2] };
        }

        double yogunluk = mp.Density;
        if (yogunluk > 0 && v.Malzeme is not null && v.Malzeme.Yogunluk is null)
        {
            v.Malzeme.Yogunluk = yogunluk;
        }

        AgKutle? ag = AgKutle.Hesapla(v.Ucgenler);

        // Saglama 1: kutle merkezi agla tutuyor mu (ag yanlis uzaydaysa tutmaz).
        if (ag is not null && v.KutleMerkezi is not null)
        {
            double kosegen = Math.Pow(ag.Hacim, 1.0 / 3.0);
            double fark = V3.Uzaklik(ag.Merkez, new V3(c![0], c[1], c[2]));
            if (fark > 0.05 * kosegen && fark > 1e-4)
            {
                _uyarilar.Add(ad + ": SOLIDWORKS kütle merkezi ile ağın kütle merkezi "
                              + Metin.Sayi(fark * 1000) + " mm farklı.");
            }
        }

        if (l is null || l.Length < 9)
        {
            return;
        }

        // L = [Lxx Lxy Lxz; Lyx Lyy Lyz; Lzx Lzy Lzz]
        double pxy = (l[1] + l[3]) / 2, pxz = (l[2] + l[6]) / 2, pyz = (l[5] + l[7]) / 2;

        // Saglama 2: carpim terimlerinin isareti. isaret = +1: L zaten tensor; -1: pozitif integral.
        double isaret = -1;
        if (ag is not null)
        {
            double olcek = kutle / ag.Hacim;
            double qxy = ag.Tensor[3] * olcek, qxz = ag.Tensor[4] * olcek, qyz = ag.Tensor[5] * olcek;
            double iz = (ag.Tensor[0] + ag.Tensor[1] + ag.Tensor[2]) * olcek;
            double qBoy = Math.Sqrt((qxy * qxy) + (qxz * qxz) + (qyz * qyz));
            double pBoy = Math.Sqrt((pxy * pxy) + (pxz * pxz) + (pyz * pyz));
            double nokta = (pxy * qxy) + (pxz * qxz) + (pyz * qyz);
            if (qBoy > 1e-3 * iz && pBoy > 0 && Math.Abs(nokta) > 0.5 * pBoy * qBoy)
            {
                isaret = nokta > 0 ? 1 : -1;
            }
        }

        v.Atalet = new[] { l[0], l[4], l[8], isaret * pxy, isaret * pxz, isaret * pyz };
    }
}
