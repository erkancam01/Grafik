using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Xml;

namespace SwAnaliz.Eklenti;

/// <summary>
/// SOLIDWORKS MALZEME VERITABANINDAN (.sldmat) yogunluk, E ve Poisson orani.
/// </summary>
/// <remarks>
/// .sldmat bir XML dosyasi:
///   &lt;material name="AISI 302"&gt; ... &lt;physicalproperties&gt;
///       &lt;EX value="1.93e11"/&gt; &lt;NUXY value="0.25"/&gt; &lt;DENS value="7900"/&gt;
/// Degerler SI. Veritabani adi (IPartDoc.GetMaterialPropertyName2'nin
/// verdigi, ornegin "SOLIDWORKS Materials") verilen klasorlerde
/// "&lt;ad&gt;.sldmat" olarak aranir. Bulunamazsa ya da okunamazsa sessizce
/// bos doner: malzeme yalniz adiyla yazilir. Her veritabani bir kez okunur.
/// Saf; SOLIDWORKS bilmez.
/// </remarks>
internal sealed class MalzemeVeritabani
{
    private readonly List<string> _klasorler = new List<string>();

    private readonly Dictionary<string, Dictionary<string, double?[]>> _onbellek =
        new Dictionary<string, Dictionary<string, double?[]>>(StringComparer.OrdinalIgnoreCase);

    internal MalzemeVeritabani(IEnumerable<string> klasorler)
    {
        foreach (string k in klasorler)
        {
            string t = k.Trim().Trim('"');
            if (t.Length > 0 && !_klasorler.Contains(t))
            {
                _klasorler.Add(t);
            }
        }
    }

    /// <summary>Malzemenin yogunluk, E, nu degerlerini doldurur (bulunamayan dokunulmaz).</summary>
    internal void Doldur(string veritabani, Malzeme m)
    {
        Dictionary<string, double?[]> tablo = Yukle(veritabani);
        if (!tablo.TryGetValue(m.Ad.Trim(), out double?[]? d))
        {
            return;
        }

        m.Yogunluk ??= d[0];
        m.E ??= d[1];
        m.Nu ??= d[2];
    }

    private Dictionary<string, double?[]> Yukle(string veritabani)
    {
        if (_onbellek.TryGetValue(veritabani, out Dictionary<string, double?[]>? hazir))
        {
            return hazir;
        }

        var tablo = new Dictionary<string, double?[]>(StringComparer.OrdinalIgnoreCase);
        _onbellek[veritabani] = tablo;
        if (veritabani.Length == 0)
        {
            return tablo;
        }

        foreach (string yol in Adaylar(veritabani))
        {
            try
            {
                if (!File.Exists(yol))
                {
                    continue;
                }

                var belge = new XmlDocument { XmlResolver = null };
                var ayar = new XmlReaderSettings { DtdProcessing = DtdProcessing.Ignore, XmlResolver = null };
                using (XmlReader okuyucu = XmlReader.Create(yol, ayar))
                {
                    belge.Load(okuyucu);
                }

                if (belge.DocumentElement is not null)
                {
                    Topla(belge.DocumentElement, tablo);
                }

                if (tablo.Count > 0)
                {
                    break;
                }
            }
#pragma warning disable CA1031 // bozuk veritabani: sonraki aday
            catch (Exception)
#pragma warning restore CA1031
            {
            }
        }

        return tablo;
    }

    private static void Topla(XmlElement dugum, Dictionary<string, double?[]> tablo)
    {
        foreach (XmlNode cocuk in dugum.ChildNodes)
        {
            if (cocuk is not XmlElement e)
            {
                continue;
            }

            if (string.Equals(e.LocalName, "material", StringComparison.OrdinalIgnoreCase))
            {
                string ad = e.GetAttribute("name").Trim();
                if (ad.Length > 0 && !tablo.ContainsKey(ad))
                {
                    tablo[ad] = Ozellikler(e);
                }
            }
            else
            {
                Topla(e, tablo);   // classification > material
            }
        }
    }

    private static double?[] Ozellikler(XmlElement malzeme)
    {
        var d = new double?[3];
        foreach (XmlNode cocuk in malzeme.ChildNodes)
        {
            if (cocuk is not XmlElement fiziksel
                || !string.Equals(fiziksel.LocalName, "physicalproperties", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            foreach (XmlNode o in fiziksel.ChildNodes)
            {
                if (o is not XmlElement oz)
                {
                    continue;
                }

                double? deger = Sayi(oz.GetAttribute("value"));
                switch (oz.LocalName.ToUpperInvariant())
                {
                    case "DENS":
                        d[0] = deger;
                        break;
                    case "EX":
                        d[1] = deger;
                        break;
                    case "NUXY":
                        d[2] = deger;
                        break;
                }
            }
        }

        return d;
    }

    private IEnumerable<string> Adaylar(string veritabani)
    {
        // Ad tam yol olarak da gelebilir.
        if (veritabani.IndexOfAny(new[] { '\\', '/' }) >= 0)
        {
            yield return veritabani;
            yield return veritabani + ".sldmat";
        }

        string ad = veritabani.EndsWith(".sldmat", StringComparison.OrdinalIgnoreCase) ? veritabani : veritabani + ".sldmat";
        foreach (string k in _klasorler)
        {
            string yol;
            try
            {
                yol = Path.Combine(k, ad);
            }
            catch (ArgumentException)
            {
                continue;
            }

            yield return yol;
        }
    }

    private static double? Sayi(string? s)
    {
        if (s is null || s.Length == 0)
        {
            return null;
        }

        if (double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out double d)
            && !double.IsNaN(d) && !double.IsInfinity(d))
        {
            return d;
        }

        return null;
    }
}
