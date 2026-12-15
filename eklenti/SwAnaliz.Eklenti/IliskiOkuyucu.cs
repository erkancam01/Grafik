using System;
using System.Collections.Generic;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace SwAnaliz.Eklenti;

/// <summary>Bir bilesen adinin pakette neye karsilik geldigi.</summary>
internal sealed class VarlikCozumu
{
    /// <summary>Parca kimligi; null = zemin.</summary>
    internal string? Parca;

    /// <summary>Bilesenin DUNYA (ust montaj) donusumu.</summary>
    internal Donusum Dunya = Donusum.Birim;
}

/// <summary>Iliskilerin okunacagi belge: ust montaj ya da esnek bir alt montaj ornegi.</summary>
internal sealed class IliskiBaglami
{
    internal IModelDoc2 Belge = null!;

    /// <summary>Ust montajda ""; alt montajda "AltMontaj-1/".</summary>
    internal string Onek = "";

    /// <summary>Alt montajin kullanilan yapilandirmasi (ust montajda null = etkin).</summary>
    internal string? Yapilandirma;

    /// <summary>Alt montajin dunya donusumu; ust montajda null.</summary>
    internal Donusum? AltDunya;

    /// <summary>Alt montajin kendi referanslarina (orijin, ana duzlemler) yapilan iliskinin karsiligi.</summary>
    internal VarlikCozumu? KendiCozumu;

    internal bool Ust => AltDunya is null;
}

/// <summary>
/// MONTAJ ILISKILERI (mates) -> <see cref="IliskiKaydi"/>.
/// </summary>
/// <remarks>
/// Iliskiler belgenin "MateGroup" ozelliginin altindan (klasorler dahil)
/// okunur. Esnek alt montajlarin iliskileri ALT MONTAJ BELGESINDEN okunur:
/// orada bilesen adlari alt montaja goredir ("Pim-1"), pakette
/// "AltMontaj-1/Pim-1" olarak aranir.
///
/// VARLIK KOORDINATLARI - IMateEntity2.EntityParams:
///   [0..2] nokta, [3..5] yon, [6] yaricap, [7] ikinci yaricap.
/// Bu degerler ILISKININ AIT OLDUGU MONTAJ BELGESININ uzayindadir
/// (inanilan; belgelerde acik degil). Bu yuzden:
///   * Ust montaj iliskisinde: dunya = deger (donusum yok).
///   * Alt montaj iliskisinde: varligin bileseni biliniyorsa
///       dunya = W_bilesen(ust montajda) * T_bilesen(alt montaj belgesinde)^-1 * deger
///     yani deger once bilesenin KENDI uzayina indirilir, sonra bilesenin
///     ust montajdaki gercek konumuna tasinir. Esnek alt montaj ust montajda
///     kendi belgesinden FARKLI bir konumda cozulmus olsa bile sonuc dogru
///     cikar. Bilesen yoksa (alt montajin kendi duzlemi):
///       dunya = W_altmontaj * deger.
/// Ayni iliski iki kez gelirse (klasor + sira) bir kez yazilir.
/// </remarks>
internal sealed class IliskiOkuyucu
{
    private readonly IMathUtility? _mu;
    private readonly Func<string, VarlikCozumu?> _coz;
    private readonly List<string> _uyarilar;
    private readonly HashSet<string> _gorulen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

    internal IliskiOkuyucu(IMathUtility? mu, Func<string, VarlikCozumu?> coz, List<string> uyarilar)
    {
        _mu = mu;
        _coz = coz;
        _uyarilar = uyarilar;
    }

    internal void Oku(IliskiBaglami b, List<IliskiKaydi> cikti)
    {
        foreach (IFeature ozellik in SwYardim.Ozellikler(b.Belge))
        {
            if (SwYardim.TurAdi(ozellik) != "MateGroup")
            {
                continue;
            }

            foreach (IFeature alt in SwYardim.AltOzellikler(ozellik))
            {
                Isle(b, alt, cikti, 0);
            }
        }
    }

    private void Isle(IliskiBaglami b, IFeature ozellik, List<IliskiKaydi> cikti, int derinlik)
    {
        string ad = "?";
        try
        {
            ad = ozellik.Name ?? "?";
            object ozelHam = ozellik.GetSpecificFeature2();
            if (ozelHam is IMate2 iliski)
            {
                if (!_gorulen.Add(b.Onek + ad))
                {
                    return;
                }

                IliskiKaydi? k = IliskiOku(b, ozellik, iliski, ad);
                if (k is not null)
                {
                    cikti.Add(k);
                }

                return;
            }

            // Iliski klasoru: icindekiler.
            if (ozelHam is IFeatureFolder klasor && derinlik < 8)
            {
                object icHam = klasor.GetFeatures();
                foreach (IFeature ic in SwYardim.Liste<IFeature>(icHam))
                {
                    Isle(b, ic, cikti, derinlik + 1);
                }
            }
        }
#pragma warning disable CA1031 // tek iliski butun aktarimi dusurmez
        catch (Exception hata)
#pragma warning restore CA1031
        {
            _uyarilar.Add("İlişki '" + b.Onek + ad + "' okunamadı: " + hata.Message);
        }
    }

    private IliskiKaydi? IliskiOku(IliskiBaglami b, IFeature ozellik, IMate2 iliski, string ad)
    {
        int swTur = iliski.Type;
        var k = new IliskiKaydi
        {
            Ad = b.Onek + ad,
            SwTur = swTur,
            Tur = TurAdi(swTur),
            Bastirilmis = SwYardim.Bastirilmis(ozellik, b.Yapilandirma),
        };

        try
        {
            k.Hizalama = HizalamaAdi(iliski.Alignment);
        }
#pragma warning disable CA1031 // bazi iliski turlerinde hizalama yok
        catch (Exception)
#pragma warning restore CA1031
        {
            k.Hizalama = null;
        }

        Kalkan.Sessiz("ilişki değeri " + ad, () => DegerleriOku(ozellik, iliski, k));

        int sayi = iliski.GetMateEntityCount();
        for (int i = 0; i < sayi; i++)
        {
            MateEntity2? varlik = iliski.MateEntity(i);
            if (varlik is null)
            {
                continue;
            }

            VarlikKaydi? v = VarlikOku(b, varlik, out string? sorun);
            if (v is null)
            {
                _uyarilar.Add("İlişki '" + k.Ad + "' atlandı: " + (sorun ?? "varlık okunamadı") + ".");
                return null;
            }

            k.Varliklar.Add(v);
        }

        return k;
    }

    private VarlikKaydi? VarlikOku(IliskiBaglami b, IMateEntity2 varlik, out string? sorun)
    {
        sorun = null;
        int tip = varlik.ReferenceType2;
        string cins = CinsAdi(tip);

        object paramHam = varlik.EntityParams;
        double[]? p = SwYardim.Sayilar(paramHam);

        // Varligin bileseni ve paketteki karsiligi.
        Component2? bilesen = varlik.ReferenceComponent;
        VarlikCozumu? cozum;
        Donusum? yerelden = null;   // deger uzayindan dunyaya
        if (bilesen is null)
        {
            cozum = b.Ust ? new VarlikCozumu { Parca = null } : b.KendiCozumu;
            if (cozum is null)
            {
                sorun = "alt montajın kendi referansı pakette bir cisme karşılık gelmiyor";
                return null;
            }

            yerelden = b.AltDunya;   // ust montajda null = donusum yok
        }
        else
        {
            string tamAd = b.Onek + (bilesen.Name2 ?? "");
            cozum = _coz(tamAd);
            if (cozum is null)
            {
                sorun = "'" + tamAd + "' bileşeni pakette yok (bastırılmış, zarf ya da gövdesiz)";
                return null;
            }

            if (!b.Ust)
            {
                Donusum yerel = SwYardim.Donusum(_mu, bilesen.Transform2);
                yerelden = cozum.Dunya.Carp(yerel.Ters());
            }
        }

        var v = new VarlikKaydi { Parca = cozum.Parca, Cins = cins };
        if (p is not null && p.Length >= 3)
        {
            var nokta = new V3(p[0], p[1], p[2]);
            V3? yon = p.Length >= 6 ? new V3(p[3], p[4], p[5]) : (V3?)null;
            if (yerelden is not null)
            {
                nokta = yerelden.Nokta(nokta);
                yon = yon is null ? null : yerelden.Yon(yon.Value);
            }

            v.Nokta = nokta;
            v.Yon = cins == "point" || cins == "sphere" ? null : yon?.Birim();
            bool yaricapli = cins == "cylinder" || cins == "sphere" || cins == "circle" || cins == "cone";
            if (yaricapli && p.Length >= 7)
            {
                v.Yaricap = p[6];
            }

            if (cins == "cone" && p.Length >= 8)
            {
                v.Yaricap2 = p[7];
            }
        }
        else
        {
            // Deger yok (or. kilit iliskisinde bilesenin kendisi): bilesenin orijini.
            v.Cins = "other";
            v.Nokta = bilesen is null ? (b.AltDunya?.Oteleme ?? V3.Sifir) : cozum.Dunya.Oteleme;
        }

        return v;
    }

    /// <summary>Deger, sinir ve oran - iliski turune ozgu tanim verisinden.</summary>
    private static void DegerleriOku(IFeature ozellik, IMate2 iliski, IliskiKaydi k)
    {
        object tanim = ozellik.GetDefinition();
        switch (k.SwTur)
        {
            case (int)swMateType_e.swMateDISTANCE:   // 5
                if (tanim is IDistanceMateFeatureData mesafe)
                {
                    k.Deger = mesafe.Distance;
                    if (mesafe.IsAdvancedMate && mesafe.MaximumDistance > mesafe.MinimumDistance)
                    {
                        k.Min = mesafe.MinimumDistance;
                        k.Max = mesafe.MaximumDistance;
                    }
                }
                else
                {
                    k.Deger = OlcuDegeri(iliski);
                    SinirYedek(iliski, k);
                }

                break;

            case (int)swMateType_e.swMateANGLE:   // 6
                if (tanim is IAngleMateFeatureData aci)
                {
                    k.Deger = aci.Angle;
                    if (aci.IsAdvancedMate && aci.MaximumAngle > aci.MinimumAngle)
                    {
                        k.Min = aci.MinimumAngle;
                        k.Max = aci.MaximumAngle;
                    }
                }
                else
                {
                    k.Deger = OlcuDegeri(iliski);
                    SinirYedek(iliski, k);
                }

                break;

            // ORAN GELENEGI (TASARIM.md'de "ratio"): disli ve dogrusal baglayicida
            // pay/payda; kremayer ve vidada DEVIR BASINA ILERLEME (m/dev). "Ters"
            // isaretliyse oran negatif yazilir.
            case (int)swMateType_e.swMateGEAR:   // 10
                if (tanim is IGearMateFeatureData disli && disli.GearRatioDenominator != 0)
                {
                    k.Oran = Isaret(disli.Reverse) * disli.GearRatioNumerator / disli.GearRatioDenominator;
                }

                break;

            case (int)swMateType_e.swMateRACKPINION:   // 13
                if (tanim is IRackPinionMateFeatureData kremayer)
                {
                    double deger = kremayer.DiameterVal;
                    double ilerleme = kremayer.DiameterType == (int)swRackPinionMateDistanceOptions_e.swPinionPitchDiameter   // 0
                        ? Math.PI * deger
                        : deger;   // swRackTravelPerRevolution = 1
                    k.Oran = Isaret(kremayer.Reverse) * ilerleme;
                }

                break;

            case (int)swMateType_e.swMateSCREW:   // 17
                if (tanim is IScrewMateFeatureData vida)
                {
                    double deger = vida.RevolutionVal;
                    double? adim = vida.RevolutionType == (int)swScrewMateDistanceOptions_e.swRevolutionsPerUnitLength   // 0
                        ? (deger != 0 ? 1.0 / deger : (double?)null)
                        : deger;   // swDistancePerRevolution = 1
                    k.Oran = adim is null ? null : Isaret(vida.Reverse) * adim;
                }

                break;

            case (int)swMateType_e.swMateLINEARCOUPLER:   // 18
                if (tanim is ILinearCouplerMateFeatureData bag && bag.CouplerRatioDenominator != 0)
                {
                    k.Oran = Isaret(bag.Reverse) * bag.CouplerRatioNumerator / bag.CouplerRatioDenominator;
                }

                break;
        }
    }

    private static double Isaret(bool ters) => ters ? -1 : 1;

    private static double? OlcuDegeri(IMate2 iliski)
    {
        DisplayDimension? olcu = iliski.DisplayDimension;
        Dimension? d = olcu?.GetDimension2(0);
        return d?.SystemValue;
    }

    private static void SinirYedek(IMate2 iliski, IliskiKaydi k)
    {
        double en = iliski.MinimumVariation, ust = iliski.MaximumVariation;
        if (ust > en && (en != 0 || ust != 0))
        {
            k.Min = en;
            k.Max = ust;
        }
    }

    /// <summary>swMateType_e -> TASARIM.md'deki tur adi.</summary>
    internal static string TurAdi(int swTur)
    {
        switch (swTur)
        {
            case (int)swMateType_e.swMateCOINCIDENT: return "coincident";         // 0
            case (int)swMateType_e.swMateCONCENTRIC: return "concentric";         // 1
            case (int)swMateType_e.swMatePERPENDICULAR: return "perpendicular";   // 2
            case (int)swMateType_e.swMatePARALLEL: return "parallel";             // 3
            case (int)swMateType_e.swMateTANGENT: return "tangent";               // 4
            case (int)swMateType_e.swMateDISTANCE: return "distance";             // 5
            case (int)swMateType_e.swMateANGLE: return "angle";                   // 6
            case (int)swMateType_e.swMateSYMMETRIC: return "symmetric";           // 8
            case (int)swMateType_e.swMateCAMFOLLOWER: return "cam";               // 9
            case (int)swMateType_e.swMateGEAR: return "gear";                     // 10
            case (int)swMateType_e.swMateWIDTH: return "width";                   // 11
            case (int)swMateType_e.swMateRACKPINION: return "rack_pinion";        // 13
            case (int)swMateType_e.swMatePATH: return "path";                     // 15
            case (int)swMateType_e.swMateLOCK: return "lock";                     // 16
            case (int)swMateType_e.swMateSCREW: return "screw";                   // 17
            case (int)swMateType_e.swMateLINEARCOUPLER: return "linear_coupler";  // 18
            case (int)swMateType_e.swMateUNIVERSALJOINT: return "universal";      // 19
            case (int)swMateType_e.swMateSLOT: return "slot";                     // 21
            case (int)swMateType_e.swMateHINGE: return "hinge";                   // 22
            case (int)swMateType_e.swMatePROFILECENTER: return "profile_center";  // 24

            // UNKNOWN 7, LOCKTOSKETCH 12, MAXMATES 14, COORDINATE 20, SLIDER 23, MAGNETIC 25
            default: return "unknown";
        }
    }

    /// <summary>swMateAlign_e -> "aligned" | "anti_aligned" | "closest".</summary>
    internal static string? HizalamaAdi(int hizalama)
    {
        switch (hizalama)
        {
            case (int)swMateAlign_e.swMateAlignALIGNED: return "aligned";            // 0
            case (int)swMateAlign_e.swMateAlignANTI_ALIGNED: return "anti_aligned";  // 1
            case (int)swMateAlign_e.swMateAlignCLOSEST: return "closest";            // 2
            default: return null;
        }
    }

    /// <summary>swMateEntity2ReferenceType_e -> varlik cinsi.</summary>
    internal static string CinsAdi(int tip)
    {
        switch (tip)
        {
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Point: return "point";        // 0
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Line: return "line";          // 1
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Circle: return "circle";      // 2
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Plane: return "plane";        // 3
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Cylinder: return "cylinder";  // 4
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Sphere: return "sphere";      // 5
            case (int)swMateEntity2ReferenceType_e.swMateEntity2ReferenceType_Cone: return "cone";          // 7

            // Set 6, SweptSurface 8, MultipleSurface 9, GenSurface 10, Ellipse 11, GeneralCurve 12, UNKNOWN 13
            default: return "other";
        }
    }
}
