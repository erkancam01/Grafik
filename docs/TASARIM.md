# SW Analiz — Tasarım ve Sözleşmeler

Bu dosya üç parçanın **ortak sözleşmesidir**:

1. **Eklenti** (`eklenti/`, C# net48): SOLIDWORKS 2022 montajını `.swanaliz` paketine aktarır.
2. **Uygulama çekirdeği** (`uygulama/swanaliz/`, Python + Project Chrono): paketi okur, fizik modelini kurar, çözer.
3. **Arayüz** (`uygulama/web/`, three.js): ayrı bir pencerede çalışır, çekirdekle WebSocket üzerinden konuşur.

Bir tarafta değişen alan **burada** da değişir.

---

## 1. `.swanaliz` paketi

Bir **zip** dosyası. İçinde:

```
model.json          UTF-8, aşağıdaki şema
meshes/<ad>.stl     ikili (binary) STL; METRE; PARÇANIN KENDİ (yerel) koordinatında
```

Aynı parça dosyasının (aynı yapılandırma) birden çok örneği **tek bir** STL'i paylaşır.

### 1.1 `model.json`

```jsonc
{
  "format": "swanaliz",
  "version": 1,
  "source": {
    "assembly": "Mekanizma.SLDASM",      // dosya adı
    "path": "C:\\Projeler\\Mekanizma.SLDASM",
    "solidworks": "30.1.0",              // RevisionNumber
    "exported_at": "2026-12-15T14:00:00Z",
    "exporter": "SwAnaliz.Eklenti 1.0.0"
  },
  "units": "SI",                         // tüm uzunluklar m, kütle kg, açı rad
  "up": [0, 1, 0],                       // yerçekimi -up yönünde (SOLIDWORKS varsayılanı +Y)
  "parts": [ /* Part */ ],
  "mates": [ /* Mate */ ],
  "warnings": [ "…" ]                    // isteğe bağlı: eklentinin aktarım uyarıları (Türkçe, açılışta gösterilir)
}
```

### 1.2 Part

```jsonc
{
  "id": "c1",                          // pakette benzersiz
  "name": "Pim-1",                     // ağaçtaki ad; alt montajda "AltMontaj-1/Pim-1"
  "file": "Pim.SLDPRT",
  "config": "Varsayılan",
  "mesh": "meshes/Pim__Varsayilan.stl",
  "transform": [r00, r01, r02, tx,     // parça-yerel -> dünya, satır öncelikli 4x4, metre
                r10, r11, r12, ty,
                r20, r21, r22, tz,
                0,   0,   0,   1],
  "fixed": false,                      // montajda "Sabit" (fixed) ise true
  "hidden": false,
  "mass": 0.0123,                      // kg; bilinmiyorsa null (çekirdek ağdan hesaplar)
  "com": [0.0, 0.0, 0.0],              // parça-yerel, m; null olabilir
  "inertia": [Ixx, Iyy, Izz, Ixy, Ixz, Iyz], // COM'da, parça-yerel eksenler, kg·m²; null olabilir
                                       // TENSÖR işareti: Ixy = -∫xy dm (SOLIDWORKS "çarpım" değerinin eksi işaretlisi)
  "material": { "name": "AISI 302", "density": 7900, "E": 1.93e11, "nu": 0.25 }, // null olabilir
  "color": [0.8, 0.8, 0.82],           // 0..1
  "group": null,                       // rijit alt montaj: aynı grup kimliğindeki parçalar tek cisim gibi hareket eder
  "hints": {                           // hepsi isteğe bağlı; eklenti bulabildiğini yazar
    "sweep_paths": [                   // Süpürme (sweep) unsurunun yolu (yay teli ekseni)
      { "points": [[x, y, z], ...],     // parça-yerel, m, yol boyunca sıralı
        "profile": { "shape": "circle", "diameter": 0.001 } }   // ya da {"shape":"rect","width":..,"height":..}
    ],
    "helix": { "diameter": 0.008, "pitch": 0.003, "turns": 6.0,        // Helis unsuru varsa
               "axis_point": [0, 0, 0], "axis_dir": [0, 1, 0] },        // parça-yerel
    "sheet_thickness": null,           // sac levha parçası ise kalınlık (m)
    "name_says_spring": false          // dosya/parça adında "yay" ya da "spring" geçiyor
  }
}
```

### 1.3 Mate (montaj ilişkisi)

```jsonc
{
  "id": "m1",
  "name": "Eş Merkezli1",
  "type": "concentric",        // aşağıdaki listeden
  "swtype": 1,                 // swMateType_e sayısal değeri (hata ayıklama için)
  "suppressed": false,
  "alignment": "aligned",      // "aligned" | "anti_aligned" | "closest" | null
  "value": null,               // mesafe (m) ya da açı (rad) ilişkilerinde değer
  "min": null, "max": null,    // sınır (limit) ilişkilerinde
  "ratio": null,               // dişli / doğrusal bağlayıcı: pay/payda (ters ilişkide eksi);
                               // kremayer-pinyon ve vida: tur başına metre (ters ilişkide eksi)
  "entities": [                // DÜNYA koordinatında, ilişkinin O ANKİ (çözülmüş) konumunda
    { "part": "c1",            // null => montajın kendi referansı (orijin, ana düzlemler) = zemin
      "kind": "cylinder",      // "point" | "line" | "plane" | "cylinder" | "cone" | "sphere" | "circle" | "other"
      "point": [x, y, z],      // düzlemde bir nokta / eksende bir nokta / merkez
      "dir": [x, y, z],        // düzlem normali / eksen yönü (birim); nokta için null
      "radius": 0.002,         // silindir/küre/daire yarıçapı; yoksa null
      "radius2": null }
  ]
}
```

`type` değerleri: `coincident`, `concentric`, `perpendicular`, `parallel`, `tangent`, `distance`, `angle`,
`lock`, `gear`, `rack_pinion`, `screw`, `hinge`, `slot`, `width`, `symmetric`, `cam`, `path`,
`universal`, `linear_coupler`, `profile_center`, `unknown`.

**Önemli:** varlıklar ilişkinin çözülmüş anındaki dünya konumunda verilir. Çekirdek ilişkinin
*değerini* değil, **hangi serbestlik derecelerini kilitlediğini** kullanır; değer zaten mevcut
konumda sağlanmıştır.

---

## 2. Rol modeli (parça başına seçim)

| rol | arayüzde | anlamı |
|---|---|---|
| `rigid` | Hareketli | rijit cisim, ilişkiler ve temasla hareket eder |
| `fixed` | Sabit | zemine kilitli |
| `coil_spring` | Helezon yay | tel, helis ekseni boyunca esnek çubuk olarak modellenir (basılır, uzar, yana eğilir) |
| `wire_spring` | Tel / mandal yayı | tel, süpürme yolu boyunca esnek çubuk (burulma yayları, şekilli teller) |
| `leaf_spring` | Sac / yaprak yay | ince şerit, esnek levha şeridi olarak modellenir |
| `ignore` | Hesaba katma | gizlenir, fizikte yok |

Çekirdek her parça için bir **otomatik rol** önerir (`auto_role` + `role_reason`); kullanıcı değiştirir.

Yay parametreleri (`SpringParams`):

```jsonc
{ "wire_d": 0.001, "mean_d": 0.008, "turns": 6.0, "free_length": 0.020,
  "width": null, "thickness": null,          // yaprak yay için
  "material": "yay_celigi",                  // anahtar; malzeme tablosu çekirdekte
  "E": 2.06e11, "G": 7.93e10, "density": 7850,
  "k": 3214.0,                               // N/m (helezon), N·m/rad (burulma) — hesaplanmış, salt okunur
  "source": "sw" | "mesh_fit" | "user",
  "attach": { "start": "c3" | null, "end": "c7" | null }   // uçların kaynaklandığı parçalar (null = yalnız temas)
}
```

---

## 3. WebSocket protokolü

Adres: `ws://127.0.0.1:<port>/ws`. Her ileti bir JSON nesnesi, `t` alanı türü verir.
Ağ dosyaları HTTP ile: `GET /mesh/<mesh yolu>` (ikili STL, parça-yerel, metre).
Dosya yükleme: `POST /api/upload` (multipart, alan adı `file`) → sunucu yükler ve `model` yollar.

### 3.1 Sunucu → istemci

```jsonc
{ "t": "hello", "version": 1, "app": "SW Analiz", "file": "C:\\...\\x.swanaliz" | null }

{ "t": "status", "state": "idle" | "building" | "ready" | "running" | "paused" | "error",
  "message": "Model kuruluyor…", "progress": 0.0 }

{ "t": "toast", "level": "info" | "warn" | "error", "text": "…" }

{ "t": "model",
  "name": "Mekanizma",
  "parts": [ { "id": "c1", "name": "Pim-1", "file": "Pim.SLDPRT",
               "mesh_url": "/mesh/meshes/Pim__Varsayilan.stl",
               "transform": [16 sayı],            // başlangıç konumu (parça-yerel -> dünya)
               "color": [r, g, b],
               "role": "rigid", "auto_role": "rigid", "role_reason": "…",
               "spring": SpringParams | null,      // yay rolündeyse
               "bbox": [[minx, miny, minz], [maxx, maxy, maxz]] } ],   // dünya
  "joints": [ { "id": "j1", "a": "c1", "b": "c2" | null,   // null = zemin
                "kind": "revolute" | "prismatic" | "cylindrical" | "planar" | "spherical" |
                        "fixed" | "parallel" | "generic",
                "label": "Döner (Eş merkezli1 + Çakışık3)",
                "origin": [x, y, z], "axis": [x, y, z] | null,
                "mates": ["m1", "m3"] } ],
  "skipped_mates": [ { "id": "m9", "name": "Dişli1", "type": "gear", "reason": "…" } ],
  "drivers": [ Driver ],
  "settings": { "precision": 50, "gravity": true },
  "warnings": [ "…" ] }

{ "t": "frame",
  "time": 0.1234, "step": 1234,
  "bodies":  { "c1": [x, y, z, qw, qx, qy, qz] },   // parça-yerel çerçevenin dünyadaki pozu
  "springs": { "c5": { "pts": [[x, y, z], ...],      // tel ekseni (dünya)
                       "radius": 0.0005,             // tel yarıçapı (çizim)
                       "length": 0.0183,             // uçlar arası boy (helezon) 
                       "inner_d": 0.0069, "outer_d": 0.0091, "force": 5.3 } },
  "drivers": { "d1": { "value": 12.3, "unit": "N·m" } },
  "contacts": 42,
  "rtf": 0.35 }                                       // gerçek zaman oranı (1 = gerçek zamanlı)
```

`Driver`:

```jsonc
{ "id": "d1",
  "kind": "motor" | "force",
  "part": "c2",
  "joint": "j3" | null,          // motor bir mafsalın eksenine bağlıysa
  "point": [x, y, z],            // dünya
  "dir": [x, y, z],              // motorda dönme ekseni, kuvvette kuvvet yönü (birim)
  "mode": "speed" | "torque" | "force",
  "value": 30.0,                 // speed: dev/dk, torque: N·m, force: N
  "enabled": true,
  "label": "Motor 1" }
```

### 3.2 İstemci → sunucu

```jsonc
{ "t": "open_dialog" }                                  // masaüstü dosya seçme penceresi
{ "t": "open", "path": "C:\\...\\x.swanaliz" }
{ "t": "open_demo" }                                   // örnek mekanizmayı aç
{ "t": "set_role", "part": "c5", "role": "coil_spring" }
{ "t": "set_spring", "part": "c5", "params": { "wire_d": 0.001, "mean_d": 0.008, "turns": 6, "free_length": 0.02, "material": "yay_celigi" } }
{ "t": "add_driver", "driver": { /* Driver, id hariç */ } }
{ "t": "update_driver", "id": "d1", "value": 60, "mode": "speed", "enabled": true }
{ "t": "remove_driver", "id": "d1" }
{ "t": "precision", "value": 0..100 }
{ "t": "gravity", "on": true }
{ "t": "play" } | { "t": "pause" } | { "t": "reset" } | { "t": "step" }
{ "t": "drag_start", "part": "c2", "point": [x, y, z] }  // dünya; parçayı fareyle tut
{ "t": "drag_move", "target": [x, y, z] }                // imlecin hedef noktası (dünya)
{ "t": "drag_end" }
```

Kurallar:

* Rol, yay parametresi ya da hassasiyet değişince sunucu modeli **yeniden kurar** ve yeni bir
  `model` + `t=0` anındaki bir `frame` yollar.
* Sürücü ekleme/değiştirme ve yerçekimi çalışırken anında uygulanır.
* Oynatılırken sunucu ~30 kare/sn `frame` yollar. Zaman çizelgesi (geri sarma) istemcide kaydedilen
  karelerle yapılır.

---

## 4. Hassasiyet (0–100)

Tek kaydırıcı. 0 = kaba ve hızlı (elle kurcalamak için), 100 = Chrono'nun izin verdiği en ince ayar.
Eşleme `uygulama/swanaliz/hassasiyet.py` içinde; zaman adımı, yay parça sayısı, temas ayrıştırma
inceliği ve temas sertliği bu tek sayıdan türetilir.
