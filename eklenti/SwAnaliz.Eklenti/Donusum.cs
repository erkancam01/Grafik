using System;

namespace SwAnaliz.Eklenti;

/// <summary>Uc boyutlu nokta / yon (metre). Saf matematik, SOLIDWORKS bilmez.</summary>
internal readonly struct V3
{
    internal readonly double X;
    internal readonly double Y;
    internal readonly double Z;

    internal V3(double x, double y, double z)
    {
        X = x;
        Y = y;
        Z = z;
    }

    internal static V3 Sifir => new V3(0, 0, 0);

    public static V3 operator +(V3 a, V3 b) => new V3(a.X + b.X, a.Y + b.Y, a.Z + b.Z);

    public static V3 operator -(V3 a, V3 b) => new V3(a.X - b.X, a.Y - b.Y, a.Z - b.Z);

    public static V3 operator -(V3 a) => new V3(-a.X, -a.Y, -a.Z);

    public static V3 operator *(V3 a, double k) => new V3(a.X * k, a.Y * k, a.Z * k);

    internal double Uzunluk => Math.Sqrt((X * X) + (Y * Y) + (Z * Z));

    internal static double Nokta(V3 a, V3 b) => (a.X * b.X) + (a.Y * b.Y) + (a.Z * b.Z);

    internal static V3 Capraz(V3 a, V3 b) =>
        new V3((a.Y * b.Z) - (a.Z * b.Y), (a.Z * b.X) - (a.X * b.Z), (a.X * b.Y) - (a.Y * b.X));

    internal static double Uzaklik(V3 a, V3 b) => (a - b).Uzunluk;

    /// <summary>Birim yon; boyu sifira yakinsa null.</summary>
    internal V3? Birim()
    {
        double u = Uzunluk;
        if (u < 1e-15 || double.IsNaN(u) || double.IsInfinity(u))
        {
            return null;
        }

        return new V3(X / u, Y / u, Z / u);
    }

    internal bool Gecerli => !(double.IsNaN(X) || double.IsNaN(Y) || double.IsNaN(Z)
                               || double.IsInfinity(X) || double.IsInfinity(Y) || double.IsInfinity(Z));

    /// <summary>Dizi okur; en az uc elemani yoksa null.</summary>
    internal static V3? Dizi(double[]? d, int bas = 0)
    {
        if (d is null || d.Length < bas + 3)
        {
            return null;
        }

        return new V3(d[bas], d[bas + 1], d[bas + 2]);
    }

    internal double[] Dizi() => new[] { X, Y, Z };
}

/// <summary>
/// Afin donusum: <c>dunya = R * yerel + T</c> (SUTUN vektoru gelenegi).
/// R olcek icerebilir (SOLIDWORKS bilesen olcegi hemen her zaman 1).
/// </summary>
/// <remarks>
/// SOLIDWORKS'un IMathTransform.ArrayData dizisi SATIR vektoru gelenegini
/// kullanir (x' = x*a0 + y*a3 + z*a6 + a9 ...): ilk dokuz deger bizim R'nin
/// DEVRIGIDIR. Karisiklik olmasin diye bu tip SOLIDWORKS dizisinden degil,
/// <see cref="SwYardim.Donusum"/> ile noktalar donusturulerek kurulur.
/// </remarks>
internal sealed class Donusum
{
    /// <summary>R (satir oncelikli 3x3).</summary>
    private readonly double[] _r;

    /// <summary>Oteleme.</summary>
    private readonly V3 _t;

    internal Donusum(double[] r, V3 t)
    {
        if (r is null || r.Length != 9)
        {
            throw new ArgumentException("R 9 elemanli olmali.", nameof(r));
        }

        _r = (double[])r.Clone();
        _t = t;
    }

    internal static Donusum Birim { get; } = new Donusum(new double[] { 1, 0, 0, 0, 1, 0, 0, 0, 1 }, V3.Sifir);

    /// <summary>Sutunlari verilen eksenlerden (yerel X, Y, Z'nin dunyadaki karsiligi) kurar.</summary>
    internal static Donusum Sutunlardan(V3 x, V3 y, V3 z, V3 t) =>
        new Donusum(new[] { x.X, y.X, z.X, x.Y, y.Y, z.Y, x.Z, y.Z, z.Z }, t);

    internal V3 Oteleme => _t;

    internal V3 Nokta(V3 p) => new V3(
        (_r[0] * p.X) + (_r[1] * p.Y) + (_r[2] * p.Z) + _t.X,
        (_r[3] * p.X) + (_r[4] * p.Y) + (_r[5] * p.Z) + _t.Y,
        (_r[6] * p.X) + (_r[7] * p.Y) + (_r[8] * p.Z) + _t.Z);

    /// <summary>Yonu dondurur (oteleme yok).</summary>
    internal V3 Yon(V3 v) => new V3(
        (_r[0] * v.X) + (_r[1] * v.Y) + (_r[2] * v.Z),
        (_r[3] * v.X) + (_r[4] * v.Y) + (_r[5] * v.Z),
        (_r[6] * v.X) + (_r[7] * v.Y) + (_r[8] * v.Z));

    /// <summary>this * diger (once diger, sonra this uygulanir).</summary>
    internal Donusum Carp(Donusum diger)
    {
        double[] a = _r;
        double[] b = diger._r;
        var r = new double[9];
        for (int i = 0; i < 3; i++)
        {
            for (int j = 0; j < 3; j++)
            {
                r[(i * 3) + j] = (a[i * 3] * b[j]) + (a[(i * 3) + 1] * b[3 + j]) + (a[(i * 3) + 2] * b[6 + j]);
            }
        }

        return new Donusum(r, Nokta(diger._t));
    }

    /// <summary>Tersi (genel 3x3 tersi; olcekli donusumlerde de dogru).</summary>
    internal Donusum Ters()
    {
        double[] m = _r;
        double det = (m[0] * ((m[4] * m[8]) - (m[5] * m[7])))
                     - (m[1] * ((m[3] * m[8]) - (m[5] * m[6])))
                     + (m[2] * ((m[3] * m[7]) - (m[4] * m[6])));
        if (Math.Abs(det) < 1e-300)
        {
            throw new InvalidOperationException("Dönüşüm tersinir değil.");
        }

        double k = 1.0 / det;
        var t = new[]
        {
            ((m[4] * m[8]) - (m[5] * m[7])) * k,
            ((m[2] * m[7]) - (m[1] * m[8])) * k,
            ((m[1] * m[5]) - (m[2] * m[4])) * k,
            ((m[5] * m[6]) - (m[3] * m[8])) * k,
            ((m[0] * m[8]) - (m[2] * m[6])) * k,
            ((m[2] * m[3]) - (m[0] * m[5])) * k,
            ((m[3] * m[7]) - (m[4] * m[6])) * k,
            ((m[1] * m[6]) - (m[0] * m[7])) * k,
            ((m[0] * m[4]) - (m[1] * m[3])) * k,
        };
        var ters = new Donusum(t, V3.Sifir);
        V3 ot = ters.Yon(_t);
        return new Donusum(t, -ot);
    }

    /// <summary>Iki donusum ayni mi (metre / birimsiz tolerans).</summary>
    internal bool Yakin(Donusum diger, double tol)
    {
        for (int i = 0; i < 9; i++)
        {
            if (Math.Abs(_r[i] - diger._r[i]) > tol)
            {
                return false;
            }
        }

        return V3.Uzaklik(_t, diger._t) <= tol;
    }

    internal bool BirimeYakin(double tol) => Yakin(Birim, tol);

    /// <summary>model.json icin: satir oncelikli 4x4, sutun vektoru gelenegi (dunya = M * yerel).</summary>
    internal double[] Satir16() => new[]
    {
        _r[0], _r[1], _r[2], _t.X,
        _r[3], _r[4], _r[5], _t.Y,
        _r[6], _r[7], _r[8], _t.Z,
        0, 0, 0, 1,
    };

    /// <summary>R'nin elemani (satir i, sutun j).</summary>
    internal double R(int i, int j) => _r[(i * 3) + j];

    internal bool Gecerli
    {
        get
        {
            foreach (double d in _r)
            {
                if (double.IsNaN(d) || double.IsInfinity(d))
                {
                    return false;
                }
            }

            return _t.Gecerli;
        }
    }
}
