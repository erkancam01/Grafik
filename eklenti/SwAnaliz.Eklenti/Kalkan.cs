using System;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace SwAnaliz.Eklenti;

/// <summary>
/// EKLENTIDEN SOLIDWORKS'E HICBIR ISTISNA SIZMAZ.
/// </summary>
/// <remarks>
/// Eklenti SOLIDWORKS'un KENDI surecinde ve ana is parcaciginda calisir.
/// Disari sizan bir .NET istisnasi SOLIDWORKS'un ileti dongusune cikar ve
/// sureci indirebilir. Bu yuzden her giris noktasi (ConnectToSW,
/// DisconnectFromSW, komut geri cagrilari) <see cref="Calistir"/>'dan gecer.
/// Hata once GUNLUGE yazilir (%LOCALAPPDATA%\SwAnaliz\eklenti-hata.log),
/// sonra kullaniciya kutu gosterilir. Kutu acikken gelen ikinci hata yalniz
/// gunluge gider (ic ice kutu SOLIDWORKS'u fiilen dondururdu).
/// </remarks>
internal static class Kalkan
{
    private const long EnFazlaGunluk = 1024 * 1024;
    private const int EnFazlaKutuMetni = 1800;

    private static readonly object GunlukKilidi = new object();
    private static int _kutuAcik;

    /// <summary>Eklentinin kendi klasoru: %LOCALAPPDATA%\SwAnaliz.</summary>
    internal static string VeriKlasoru { get; } = VeriKlasorunuBul();

    /// <summary>Hata gunlugunun yolu.</summary>
    internal static string GunlukYolu => Path.Combine(VeriKlasoru, "eklenti-hata.log");

    /// <summary>
    /// Isi kalkan altinda kosturur. Istisna cikarsa sebebi yazar, gosterir
    /// ve <c>false</c> doner.
    /// </summary>
    internal static bool Calistir(string ne, Action is_)
    {
        try
        {
            is_();
            return true;
        }
#pragma warning disable CA1031 // son durak: her sey yakalanmali
        catch (Exception hata)
#pragma warning restore CA1031
        {
            Bildir(ne, hata, kutu: true);
            return false;
        }
    }

    /// <summary>Kalkan altinda kosturur; hata olursa yalniz gunluge yazar, kutu acmaz.</summary>
    internal static bool Sessiz(string ne, Action is_)
    {
        try
        {
            is_();
            return true;
        }
#pragma warning disable CA1031
        catch (Exception hata)
#pragma warning restore CA1031
        {
            Bildir(ne, hata, kutu: false);
            return false;
        }
    }

    /// <summary>Hatayi gunluge yazar; istenirse kutu da gosterir. Hic atmaz.</summary>
    internal static void Bildir(string ne, Exception? hata, bool kutu)
    {
        try
        {
            string baslik = "SW Analiz eklentisi — " + ne + " hatası";
            string metin = hata?.ToString() ?? "Sebebi okunamayan bir hata oluştu.";
            GunlugeYaz(baslik, metin);
            if (kutu)
            {
                KutuGoster(baslik, metin);
            }
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
            // Bildirmek bile tutmadiysa yapilacak bir sey yok; onemli olan
            // buradan disari istisna cikmamasi.
        }
    }

    /// <summary>Gunluge bir satir ekler. Hic atmaz.</summary>
    internal static void GunlugeYaz(string baslik, string metin)
    {
        lock (GunlukKilidi)
        {
            try
            {
                Directory.CreateDirectory(VeriKlasoru);
                var bilgi = new FileInfo(GunlukYolu);
                if (bilgi.Exists && bilgi.Length > EnFazlaGunluk)
                {
                    string eski = Path.Combine(VeriKlasoru, "eklenti-hata.eski.log");
                    File.Delete(eski);
                    File.Move(GunlukYolu, eski);
                }

                string satir = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture)
                               + "  " + baslik + System.Environment.NewLine + metin
                               + System.Environment.NewLine + System.Environment.NewLine;
                File.AppendAllText(GunlukYolu, satir, new UTF8Encoding(false));
            }
#pragma warning disable CA1031 // gunluk yazamamak hicbir seyi dusurmez
            catch (Exception)
#pragma warning restore CA1031
            {
            }
        }
    }

    private static void KutuGoster(string baslik, string metin)
    {
        if (Interlocked.CompareExchange(ref _kutuAcik, 1, 0) != 0)
        {
            return;
        }

        try
        {
            string govde = metin.Length > EnFazlaKutuMetni
                ? metin.Substring(0, EnFazlaKutuMetni) + " …"
                : metin;
            MessageBox.Show(
                "Ayrıntı günlüğe yazıldı: " + GunlukYolu + System.Environment.NewLine
                + System.Environment.NewLine + govde,
                baslik,
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
        }
        finally
        {
            Interlocked.Exchange(ref _kutuAcik, 0);
        }
    }

    private static string VeriKlasorunuBul()
    {
        try
        {
            string taban = System.Environment.GetFolderPath(System.Environment.SpecialFolder.LocalApplicationData);
            if (taban.Length == 0)
            {
                taban = Path.GetTempPath();
            }

            return Path.Combine(taban, "SwAnaliz");
        }
#pragma warning disable CA1031
        catch (Exception)
#pragma warning restore CA1031
        {
            return Path.Combine(Path.GetTempPath(), "SwAnaliz");
        }
    }
}
