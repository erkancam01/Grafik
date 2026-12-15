using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace SwAnaliz.Eklenti;

/// <summary>
/// Elle yazilmis kucuk JSON yazicisi (net48'de JSON yok, NuGet yasak).
/// </summary>
/// <remarks>
/// Sayilar degismez kulturle ("R") yazilir; NaN / sonsuz JSON'da olmadigi
/// icin null yazilir. Virgulleri yazici kendisi koyar: her deger/ad
/// oncesinde bulundugu kabin ilk elemani mi diye bakar.
/// </remarks>
internal sealed class JsonYazici
{
    private readonly StringBuilder _sb = new StringBuilder(1 << 16);
    private readonly Stack<bool> _ilk = new Stack<bool>();
    private readonly bool _girintili;
    private bool _adBekliyor;

    internal JsonYazici(bool girintili = true)
    {
        _girintili = girintili;
    }

    public override string ToString() => _sb.ToString();

    internal JsonYazici NesneBasla()
    {
        DegerOncesi();
        _sb.Append('{');
        _ilk.Push(true);
        return this;
    }

    internal JsonYazici NesneBitir()
    {
        bool bos = _ilk.Pop();
        if (!bos)
        {
            YeniSatir();
        }

        _sb.Append('}');
        return this;
    }

    internal JsonYazici DiziBasla()
    {
        DegerOncesi();
        _sb.Append('[');
        _ilk.Push(true);
        return this;
    }

    internal JsonYazici DiziBitir()
    {
        bool bos = _ilk.Pop();
        if (!bos)
        {
            YeniSatir();
        }

        _sb.Append(']');
        return this;
    }

    /// <summary>Sayi dizisini tek satirda yazar ([x, y, z] gibi).</summary>
    internal JsonYazici SayiDizisi(IList<double>? sayilar)
    {
        if (sayilar is null)
        {
            return Bos();
        }

        DegerOncesi();
        _sb.Append('[');
        for (int i = 0; i < sayilar.Count; i++)
        {
            if (i > 0)
            {
                _sb.Append(", ");
            }

            SayiYaz(sayilar[i]);
        }

        _sb.Append(']');
        return this;
    }

    internal JsonYazici Ad(string ad)
    {
        if (_ilk.Count == 0)
        {
            throw new InvalidOperationException("Ad yalnız nesne içinde yazılır.");
        }

        Ayirici();
        MetinYaz(ad);
        _sb.Append(": ");
        _adBekliyor = true;
        return this;
    }

    internal JsonYazici Metin(string? deger)
    {
        if (deger is null)
        {
            return Bos();
        }

        DegerOncesi();
        MetinYaz(deger);
        return this;
    }

    internal JsonYazici Sayi(double? deger)
    {
        if (deger is null)
        {
            return Bos();
        }

        DegerOncesi();
        SayiYaz(deger.Value);
        return this;
    }

    internal JsonYazici Tamsayi(long deger)
    {
        DegerOncesi();
        _sb.Append(deger.ToString(CultureInfo.InvariantCulture));
        return this;
    }

    internal JsonYazici Mantik(bool deger)
    {
        DegerOncesi();
        _sb.Append(deger ? "true" : "false");
        return this;
    }

    internal JsonYazici Bos()
    {
        DegerOncesi();
        _sb.Append("null");
        return this;
    }

    // Kisayollar: ad + deger.
    internal JsonYazici Alan(string ad, string? deger) => Ad(ad).Metin(deger);

    internal JsonYazici Alan(string ad, double? deger) => Ad(ad).Sayi(deger);

    internal JsonYazici Alan(string ad, bool deger) => Ad(ad).Mantik(deger);

    internal JsonYazici Alan(string ad, IList<double>? deger) => Ad(ad).SayiDizisi(deger);

    private void DegerOncesi()
    {
        if (_adBekliyor)
        {
            _adBekliyor = false;
            return;
        }

        if (_ilk.Count > 0)
        {
            Ayirici();
        }
    }

    private void Ayirici()
    {
        bool ilk = _ilk.Pop();
        if (!ilk)
        {
            _sb.Append(',');
        }

        _ilk.Push(false);
        YeniSatir();
    }

    private void YeniSatir()
    {
        if (!_girintili)
        {
            return;
        }

        _sb.Append('\n');
        _sb.Append(' ', _ilk.Count * 2);
    }

    private void SayiYaz(double d)
    {
        if (double.IsNaN(d) || double.IsInfinity(d))
        {
            _sb.Append("null");
            return;
        }

        if (d == 0)
        {
            _sb.Append('0');   // "-0" yazilmasin
            return;
        }

        _sb.Append(d.ToString("R", CultureInfo.InvariantCulture));
    }

    private void MetinYaz(string s)
    {
        _sb.Append('"');
        foreach (char c in s)
        {
            switch (c)
            {
                case '"': _sb.Append("\\\""); break;
                case '\\': _sb.Append("\\\\"); break;
                case '\n': _sb.Append("\\n"); break;
                case '\r': _sb.Append("\\r"); break;
                case '\t': _sb.Append("\\t"); break;
                case '\b': _sb.Append("\\b"); break;
                case '\f': _sb.Append("\\f"); break;
                default:
                    if (c < 0x20 || c == (char)0x2028 || c == (char)0x2029)
                    {
                        _sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                    }
                    else
                    {
                        _sb.Append(c);
                    }

                    break;
            }
        }

        _sb.Append('"');
    }
}
