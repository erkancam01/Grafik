using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace SwAnaliz.Eklenti;

/// <summary>Ad / dosya adi yardimcilari. Saf; SOLIDWORKS bilmez.</summary>
internal static class Metin
{
    /// <summary>
    /// Zip icindeki ag dosyasi icin GUVENLI ad: Turkce harfler ASCII'ye
    /// cevrilir (Varsayılan -> Varsayilan), geri kalan her sey '_' olur.
    /// </summary>
    internal static string GuvenliAd(string? ad)
    {
        if (ad is null || ad.Length == 0)
        {
            return "adsiz";
        }

        var sb = new StringBuilder(ad.Length);
        foreach (char c in ad)
        {
            string? karsilik = Ascii(c);
            if (karsilik is not null)
            {
                sb.Append(karsilik);
            }
            else if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '.')
            {
                sb.Append(c);
            }
            else
            {
                sb.Append('_');
            }
        }

        string sonuc = sb.ToString().Trim('.', '_');
        if (sonuc.Length == 0)
        {
            return "adsiz";
        }

        return sonuc.Length > 80 ? sonuc.Substring(0, 80) : sonuc;
    }

    /// <summary>Windows dosya adi olarak kullanilabilir hale getirir (Turkce harfler kalir).</summary>
    internal static string DosyaAdi(string? ad)
    {
        if (ad is null || ad.Length == 0)
        {
            return "Montaj";
        }

        var gecersiz = new HashSet<char>(Path.GetInvalidFileNameChars());
        var sb = new StringBuilder(ad.Length);
        foreach (char c in ad)
        {
            sb.Append(gecersiz.Contains(c) ? '_' : c);
        }

        string sonuc = sb.ToString().Trim().TrimEnd('.');
        return sonuc.Length == 0 ? "Montaj" : sonuc;
    }

    /// <summary>
    /// Adda "yay" ya da "spring" geciyor mu - TURKCE GUVENLI.
    /// </summary>
    /// <remarks>
    /// Turkce kulturde "SPRING".ToLower() = "sprıng" (noktasiz i) olur ve
    /// esleme kacar; "YAY" de "İ/ı" iceren yazimlarda sorun cikarir. Bu yuzden
    /// once butun I/İ/ı/i bicimleri duz 'i'ye indirilir, sonra degismez
    /// kulturle kucuk harfe cevrilir.
    /// </remarks>
    internal static bool YayAdiMi(string? ad)
    {
        if (ad is null || ad.Length == 0)
        {
            return false;
        }

        var sb = new StringBuilder(ad.Length);
        foreach (char c in ad)
        {
            switch (c)
            {
                case 'I':
                case 'İ':
                case 'ı':
                    sb.Append('i');
                    break;
                default:
                    sb.Append(char.ToLowerInvariant(c));
                    break;
            }
        }

        string kucuk = sb.ToString();
        return kucuk.IndexOf("yay", System.StringComparison.Ordinal) >= 0
               || kucuk.IndexOf("spring", System.StringComparison.Ordinal) >= 0;
    }

    /// <summary>"Alt-1/Pim-1" -> "Pim-1".</summary>
    internal static string SonParca(string ad)
    {
        int i = ad.LastIndexOf('/');
        return i >= 0 ? ad.Substring(i + 1) : ad;
    }

    internal static string Sayi(double d) => d.ToString("0.###", CultureInfo.InvariantCulture);

    private static string? Ascii(char c)
    {
        switch (c)
        {
            case 'ç': return "c";
            case 'Ç': return "C";
            case 'ğ': return "g";
            case 'Ğ': return "G";
            case 'ı': return "i";
            case 'İ': return "I";
            case 'ö': return "o";
            case 'Ö': return "O";
            case 'ş': return "s";
            case 'Ş': return "S";
            case 'ü': return "u";
            case 'Ü': return "U";
            case 'â': return "a";
            case 'Â': return "A";
            case 'î': return "i";
            case 'Î': return "I";
            case 'û': return "u";
            case 'Û': return "U";
            case 'ä': return "a";
            case 'Ä': return "A";
            case 'é': return "e";
            case 'É': return "E";
            case 'è': return "e";
            case 'ß': return "ss";
            case ' ': return "_";
            default: return null;
        }
    }
}
