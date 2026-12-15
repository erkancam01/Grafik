"""Hassasiyet (0–100) → fizik ayarları.

Tek kaydırıcı, tek sayı. Burada türetilen her ayarın gerekçesi ölçüme
dayanıyor (prototip ölçümleri, Aralık 2026, Chrono 9.0.1):

* Temas modeli SMC + Hertz. Kararlılık sınırı kabaca dt ~ 1/sqrt(E):
  E=1e7 Pa iken dt=5e-4 s kararlı, E=1e8 iken 2e-4, E=1e9 iken ~5e-5.
  İki dişli testinde (m=1, z=20/30) bu ikililerle aktarım oranı tam
  çıktı (4,188 rad/s, beklenen 4,189).
* Yay, rijit parça zinciri + elastik bağlarla kuruluyor. Çokgen zincir
  teorik helisten biraz serttir (sarım başına 6 parçada %6,4, 12'de %1,9,
  24'te %0,4); fizik.py bu farkı ölçülmüş tabloyla düzeltir. Maliyetin
  çoğu bağların sayısal Jacobian'ı: parça başına adımda ~45-60 µs.
* Kaba uçta (0) amaç elle kurcalarken akıcılık, ince uçta (100) Chrono'nun
  makul sürede verebildiği en küçük adım ve en sert temas.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Ayarlar:
    hassasiyet: int          # 0..100
    dt: float                # s, temel zaman adımı
    temas_E: float           # Pa, Hertz temasında kullanılan elastisite modülü
    yay_parca_sarim: int     # helezon yayda sarım başına rijit parça sayısı
    yay_parca_boy_d: float   # tel yayında parça boyu / tel çapı oranı (helis dışı)
    kenar_payi: float        # çarpışma zarfı, model boyuna oranı
    yay_sonum: float         # yay bağlarında sönüm (K ile orantılı, s)

    def sozluk(self) -> dict:
        return asdict(self)


def ayarlar(hassasiyet: float) -> Ayarlar:
    p = int(round(max(0.0, min(100.0, float(hassasiyet)))))
    s = p / 100.0
    # Kaydırıcının ortası (50) hızlı tarafa yakın: s² ile, 50 -> 0,25.
    # Uçlar değişmez: 0 en kaba, 100 Chrono'nun kararlı verebildiği en ince.
    q = s * s
    temas_E = 10 ** (7.0 + 2.0 * q)        # 1e7 .. 1e9 Pa
    dt = 4e-4 * 10 ** (-0.85 * q)          # 4e-4 .. 5.6e-5 s (kararlılık sınırının ~%80'i)
    yay_parca = int(round(6 + 18 * q))     # sarım başına 6 .. 24 parça (50'de 10)
    parca_boy_d = 2.5 - 1.0 * q            # 2.5d .. 1.5d
    kenar = 4e-4 - 3e-4 * q                # model boyunun binde 0.4 .. 0.1'i
    sonum = 2e-4 * (1.0 - 0.75 * q)        # biraz sönüm kabada titremeyi keser
    return Ayarlar(p, dt, temas_E, yay_parca, parca_boy_d, kenar, sonum)
