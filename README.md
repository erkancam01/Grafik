# SW Analiz

SOLIDWORKS montajındaki mekanizmanın **gerçekten çalışıp çalışmadığını** görmek için ücretsiz
bir benzetim (simülasyon) aracı. Hareket Analizi'nin yapamadığını yapar: seçtiğin parçalar
**yay gibi davranır** (basılır, uzar, yana eğilir, komşu parçalara değer), dişliler birbirini
**dişleriyle** sürer, parçalar birbirine çarpar.

Amaç dayanım hesabı değil; mekanizmanın doğru çalıştığını görmek.

```
SOLIDWORKS ──(eklenti: "SW Analiz'e Gönder")──► .swanaliz paketi ──► SW Analiz penceresi
                                                                       (Project Chrono fizik motoru)
```

![Örnek mekanizma çalışırken: basma yayı seçili, boy / iç çap / kuvvet canlı](docs/ekran/calisiyor.jpg)

## Kurulum (Windows, bir kez)

1. Bu klasörü bilgisayara indir (ör. `C:\Araclar\SwAnaliz`).
2. **`KUR.bat`** dosyasına çift tıkla. Yönetici gerekmez.
   Ücretsiz Python (Miniforge) ve fizik motorunu (Project Chrono) kurar.
   İlk kurulum yaklaşık **2 GB indirir, 10-20 dakika** sürer. Masaüstüne "SW Analiz" kısayolu koyar.
3. SOLIDWORKS eklentisi için **`EKLENTI-KUR.bat`** → sağ tık → **Yönetici olarak çalıştır**.
   (Eklentisiz de çalışır: SW Analiz'i açıp **Örnek**'e bas.)

Kaldırmak için: `EKLENTI-KALDIR.bat` (yönetici) ve `%LOCALAPPDATA%\SwAnaliz` klasörünü sil.

## Kullanım

1. SOLIDWORKS'te montajı aç → menü çubuğunda **SW Analiz › SW Analiz'e Gönder** (ya da komut
   yöneticisindeki düğme). Montaj ve ilişkileri aktarılır, SW Analiz penceresi açılır.
2. Soldaki listede her parçanın **rolü** var. Program kendisi tahmin eder, sen değiştirirsin:

   | Rol | Ne olur |
   |---|---|
   | Hareketli | Rijit parça; ilişkiler ve temasla hareket eder |
   | Sabit | Yere kilitli |
   | Helezon yay | Basma/çekme yayı: tel boyunca esnek; basılır, uzar, yana eğilir, sarımları birbirine değer |
   | Tel / mandal yayı | Burulma yayı, şekilli tel |
   | Sac / yaprak yay | İnce şerit; eğilir |
   | Hesaba katma | Yok sayılır |

   Yay seçince tel çapı, ortalama çap, sarım sayısı, serbest boy ve **malzeme** görünür;
   yay sabiti (k) hesaplanır. Değiştirirsen model yeniden kurulur.
3. **Sürücü ekle:** Motor (dev/dk ya da N·m), Kuvvet (N) ya da **Elle çek** (parçayı fareyle tut, sürükle).
4. ▶ **Oynat**. Yayın anlık boyu, **iç çapı / dış çapı** ve kuvveti grafikte görünür.
5. **Hassasiyet** kaydırıcısı (0–100): 0 kaba ve hızlı, 100 Chrono'nun izin verdiği en ince ayar.
6. Hesap gerçek zamandan yavaştır; alttaki **zaman çubuğu** hesaplananı kaydeder, geri sarıp
   gerçek hızda izleyebilirsin.

| Grafik | Elle çek |
|---|---|
| ![Grafik](docs/ekran/grafik.jpg) | ![Elle çek](docs/ekran/elle-cek.jpg) |

### İlişkiler nasıl kullanılır

* İlişkiler (eş merkezli, çakışık, …) **mafsala** çevrilir (döner, kayar, …). Bir parça çiftini
  birden çok ilişki bağlıyorsa hepsi **tek, artıksız** mafsala birleştirilir.
* İlişkiyle bağlı parçalar **arasında temas hesaplanmaz** (pim delikte sıkışmasın).
  İlişkisiz parçalar (ör. dişli dişleri) **gerçek temasla** çalışır.
* Dişli / kremayer ilişkileri kısıta çevrilmez: dişler temasla kavrar. Parçada diş yoksa hareket aktarılmaz.
* Yay uçları, ilişkili olduğu (yoksa değdiği) parçaya kaynaklanır; yay panelinden değiştirilebilir.

## Bilinen sınırlar (dürüst durum)

* **Eklenti gerçek SOLIDWORKS'te henüz denenmedi.** Derlenir ve paket biçimi test edilir; ama
  SOLIDWORKS API'sinin bazı davranışları (bileşen dönüşümü, ilişki varlıklarının koordinatı,
  süpürme/helis okuma) varsayımdır. İlk denemede `%LOCALAPPDATA%\SwAnaliz\swanaliz.log` ve
  `EKLENTI-KURULUM-LOG.txt` bakılacak ilk yerlerdir.
* **Hız:** örnek mekanizma (2 yay, ~100 tel parçası, ~8 000 temas üçgeni) gerçek zamanın yaklaşık
  1/25 (hassasiyet 0) ile 1/40 (hassasiyet 50) arası hızda hesaplanır (bulut sunucusunda ölçüldü;
  güçlü bir masaüstünde daha hızlı olabilir). Çok büyük ağlar çarpışma için otomatik seyreltilir
  (görüntü değişmez).
* **Hafif parçalar ağırlaştırılır:** Chrono'nun bu sürümünde temas kuvveti açık (explicit) çözülüyor.
  Birkaç gramlık parçalar (yay teli, küçük kol, biyel) sert temas arasında savrulup modeli
  patlatabildiği için en az bir kütleyle hesaplanır (hassasiyete ve model boyuna göre; 10 cm'lik
  modelde ~55–110 g). Yay teli de ağırlaştırılır (örnekte 0,3–0,9 g'lık yaylar ~30–65 g).
  Fazla ağırlık yerçekimiyle dengelenir: duruş ve kuvvetler doğru, ama hızlı hareketlerde
  eylemsizlik gerçektekinden büyüktür (yay geri sıçraması ve titreşimi daha yavaştır).
* **Elle çekme** bir "el" gibidir: fareyi sınırlı hızla izler, kuvveti temasın taşıyabileceğiyle
  sınırlıdır (10 cm'lik modelde kabada ~33 N, hassasiyet arttıkça artar, üstü ~66 N). Çok sert bir
  yaya karşı çekerken parça fareye tam yetişmeyebilir.
* Helezon yay sertliği teoriye ~%5 yakın (kapalı uçlarda ölü sarımlar plakaya kaynaklı sayılır).

## Klasörler

| Klasör | İçerik |
|---|---|
| `eklenti/` | SOLIDWORKS 2022 eklentisi (C#, .NET Framework 4.8) — montajı `.swanaliz` paketine aktarır |
| `uygulama/swanaliz/` | Çekirdek (Python): paket okuma, ilişki → mafsal, yay geometrisi, Chrono fiziği, sunucu |
| `uygulama/web/` | Arayüz (three.js, internetsiz çalışır) |
| `docs/TASARIM.md` | Paket biçimi, roller, arayüz–çekirdek protokolü |
| `testler/` | Otomatik testler |

## Geliştirici notları

```bat
SW-ANALIZ-KONSOL.bat --ornek
```

Linux'ta (conda ortamıyla):

```bash
PYTHONPATH=uygulama python -m swanaliz --ornek --tarayici
```

```bash
PYTHONPATH=uygulama python -m pytest testler -q
```

Arayüz uçtan uca (Playwright; ilki sahte sunucuyla, ikincisi gerçek fizikle):

```bash
node testler/e2e/arayuz.test.mjs
```

```bash
PYTHONPATH=uygulama python -m swanaliz --ornek --sunucu --port 8771
```

```bash
node testler/e2e/gercek_sunucu.test.mjs --port 8771
```

Elle çekme zorlama testi (her hareketli parçayı sallar, uzağa çeker, titretir; geri dönüş ve
durmaları sayar). Yeni bir montajın sağlamlığını görmek için:

```bash
PYTHONPATH=uygulama python -m swanaliz.zorla montaj.swanaliz --hassasiyet 0,44,100
```

Günlük dosyası: `%LOCALAPPDATA%\SwAnaliz\swanaliz.log`.
