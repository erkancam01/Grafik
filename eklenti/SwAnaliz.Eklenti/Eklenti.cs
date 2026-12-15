using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;
using SolidWorks.Interop.swpublished;

namespace SwAnaliz.Eklenti;

/// <summary>
/// SW ANALIZ'IN SOLIDWORKS EKLENTISI. Montaj belgesinde "SW Analiz" sekmesi
/// ve menusu: tek dugme "SW Analiz'e Gönder".
/// </summary>
/// <remarks>
/// AKIS: acik montaj -> %LOCALAPPDATA%\SwAnaliz\Aktarimlar\&lt;Montaj&gt;.swanaliz
/// (uzerine yazilir) -> uygulama: HKCU\Software\SwAnaliz\KlasorYolu altindaki
/// SW-ANALIZ.bat, paket yolu tek argumanla.
///
/// SOLIDWORKS'UN COKMEMESI ICIN:
///   1. Hicbir istisna disari sizmaz: her giris noktasi Kalkan'dan gecer.
///   2. Calisma zamaninda sifir NuGet paketi (AppDomain paylasiliyor).
///   3. Kapanista komut grubu / sekme silinir, COM referanslari birakilir.
///   4. ConnectToSW'de agir is yok: yalniz komutlar kurulur.
///   5. Durum geri cagrisi (GonderDurumu) cok sik cagrilir: ucuz ve atmaz.
/// </remarks>
[ComVisible(true)]
[Guid(Kimlik)]
[ProgId("SwAnaliz.Eklenti")]
public sealed class Eklenti : ISwAddin
{
    /// <summary>COM kimligi. DEGISMEZ: degisirse SOLIDWORKS bunu yeni bir eklenti sanir.</summary>
    internal const string Kimlik = "69D014D5-D678-4821-80D0-28579A56B2BB";

    internal const string Ad = "SW Analiz";
    internal const string Aciklama = "Açık montajı SW Analiz fizik uygulamasına gönderir.";

    private const int KomutGrubuKimligi = 23185;   // eklentiye ozgu, keyfi ama SABIT
    private const int GonderKimligi = 1;
    private const string DugmeAdi = "SW Analiz'e Gönder";
    private const string Ipucu = "Açık montajı fizik analizine gönderir";

    private ISldWorks? _sw;
    private ICommandManager? _komutlar;
    private bool _calisiyor;

    /// <summary>Eklenti surumu ("1.0.0").</summary>
    internal static string Surum
    {
        get
        {
            Version? v = typeof(Eklenti).Assembly.GetName().Version;
            return v is null ? "1.0.0" : v.Major + "." + v.Minor + "." + Math.Max(0, v.Build);
        }
    }

    /// <summary>SOLIDWORKS eklentiyi yuklerken cagirir.</summary>
    public bool ConnectToSW(object ThisSW, int Cookie)
    {
        bool tamam = Kalkan.Calistir("bağlanma", () =>
        {
            _sw = ThisSW as ISldWorks ?? throw new InvalidOperationException("SOLIDWORKS nesnesi alınamadı.");
            _sw.SetAddinCallbackInfo2(0, this, Cookie);
            KomutlariKur(Cookie);
        });

        if (!tamam)
        {
            Kapat();
        }

        return tamam;
    }

    /// <summary>SOLIDWORKS eklentiyi bosaltirken (ve kapanirken) cagirir.</summary>
    public bool DisconnectFromSW()
    {
        Kapat();

        // HER ZAMAN true: false donmek kapanisi zorlastirir; sorunlar gunlukte.
        return true;
    }

    // ------------------------------------------------------------------ geri cagrilar
    // SOLIDWORKS bunlari ADIYLA (IDispatch) cagirir: public kalmali, ad degismemeli.

    /// <summary>"SW Analiz'e Gönder" dugmesi.</summary>
    public void Gonder()
    {
        if (_calisiyor)
        {
            return;
        }

        _calisiyor = true;
        try
        {
            Kalkan.Calistir("aktarma", Aktar);
        }
        finally
        {
            _calisiyor = false;
        }
    }

    /// <summary>Dugme durumu: 1 = etkin (montaj acik), 0 = gri.</summary>
    public int GonderDurumu()
    {
        try
        {
            if (_calisiyor || _sw is null)
            {
                return 0;
            }

            ModelDoc2? belge = _sw.IActiveDoc2;
            return belge is not null && SwYardim.MontajMi(belge) ? 1 : 0;
        }
#pragma warning disable CA1031 // durum sorgusu SOLIDWORKS'e istisna sizdiramaz
        catch (Exception)
#pragma warning restore CA1031
        {
            return 0;
        }
    }

    // ------------------------------------------------------------------ komutlar

    private void KomutlariKur(int cerez)
    {
        if (_sw is null)
        {
            return;
        }

        _komutlar = _sw.GetCommandManager(cerez);
        if (_komutlar is null)
        {
            throw new InvalidOperationException("SOLIDWORKS komut yöneticisi alınamadı.");
        }

        // Kayitli grup bu surumun komutlarini tasimiyorsa eskisi yok sayilir.
        bool kayitVar = _komutlar.GetGroupDataFromRegistry(KomutGrubuKimligi, out object kayitliHam);
        int[]? kayitli = SwYardim.Tamsayilar(kayitliHam);
        bool oncekiniYoksay = kayitVar && !(kayitli is not null && kayitli.Length == 1 && kayitli[0] == GonderKimligi);

        // Errors parametresi yansimada "out" gorunur ama derleyici "ref" ister ([In][Out] ByRef).
        int grupHatasi = 0;
        CommandGroup? grup = _komutlar.CreateCommandGroup2(
            KomutGrubuKimligi, Ad, Ipucu, Ipucu, -1, oncekiniYoksay, ref grupHatasi);
        if (grup is null)
        {
            throw new InvalidOperationException("SOLIDWORKS komut grubu oluşturulamadı.");
        }

        string[] simgeler = Simgeler.Hazirla();
        if (simgeler.Length > 0)
        {
            grup.IconList = simgeler;
            grup.MainIconList = simgeler;
        }

        int menuVeArac = (int)swCommandItemType_e.swMenuItem | (int)swCommandItemType_e.swToolbarItem;   // 1 | 2
        int sira = grup.AddCommandItem2(
            DugmeAdi, -1, Ipucu, Ipucu, 0, nameof(Gonder), nameof(GonderDurumu), GonderKimligi, menuVeArac);

        grup.HasToolbar = true;
        grup.HasMenu = true;

        // Menu parca ve bos ekranda da gorunur ama gri kalir (GonderDurumu); sekme yalniz montajda.
        grup.ShowInDocumentType = (int)swDocTemplateTypes_e.swDocTemplateTypeNONE          // 1
                                  | (int)swDocTemplateTypes_e.swDocTemplateTypePART        // 2
                                  | (int)swDocTemplateTypes_e.swDocTemplateTypeASSEMBLY;   // 4
        grup.Activate();

        int komut = grup.get_CommandID(sira);
        int montaj = (int)swDocumentTypes_e.swDocASSEMBLY;   // 2
        CommandTab? sekme = _komutlar.GetCommandTab(montaj, Ad);
        if (sekme is not null && (!kayitVar || oncekiniYoksay))
        {
            _komutlar.RemoveCommandTab(sekme);
            sekme = null;
        }

        if (sekme is null)
        {
            sekme = _komutlar.AddCommandTab(montaj, Ad);
            CommandTabBox? kutu = sekme?.AddCommandTabBox();
            kutu?.AddCommands(
                new[] { komut },
                new[] { (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow });   // 2: buyuk dugme, yazi altta
        }
    }

    /// <summary>
    /// Kapanis: sekme ve komut grubu silinir, COM referansi birakilir. Her adim
    /// ayri kalkan altinda; iki kez cagrilmasi zararsiz.
    /// </summary>
    private void Kapat()
    {
        ICommandManager? komutlar = _komutlar;
        if (komutlar is not null)
        {
            Kalkan.Sessiz("sekmeyi silme", () =>
            {
                CommandTab? sekme = komutlar.GetCommandTab((int)swDocumentTypes_e.swDocASSEMBLY, Ad);
                if (sekme is not null)
                {
                    komutlar.RemoveCommandTab(sekme);
                }
            });
            Kalkan.Sessiz("komut grubunu silme", () => komutlar.RemoveCommandGroup(KomutGrubuKimligi));
            Kalkan.Sessiz("COM referansını bırakma", () => Marshal.ReleaseComObject(komutlar));
        }

        _komutlar = null;
        _sw = null;

        Kalkan.Sessiz("belleği bırakma", () =>
        {
            GC.Collect();
            GC.WaitForPendingFinalizers();
            GC.Collect();
            GC.WaitForPendingFinalizers();
        });
    }

    // ------------------------------------------------------------------ aktarma

    private void Aktar()
    {
        ISldWorks? sw = _sw;
        if (sw is null)
        {
            return;
        }

        ModelDoc2? belge = sw.IActiveDoc2;
        if (belge is null || !SwYardim.MontajMi(belge))
        {
            Mesaj(sw, "SW Analiz yalnızca açık bir montajla çalışır.\nÖnce bir montaj (.SLDASM) açın.", swMessageBoxIcon_e.swMbWarning);
            return;
        }

        System.Windows.Forms.Cursor? eskiImlec = System.Windows.Forms.Cursor.Current;
        System.Windows.Forms.Cursor.Current = System.Windows.Forms.Cursors.WaitCursor;
        UserProgressBar? cubuk = null;
        Kalkan.Sessiz("ilerleme çubuğu", () =>
        {
            if (sw.GetUserProgressBar(out UserProgressBar c) && c is not null)
            {
                c.Start(0, 1000, "SW Analiz: montaj aktarılıyor");
                cubuk = c;
            }
        });

        PaketModeli model;
        string yazilan;
        try
        {
            var aktarici = new Aktarici(sw);
            model = aktarici.Aktar(belge, (i, n, metin) =>
            {
                UserProgressBar? c = cubuk;
                if (c is null)
                {
                    return;
                }

                Kalkan.Sessiz("ilerleme", () =>
                {
                    c.UpdateProgress(n > 0 ? Math.Min(1000, i * 1000 / n) : 0);
                    c.UpdateTitle("SW Analiz: " + metin);
                });
            });

            string ad = Metin.DosyaAdi(Path.GetFileNameWithoutExtension(model.MontajAdi));
            string hedef = Path.Combine(Path.Combine(Kalkan.VeriKlasoru, "Aktarimlar"), ad + ".swanaliz");
            yazilan = PaketYazici.Yaz(model, hedef);
            OzetYaz(model, yazilan);
        }
        finally
        {
            UserProgressBar? c = cubuk;
            if (c is not null)
            {
                Kalkan.Sessiz("ilerleme çubuğu", () => c.End());
            }

            System.Windows.Forms.Cursor.Current = eskiImlec;
        }

        UygulamaBaslatici.Sonuc sonuc = UygulamaBaslatici.Baslat(yazilan, out string ayrinti);
        string kayit = "Model aktarıldı:\n" + yazilan + "\n\n";
        switch (sonuc)
        {
            case UygulamaBaslatici.Sonuc.Basladi:
                break;
            case UygulamaBaslatici.Sonuc.KayitYok:
                Mesaj(sw, kayit
                          + "SW Analiz uygulaması bu bilgisayarda kurulu görünmüyor "
                          + "(kayıt defterinde uygulama klasörü yok).\n\n"
                          + "Uygulama klasöründeki KUR.bat dosyasını bir kez çalıştırın, "
                          + "sonra \"" + DugmeAdi + "\" düğmesine yeniden basın.",
                    swMessageBoxIcon_e.swMbWarning);
                break;
            case UygulamaBaslatici.Sonuc.BetikYok:
                Mesaj(sw, kayit
                          + "SW-ANALIZ.bat bulunamadı:\n" + ayrinti + "\n\n"
                          + "Uygulama klasörü taşınmış ya da silinmiş olabilir; KUR.bat'ı yeniden çalıştırın.",
                    swMessageBoxIcon_e.swMbWarning);
                break;
            default:
                Mesaj(sw, kayit + "Uygulama başlatılamadı:\n" + ayrinti, swMessageBoxIcon_e.swMbStop);
                break;
        }
    }

    private static void Mesaj(ISldWorks sw, string metin, swMessageBoxIcon_e simge)
    {
        Kalkan.Sessiz("ileti", () => sw.SendMsgToUser2(metin, (int)simge, (int)swMessageBoxBtn_e.swMbOk));   // swMbOk = 2
    }

    /// <summary>Son aktarimin ozeti: %LOCALAPPDATA%\SwAnaliz\son-aktarim.txt (sorun bildirmek icin).</summary>
    private static void OzetYaz(PaketModeli model, string yol)
    {
        Kalkan.Sessiz("özet", () =>
        {
            var sb = new StringBuilder();
            sb.AppendLine("SW Analiz eklentisi " + Surum + " - " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture));
            sb.AppendLine("Montaj : " + model.MontajYolu);
            sb.AppendLine("Paket  : " + yol);
            sb.AppendLine("Parça  : " + model.Parcalar.Count + "   İlişki: " + model.Iliskiler.Count + "   Uyarı: " + model.Uyarilar.Count);
            foreach (string u in model.Uyarilar)
            {
                sb.AppendLine(" - " + u);
            }

            File.WriteAllText(Path.Combine(Kalkan.VeriKlasoru, "son-aktarim.txt"), sb.ToString(), new UTF8Encoding(true));
        });
    }

    // ------------------------------------------------------------------ COM kaydi

    /// <summary>
    /// <c>regasm</c> kaydinda cagrilir. BU IKI KANCA KAYDEDILEN SINIFIN ICINDE
    /// OLMALI: regasm [ComRegisterFunction]'i yalniz kaydedilen tipin kendi
    /// uyelerinde arar; baska sinifta sessizce hic cagrilmaz.
    /// </summary>
    [ComRegisterFunction]
    private static void Kaydet(Type tur) => EklentiKaydi.Kaydet(tur);

    /// <summary><c>regasm /unregister</c> sirasinda cagrilir.</summary>
    [ComUnregisterFunction]
    private static void Sil(Type tur) => EklentiKaydi.Sil(tur);
}
