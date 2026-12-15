# SW Analiz — SOLIDWORKS eklentisi

SOLIDWORKS'te açık montajı tek tıkla SW Analiz fizik uygulamasına gönderir.

Montaj açıkken **SW Analiz** sekmesinde **SW Analiz'e Gönder** düğmesi vardır. Aynı komut menü
çubuğundaki **SW Analiz** menüsünde de bulunur. Düğme yalnızca etkin belge bir montajsa açılır.
Basınca şunlar olur:

1. Montaj `%LOCALAPPDATA%\SwAnaliz\Aktarimlar\<MontajAdı>.swanaliz` dosyasına aktarılır. Eski
   dosyanın üzerine yazılır; o dosya açık ya da kilitliyse paket yanına tarihli bir adla kaydedilir.
   Aktarım sürerken bekleme imleci ve SOLIDWORKS'ün ilerleme çubuğu görünür.
2. Uygulama, `KUR.bat` dosyasının kayıt defterine yazdığı klasörden açılır:
   `HKCU\Software\SwAnaliz\KlasorYolu` altındaki `SW-ANALIZ.bat "<paket>"`.
   Uygulama kurulu değilse eklenti bunu söyler, paketin nereye kaydedildiğini de gösterir.

## Kurulum

Gerekenler:

- Windows 10/11, 64 bit
- SOLIDWORKS 2022. 2020 ve sonrası da çalışmalıdır ama yalnızca 2022 hedeflendi.
- .NET SDK 8 veya üstü (ücretsiz: <https://dotnet.microsoft.com/download>). Bunun yerine Visual
  Studio 2022 de olur.

.NET Framework 4.8 Windows'ta hazır gelir. İlk derlemede internet gerekebilir, çünkü makinede
.NET 4.8 geliştirme paketi yoksa NuGet'ten referans paketi iner.

Adımlar:

1. **SOLIDWORKS'ü kapatın.**
2. Ana klasördeki `EKLENTI-KUR.bat` dosyasına **sağ tıklayın → Yönetici olarak çalıştır**.
3. Betik sırayla şunları yapar:
   - SOLIDWORKS klasörünü kayıt defterinden bulur. Bulamazsa klasörü size seçtirir.
   - Eklentiyi sıfırdan derler.
   - Eklentiyi kaydeder (64 bit `regasm /codebase`).
   - SOLIDWORKS'ü açmadan eklentiyi sınar.

   Sonunda **EKLENTI HAZIR** yazmalıdır. Her şey `EKLENTI-KURULUM-LOG.txt` dosyasına da yazılır.
4. Fizik uygulaması için `KUR.bat` ayrıca bir kez çalıştırılmalıdır. Uygulama kurulu değilse
   eklenti paketi yine kaydeder, yalnızca uygulamayı açamaz.

Eklenti SOLIDWORKS her açıldığında kendiliğinden yüklenir. Sekme görünmezse **Araçlar → Eklentiler**
penceresinde **SW Analiz** satırındaki iki kutuyu işaretleyin.

**Dikkat:** Kayıt, DLL'i bulunduğu yerden gösterir. Klasörü taşırsanız ya da adını değiştirirseniz
`EKLENTI-KUR.bat` dosyasını yeniden çalıştırın.

Kurulumu yapan yönetici hesabı SOLIDWORKS'ü kullanan hesaptan farklıysa, kendiliğinden açılma
ayarı yöneticinin profiline yazılır. O durumda eklentiyi bir kez Araçlar → Eklentiler'den açın.

## Kaldırma

1. SOLIDWORKS'ü kapatın.
2. `EKLENTI-KALDIR.bat` dosyasını **yönetici olarak** çalıştırın.

Betik, eklenti nereden kurulmuş olursa olsun kaydını ve SOLIDWORKS anahtarlarını siler. Dosyalara
ve `%LOCALAPPDATA%\SwAnaliz` klasörüne dokunmaz.

## Ne aktarılır

Biçimin tamamı `docs/TASARIM.md` §1'de anlatılır. Paket, içinde `model.json` ile `meshes/*.stl`
bulunan bir zip dosyasıdır. Birimler SI'dır (m, kg, rad).

- **Parçalar:** Alt montajlar açılır ve tüm parçalar tek listede toplanır. Bastırılmış, zarf
  (envelope) ve katı gövdesi olmayan bileşenler atlanır. Her parça için şunlar yazılır:
  - konum: 4×4 dönüşüm, parçanın yerel ekseninden dünyaya
  - sabit/gizli durumu
  - kütle, kütle merkezi ve atalet (SOLIDWORKS'ten; okunamazsa `null`)
  - malzeme: ad, yoğunluk, E, ν
  - renk
- **Ağlar:** Her parça dosyası ve yapılandırması için tek bir ikili STL yazılır. Ağ parçanın kendi
  ekseninde ve metre cinsindendir.
- **Gruplar:** Rijit alt montajın parçaları aynı `group` kimliğini alır ve tek cisim gibi hareket
  eder. Esnek alt montajların parçaları serbesttir; kendi iç ilişkileri de aktarılır.
- **İpuçları:**
  - adında "yay" ya da "spring" geçen parçalar
  - süpürme yolu: sıralı nokta dizisi, aralık en çok 0,2 mm; profil çapı ya da en/boy
  - helis: çap, hatve, tur sayısı, eksen
  - sac kalınlığı
- **İlişkiler:** Üst montajın ve esnek alt montajların ilişkileri aktarılır. Her ilişki için
  şunlar yazılır:
  - tür ve SOLIDWORKS'teki sayısal tür kodu
  - bastırılmış mı
  - hizalama
  - değer, sınırlar (min/maks) ve oran
  - geometrik varlıklar: dünya koordinatında nokta, yön ve yarıçap. Montajın kendi düzlemleri
    ve orijini zemin sayılır (`part: null`).
- **Uyarılar:** Okunamayan her şey aktarımı durdurmaz, `warnings` listesine yazılır.

Son aktarımın özeti `%LOCALAPPDATA%\SwAnaliz\son-aktarim.txt` dosyasındadır. Eklenti hataları
`%LOCALAPPDATA%\SwAnaliz\eklenti-hata.log` dosyasına yazılır. Eklenti hiçbir hatayı SOLIDWORKS'e
taşımaz.

## Geliştirici notları

- `SwAnaliz.Eklenti/` C# projesidir: .NET Framework 4.8, x64. Çalışma anında hiçbir NuGet paketi
  kullanmaz, çünkü SOLIDWORKS'ün AppDomain'i paylaşılıyor. SOLIDWORKS arayüz türleri DLL'e gömülür
  (`EmbedInteropTypes`). Bu yüzden çıktı yalnızca `SwAnaliz.Eklenti.dll` dosyasıdır.
- COM kimliği `{69D014D5-D678-4821-80D0-28579A56B2BB}` değiştirilmemelidir.
- `araclar/SolidWorksBul.ps1` SOLIDWORKS klasörünü bulur. Nereye baktığını görmek için:
  `powershell -File eklenti\araclar\SolidWorksBul.ps1 -Rapor`.
- `araclar/EklentiSina.ps1` kurulumdan sonra eklentiyi SOLIDWORKS'ü açmadan sınar.
- `dogrulama/dogrula.sh` Linux'ta, SOLIDWORKS olmadan doğrulama yapar. Bunun için .NET 8 SDK
  yeterlidir. Betik şu adımları çalıştırır:
  1. Tüm kaynakları gerçek SOLIDWORKS arayüz DLL'lerine karşı derler. Bu DLL'lerin yolu `SWREF`
     ile verilir; verilmezse bu adım atlanır.
  2. Projeyi `dotnet build` ile derler.
  3. Biçim, matematik ve paket yazımını analitik sonuçlarla sınar.
  4. Örnek paketi `TASARIM.md` §1'e göre denetler ve uygulamanın kendi okuyucusuyla açar.

  Gerçek bir aktarımı denetlemek için: `python3 eklenti/dogrulama/dogrula.py <paket.swanaliz>`.
- SOLIDWORKS API'sinin çalışma anındaki davranışı bu doğrulamada sınanamaz. Bu davranış gerçek bir
  montajla elle denenmelidir.
