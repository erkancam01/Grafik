using System;
using System.Globalization;
using Microsoft.Win32;

namespace SwAnaliz.Eklenti;

/// <summary>
/// SOLIDWORKS'E "BEN VARIM" DEMEK - kayit defteri girdileri.
/// </summary>
/// <remarks>
/// <c>regasm /codebase</c> COM kaydini yapar ama SOLIDWORKS bir COM sinifini
/// kendiliginden eklenti saymaz; su iki anahtari arar:
///
///   HKLM\SOFTWARE\SolidWorks\Addins\{kimlik}
///        (Default) = 1        -> yeni kullanicida varsayilan olarak acik
///        Title / Description  -> eklenti listesinde gorunen yazilar
///   HKCU\SOFTWARE\SolidWorks\AddInsStartup\{kimlik}
///        (Default) = 1        -> bu kullanicida acilista yuklensin
///
/// HKLM yonetici hakki ister (EKLENTI-KUR.bat yonetici olarak calisir).
/// Bir anahtar yazilamazsa istisna DISARI CIKAR, regasm hata yazar:
/// yarim kayit "eklenti neden gorunmuyor" sorusu dogururdu.
/// </remarks>
internal static class EklentiKaydi
{
    private const string MakineDali = @"SOFTWARE\SolidWorks\Addins\{0}";
    private const string KullaniciDali = @"SOFTWARE\SolidWorks\AddInsStartup\{0}";

    internal static void Kaydet(Type tur)
    {
        string kimlik = Anahtar(tur);

        using (RegistryKey? dal = Registry.LocalMachine.CreateSubKey(
                   string.Format(CultureInfo.InvariantCulture, MakineDali, kimlik)))
        {
            if (dal is null)
            {
                throw new InvalidOperationException(
                    "HKLM altındaki SOLIDWORKS eklenti anahtarı açılamadı. regasm'ı yönetici olarak çalıştırın.");
            }

            dal.SetValue(null, 1, RegistryValueKind.DWord);
            dal.SetValue("Title", Eklenti.Ad, RegistryValueKind.String);
            dal.SetValue("Description", Eklenti.Aciklama, RegistryValueKind.String);
        }

        using (RegistryKey? kullanici = Registry.CurrentUser.CreateSubKey(
                   string.Format(CultureInfo.InvariantCulture, KullaniciDali, kimlik)))
        {
            kullanici?.SetValue(null, 1, RegistryValueKind.DWord);
        }
    }

    internal static void Sil(Type tur)
    {
        string kimlik = Anahtar(tur);

        Registry.LocalMachine.DeleteSubKeyTree(
            string.Format(CultureInfo.InvariantCulture, MakineDali, kimlik),
            throwOnMissingSubKey: false);

        Registry.CurrentUser.DeleteSubKeyTree(
            string.Format(CultureInfo.InvariantCulture, KullaniciDali, kimlik),
            throwOnMissingSubKey: false);
    }

    /// <summary>SOLIDWORKS anahtari suslu parantezli ve buyuk harfli bekler: {69D014D5-...}.</summary>
    private static string Anahtar(Type tur)
    {
        if (tur is null)
        {
            throw new ArgumentNullException(nameof(tur));
        }

        return tur.GUID.ToString("B").ToUpperInvariant();
    }
}
