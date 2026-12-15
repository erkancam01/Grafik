using System;
using System.Collections.Generic;

namespace SwAnaliz.Eklenti;

/// <summary>
/// Kapali ucgen agin hacmi, kutle merkezi ve atalet tensoru (BIRIM yogunluk).
/// Saf matematik (Eberly, "Polyhedral Mass Properties"); SOLIDWORKS bilmez.
/// </summary>
/// <remarks>
/// Eklentide iki is icin kullanilir, ikisi de SAGLAMA:
///   1. SOLIDWORKS'un verdigi kutle merkezi ile agin kutle merkezi tutuyor mu
///      - tutmuyorsa ag yanlis uzayda olabilir, uyari yazilir.
///   2. SOLIDWORKS'un carpim atalet terimlerinin (Lxy...) isaret gelenegi:
///      agdan hesaplanan TENSOR bilesenleriyle karsilastirilip secilir.
/// </remarks>
internal sealed class AgKutle
{
    internal double Hacim;
    internal V3 Merkez;

    /// <summary>COM'da tensor bilesenleri: Ixx, Iyy, Izz, Ixy, Ixz, Iyz (Ixy = -∫xy dm).</summary>
    internal double[] Tensor = new double[6];

    internal static AgKutle? Hesapla(List<float> u)
    {
        int sayi = u.Count / 9;
        if (sayi < 4)
        {
            return null;
        }

        var t = new double[10];
        for (int i = 0; i < sayi; i++)
        {
            int k = i * 9;
            double x0 = u[k], y0 = u[k + 1], z0 = u[k + 2];
            double x1 = u[k + 3], y1 = u[k + 4], z1 = u[k + 5];
            double x2 = u[k + 6], y2 = u[k + 7], z2 = u[k + 8];

            double a1 = x1 - x0, b1 = y1 - y0, c1 = z1 - z0;
            double a2 = x2 - x0, b2 = y2 - y0, c2 = z2 - z0;
            double d0 = (b1 * c2) - (b2 * c1);
            double d1 = (a2 * c1) - (a1 * c2);
            double d2 = (a1 * b2) - (a2 * b1);

            Alt(x0, x1, x2, out double f1x, out double f2x, out double f3x, out double g0x, out double g1x, out double g2x);
            Alt(y0, y1, y2, out _, out double f2y, out double f3y, out double g0y, out double g1y, out double g2y);
            Alt(z0, z1, z2, out _, out double f2z, out double f3z, out double g0z, out double g1z, out double g2z);

            t[0] += d0 * f1x;
            t[1] += d0 * f2x;
            t[2] += d1 * f2y;
            t[3] += d2 * f2z;
            t[4] += d0 * f3x;
            t[5] += d1 * f3y;
            t[6] += d2 * f3z;
            t[7] += d0 * ((y0 * g0x) + (y1 * g1x) + (y2 * g2x));
            t[8] += d1 * ((z0 * g0y) + (z1 * g1y) + (z2 * g2y));
            t[9] += d2 * ((x0 * g0z) + (x1 * g1z) + (x2 * g2z));
        }

        t[0] /= 6;
        t[1] /= 24;
        t[2] /= 24;
        t[3] /= 24;
        t[4] /= 60;
        t[5] /= 60;
        t[6] /= 60;
        t[7] /= 120;
        t[8] /= 120;
        t[9] /= 120;

        double hacim = t[0];
        if (Math.Abs(hacim) < 1e-18)
        {
            return null;
        }

        // Ucgenler iceri bakiyorsa butun integraller isaret degistirir.
        if (hacim < 0)
        {
            for (int i = 0; i < t.Length; i++)
            {
                t[i] = -t[i];
            }

            hacim = -hacim;
        }

        var c = new V3(t[1] / hacim, t[2] / hacim, t[3] / hacim);
        double ixx = t[5] + t[6] - (hacim * ((c.Y * c.Y) + (c.Z * c.Z)));
        double iyy = t[4] + t[6] - (hacim * ((c.Z * c.Z) + (c.X * c.X)));
        double izz = t[4] + t[5] - (hacim * ((c.X * c.X) + (c.Y * c.Y)));
        double ixy = -(t[7] - (hacim * c.X * c.Y));
        double iyz = -(t[8] - (hacim * c.Y * c.Z));
        double ixz = -(t[9] - (hacim * c.Z * c.X));

        return new AgKutle
        {
            Hacim = hacim,
            Merkez = c,
            Tensor = new[] { ixx, iyy, izz, ixy, ixz, iyz },
        };
    }

    private static void Alt(double w0, double w1, double w2,
        out double f1, out double f2, out double f3, out double g0, out double g1, out double g2)
    {
        double temp0 = w0 + w1;
        f1 = temp0 + w2;
        double temp1 = w0 * w0;
        double temp2 = temp1 + (w1 * temp0);
        f2 = temp2 + (w2 * f1);
        f3 = (w0 * temp1) + (w1 * temp2) + (w2 * f2);
        g0 = f2 + (w0 * (f1 + w0));
        g1 = f2 + (w1 * (f1 + w1));
        g2 = f2 + (w2 * (f1 + w2));
    }
}
