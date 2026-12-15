using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;

namespace SwAnaliz.Eklenti;

/// <summary>
/// KOMUT SIMGELERI - calisma aninda cizilir, depoda ikili dosya yok.
/// </summary>
/// <remarks>
/// SOLIDWORKS (2016+) ICommandGroup.IconList / MainIconList icin alti
/// boyutta (20, 32, 40, 64, 96, 128 piksel) DOSYA YOLU ister; her dosya
/// komut sayisi kadar kareyi yan yana tasiyan bir seridir. Tek komut var:
/// serit = tek kare. PNG, saydamlik korunur. Dosyalar
/// %LOCALAPPDATA%\SwAnaliz\simgeler altina her baglanmada yeniden yazilir.
/// Yazilamazsa bos dizi doner: komut simgesiz de calisir.
/// </remarks>
internal static class Simgeler
{
    internal static readonly int[] Boyutlar = { 20, 32, 40, 64, 96, 128 };

    internal static string[] Hazirla()
    {
        try
        {
            string klasor = Path.Combine(Kalkan.VeriKlasoru, "simgeler");
            Directory.CreateDirectory(klasor);
            var yollar = new string[Boyutlar.Length];
            for (int i = 0; i < Boyutlar.Length; i++)
            {
                int b = Boyutlar[i];
                string yol = Path.Combine(klasor, "swanaliz_" + b + ".png");
                using (Bitmap resim = Ciz(b))
                {
                    resim.Save(yol, ImageFormat.Png);
                }

                yollar[i] = yol;
            }

            return yollar;
        }
        catch (Exception hata) when (hata is IOException || hata is UnauthorizedAccessException
                                     || hata is ExternalException || hata is ArgumentException)
        {
            Kalkan.Bildir("simge", hata, kutu: false);
            return Array.Empty<string>();
        }
    }

    /// <summary>Mavi yuvarlak kare icinde beyaz bir yay (helezon) ve sag ust kosede ok.</summary>
    internal static Bitmap Ciz(int b)
    {
        var resim = new Bitmap(b, b, PixelFormat.Format32bppArgb);
        using (Graphics g = Graphics.FromImage(resim))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Color.Transparent);

            float k = b / 32f;
            var kutu = new RectangleF(1 * k, 1 * k, 30 * k, 30 * k);
            using (GraphicsPath yol = YuvarlakKare(kutu, 6 * k))
            using (var firca = new LinearGradientBrush(kutu, Color.FromArgb(255, 37, 99, 235), Color.FromArgb(255, 14, 116, 144), 45f))
            {
                g.FillPath(firca, yol);
            }

            // Yay: zikzak cizgi.
            using (var kalem = new Pen(Color.White, Math.Max(1.2f, 2.2f * k)))
            {
                kalem.LineJoin = LineJoin.Round;
                kalem.StartCap = LineCap.Round;
                kalem.EndCap = LineCap.Round;
                var noktalar = new[]
                {
                    new PointF(6 * k, 26 * k),
                    new PointF(9 * k, 21 * k),
                    new PointF(15 * k, 24 * k),
                    new PointF(12 * k, 18 * k),
                    new PointF(18 * k, 21 * k),
                    new PointF(15 * k, 15 * k),
                    new PointF(21 * k, 18 * k),
                    new PointF(18 * k, 12 * k),
                };
                g.DrawLines(kalem, noktalar);

                // Ok: sag ust koseye.
                g.DrawLine(kalem, 18 * k, 12 * k, 26 * k, 6 * k);
                g.DrawLine(kalem, 26 * k, 6 * k, 20 * k, 6 * k);
                g.DrawLine(kalem, 26 * k, 6 * k, 26 * k, 12 * k);
            }
        }

        return resim;
    }

    private static GraphicsPath YuvarlakKare(RectangleF r, float yaricap)
    {
        float d = yaricap * 2;
        var yol = new GraphicsPath();
        yol.AddArc(r.X, r.Y, d, d, 180, 90);
        yol.AddArc(r.Right - d, r.Y, d, d, 270, 90);
        yol.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
        yol.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        yol.CloseFigure();
        return yol;
    }
}
