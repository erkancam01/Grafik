# SW Analiz — Claude için çalışma notları

Bu dosya, işi devralan Claude oturumu içindir. Önce bunu, sonra `README.md`, `eklenti/README.md`
ve `docs/TASARIM.md` dosyalarını okuyun.

## Kullanıcı

- Türkçe yazar. Cevaplar **kısa ve doğrudan** olmalı; gerekmedikçe uzun gerekçe yazmayın.
- Komutları kopyala-yapıştır hazır verin.
- Makine mühendisliği bakış açısıyla düşünür: mekanizmanın gerçekte çalışıp çalışmadığını görmek ister.
  Yay, sac ve mandal gibi esnek parçalar onun için önemli.
- "Küçük hatalara takılıp kalmayalım, zamanla çözülür" dedi: önce görünür ve büyük sorunları çözün.
- Ne çalışıyor, ne çalışmıyor, açıkça söyleyin. Ölçmediğiniz bir şeye "düzeldi" demeyin.

## Proje

Ücretsiz bir mekanizma analiz aracı. İki parçası var:

1. **`eklenti/`** — SOLIDWORKS 2022 eklentisi (C#, .NET Framework 4.8). Açık montajı parçaları,
   kütleleri, malzemeleri, ağları (STL) ve eşleşmeleriyle birlikte bir `.swanaliz` paketine (zip)
   yazar, sonra uygulamayı açar.
   - Kurulum: `EKLENTI-KUR.bat` (yönetici olarak çalıştırılır).
   - Kayıt: DLL'i bulunduğu yerden gösterir; klasör taşınırsa yeniden kurulmalı.
   - SOLIDWORKS'te **yalnız montaj açıkken** "SW Analiz" sekmesi görünür.
2. **`uygulama/swanaliz/`** — Python + Project Chrono (pychrono 9.0.1, `ChSystemSMC`, Hertz temas)
   fizik uygulaması. Arayüz tarayıcı tabanlıdır (aiohttp sunucusu + pywebview penceresi).

### Dosya haritası

| Dosya | Ne yapar |
| --- | --- |
| `uygulama/swanaliz/fizik.py` | Çekirdek: gövdeler, yaylar, temas, sürücüler, elle çekme, adımlama, geri dönüş |
| `uygulama/swanaliz/eslesme.py` | SOLIDWORKS eşleşmeleri → Chrono mafsalları (döngü gevşetme, SD sayımı) |
| `uygulama/swanaliz/yay.py` | Yay tanıma (helezon, tel/mandal, yaprak) ve yay geometrisi |
| `uygulama/swanaliz/hassasiyet.py` | 0–100 hassasiyet → dt, temas E, parça boyu, sönüm |
| `uygulama/swanaliz/sunucu.py` | Web sunucusu ve arayüzle mesajlaşma |
| `uygulama/swanaliz/ornek.py` | Yerleşik örnek mekanizma (dişliler, krank-biyel-sürgü, basma yayı, mandal yayı, kol, dayama) |
| `uygulama/swanaliz/zorla.py` | Elle çekme zorlama testi: `python -m swanaliz.zorla PAKET\|ornek` |
| `uygulama/swanaliz/__init__.py` | Kullanılmayan pychrono alt modüllerini boş modülle değiştirir, Windows'ta PATH düzeltir |
| `testler/` | pytest testleri (80 adet) ve `e2e/` (gerçek sunucuya Playwright testi) |

## Windows'ta çalıştırma ve test

`KUR.bat`, Miniforge'u `%LOCALAPPDATA%\SwAnaliz\miniforge` klasörüne, `swanaliz` ortamını da
`envs\swanaliz` klasörüne kurar. Bu ortamda pychrono'nun `9.0.1 ..._406` yapısı var. Klasör yolu ve
Python yolu `HKCU\Software\SwAnaliz` altına yazılır (`KlasorYolu`, `PythonYolu`).

Konsoldan çalıştırmak için (cmd):

```bat
set "ENVD=%LOCALAPPDATA%\SwAnaliz\miniforge\envs\swanaliz"
set "PATH=%ENVD%;%ENVD%\Library\mingw-w64\bin;%ENVD%\Library\usr\bin;%ENVD%\Library\bin;%ENVD%\Scripts;%PATH%"
set "PYTHONPATH=%CD%\uygulama"
python -m swanaliz --ornek
```

Testler (ilk sefer `python -m pip install pytest`):

```bat
python -m pytest testler -q
python -m swanaliz.zorla ornek --hassasiyet 0,44 --paralel 3
```

- Günlük dosyası: `%LOCALAPPDATA%\SwAnaliz\swanaliz.log`.
- Eklentinin aktardığı paketler: `%LOCALAPPDATA%\SwAnaliz\Aktarimlar\`.
- Konsol penceresiyle açmak için `SW-ANALIZ-KONSOL.bat` kullanılır; hata ayıklarken işe yarar.

## Fizik kararları (değiştirmeden önce okuyun)

Hepsi ölçülerek kondu. Sabitlerin yanında, `fizik.py` içinde gerekçesi yazıyor.

- **SMC teması bu Chrono'da açık (explicit) çözülüyor.** `SetContactStiff` ölçümde etkisizdi.
  Kararlılık için kütle şu koşulu sağlamalı: m ≥ N·k_temas·dt². Bu yüzden iki kütle tabanı var;
  fazla ağırlık yerçekimiyle dengelenir, duruş ve kuvvetler değişmez:
  - Rijit gövde: `GOVDE_TEMAS_SAYISI = 300`. 10 cm'lik modelde ~55–110 g. 100 iken Kol'u
    Dayama'ya vurunca geri dönüş oluyordu.
  - Yay teli parçası: `YAY_KUTLE_KATSAYI = 6`. 1 iken tel çekilince sık sık geri dönüş oluyordu.
- **Elle çekme bir "el"dir** (`surukle_basla`, `_surukle_uygula`): fareyi sınırlı hızla izleyen
  bir yay-sönümleyici.
  - Kuvvet sınırı `_surukle_kuvvet_siniri`: kabada ~33 N, üstü ~66 N. Eskiden ~380 N'du ve model
    patlıyordu.
  - Tel tutulunca kuvvet ayrıca telin Hertz kapasitesiyle sınırlı.
  - Geri dönüşte el parçanın üstüne konur, kuvvet yarıya iner.
  - Fare bırakılınca kuvvet `SURUKLE_BIRAKMA = 0,05 s` içinde sıfırlanır. Bir anda kalkınca
    Dayama'ya bastırılan Kol 145° fırlıyordu.
- **Sekme katsayısı:** rijit temasta 0,5, yay telinde 0,1. Rijitte 0,1 iken düz yüz-yüz temasında
  (çok temas noktası) açık sönüm aşırı geliyor, Kol neredeyse çarptığı hızla geri sekiyordu.
- **Sabit parçalar:** mafsallar için tek bir zemin gövdesi var, ama her sabit parça **ayrı çarpışma
  gövdesi** alır. Mafsal teması yalnız mafsalın eşleşmelerinde geçen parçalar arasında kapatılır
  (`_etiketler`). Önceden Taban'a mafsallı Kol, Dayama'nın içinden geçiyordu.
- **Kararsızlık koruması:** her 0,05 s'de anlık görüntü alınır.
  - Patlama olursa son sağlam ana dönülür ve dt yarıya iner. dt, 0,25 s sağlıklı gidince geri büyür.
  - LU çözücüsü hata verirse (stderr izlenir, `_CerrIzleyici`) seyrek QR'ye geçilir.
- **pychrono yapı farkları:** Windows'taki `_406` yapısında `ChSystem.Update` imzası farklı.
  `_sistem_guncelle` iki imzayı da dener.
- **SDL2 penceresi:** `import pychrono` irrlicht'i de yükler ve SDL2.dll bulunamayınca süreci
  bekleten bir ileti kutusu açar. `swanaliz/__init__.py` bu yüzden pychrono'dan **önce** içe
  aktarılmalı (testler de öyle yapıyor).

## Bilinen sorunlar ve sıradaki işler

Kullanıcının istediği, henüz yapılmamış:

1. **Taşınabilir (USB flaş) sürüm.** Plan:
   - `TASINABILIR-YAP.bat`, `%LOCALAPPDATA%\SwAnaliz\miniforge\envs\swanaliz` klasörünü program
     klasöründeki `python\` altına kopyalar.
   - `SW-ANALIZ.bat`, önce `%~dp0python\python.exe` var mı bakar.
   - Taşınabilir kipte günlük dosyası da flaşa yazılır.
   - Eklenti taşınamaz (yönetici kaydı ister); yalnız fizik uygulaması taşınır.
   - Kullanıcı "yap" demedi, önerildi.

Bilinen sınırlar:

2. Orta hassasiyette (44) serbest mandal yayı doğrudan uzağa çekilince ara sıra sessiz geri dönüş
   oluyor (12 çekişte 3). Program durmuyor. Kullanıcı "takılmayalım" dedi.
3. **Mafsalla doğrudan bağlı iki parça hiç çarpışmaz.** Pimin bulunduğu parçanın üstündeki bir
   dayanak işlemez. İyileştirme fikri: çifti tümden dışlamak yerine yalnız mafsal ekseni yakınındaki
   temasları süzmek.
4. Hafif parçalar ağırlaştırıldığı için hızlı hareketler gerçekte olduğundan yavaş. Örneğin zayıf
   mandal yayı Kol'u geç geri getiriyor.
5. Hız, gerçek zamanın ~1/25–1/40'ı.
6. Sürücüler: motor (hız veya tork) ve dünyaya sabit yönlü kuvvet var. Zamanla değişen kuvvet, parçayla
   dönen kuvvet ve elle tork aracı önerildi; kullanıcı henüz istemedi.
7. Eklenti SOLIDWORKS'te kuruldu ve Araçlar → Eklentiler'de görünüyor. **Gerçek bir montajın ilk
   aktarımı henüz denenmedi.** Sıradaki büyük adım bu: kullanıcı gerçek montaj gönderince çıkan
   hataları (eşleşme tanıma, rol tahmini, ağ sorunları) düzeltmek.

## Çalışma kuralları

- **Doğrulama:** fizik değiştiyse `pytest testler` koşun. Elle çekme veya temas değiştiyse
  `python -m swanaliz.zorla ornek` da koşun.
- **Önce tekrar üretin:** kullanıcı bir hata bildirince önce bir betikle tekrar üretip ölçün, sonra
  düzeltin. Düzeltmeyi regresyon testi olarak `testler/test_fizik.py` dosyasına ekleyin.
- **Commit mesajları Türkçe** olur ve değişikliğin NEDENİNİ anlatır: kullanıcı ne gördü, sebep ne
  çıktı, ne ölçüldü.
- **`.bat` dosyaları CRLF satır sonlu ve yalnız ASCII** olmalı (`.gitattributes` bunu korur).
  Türkçe karakter kullanmayın.
- **Git:** çalışma dalı `claude/affectionate-clarke-dkqlyr`, PR: erkancam01/Grafik#7 (taslak).
- Kullanıcı kodu zip olarak indirip `C:\Araclar\SwAnaliz` klasörünün üstüne açarak güncelliyor.
  Eklenti kaydı ve `KUR.bat` bu klasörü gösteriyor; klasörü taşımayın.
