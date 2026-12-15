using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using Microsoft.Win32;

namespace SwAnaliz.Eklenti;

/// <summary>
/// SW ANALIZ UYGULAMASINI ACAR. Uygulamanin yeri kayit defterinde:
/// HKCU\Software\SwAnaliz, deger "KlasorYolu" (uygulamanin KUR.bat'i yazar).
/// Calistirilan: "&lt;KlasorYolu&gt;\SW-ANALIZ.bat" "&lt;paket yolu&gt;". SOLIDWORKS bilmez.
/// </summary>
internal static class UygulamaBaslatici
{
    private const string Anahtar = @"Software\SwAnaliz";
    private const string Deger = "KlasorYolu";
    private const string Betik = "SW-ANALIZ.bat";

    internal enum Sonuc
    {
        Basladi,
        KayitYok,
        BetikYok,
        Hata,
    }

    /// <summary>Uygulamayi paketle baslatir; olmazsa nedenini <paramref name="ayrinti"/>'ya yazar.</summary>
    internal static Sonuc Baslat(string paket, out string ayrinti)
    {
        ayrinti = "";
        string? klasor = null;
        try
        {
            using (RegistryKey? k = Registry.CurrentUser.OpenSubKey(Anahtar))
            {
                klasor = k?.GetValue(Deger) as string;
            }
        }
        catch (Exception hata) when (hata is System.Security.SecurityException || hata is UnauthorizedAccessException || hata is IOException)
        {
            ayrinti = hata.Message;
            return Sonuc.KayitYok;
        }

        if (klasor is null || klasor.Trim().Length == 0)
        {
            return Sonuc.KayitYok;
        }

        klasor = klasor.Trim().Trim('"');
        string betik = Path.Combine(klasor, Betik);
        ayrinti = betik;
        if (!File.Exists(betik))
        {
            return Sonuc.BetikYok;
        }

        try
        {
            var bilgi = new ProcessStartInfo
            {
                FileName = betik,
                Arguments = "\"" + paket + "\"",
                WorkingDirectory = klasor,
                UseShellExecute = true,
                WindowStyle = ProcessWindowStyle.Minimized,
            };
            using (Process.Start(bilgi))
            {
            }

            return Sonuc.Basladi;
        }
        catch (Exception hata) when (hata is Win32Exception || hata is InvalidOperationException || hata is IOException)
        {
            ayrinti = betik + ": " + hata.Message;
            return Sonuc.Hata;
        }
    }
}
