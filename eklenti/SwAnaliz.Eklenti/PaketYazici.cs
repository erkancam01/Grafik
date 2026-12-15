using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;

namespace SwAnaliz.Eklenti;

/// <summary>
/// .swanaliz paketini yazar: zip icinde model.json + meshes/*.stl.
/// Bicim docs/TASARIM.md §1 - alan adlari Python tarafiyla SOZLESMEDIR.
/// Saf; SOLIDWORKS bilmez.
/// </summary>
internal static class PaketYazici
{
    /// <summary>Paketi once gecici dosyaya yazar, sonra hedefin yerine koyar.</summary>
    /// <returns>Gercekte yazilan yol (hedef kilitliyse yanina yeni adla).</returns>
    internal static string Yaz(PaketModeli model, string hedef)
    {
        string klasor = Path.GetDirectoryName(hedef) ?? ".";
        Directory.CreateDirectory(klasor);
        string gecici = hedef + ".yaziliyor";

        using (var akis = new FileStream(gecici, FileMode.Create, FileAccess.Write, FileShare.None))
        using (var zip = new ZipArchive(akis, ZipArchiveMode.Create, leaveOpen: false))
        {
            var yazilan = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (ParcaKaydi p in model.Parcalar)
            {
                if (!yazilan.Add(p.Veri.AgYolu))
                {
                    continue;   // ayni parca + yapilandirma: tek STL
                }

                ZipArchiveEntry giris = zip.CreateEntry(p.Veri.AgYolu, CompressionLevel.Optimal);
                using (Stream s = giris.Open())
                {
                    StlYaz(s, p.Veri.Ucgenler, p.Dosya);
                }
            }

            ZipArchiveEntry json = zip.CreateEntry("model.json", CompressionLevel.Optimal);
            using (Stream s = json.Open())
            {
                byte[] baytlar = new UTF8Encoding(false).GetBytes(Json(model));
                s.Write(baytlar, 0, baytlar.Length);
            }
        }

        try
        {
            if (File.Exists(hedef))
            {
                File.Delete(hedef);
            }

            File.Move(gecici, hedef);
            return hedef;
        }
        catch (Exception hata) when (hata is IOException || hata is UnauthorizedAccessException)
        {
            // Hedef acik/kilitli (uygulama hala okuyor olabilir): yanina yeni adla.
            string yeni = Path.Combine(
                klasor,
                Path.GetFileNameWithoutExtension(hedef) + "_"
                + DateTime.Now.ToString("yyyyMMdd_HHmmss", CultureInfo.InvariantCulture)
                + Path.GetExtension(hedef));
            File.Move(gecici, yeni);
            return yeni;
        }
    }

    /// <summary>Ikili STL: 80 bayt baslik, ucgen sayisi, her ucgende normal + 3 kose + 2 bayt.</summary>
    internal static void StlYaz(Stream hedef, List<float> u, string ad)
    {
        int sayi = u.Count / 9;
        using (var w = new BinaryWriter(hedef, Encoding.ASCII, leaveOpen: true))
        {
            var baslik = new byte[80];
            byte[] metin = Encoding.ASCII.GetBytes("SwAnaliz " + Metin.GuvenliAd(ad) + " (m, parca-yerel)");
            Array.Copy(metin, baslik, Math.Min(metin.Length, 80));
            w.Write(baslik);
            w.Write((uint)sayi);
            for (int i = 0; i < sayi; i++)
            {
                int k = i * 9;
                double ax = u[k], ay = u[k + 1], az = u[k + 2];
                double bx = u[k + 3], by = u[k + 4], bz = u[k + 5];
                double cx = u[k + 6], cy = u[k + 7], cz = u[k + 8];
                double ux = bx - ax, uy = by - ay, uz = bz - az;
                double vx = cx - ax, vy = cy - ay, vz = cz - az;
                double nx = (uy * vz) - (uz * vy);
                double ny = (uz * vx) - (ux * vz);
                double nz = (ux * vy) - (uy * vx);
                double nu = Math.Sqrt((nx * nx) + (ny * ny) + (nz * nz));
                if (nu > 0)
                {
                    nx /= nu;
                    ny /= nu;
                    nz /= nu;
                }

                w.Write((float)nx);
                w.Write((float)ny);
                w.Write((float)nz);
                for (int j = 0; j < 9; j++)
                {
                    w.Write(u[k + j]);
                }

                w.Write((ushort)0);
            }
        }
    }

    /// <summary>model.json metni.</summary>
    internal static string Json(PaketModeli m)
    {
        var j = new JsonYazici();
        j.NesneBasla();
        j.Alan("format", "swanaliz");
        j.Ad("version").Tamsayi(1);

        j.Ad("source").NesneBasla();
        j.Alan("assembly", m.MontajAdi);
        j.Alan("path", m.MontajYolu);
        j.Alan("solidworks", m.SolidWorksSurumu);
        j.Alan("exported_at", DateTime.UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture));
        j.Alan("exporter", m.Aktarici);
        j.NesneBitir();

        j.Alan("units", "SI");
        j.Alan("up", new double[] { 0, 1, 0 });

        j.Ad("parts").DiziBasla();
        foreach (ParcaKaydi p in m.Parcalar)
        {
            ParcaYaz(j, p);
        }

        j.DiziBitir();

        j.Ad("mates").DiziBasla();
        foreach (IliskiKaydi r in m.Iliskiler)
        {
            IliskiYaz(j, r);
        }

        j.DiziBitir();

        j.Ad("warnings").DiziBasla();
        foreach (string u in m.Uyarilar)
        {
            j.Metin(u);
        }

        j.DiziBitir();
        j.NesneBitir();
        return j.ToString() + "\n";
    }

    private static void ParcaYaz(JsonYazici j, ParcaKaydi p)
    {
        ParcaVerisi v = p.Veri;
        j.NesneBasla();
        j.Alan("id", p.Id);
        j.Alan("name", p.Ad);
        j.Alan("file", p.Dosya);
        j.Alan("config", p.Yapilandirma);
        j.Alan("mesh", v.AgYolu);
        j.Alan("transform", p.Dunya.Satir16());
        j.Alan("fixed", p.Sabit);
        j.Alan("hidden", p.Gizli);
        j.Alan("mass", v.Kutle);
        j.Alan("com", v.KutleMerkezi);
        j.Alan("inertia", v.Atalet);

        j.Ad("material");
        if (v.Malzeme is null)
        {
            j.Bos();
        }
        else
        {
            j.NesneBasla();
            j.Alan("name", v.Malzeme.Ad);
            j.Alan("density", v.Malzeme.Yogunluk);
            j.Alan("E", v.Malzeme.E);
            j.Alan("nu", v.Malzeme.Nu);
            j.NesneBitir();
        }

        j.Alan("color", p.Renk);
        j.Alan("group", p.Grup);

        j.Ad("hints").NesneBasla();
        j.Ad("sweep_paths").DiziBasla();
        foreach (SupurmeYolu y in v.SupurmeYollari)
        {
            j.NesneBasla();
            j.Ad("points").DiziBasla();
            foreach (V3 n in y.Noktalar)
            {
                j.SayiDizisi(n.Dizi());
            }

            j.DiziBitir();
            j.Ad("profile");
            if (y.ProfilSekli == "circle")
            {
                j.NesneBasla().Alan("shape", "circle").Alan("diameter", y.Cap).NesneBitir();
            }
            else if (y.ProfilSekli == "rect")
            {
                j.NesneBasla().Alan("shape", "rect").Alan("width", y.Genislik).Alan("height", y.Yukseklik).NesneBitir();
            }
            else
            {
                j.Bos();
            }

            j.NesneBitir();
        }

        j.DiziBitir();

        j.Ad("helix");
        if (v.Helis is null)
        {
            j.Bos();
        }
        else
        {
            Helis h = v.Helis;
            j.NesneBasla();
            j.Alan("diameter", h.Cap);
            j.Alan("pitch", h.Adim);
            j.Alan("turns", h.Tur);
            j.Alan("axis_point", h.EksenNoktasi?.Dizi());
            j.Alan("axis_dir", h.EksenYonu?.Dizi());
            j.NesneBitir();
        }

        j.Alan("sheet_thickness", v.SacKalinligi);
        j.Alan("name_says_spring", p.AdYaySoyler);
        j.NesneBitir();

        j.NesneBitir();
    }

    private static void IliskiYaz(JsonYazici j, IliskiKaydi r)
    {
        j.NesneBasla();
        j.Alan("id", r.Id);
        j.Alan("name", r.Ad);
        j.Alan("type", r.Tur);
        j.Ad("swtype").Tamsayi(r.SwTur);
        j.Alan("suppressed", r.Bastirilmis);
        j.Alan("alignment", r.Hizalama);
        j.Alan("value", r.Deger);
        j.Alan("min", r.Min);
        j.Alan("max", r.Max);
        j.Alan("ratio", r.Oran);
        j.Ad("entities").DiziBasla();
        foreach (VarlikKaydi v in r.Varliklar)
        {
            j.NesneBasla();
            j.Alan("part", v.Parca);
            j.Alan("kind", v.Cins);
            j.Alan("point", v.Nokta.Dizi());
            j.Alan("dir", v.Yon?.Dizi());
            j.Alan("radius", v.Yaricap);
            j.Alan("radius2", v.Yaricap2);
            j.NesneBitir();
        }

        j.DiziBitir();
        j.NesneBitir();
    }
}
