using System;
using System.Collections.Generic;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace SwAnaliz.Eklenti;

/// <summary>
/// SOLIDWORKS'TEN DEGER OKUMANIN ORTAK YOLU.
/// </summary>
/// <remarks>
/// GOMULU INTEROP'TA "object" DONEN UYE "dynamic"TIR. Ona dogrudan
/// (T)x donusumu ya da bir metoda arguman olarak vermek Microsoft.CSharp
/// baglayicisini ister - eklenti onu tasimaz, derleme CS0656 ile kirilir.
/// Bu yuzden her "object" donus ONCE <c>object o = ...</c> ya da
/// <c>... as T</c> ile duraganlastirilir; bu dosyadaki yardimcilar bunu
/// tek yerde yapar.
/// </remarks>
internal static class SwYardim
{
    internal static double[]? Sayilar(object? o)
    {
        if (o is double[] d)
        {
            return d;
        }

        if (o is float[] f)
        {
            var r = new double[f.Length];
            for (int i = 0; i < f.Length; i++)
            {
                r[i] = f[i];
            }

            return r;
        }

        if (o is object[] a)
        {
            var r = new double[a.Length];
            for (int i = 0; i < a.Length; i++)
            {
                if (a[i] is double x)
                {
                    r[i] = x;
                }
                else if (a[i] is float y)
                {
                    r[i] = y;
                }
                else
                {
                    return null;
                }
            }

            return r;
        }

        return null;
    }

    internal static float[]? Kesirler(object? o)
    {
        if (o is float[] f)
        {
            return f;
        }

        double[]? d = Sayilar(o);
        if (d is null)
        {
            return null;
        }

        var r = new float[d.Length];
        for (int i = 0; i < d.Length; i++)
        {
            r[i] = (float)d[i];
        }

        return r;
    }

    internal static int[]? Tamsayilar(object? o)
    {
        if (o is int[] d)
        {
            return d;
        }

        if (o is object[] a)
        {
            var r = new int[a.Length];
            for (int i = 0; i < a.Length; i++)
            {
                if (a[i] is int x)
                {
                    r[i] = x;
                }
                else
                {
                    return null;
                }
            }

            return r;
        }

        return null;
    }

    /// <summary>COM dizisini nesne listesine cevirir (null -> bos).</summary>
    internal static object[] Nesneler(object? o)
    {
        if (o is object[] a)
        {
            return a;
        }

        if (o is Array dizi)
        {
            var r = new object[dizi.Length];
            int i = 0;
            foreach (object? e in dizi)
            {
                r[i++] = e!;
            }

            return r;
        }

        return o is null ? Array.Empty<object>() : new[] { o };
    }

    internal static List<T> Liste<T>(object? o)
        where T : class
    {
        var r = new List<T>();
        foreach (object e in Nesneler(o))
        {
            if (e is T t)
            {
                r.Add(t);
            }
        }

        return r;
    }

    /// <summary>
    /// IMathTransform -> bizim <see cref="Donusum"/>.
    /// </summary>
    /// <remarks>
    /// NEDEN NOKTALARLA: IMathTransform.ArrayData satir vektoru gelenegini
    /// kullanir (ilk dokuz deger sutun gelenegindeki R'nin DEVRIGIDIR, sonra
    /// oteleme, sonra olcek). Diziyi elle yorumlamak yerine yerel orijin ve
    /// uc birim eksen NOKTASI SOLIDWORKS'un kendi MultiplyTransform'undan
    /// gecirilir: R'nin sutunlari = donusmus eksen noktasi - donusmus orijin,
    /// T = donusmus orijin. Gelenek ne olursa olsun sonuc dogrudur.
    /// MathUtility kullanilamazsa ArrayData belgelenmis gelenekle okunur.
    /// </remarks>
    internal static Donusum Donusum(IMathUtility? mu, MathTransform? xf)
    {
        if (xf is null)
        {
            return SwAnaliz.Eklenti.Donusum.Birim;
        }

        if (mu is not null)
        {
            try
            {
                V3 o = NoktaDonustur(mu, xf, V3.Sifir);
                V3 x = NoktaDonustur(mu, xf, new V3(1, 0, 0)) - o;
                V3 y = NoktaDonustur(mu, xf, new V3(0, 1, 0)) - o;
                V3 z = NoktaDonustur(mu, xf, new V3(0, 0, 1)) - o;
                Donusum d = SwAnaliz.Eklenti.Donusum.Sutunlardan(x, y, z, o);
                if (d.Gecerli)
                {
                    return d;
                }
            }
#pragma warning disable CA1031 // asagidaki yedek yol denenir
            catch (Exception)
#pragma warning restore CA1031
            {
            }
        }

        object ham = xf.ArrayData;
        double[]? a = Sayilar(ham);
        if (a is null || a.Length < 13)
        {
            throw new InvalidOperationException("Dönüşüm okunamadı.");
        }

        // Satir vektoru: x' = s*(x*a0 + y*a3 + z*a6) + a9 ... -> sutun R = devrik * s.
        double s = a[12] == 0 ? 1 : a[12];
        return new Donusum(
            new[]
            {
                a[0] * s, a[3] * s, a[6] * s,
                a[1] * s, a[4] * s, a[7] * s,
                a[2] * s, a[5] * s, a[8] * s,
            },
            new V3(a[9], a[10], a[11]));
    }

    private static V3 NoktaDonustur(IMathUtility mu, MathTransform xf, V3 p)
    {
        object ham = mu.CreatePoint(p.Dizi());
        if (ham is not IMathPoint nokta)
        {
            throw new InvalidOperationException("MathPoint oluşturulamadı.");
        }

        object sonuc = nokta.MultiplyTransform(xf);
        if (sonuc is not IMathPoint donmus)
        {
            throw new InvalidOperationException("MathPoint dönüştürülemedi.");
        }

        object dizi = donmus.ArrayData;
        V3? v = V3.Dizi(Sayilar(dizi));
        if (v is null)
        {
            throw new InvalidOperationException("MathPoint okunamadı.");
        }

        return v.Value;
    }

    /// <summary>Belge turu (swDocumentTypes_e: 1 parca, 2 montaj, 3 teknik resim).</summary>
    internal static int BelgeTuru(IModelDoc2? belge)
    {
        if (belge is null)
        {
            return (int)swDocumentTypes_e.swDocNONE;   // 0
        }

        // DIKKAT: IModelDoc2.GetType() belge turunu int olarak doner ve
        // object.GetType()'i golgeler.
        return belge.GetType();
    }

    internal static bool MontajMi(IModelDoc2? belge) => BelgeTuru(belge) == (int)swDocumentTypes_e.swDocASSEMBLY;   // 2

    /// <summary>Ozelligin verilen yapilandirmada bastirilmis olup olmadigi; okunamazsa etkin yapilandirmaya bakar.</summary>
    internal static bool Bastirilmis(IFeature ozellik, string? yapilandirma)
    {
        if (yapilandirma is not null && yapilandirma.Length > 0)
        {
            try
            {
                object ham = ozellik.IsSuppressed2(
                    (int)swInConfigurationOpts_e.swSpecifyConfiguration,   // 3
                    new[] { yapilandirma });
                if (ham is bool[] d && d.Length > 0)
                {
                    return d[0];
                }

                if (ham is object[] o && o.Length > 0 && o[0] is bool b)
                {
                    return b;
                }
            }
#pragma warning disable CA1031 // asagidaki yedek yol denenir
            catch (Exception)
#pragma warning restore CA1031
            {
            }
        }

        return ozellik.IsSuppressed();
    }

    /// <summary>Belgenin ozelliklerini (ust duzey) sirayla dolasir.</summary>
    internal static IEnumerable<IFeature> Ozellikler(IModelDoc2 belge)
    {
        object ilk = belge.FirstFeature();
        var ozellik = ilk as IFeature;
        int sinir = 100000;
        while (ozellik is not null && sinir-- > 0)
        {
            yield return ozellik;
            object sonraki = ozellik.GetNextFeature();
            ozellik = sonraki as IFeature;
        }
    }

    /// <summary>Ozelligin alt ozellikleri.</summary>
    internal static IEnumerable<IFeature> AltOzellikler(IFeature ust)
    {
        object ilk = ust.GetFirstSubFeature();
        var ozellik = ilk as IFeature;
        int sinir = 100000;
        while (ozellik is not null && sinir-- > 0)
        {
            yield return ozellik;
            object sonraki = ozellik.GetNextSubFeature();
            ozellik = sonraki as IFeature;
        }
    }

    internal static string TurAdi(IFeature ozellik)
    {
        try
        {
            return ozellik.GetTypeName2() ?? "";
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
            return "";
        }
    }
}
