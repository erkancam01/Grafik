"""Fizik katmanı: paket.Model + parça rolleri -> Project Chrono sistemi.

Kararlar prototip ölçümlerine dayanır (Chrono 9.0.1, Aralık 2026):

* ``ChSystemSMC`` + Hertz temas. NSC çözücüleri dişli temasında titredi,
  Hooke modeli anlamsız kuvvet üretti.
* Çarpışma ``MULTICORE``. Bullet mm ölçekte teması geç yakalayıp parçayı
  fırlattı.
* Çözücü seyrek LU, zaman adımlayıcı ``EULER_IMPLICIT_LINEARIZED``. LU
  ayrıştırması QR'den ~35 kat hızlı (örnek: 0,9 ms / 31 ms). Artık
  (redundant) kısıtta LU tekil matriste başarısız olabilir: Chrono bunu
  yalnız stderr'e yazar; ``_CerrIzleyici`` bu satırı yakalar ve o an seyrek
  QR'ye (en küçük kareler, dayanıklı) geçilip son sağlam ana dönülür.
* SMC teması bu sürümde adım içinde açık (explicit) uygulanıyor
  (``SetContactStiff`` ölçümde etkisiz). Bu yüzden yay teli parçalarında
  kütle ölçekleme var (bkz. ``YAY_KUTLE_KATSAYI``).
* Rijit parça ``ChBodyAuxRef``: referans çerçevesi t=0'da dünya ile
  çakışık, kütle merkezi ayrı. Düz ``ChBody`` kütle merkezini referansa
  koyar ve yerçekimi momentini yanlış verir.
* Yay: tel ekseni boyunca küçük rijit parçalar + 6 eksenli elastik bağ
  (``ChLoadBodyBodyBushingGeneric``). Chrono'nun FEA kirişleri helis
  geometrisinde ön gerinim üretti (yüksüz telde 15 mm kayma); bu yöntem
  teorik yay sertliğine sarım başına 16 parçada %1,3 yaklaşıyor.
* İlişkiyle bağlı parçalar arasında temas yok (pim-delik sıkışmasın):
  önce çarpışma aileleri, kalan çiftler için temas geri çağrısı.

Bu modül tek iş parçacıklıdır: tüm çağrılar simülasyon iş parçacığından
yapılmalı.
"""

from __future__ import annotations

import atexit
import logging
import math
import os
import sys
import threading
import time
from dataclasses import dataclass, field

import numpy as np
import pychrono as ch

from . import eslesme, paket, yay
from .hassasiyet import ayarlar as hassasiyet_ayarlari

log = logging.getLogger("swanaliz.fizik")

try:  # isteğe bağlı: büyük çarpışma ağlarını seyreltmek için
    import fast_simplification as _seyrelt
except Exception:  # pragma: no cover - kurulum eksikse ağ olduğu gibi kullanılır
    _seyrelt = None

# Çarpışma ağı bu sayıdan çok üçgenliyse seyreltilir (görüntü ağı değişmez).
# Multicore geniş evresi üçgen sayısıyla doğrusal üstü büyüyor (örnek: 8 200
# üçgen 11,9 ms, yarısı 4,0 ms).
CARPISMA_UCGEN_SINIR = 6000

YAY_ROLLERI = ("coil_spring", "wire_spring", "leaf_spring")
ROLLER = ("rigid", "fixed") + YAY_ROLLERI + ("ignore",)

_RAMPA = 0.15        # s, sürücü açılınca değer bu sürede tam değere çıkar

# Elle çekme ("el"): fareyi izleyen yay-sönümleyici.
SURUKLE_HIZ = 5.0        # el en çok (model boyu × bu) / s hızla ilerler (benzetim zamanı)
SURUKLE_GERILME = 0.02   # el tam kuvvete model boyunun bu oranında gerilince ulaşır
SURUKLE_F_TEMAS = 30.0   # N; temas_E = 1e7 Pa, model boyu 0,1 m iken (ölçüldü: 44 N sorunsuz, 165 N bozuldu)
SURUKLE_F_EL = 60.0      # N; model boyu 0,1 m iken insan elinin üst sınırı
SURUKLE_TEL_KURE = 10     # yay teli tutulunca kuvveti taşıdığı varsayılan küre (temas) sayısı
DT_TOPARLANMA = 0.25       # s; adım küçültüldükten sonra bu kadar sağlıklı gidince iki katına döner
# Fare bırakılınca el kuvveti bu sürede (benzetim zamanı) sıfıra iner. Birden
# kalkınca, Dayama'ya bastırılmış Kol'daki temas ezilmesi bir anda boşalıp Kol'u
# fırlatıyordu (ölçüldü: 145° savrulma, yay bacağı tırnaktan çıktı).
SURUKLE_BIRAKMA = 0.05
_KAYNAK_MATE = {"coincident", "lock", "distance", "concentric", "parallel", "hinge",
                "profile_center", "symmetric", "width"}

# Çokgen helis zinciri teorik helisten serttir. Ölçüm (6 sarım, d=1, D=8 mm,
# uçlar kaynaklı, 10 N): çökme / teori. Sertlik bu oranla çarpılarak düzeltilir.
_HELIS_DUZELTME = ((6, 0.9358), (8, 0.9605), (10, 0.9732), (12, 0.9806),
                   (16, 0.9889), (24, 0.9959), (32, 0.9989), (64, 1.0))

# Yay telinin temas sertliği / rijit temas sertliği. Tel parçaları çok hafif (mg);
# rijit parçalarla aynı sertlikte temas, tel çarpınca adımı patlatıyor.
YAY_TEMAS_E_ORAN = 0.1
# Tel parçası kütlesi en az: küre sayısı * temas sertliği * dt^2 * katsayı (kütle
# ölçekleme). Fazla kütlenin ağırlığı ayrıca dengelenir; durağan yay davranışı değişmez.
# 1 iken durağan yay sağlamdı ama tel elle çekilince ya da üstüne parça bastırılınca
# (aynı küreye iki temas, derin iz) ara sıra geri dönüş oluyordu. Elle çekme zorlama
# testinde (3 model ölçeği, kaba hassasiyet): 1 → sık, 4 → 24 çekişte 2, 6 ve 12 → 0.
YAY_KUTLE_KATSAYI = 6.0   # m_parça >= bu · küre sayısı · k_temas · dt²
YAY_TEMAS_DERINLIK = 1e-5  # k_temas'ın hesaplandığı iz derinliği (m, model ölçeğiyle çarpılır)
YAY_KURE_ARALIK = 0.9     # tel küre zincirinde küre aralığı / yarıçap
YAY_ATALET_KATSAYI = 1.0   # tel parçası dönme ataleti en az m·(l/2+r)² · bu
# Rijit gövde en küçük kütlesi: bu kadar eşzamanlı temas · k_temas · dt². 100 iken
# serbest çekişler sağlamdı ama Kol'u sabit Dayama'ya vurunca (düz yüz-yüz teması,
# çok sayıda temas noktası) geri dönüş oluyordu; 300 ile zorlama testinde hiç olmadı.
GOVDE_TEMAS_SAYISI = 300

_AILE_SAYISI = 14
BAG_TURU = "burc"     # "burc": 6 eksenli elastik bağ (ölçülü, kararlı). "rsda" denendi: RSDA sertliği örtük değil, patlıyor.


# ---------------------------------------------------------------- yardımcılar


def _sistem_guncelle(sistem, t: float) -> None:
    """ChSystem.Update: pychrono yapıları arasında imza değişti.

    Eski yapılar Update(t, bool update_assets); yeniler (Windows'ta kurulan
    9.0.1 h..._406 gibi) Update(t, UpdateFlags) ve tek argümanlı Update(t).
    """
    try:
        sistem.Update(t, False)
    except (TypeError, NotImplementedError):
        sistem.Update(t)

def _vek(a) -> ch.ChVector3d:
    return ch.ChVector3d(float(a[0]), float(a[1]), float(a[2]))


def _dizi(v) -> np.ndarray:
    return np.array([v.x, v.y, v.z], dtype=float)


def _qdizi(q) -> np.ndarray:
    return np.array([q.e0, q.e1, q.e2, q.e3], dtype=float)


def _chq(q) -> ch.ChQuaterniond:
    return ch.ChQuaterniond(float(q[0]), float(q[1]), float(q[2]), float(q[3]))


def dikle(R: np.ndarray) -> np.ndarray:
    """En yakın dönme matrisi (ölçek / sayısal kayma temizlenir)."""
    U, _, Vt = np.linalg.svd(np.asarray(R, dtype=float))
    M = U @ Vt
    if np.linalg.det(M) < 0:
        U[:, -1] *= -1
        M = U @ Vt
    return M


def mat_quat(R: np.ndarray) -> np.ndarray:
    """3x3 dönme (sütunlar = eksenler) -> (w, x, y, z)."""
    m = R
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [(m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s]
    q = np.array(q, dtype=float)
    return q / np.linalg.norm(q)


def quat_mat(q) -> np.ndarray:
    w, x, y, z = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def quat_carp(a, b) -> np.ndarray:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    ])


def eksen_cercevesi(x, yukari=None, z_tercih=None) -> np.ndarray:
    """x eksenli dik çerçeve (sütunlar x, y, z).

    z_tercih verilirse z ona (x'e dik izdüşümü) hizalanır; yoksa y yukari'ya.
    """
    x = np.asarray(x, dtype=float)
    x = x / max(np.linalg.norm(x), 1e-300)
    if z_tercih is not None:
        z = np.asarray(z_tercih, dtype=float) - x * float(np.dot(z_tercih, x))
        if np.linalg.norm(z) < 1e-9:
            z = _herhangi_dik(x)
        z /= np.linalg.norm(z)
        y = np.cross(z, x)
        return np.column_stack([x, y, z])
    up = np.array([0.0, 1.0, 0.0]) if yukari is None else np.asarray(yukari, dtype=float)
    y = up - x * float(np.dot(up, x))
    if np.linalg.norm(y) < 1e-9:
        y = _herhangi_dik(x)
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    return np.column_stack([x, y, z])


def z_cercevesi(z) -> np.ndarray:
    """z ekseni verilen dik çerçeve."""
    z = np.asarray(z, dtype=float)
    z = z / max(np.linalg.norm(z), 1e-300)
    x = _herhangi_dik(z)
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def z_cercevesi_tam(R: np.ndarray, eksen: int) -> np.ndarray:
    """R'nin `eksen` numaralı sütununu z yapan sağ el çerçevesi (dönüşümlü sıra)."""
    i, j, k = (eksen + 1) % 3, (eksen + 2) % 3, eksen
    return np.column_stack([R[:, i], R[:, j], R[:, k]])


def _herhangi_dik(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    a = np.array([1.0, 0.0, 0.0]) if abs(v[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    d = np.cross(v, a)
    return d / np.linalg.norm(d)


def nokta_ucgen_uzaklik(p, A, B, C) -> np.ndarray:
    """Bir noktanın üçgenlere uzaklığı (vektörel)."""
    p = np.asarray(p, dtype=float)
    ab = B - A
    ac = C - A
    n = np.cross(ab, ac)
    nn = np.einsum("ij,ij->i", n, n)
    nn_g = np.where(nn > 1e-300, nn, 1.0)
    ap = p - A
    t = np.einsum("ij,ij->i", ap, n) / nn_g
    q = p - t[:, None] * n
    v2 = q - A
    d00 = np.einsum("ij,ij->i", ab, ab)
    d01 = np.einsum("ij,ij->i", ab, ac)
    d11 = np.einsum("ij,ij->i", ac, ac)
    d20 = np.einsum("ij,ij->i", v2, ab)
    d21 = np.einsum("ij,ij->i", v2, ac)
    den = d00 * d11 - d01 * d01
    den = np.where(np.abs(den) > 1e-300, den, 1.0)
    v = (d11 * d20 - d01 * d21) / den
    w = (d00 * d21 - d01 * d20) / den
    u = 1.0 - v - w
    ic = (u >= 0) & (v >= 0) & (w >= 0) & (nn > 1e-300)
    d_duz = np.abs(t) * np.sqrt(nn)

    def kenar(P, Q):
        d = Q - P
        dd = np.einsum("ij,ij->i", d, d)
        s = np.clip(np.einsum("ij,ij->i", p - P, d) / np.where(dd > 1e-300, dd, 1.0), 0.0, 1.0)
        r = P + s[:, None] * d - p
        return np.sqrt(np.einsum("ij,ij->i", r, r))

    d_kenar = np.minimum(np.minimum(kenar(A, B), kenar(B, C)), kenar(C, A))
    return np.where(ic, d_duz, d_kenar)


def ag_uzaklik(p, V, F) -> float:
    """Noktanın ağa (yüzeye) en kısa uzaklığı."""
    if len(F) == 0:
        return float("inf")
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    # kaba eleme: üçgen kutusu noktaya en yakın olanlar
    lo = np.minimum(np.minimum(A, B), C)
    hi = np.maximum(np.maximum(A, B), C)
    kd = np.sqrt((np.maximum(0.0, np.maximum(lo - p, p - hi)) ** 2).sum(1))
    if len(kd) > 256:
        sinir = np.partition(kd, 255)[255]
        sec = kd <= sinir
        A, B, C = A[sec], B[sec], C[sec]
    return float(nokta_ucgen_uzaklik(p, A, B, C).min())


def _tel_kesit(sekil: str, d=None, b=None, t=None) -> dict:
    """Kesit özellikleri. Çerçeve: x tel boyunca, y kalınlık, z genişlik."""
    if sekil == "circle":
        A = math.pi * d * d / 4
        I = math.pi * d ** 4 / 64
        return {"A": A, "Iy": I, "Iz": I, "J": 2 * I, "kappa": 0.9, "r": d / 2}
    # dikdörtgen şerit: y kalınlık t, z genişlik b
    A = b * t
    Iz = b * t ** 3 / 12          # z ekseni etrafında eğilme (y yönünde sehim)
    Iy = t * b ** 3 / 12          # y ekseni etrafında eğilme (z yönünde sehim)
    a, c = max(b, t), min(b, t)
    J = a * c ** 3 * (1 / 3 - 0.21 * c / a * (1 - c ** 4 / (12 * a ** 4)))
    return {"A": A, "Iy": Iy, "Iz": Iz, "J": J, "kappa": 5 / 6, "r": t / 2}


# ---------------------------------------------------------------- veri yapıları

class _CerrIzleyici:
    """C++ tarafının stderr'ini (fd 2) izler; çözücü hatasını sayar.

    Chrono, LU ayrıştırması başarısız olunca yalnız ``std::cerr``'e yazar;
    Python'a hata dönmez. Satırlar aynen asıl stderr'e aktarılır.
    """

    _tek = None

    def __init__(self):
        self.hata = 0
        self.etkin = False
        try:
            asil = os.dup(2)
        except OSError:
            # pythonw.exe (Windows, konsolsuz): fd 2 hiç açık değil. Yine de izle;
            # yoksa LU hatası görülemez ve her zaman yavaş QR'ye düşülürdü.
            try:
                asil = os.open(os.devnull, os.O_WRONLY)
            except OSError:
                return
        try:
            r, w = os.pipe()
            os.dup2(w, 2)
            os.close(w)
        except OSError:
            return
        self._asil, self._r = asil, r
        self.etkin = True
        self._is = threading.Thread(target=self._oku, name="chrono-cerr", daemon=True)
        self._is.start()
        atexit.register(self._kapat)

    def _kapat(self):
        """Çıkışta: fd 2'yi geri ver, borudakileri boşalt (son hata satırları kaybolmasın)."""
        try:
            sys.stderr.flush()
        except Exception:  # noqa: BLE001
            pass
        try:
            os.dup2(self._asil, 2)
        except OSError:
            return
        self._is.join(1.0)

    def _oku(self):
        tampon = b""
        while True:
            try:
                parca = os.read(self._r, 4096)
            except OSError:
                return
            if not parca:
                return
            try:
                os.write(self._asil, parca)
            except OSError:
                pass
            tampon = (tampon + parca)[-8192:]
            while b"\n" in tampon:
                satir, tampon = tampon.split(b"\n", 1)
                if b"FACTORIZE failed" in satir or b"Solver setup failed" in satir:
                    self.hata += 1

    @classmethod
    def al(cls):
        if cls._tek is None:
            cls._tek = cls()
        return cls._tek


@dataclass
class _Govde:
    anahtar: str | None          # None = zemin
    body: object
    parcalar: list
    kutle: float
    etiket: int
    sabit: bool = False
    gercek_kutle: float = 0.0
    denge: list = field(default_factory=list)
    parca_etiket: dict = field(default_factory=dict)   # parça id -> çarpışma etiketi


@dataclass
class _Yay:
    pid: str
    rol: str
    parcalar: list               # ChBody listesi (tel parçaları)
    boylar: np.ndarray
    cizim_r: float               # tel yarıçapı / yarı kalınlık (çizim)
    tel_d: float
    k: float | None
    serbest_boy: float | None
    eksen: np.ndarray | None     # helezonda yay ekseni (dünya, t=0)
    kaynaklar: list = field(default_factory=list)   # (uc, link, govde anahtari)
    etiketler: list = field(default_factory=list)
    kutle: float = 0.0
    uc_baglanti: dict = field(default_factory=dict)   # {"start": pid|None, "end": pid|None}
    olu: dict = field(default_factory=dict)           # ölü sarım parça indisleri (uç başına)
    olu_kaynakli: dict = field(default_factory=dict)  # uçta gövdeye kaynaklı parça sayısı


class _DislamaCB(ch.AddContactCallback):
    """Aile maskesiyle ayrılamayan çiftlerin temasını sıfırlar."""

    def __init__(self, ciftler: set):
        super().__init__()
        self.ciftler = ciftler

    def OnAddContact(self, info, mat):  # noqa: N802 (Chrono adı)
        try:
            a = info.modelA.GetPhysicsItem().GetTag()
            b = info.modelB.GetPhysicsItem().GetTag()
        except Exception:
            return
        if (a, b) in self.ciftler or (b, a) in self.ciftler:
            m = ch.CastToChContactMaterialCompositeSMC(mat)
            m.E_eff = 0.0
            m.G_eff = 0.0
            m.mu_eff = 0.0
            m.cr_eff = 1.0
            m.kn = 0.0
            m.kt = 0.0
            m.gn = 0.0
            m.gt = 0.0


class _TemasRapor(ch.ReportContactCallback):
    def __init__(self):
        super().__init__()
        self.kayit = []

    def OnReportContact(self, pA, pB, plane_coord, distance, eff_radius,  # noqa: N802
                        react_forces, react_torques, contactobjA, contactobjB, offset=0):
        try:
            a = contactobjA.GetPhysicsItem().GetTag()
            b = contactobjB.GetPhysicsItem().GetTag()
        except Exception:
            return True
        self.kayit.append((a, b, float(distance)))
        return True


class KurulumHatasi(RuntimeError):
    pass


# ---------------------------------------------------------------- dünya

class Dunya:
    """Bir modelin Chrono'daki hali.

    roller:     {parça id: rol}
    yay_param:  {parça id: SpringParams sözlüğü} (TASARIM §2)
    suruculer:  Driver sözlükleri (TASARIM §3)
    onbellek:   yeniden kurulumlar arasında paylaşılan sözlük (ağlar, yay uydurmaları)
    """

    def __init__(self, model, roller: dict, yay_param: dict | None = None,
                 suruculer=(), hassasiyet: float = 50, yercekimi: bool = True,
                 onbellek: dict | None = None, ilerleme=None):
        self.model = model
        self.roller = dict(roller)
        self.yay_param = {k: dict(v) for k, v in (yay_param or {}).items() if v}
        self.A = hassasiyet_ayarlari(hassasiyet)
        self.yercekimi = bool(yercekimi)
        self.onbellek = onbellek if onbellek is not None else {}
        self.ilerleme = ilerleme or (lambda mesaj, oran: None)
        self.uyarilar: list[str] = []
        self.parca = {p.id: p for p in model.parts}
        self.dt = self.A.dt
        self._kucultme_t = 0.0
        self.adim_sayisi = 0
        self.suruculer: dict[str, dict] = {}
        self._surucu_sayac = 0
        self.surukle = None
        self._olaylar: list[tuple[str, str]] = []
        self._anliklar: list = []
        self._son_anlik_t = -1e9
        self.durdu = False
        t0 = time.perf_counter()
        self._kur()
        for s in suruculer or ():
            try:
                self.surucu_ekle(dict(s))
            except Exception as e:  # sürücü kurulamazsa model yine açılsın
                self.uyarilar.append(f"Sürücü eklenemedi ({s.get('label') or s.get('id')}): {e}")
        self._anlik_al(zorla=True)
        self.kurulum_suresi = time.perf_counter() - t0

    # ------------------------------------------------------------ kurulum

    def _ag(self, pid):
        """Parçanın dünya koordinatındaki ağı (V, F) — önbellekli."""
        anahtar = ("dunya_ag", pid)
        if anahtar not in self.onbellek:
            p = self.parca[pid]
            V, F = paket.part_mesh(self.model, p)
            T = np.asarray(p.transform, dtype=float).reshape(4, 4)
            Vw = np.asarray(V, dtype=float) @ T[:3, :3].T + T[:3, 3]
            self.onbellek[anahtar] = (Vw, np.asarray(F, dtype=np.int64))
        return self.onbellek[anahtar]

    def _ch_ag(self, pid):
        anahtar = ("ch_ag", pid)
        if anahtar not in self.onbellek:
            Vw, F = self._ag(pid)
            if len(F) > CARPISMA_UCGEN_SINIR and _seyrelt is not None:
                try:
                    V2, F2 = _seyrelt.simplify(np.ascontiguousarray(Vw, np.float64),
                                               np.ascontiguousarray(F, np.int64),
                                               target_count=CARPISMA_UCGEN_SINIR)
                    if len(F2) >= 4:
                        log.info("%s: çarpışma ağı %d -> %d üçgen", self.parca[pid].name, len(F), len(F2))
                        Vw, F = np.asarray(V2, float), np.asarray(F2, np.int64)
                except Exception as e:  # pragma: no cover
                    log.warning("ağ seyreltilemedi (%s): %s", pid, e)
            tm = ch.ChTriangleMeshConnected()
            cv = tm.GetCoordsVertices()
            ci = tm.GetIndicesVertexes()
            for x, y, z in Vw.tolist():
                cv.push_back(ch.ChVector3d(x, y, z))
            for a, b, c in F.tolist():
                ci.push_back(ch.ChVector3i(a, b, c))
            self.onbellek[anahtar] = tm
        return self.onbellek[anahtar]

    def _kur(self):
        A = self.A
        self.ilerleme("Model hazırlanıyor…", 0.05)
        etkin = [p for p in self.model.parts if self.roller.get(p.id, "rigid") != "ignore"]
        if not etkin:
            raise KurulumHatasi("Hesaba katılacak parça yok.")

        # model boyu: temas ayarları buna göre ölçeklenir
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        for p in etkin:
            Vw, _ = self._ag(p.id)
            if len(Vw):
                lo = np.minimum(lo, Vw.min(0))
                hi = np.maximum(hi, Vw.max(0))
        if not np.all(np.isfinite(lo)):
            raise KurulumHatasi("Parçaların ağı boş.")
        self.kutu = (lo, hi)
        self.L = float(max(np.linalg.norm(hi - lo), 1e-3))
        s = min(max(self.L / 0.1, 0.1), 10.0)
        self.olcek = s
        self.r_supur = 2e-5 * s                      # ağ küre süpürme yarıçapı
        ch.ChCollisionInfo.SetDefaultEffectiveCurvatureRadius(1e-3 * s)
        ch.ChCollisionModel.SetDefaultSuggestedEnvelope(max(A.kenar_payi * self.L * 0.5, 1e-6))
        ch.ChCollisionModel.SetDefaultSuggestedMargin(max(A.kenar_payi * self.L * 0.25, 5e-7))

        sys_ = ch.ChSystemSMC()
        sys_.SetContactStiff(True)
        sys_.SetCollisionSystemType(ch.ChCollisionSystem.Type_MULTICORE)
        sys_.SetContactForceModel(ch.ChSystemSMC.Hertz)
        sys_.UseMaterialProperties(True)
        self.sys = sys_
        self.up = np.asarray(getattr(self.model, "up", None) if getattr(self.model, "up", None) is not None
                             else [0, 1, 0], dtype=float)
        self.up = self.up / max(np.linalg.norm(self.up), 1e-12)
        self.yercekimi_ayarla(self.yercekimi)

        cm = ch.ChContactMaterialSMC()
        cm.SetYoungModulus(float(A.temas_E))
        cm.SetPoissonRatio(0.3)
        cm.SetFriction(0.2)
        # 0,1 iken düz yüz-yüz temasında (çok temas noktası) açık sönüm aşırı geliyor ve
        # Kol Dayama'dan neredeyse çarptığı hızla geri sekiyordu; 0,5 ile sekme kayboldu.
        cm.SetRestitution(0.5)
        self.cmat = cm
        cy = ch.ChContactMaterialSMC()
        cy.SetYoungModulus(float(A.temas_E) * YAY_TEMAS_E_ORAN)
        cy.SetPoissonRatio(0.3)
        cy.SetFriction(0.2)
        cy.SetRestitution(0.1)
        self.cmat_yay = cy

        self.yuk = ch.ChLoadContainer()
        sys_.Add(self.yuk)

        # roller -> gövde anahtarları
        self._etiket_say = 0
        self.etiket_govde: dict[int, object] = {}
        body_of: dict[str, str | None] = {}
        yaylar: list[str] = []
        yok: set[str] = set()
        grup_sabit = set()
        for p in self.model.parts:
            r = self.roller.get(p.id, "rigid")
            if r == "fixed" and p.group:
                grup_sabit.add(p.group)
        for p in self.model.parts:
            r = self.roller.get(p.id, "rigid")
            if r == "ignore":
                yok.add(p.id)
            elif r in YAY_ROLLERI:
                yaylar.append(p.id)
            elif r == "fixed" or (p.group and p.group in grup_sabit):
                body_of[p.id] = None
            else:
                body_of[p.id] = ("g:" + str(p.group)) if p.group else p.id

        # yay geometrisini önce çıkar: çıkmazsa parça rijit sayılır
        self.ilerleme("Yaylar inceleniyor…", 0.15)
        self.yay_geo: dict[str, dict] = {}
        for pid in list(yaylar):
            try:
                g = self._yay_geometri(pid)
            except Exception as e:  # tek yay yüzünden model düşmesin
                g = None
                self.uyarilar.append(f"{self.parca[pid].name}: yay ekseni çıkarılamadı ({e}).")
            if g is None:
                yaylar.remove(pid)
                body_of[pid] = pid
                self.roller[pid] = "rigid"
                self.uyarilar.append(f"{self.parca[pid].name}: yay olarak kurulamadı, rijit kabul edildi.")
            else:
                self.yay_geo[pid] = g

        self.ilerleme("İlişkiler mafsala çevriliyor…", 0.25)
        self.birlesim = eslesme.combine(self.model, body_of, set(yaylar), yok)
        self.uyarilar.extend(self.birlesim.warnings)
        self.body_of = body_of

        # gövdeler
        self.ilerleme("Gövdeler kuruluyor…", 0.35)
        self.zemin = self._govde_kur(None, [pid for pid, k in body_of.items() if k is None])
        self.govdeler: dict[str | None, _Govde] = {None: self.zemin}
        anahtarlar: dict[str, list[str]] = {}
        for pid, k in body_of.items():
            if k is not None:
                anahtarlar.setdefault(k, []).append(pid)
        for i, (k, pids) in enumerate(anahtarlar.items()):
            self.govdeler[k] = self._govde_kur(k, pids)
            self.ilerleme("Gövdeler kuruluyor…", 0.35 + 0.3 * (i + 1) / max(len(anahtarlar), 1))
        self.anahtar_parca = {k: g.parcalar[0] if g.parcalar else None for k, g in self.govdeler.items()}

        # parça pozları (kare çıktısı için)
        self._parca_poz = {}
        for pid, k in body_of.items():
            T = np.asarray(self.parca[pid].transform, dtype=float).reshape(4, 4)
            R = T[:3, :3]
            if abs(np.linalg.det(R) - 1.0) > 1e-3:
                if np.linalg.det(R) < 0:
                    self.uyarilar.append(f"{self.parca[pid].name}: aynalanmış dönüşüm; görüntü yanlış olabilir.")
                R = dikle(R)
            self._parca_poz[pid] = (k, mat_quat(R), T[:3, 3].copy())

        # mafsallar
        self.dislama: set[tuple[int, int]] = set()
        self.mafsallar: dict[str, tuple] = {}
        for J in self.birlesim.joints:
            a, b = J.a, J.b
            if a is None:
                a, b = b, a
            if a is None or a not in self.govdeler or (b is not None and b not in self.govdeler):
                continue
            ga, gb = self.govdeler[a], self.govdeler[b]
            c = [bool(x) for x in J.constrained]
            L = ch.ChLinkMateGeneric(*c)
            q = mat_quat(dikle(J.rot))
            L.Initialize(ga.body, gb.body, ch.ChFramed(_vek(J.origin), _chq(q)))
            sys_.Add(L)
            self.mafsallar[J.id] = (J, L)
            jp = {e.part for mid in J.mates for mt in self.model.mates if mt.id == mid
                  for e in mt.entities if e.part}
            for ea in self._etiketler(ga, jp):
                for eb in self._etiketler(gb, jp):
                    self._dislama_ekle(ea, eb)

        for c in self.birlesim.couplings:
            ad = c.get("mate")
            m = next((m for m in self.model.mates if m.id == ad), None)
            self.uyarilar.append(
                f"{m.name if m else ad}: {c.get('kind')} ilişkisi kısıta çevrilmedi; dişler ağ temasıyla çalışır "
                "(parçada diş yoksa hareket aktarılmaz).")

        # yaylar
        self.ilerleme("Yaylar kuruluyor…", 0.7)
        self.yaylar: dict[str, _Yay] = {}
        self._komsu_dislama: set[tuple[int, int]] = set()
        for pid in yaylar:
            self.yaylar[pid] = self._yay_kur(pid)

        # başlangıçta iç içe geçen çiftler
        self.ilerleme("Temaslar denetleniyor…", 0.85)
        self._baslangic_girisimi()
        self._aileleri_ata()

        # fare ile çekme için sabit gövde
        self.fare = ch.ChBody()
        self.fare.SetFixed(True)
        self.fare.EnableCollision(False)
        sys_.Add(self.fare)

        # Seyrek LU (hızlı); tekil matriste QR'ye düşülür (bkz. _cozucu_denetle).
        self._cerr = _CerrIzleyici.al()
        self._cerr_say = self._cerr.hata
        self._qr_bitis = None          # QR'ye geçildiyse LU'ya dönülecek benzetim zamanı
        self._lu_deneme = 0            # LU'dan QR'ye kaç kez düşüldü (3'te QR'de kalınır)
        self._cozucu_kur("lu" if self._cerr.etkin else "qr")
        sys_.SetTimestepperType(ch.ChTimestepper.Type_EULER_IMPLICIT_LINEARIZED)
        n_is = max(1, min(os.cpu_count() or 1, 8))
        sys_.SetNumThreads(n_is, n_is, 1)

        self.hareketli = [g.body for k, g in self.govdeler.items() if k is not None]
        for y in self.yaylar.values():
            self.hareketli.extend(y.parcalar)
        self._baslangic_konum = [_dizi(b.GetPos()) for b in self.hareketli]
        self.ilerleme("Hazır", 1.0)

    def _yeni_etiket(self, body) -> int:
        self._etiket_say += 1
        body.SetTag(self._etiket_say)
        self.etiket_govde[self._etiket_say] = body
        return self._etiket_say

    @staticmethod
    def _etiketler(g: _Govde, parcalar=None) -> list[int]:
        """Gövdenin çarpışma etiketleri; ``parcalar`` verilirse yalnız onlarınki.

        Verilen parçalardan hiçbiri bu gövdede değilse (ör. ilişki montaj düzlemine)
        gövdenin tüm etiketleri döner (eski, temkinli davranış).
        """
        tum = sorted(set(g.parca_etiket.values())) or [g.etiket]
        if not parcalar:
            return tum
        sec = sorted({e for p, e in g.parca_etiket.items() if p in parcalar})
        return sec or tum

    def _dislama_ekle(self, a: int, b: int):
        if a != b:
            self.dislama.add((min(a, b), max(a, b)))

    # ---------------------------------------------------- kütle özellikleri

    def _parca_kutle(self, pid):
        """(kütle, dünya kütle merkezi, dünya eksenlerinde KM'deki atalet tensörü)."""
        anahtar = ("kutle", pid)
        if anahtar in self.onbellek:
            return self.onbellek[anahtar]
        p = self.parca[pid]
        Vw, F = self._ag(pid)
        T = np.asarray(p.transform, dtype=float).reshape(4, 4)
        R = dikle(T[:3, :3])
        mat = p.material or {}
        rho = float(mat.get("density") or 0) or 7800.0
        m = c = I = None
        try:
            import trimesh
            tm = trimesh.Trimesh(Vw, F, process=False)
            if tm.is_watertight:
                if tm.volume < 0:
                    tm.invert()
                if tm.volume > 1e-15:
                    tm.density = rho
                    m = float(tm.mass)
                    c = np.asarray(tm.center_mass, dtype=float)
                    I = np.asarray(tm.moment_inertia, dtype=float)
        except Exception:
            m = None
        if p.mass is not None and p.mass > 0:
            if m is not None and m > 0:
                I = I * (float(p.mass) / m)
            m = float(p.mass)
        if p.com is not None and np.all(np.isfinite(p.com)):
            c = R @ np.asarray(p.com, dtype=float) + T[:3, 3]
        lo, hi = Vw.min(0), Vw.max(0)
        boy = np.maximum(hi - lo, 1e-6)
        if m is None or not math.isfinite(m) or m <= 0:
            m = float(np.prod(boy) * rho * 0.5)
        if c is None:
            c = (lo + hi) / 2
        if I is None and p.inertia is not None and len(p.inertia) == 6 and np.all(np.isfinite(p.inertia)):
            ixx, iyy, izz, ixy, ixz, iyz = [float(x) for x in p.inertia]
            Il = np.array([[ixx, ixy, ixz], [ixy, iyy, iyz], [ixz, iyz, izz]])
            I = R @ Il @ R.T
        if I is None or not np.all(np.isfinite(I)) or np.linalg.eigvalsh(0.5 * (I + I.T)).min() <= 0:
            a, b, cc = boy
            I = m / 12 * np.diag([b * b + cc * cc, a * a + cc * cc, a * a + b * b])
        I = 0.5 * (I + I.T)
        sonuc = (m, c, I)
        self.onbellek[anahtar] = sonuc
        return sonuc

    def _govde_kur(self, anahtar, pids) -> _Govde:
        b = ch.ChBodyAuxRef()
        M = 0.0
        C = np.zeros(3)
        if pids:
            veri = [self._parca_kutle(pid) for pid in pids]
            M = sum(v[0] for v in veri)
            C = sum(v[0] * v[1] for v in veri) / M
            I = np.zeros((3, 3))
            for m, c, Ii in veri:
                d = c - C
                I += Ii + m * (np.dot(d, d) * np.eye(3) - np.outer(d, d))
        else:
            M, I = 1.0, np.eye(3) * 1e-6
        M = max(M, 1e-9)
        M_gercek = M
        if pids and anahtar is not None:
            m_min = self._govde_min_kutle()
            if m_min > M:
                # atalet aynı oranda: dönme yarıçapı (kütle dağılımı) değişmez
                I = I * (m_min / M)
                M = m_min
        w = np.linalg.eigvalsh(I)
        if w.min() <= max(w.max(), 1e-18) * 1e-9:
            I = I + np.eye(3) * max(w.max(), 1e-15) * 1e-6
        b.SetMass(float(M))
        b.SetInertiaXX(_vek(np.diag(I)))
        b.SetInertiaXY(_vek([I[0, 1], I[0, 2], I[1, 2]]))
        b.SetFrameCOMToRef(ch.ChFramed(_vek(C), ch.QUNIT))
        # Sabit parçaların her biri ayrı (sabit) çarpışma gövdesi alır: mafsal teması
        # yalnız mafsalın gerçekten bağladığı sabit parçayla kapatılsın. Hepsi tek
        # gövdeyken Taban'a mafsallı Kol, Dayama'nın da içinden geçiyordu.
        ayri = anahtar is None and len(pids) > 1
        ek = []
        for pid in pids:
            Vw, F = self._ag(pid)
            if len(F) == 0:
                continue
            shp = ch.ChCollisionShapeTriangleMesh(self.cmat, self._ch_ag(pid), False, False, self.r_supur)
            if ayri:
                fb = ch.ChBody()
                fb.SetFixed(True)
                fb.AddCollisionShape(shp)
                fb.EnableCollision(True)
                self.sys.Add(fb)
                ek.append((pid, fb))
            else:
                b.AddCollisionShape(shp)
        b.EnableCollision(bool(pids) and not ayri)
        b.SetFixed(anahtar is None)
        self.sys.Add(b)
        g = _Govde(anahtar, b, list(pids), float(M), 0, anahtar is None)
        g.gercek_kutle = float(M_gercek)
        g.etiket = self._yeni_etiket(b)
        g.parca_etiket = {pid: self._yeni_etiket(fb) for pid, fb in ek} if ayri else {pid: g.etiket for pid in pids}
        if M > M_gercek * (1 + 1e-9):
            # ölçekleme fazlasının ağırlığı dengelenir: parça sarkmaz, yükler doğru kalır
            g.denge = [(b, b.AddAccumulator(), M - M_gercek)]
            self._denge_uygula(g)
            log.info("hafif gövde %s: kütle %.4g -> %.4g kg (açık temas kararlılığı)", anahtar, M_gercek, M)
        return g

    def _govde_min_kutle(self) -> float:
        """Rijit gövdenin açık (explicit) temasta kararlı kalacağı en küçük kütle.

        Yaydaki kütle ölçeklemenin rijit karşılığı (bkz. _yay_kur): m >= N·k_temas·dt².
        Ağ-ağ temasında aynı bölge için çok sayıda temas noktası çıkıyor (dişlide
        60-150); N = GOVDE_TEMAS_SAYISI. Örnekte 1,7-3 g'lık krank/biyel/sürgü elle
        çekilince patlıyordu; en az ~20 g ile (hassasiyet 0) serbest çekişte kurtarma
        gerekmedi, sabit dayanağa vuruşta ~55 g gerekti (bkz. GOVDE_TEMAS_SAYISI).
        """
        nu2 = 1 - 0.3 ** 2
        E_eff = float(self.A.temas_E) / (2 * nu2)
        R_ref = 1e-3 * self.olcek
        k_temas = 2.0 * E_eff * math.sqrt(R_ref * YAY_TEMAS_DERINLIK * self.olcek)
        return GOVDE_TEMAS_SAYISI * k_temas * self.A.dt ** 2

    # ----------------------------------------------------------- yaylar

    def _yay_uydur(self, pid):
        anahtar = ("yay_uydur", pid)
        if anahtar not in self.onbellek:
            p = self.parca[pid]
            V, F = paket.part_mesh(self.model, p)
            sonuc = {}
            try:
                sonuc["coil"] = yay.fit_coil(np.asarray(V, float), np.asarray(F))
            except Exception:
                sonuc["coil"] = None
            try:
                bilgi = yay.sweep_info(p.hints or {})
            except Exception:
                bilgi = None
            sonuc["hint"] = None
            if bilgi is not None:
                if bilgi.get("shape") == "rect":
                    w_, h_ = float(bilgi["width"]), float(bilgi["height"])
                    sonuc["hint"] = {"points": bilgi["points"], "width": max(w_, h_), "thickness": min(w_, h_)}
                else:
                    sonuc["hint"] = {"points": bilgi["points"], "diameter": float(bilgi["diameter"])}
            sonuc["strip"] = None
            if self.roller.get(pid) == "leaf_spring":
                sonuc["strip"] = self._serit_uydur(p, V, F)
                sonuc["strip_denendi"] = True
            self.onbellek[anahtar] = sonuc
        sonuc = self.onbellek[anahtar]
        if self.roller.get(pid) == "leaf_spring" and sonuc.get("strip") is None and "strip_denendi" not in sonuc:
            p = self.parca[pid]
            V, F = paket.part_mesh(self.model, p)
            sonuc["strip"] = self._serit_uydur(p, V, F)
            sonuc["strip_denendi"] = True
        return sonuc

    @staticmethod
    def _serit_uydur(p, V, F):
        th = (p.hints or {}).get("sheet_thickness") if p.hints else None
        try:
            return yay.fit_strip(np.asarray(V, float), np.asarray(F), thickness=th)
        except TypeError:
            return yay.fit_strip(np.asarray(V, float), np.asarray(F))
        except Exception:
            return None

    def _yay_geometri(self, pid) -> dict | None:
        """Yay telinin dünya koordinatında ekseni ve kesiti."""
        p = self.parca[pid]
        rol = self.roller[pid]
        prm = self.yay_param.get(pid, {})
        T = np.asarray(p.transform, dtype=float).reshape(4, 4)
        R, t = T[:3, :3], T[:3, 3]
        uy = self._yay_uydur(pid)
        hint = uy.get("hint")
        hint_pts, hint_d, hint_rect = None, None, None
        if hint is not None:
            if isinstance(hint, dict):
                hint_pts = np.asarray(hint.get("points"), float) if hint.get("points") is not None else None
                hint_d = hint.get("diameter") or hint.get("wire_d")
                if hint.get("width") and hint.get("thickness"):
                    hint_rect = (float(hint["width"]), float(hint["thickness"]))
            else:
                hint_pts, hint_d = np.asarray(hint[0], float), hint[1]
        coil = uy.get("coil")
        A = self.A
        g: dict = {"rol": rol}
        mat_E = float(prm.get("E") or 0) or None
        mat_G = float(prm.get("G") or 0) or None
        mat_rho = float(prm.get("density") or 0) or None
        mal = yay.MATERIALS.get(prm.get("material") or "yay_celigi", yay.MATERIALS["yay_celigi"])
        g["E"] = mat_E or mal["E"]
        g["G"] = mat_G or mal["G"]
        g["rho"] = mat_rho or mal["density"]

        if rol == "coil_spring":
            d = float(prm.get("wire_d") or (coil or {}).get("wire_d") or hint_d or 0)
            if d <= 0:
                return None
            pts_l = None
            eksen_n, eksen_y = None, None
            if coil is not None:
                pts_l = np.asarray(coil["centerline"], float)
                eksen_n = np.asarray(coil["axis_point"], float)
                eksen_y = np.asarray(coil["axis_dir"], float)
            elif hint_pts is not None and len(hint_pts) > 3:
                pts_l = hint_pts
                try:
                    eksen_n, eksen_y = yay.helix_axis(pts_l)
                except Exception:
                    pass
            hx = (p.hints or {}).get("helix") if p.hints else None
            if eksen_y is None and hx:
                eksen_n = np.asarray(hx.get("axis_point"), float)
                eksen_y = np.asarray(hx.get("axis_dir"), float)
            # kullanıcı geometriyi değiştirdiyse ideal helis kur
            ref = {"mean_d": (coil or {}).get("mean_d") or (hx or {}).get("diameter"),
                   "turns": (coil or {}).get("turns") or (hx or {}).get("turns"),
                   "free_length": (coil or {}).get("free_length")}
            degisti = False
            for k in ("mean_d", "turns", "free_length"):
                v = prm.get(k)
                if v and ref.get(k) and abs(float(v) - float(ref[k])) > 0.01 * abs(float(ref[k])):
                    degisti = True
            if (pts_l is None or degisti) and eksen_y is not None:
                Dm = float(prm.get("mean_d") or ref["mean_d"] or 0)
                n = float(prm.get("turns") or ref["turns"] or 0)
                Lf = float(prm.get("free_length") or ref["free_length"] or 0)
                if Dm <= 0 or n <= 0 or Lf <= d:
                    return None
                pts_l = _ideal_helis(eksen_n, eksen_y, Dm, n, Lf, d, pts_l,
                                     (coil or {}).get("handedness", 1))
            if pts_l is None or len(pts_l) < 4:
                return None
            pts = pts_l @ R.T + t
            ey = None if eksen_y is None else R @ (np.asarray(eksen_y, float) / np.linalg.norm(eksen_y))
            Dm = float(prm.get("mean_d") or ref["mean_d"] or (coil or {}).get("mean_d") or 8 * d)
            seg = math.pi * Dm / A.yay_parca_sarim
            seg = max(seg, 0.6 * d)
            n_tur = math.pi * Dm / seg
            g["duzeltme"] = float(np.interp(math.log(n_tur), [math.log(a) for a, _ in _HELIS_DUZELTME],
                                            [b for _, b in _HELIS_DUZELTME]))
            if ey is not None and np.dot(pts[-1] - pts[0], ey) < 0:
                ey = -ey
            g.update(pts=pts, kesit=_tel_kesit("circle", d=d), d=d, seg=seg, eksen=ey,
                     ust=ey, serbest_boy=float(prm.get("free_length") or ref["free_length"] or 0) or None,
                     mean_d=Dm, n=float(prm.get("turns") or ref["turns"] or 0) or None)
            return g

        if rol == "wire_spring":
            d = float(prm.get("wire_d") or hint_d or (coil or {}).get("wire_d") or 0)
            pts_l = hint_pts if hint_pts is not None and len(hint_pts) > 2 else (
                np.asarray(coil["centerline"], float) if coil is not None else None)
            if pts_l is None or d <= 0:
                return None
            pts = pts_l @ R.T + t
            seg = max(A.yay_parca_boy_d * d, _yol_boyu(pts) / 400)
            g.update(pts=pts, kesit=_tel_kesit("circle", d=d), d=d, seg=seg, eksen=None, ust=None,
                     serbest_boy=None,
                     uyarlamali=(2 * math.pi / A.yay_parca_sarim, 0.6 * d,
                                 max(1.5 * A.yay_parca_boy_d * d, _yol_boyu(pts) / 60)))
            return g

        if rol == "leaf_spring":
            st = uy.get("strip")
            pts_l, b, th, wdir = None, None, None, None
            if hint_pts is not None and hint_rect is not None:
                pts_l, (b, th) = hint_pts, hint_rect
            elif st is not None:
                pts_l = np.asarray(st.get("midline") if st.get("midline") is not None else st.get("centerline"), float)
                b = st.get("width")
                th = st.get("thickness")
                wdir = st.get("width_dir")
            b = float(prm.get("width") or b or 0)
            th = float(prm.get("thickness") or th or (p.hints or {}).get("sheet_thickness") or 0)
            if pts_l is None or len(pts_l) < 2 or b <= 0 or th <= 0:
                return None
            pts = pts_l @ R.T + t
            if wdir is not None:
                wdir = R @ np.asarray(wdir, float)
            else:
                wdir = _serit_genislik_yonu(self._ag(pid)[0], pts)
            N = int(round(8 + 32 * A.hassasiyet / 100))
            seg = max(_yol_boyu(pts) / N, 1e-5)
            g.update(pts=pts, kesit=_tel_kesit("rect", b=b, t=th), d=th, b=b, seg=seg, eksen=None,
                     genislik=wdir, serbest_boy=None)
            return g
        return None

    def _yay_kur(self, pid) -> _Yay:
        g = self.yay_geo[pid]
        p = self.parca[pid]
        pts = np.asarray(g["pts"], float)
        if g.get("uyarlamali"):
            pts = _uyarlamali_ornekle(pts, *g["uyarlamali"])
        else:
            try:
                pts = np.asarray(yay.resample(pts, g["seg"]), float)
            except Exception:
                pts = _yeniden_ornekle(pts, g["seg"])
        if len(pts) < 3:
            pts = _yeniden_ornekle(np.asarray(g["pts"], float), _yol_boyu(g["pts"]) / 4)
        kes = g["kesit"]
        E, G, rho = g["E"], g["G"], g["rho"]
        duz = float(g.get("duzeltme", 1.0))
        rect = g["rol"] == "leaf_spring"
        parcalar, boylar, etiketler = [], [], []
        cerceveler = []
        toplam_m = 0.0
        # boş parçaları at, eklemlerdeki dönüş açıları
        sec = [0]
        for i in range(1, len(pts)):
            if np.linalg.norm(pts[i] - pts[sec[-1]]) > 1e-9:
                sec.append(i)
        pts = pts[sec]
        n_parca = len(pts) - 1
        # Kütle ölçekleme. Bu Chrono sürümünde SMC temas kuvveti adım içinde açık
        # (explicit) uygulanıyor (SetContactStiff etkisiz; ölçüldü). Açık temasın
        # kararlılık sınırı: m >= k_temas · dt². Gerçek tel parçası kütlesi (µg)
        # bunun çok altında kalır; küre başına bir temas sayılarak en küçük kütle
        # buradan bulunur, fazlanın ağırlığı ayrıca dengelenir (sarkmaz).
        r_t = kes["r"]
        nu2 = 1 - 0.3 ** 2
        E_t = float(self.A.temas_E)
        E_eff = 1.0 / (nu2 / (E_t * YAY_TEMAS_E_ORAN) + nu2 / E_t)
        R_ref = max(r_t, 1e-3 * self.olcek)
        k_kure = 2.0 * E_eff * math.sqrt(R_ref * YAY_TEMAS_DERINLIK * self.olcek)
        m_kure = YAY_KUTLE_KATSAYI * k_kure * self.A.dt ** 2
        ek_kutle = []
        yon = np.diff(pts, axis=0)
        yon /= np.linalg.norm(yon, axis=1, keepdims=True)
        donus = np.zeros(len(pts))
        donus[1:-1] = np.arccos(np.clip(np.einsum("ij,ij->i", yon[:-1], yon[1:]), -1.0, 1.0))
        for i in range(len(pts) - 1):
            a, b_ = pts[i], pts[i + 1]
            l = float(np.linalg.norm(b_ - a))
            if l < 1e-9:
                continue
            c = (a + b_) / 2
            if rect:
                Rf = eksen_cercevesi(b_ - a, z_tercih=g["genislik"])
            else:
                Rf = eksen_cercevesi(b_ - a, yukari=g.get("ust"))
            bd = ch.ChBody()
            # çarpışma şekli yerleşimi (aşağıda eklenir): uçlardan geri çekilmiş aralık
            j = len(parcalar)
            th_bas = donus[j] if j < len(donus) else 0.0
            th_son = donus[j + 1] if j + 1 < len(donus) else 0.0
            r_eff = kes["r"]
            e_bas = r_eff if j == 0 else 1.15 * r_eff / math.cos(min(th_bas, 1.4) / 2)
            e_son = r_eff if j == n_parca - 1 else 1.15 * r_eff / math.cos(min(th_son, 1.4) / 2)
            x0, x1 = -l / 2 + e_bas, l / 2 - e_son
            if x1 < x0:
                x0 = x1 = 0.5 * (x0 + x1)
            adet = 4 if rect else (max(1, int(math.ceil((x1 - x0) / (YAY_KURE_ARALIK * r_eff))) + 1)
                                   if x1 > x0 else 1)
            m0 = rho * kes["A"] * l
            m = max(m0, m_kure * adet)
            if rect:
                bb, tt = g["b"], g["d"]
                Ixx = m * (tt * tt + bb * bb) / 12
                Iyy = m * (l * l + bb * bb) / 12
                Izz = m * (l * l + tt * tt) / 12
            else:
                r = kes["r"]
                Ixx = 0.5 * m * r * r
                Iyy = Izz = m * (3 * r * r + l * l) / 12
            # dönme ataleti ölçekleme: temas parça ucunda (kol ~ l/2 + r) etkir; çok
            # küçük atalette dönme kipi temas sertliğiyle adımı aşar ve tel patlar.
            # Yayın kendi dönme ataleti mekanizma için önemsiz olduğundan büyütülür.
            I_min = YAY_ATALET_KATSAYI * m * (0.5 * l + kes["r"]) ** 2
            Ixx, Iyy, Izz = max(Ixx, I_min), max(Iyy, I_min), max(Izz, I_min)
            bd.SetMass(m)
            bd.SetInertiaXX(ch.ChVector3d(Ixx, Iyy, Izz))
            bd.SetPos(_vek(c))
            bd.SetRot(_chq(mat_quat(Rf)))
            # Çarpışma şekli. Multicore'da yalnız küre-ağ ve ağ-ağ teması doğru çalışıyor
            # (kapsül/kutu/silindir ağın içinden geçti), bu yüzden tel = küre zinciri,
            # şerit = küçük kutu ağı. Komşu parçaların uç şekilleri kıvrımda bile
            # birbirine değmesin diye ekleme yerinden e kadar geri çekilir.
            if rect:
                bd.AddCollisionShape(ch.ChCollisionShapeTriangleMesh(
                    self.cmat_yay, _kutu_agi(x0 - r_eff, x1 + r_eff, g["d"], g["b"]), False, False,
                    min(self.r_supur, g["d"] / 4)))
            else:
                r = kes["r"]
                for xi in (np.linspace(x0, x1, adet) if adet > 1 else [0.5 * (x0 + x1)]):
                    bd.AddCollisionShape(ch.ChCollisionShapeSphere(self.cmat_yay, r),
                                         ch.ChFramed(ch.ChVector3d(float(xi), 0, 0)))
            bd.EnableCollision(True)
            self.sys.Add(bd)
            parcalar.append(bd)
            boylar.append(l)
            cerceveler.append((a, b_, Rf))
            etiketler.append(self._yeni_etiket(bd))
            toplam_m += m0
            ek_kutle.append(m - m0)
        if len(parcalar) < 2:
            raise KurulumHatasi(f"{p.name}: yay çok kısa.")
        for j in range(len(etiketler) - 1):
            self._komsu_dislama.add((etiketler[j], etiketler[j + 1]))
        # elastik bağlar
        beta = self.A.yay_sonum
        baglar = []
        for i in range(1, len(parcalar)):
            la, lb = boylar[i - 1], boylar[i]
            l = 0.5 * (la + lb)
            nokta = cerceveler[i][0]
            tvec = cerceveler[i][1] - cerceveler[i - 1][0]
            if rect:
                Rf = eksen_cercevesi(tvec, z_tercih=g["genislik"])
            else:
                Rf = eksen_cercevesi(tvec, yukari=g.get("ust"))
            Ak = kes["A"]
            diag = [duz * E * Ak / l, duz * kes["kappa"] * G * Ak / l, duz * kes["kappa"] * G * Ak / l,
                    duz * G * kes["J"] / l, duz * E * kes["Iy"] / l, duz * E * kes["Iz"] / l]
            if BAG_TURU == "rsda":
                # tel boyu ve kesme yönünde rijit (küresel mafsal), dönmelerde yay:
                # bu yayda esnekliğin %99'undan fazlası burulma ve eğilmeden gelir.
                Lk = ch.ChLinkMateGeneric(True, True, True, False, False, False)
                Lk.Initialize(parcalar[i - 1], parcalar[i], ch.ChFramed(_vek(nokta), _chq(mat_quat(Rf))))
                self.sys.Add(Lk)
                for eks, kk in ((0, diag[3]), (1, diag[4]), (2, diag[5])):
                    rs = ch.ChLinkRSDA()
                    rs.Initialize(parcalar[i - 1], parcalar[i],
                                  ch.ChFramed(_vek(nokta), _chq(mat_quat(z_cercevesi_tam(Rf, eks)))))
                    rs.SetRestAngle(0.0)
                    rs.SetSpringCoefficient(float(kk))
                    rs.SetDampingCoefficient(float(beta * kk))
                    self.sys.Add(rs)
                continue
            K = ch.ChMatrix66d()
            Rm = ch.ChMatrix66d()
            K.SetZero()
            Rm.SetZero()
            for r_ in range(6):
                K.SetItem(r_, r_, float(diag[r_]))
                Rm.SetItem(r_, r_, float(beta * diag[r_]))
            fr = ch.ChFramed(_vek(nokta), _chq(mat_quat(Rf)))
            bg = ch.ChLoadBodyBodyBushingGeneric(parcalar[i - 1], parcalar[i], fr, K, Rm)
            self.yuk.Add(bg)
            baglar.append(bg)

        prm = self.yay_param.get(pid, {})
        k_sabit = prm.get("k")
        if not k_sabit and g["rol"] == "coil_spring" and g.get("n"):
            try:
                k_sabit = yay.coil_rate(G, g["d"], g["mean_d"], max(g["n"] - 2 if g["n"] > 4 else g["n"], 0.5))
            except Exception:
                k_sabit = None
        Y = _Yay(pid, g["rol"], parcalar, np.array(boylar), kes["r"], g["d"],
                 float(k_sabit) if k_sabit else None, g.get("serbest_boy"), g.get("eksen"),
                 etiketler=etiketler, kutle=toplam_m)
        Y.baglar = baglar
        # ölçekleme fazlası kütlenin ağırlığını dengele
        Y.denge = []
        for bd, dm in zip(parcalar, ek_kutle):
            if dm > 0:
                Y.denge.append((bd, bd.AddAccumulator(), dm))
        self._denge_uygula(Y)
        Y.ilk_pts = pts
        # Kapalı uçlu basma yayında uçtaki ölü sarımlar plakaya yaslı durur ve
        # yaylanmaz (k hesabı da n_aktif = toplam - 2 ile yapılır). Bu parçalar
        # uç bağlandığı gövdeye kaynaklanır; yoksa yay teoriden yumuşak çıkar ve
        # ölü sarım komşu sarıma sürtüp titreşir.
        Y.olu = {"start": [], "end": []}
        if g["rol"] == "coil_spring":
            n_top = g.get("n")
            try:
                na = float(prm.get("n_active") or 0)
            except (TypeError, ValueError):
                na = 0.0
            if not na and n_top and prm.get("closed_ends"):
                na = max(1.0, n_top - 2.0)
            if n_top and 0 < na < n_top:
                olu_tur = min(1.5, 0.5 * (n_top - na))
                yay_boy = math.hypot(math.pi * g["mean_d"], g["d"]) * olu_tur
                s_orta = np.cumsum(boylar) - 0.5 * np.asarray(boylar)
                toplam = float(np.sum(boylar))
                n_p = len(parcalar)
                bas = [j for j in range(n_p) if s_orta[j] < yay_boy]
                son = [j for j in range(n_p) if toplam - s_orta[j] < yay_boy]
                if n_p - len(bas) - len(son) >= 4:
                    Y.olu = {"start": bas, "end": son}
        self._yay_uclari_bagla(Y, pts, g)
        return Y

    def _yay_uclari_bagla(self, Y: _Yay, pts, g):
        """Yay uçlarını yakındaki gövdeye kaynakla (ya da kullanıcı seçimine göre)."""
        pid = Y.pid
        prm = self.yay_param.get(pid, {})
        attach = prm.get("attach")
        uclar = {"start": (pts[0], Y.parcalar[0], 0), "end": (pts[-1], Y.parcalar[-1], len(Y.parcalar) - 1)}
        tol = 1.0 * Y.tel_d + 4 * self.r_supur + 0.02 * (g.get("b") or 0)

        # aday gövdeler: ilişki varsa yalnız ilişkili gövdeler, yoksa hepsi
        aday: list = []
        ek = self.birlesim.spring_attach.get(pid) if hasattr(self.birlesim, "spring_attach") else None
        if ek:
            tipler = {m.id: m.type for m in self.model.mates}
            for e in ek:
                if tipler.get(e.get("mate"), "coincident") in _KAYNAK_MATE:
                    k = e.get("other")
                    if k in self.govdeler and k not in aday:
                        aday.append(k)
        # kullanıcı uç bağlantısını elle seçtiyse (sunucu "attach_elle" işaretler) ona uy
        elle = isinstance(attach, dict) and bool(prm.get("attach_elle"))
        if not ek and not elle:
            aday = list(self.govdeler.keys())

        for uc, (nokta, govde_parca, idx) in uclar.items():
            hedef = "auto"
            if elle and uc in attach:
                hedef = attach[uc]
            secilen = None
            secilen_parca = None
            if hedef == "auto":
                en_iyi = None
                for k in aday:
                    gv = self.govdeler[k]
                    d, pp = self._govde_uzaklik(gv, nokta, tol)
                    if d <= tol and (en_iyi is None or d < en_iyi[0]):
                        en_iyi = (d, k, pp)
                if en_iyi is not None:
                    secilen, secilen_parca = en_iyi[1], en_iyi[2]
                else:
                    Y.uc_baglanti[uc] = None
                    continue
            elif hedef is None:
                Y.uc_baglanti[uc] = None
                continue
            else:
                if hedef not in self.body_of:
                    Y.uc_baglanti[uc] = None
                    self.uyarilar.append(f"{self.parca[pid].name}: uç bağlantısı geçersiz ({hedef}).")
                    continue
                secilen = self.body_of[hedef]
                secilen_parca = hedef
            gv = self.govdeler[secilen]
            L = ch.ChLinkMateGeneric(True, True, True, True, True, True)
            q = _qdizi(govde_parca.GetRot())
            L.Initialize(govde_parca, gv.body, ch.ChFramed(_vek(nokta), _chq(q)))
            self.sys.Add(L)
            Y.kaynaklar.append((uc, L, secilen))
            Y.uc_baglanti[uc] = secilen_parca or self.anahtar_parca.get(secilen)
            n = len(Y.parcalar)
            # ölü sarım parçaları da gövdeye kaynaklı; temasa girmezler
            olu = [j for j in Y.olu.get(uc, []) if j != idx]
            for j in olu:
                bj = Y.parcalar[j]
                Lo = ch.ChLinkMateGeneric(True, True, True, True, True, True)
                Lo.Initialize(bj, gv.body, ch.ChFramed(ch.ChVector3d(bj.GetPos()), ch.ChQuaterniond(bj.GetRot())))
                self.sys.Add(Lo)
                Y.kaynaklar.append((uc, Lo, secilen))
                bj.EnableCollision(False)
            if olu:
                Y.parcalar[idx].EnableCollision(False)
                Y.olu_kaynakli[uc] = len(olu) + 1
            # uca yakın parçalar kaynaklandığı gövdeye çarpmasın
            m_ = Y.olu_kaynakli.get(uc, 1) + 2
            for k_ in range(m_):
                j = k_ if idx == 0 else n - 1 - k_
                if 0 <= j < n:
                    for e in self._etiketler(gv, {secilen_parca} if secilen_parca else None):
                        self._dislama_ekle(Y.etiketler[j], e)

    def _govde_uzaklik(self, gv: _Govde, p, tol):
        """(en kısa uzaklık, en yakın parça id)"""
        en, en_p = float("inf"), None
        for pid in gv.parcalar:
            Vw, F = self._ag(pid)
            if len(Vw) == 0:
                continue
            lo, hi = Vw.min(0) - tol, Vw.max(0) + tol
            if np.any(p < lo) or np.any(p > hi):
                continue
            d = ag_uzaklik(p, Vw, F)
            if d < en:
                en, en_p = d, pid
        return en, en_p

    # -------------------------------------------------- temas dışlama

    def _baslangic_girisimi(self):
        """t=0'da derin iç içe geçen çiftleri bul; aralarındaki teması kapat."""
        try:
            self.sys.Setup()
            self.sys.ComputeCollisions()
            rap = _TemasRapor()
            self.sys.GetContactContainer().ReportAllContacts(rap)
        except Exception as e:  # pragma: no cover
            self.uyarilar.append(f"Başlangıç temas denetimi yapılamadı: {e}")
            return
        esik = -max(5 * self.r_supur, 1e-4 * self.olcek)
        en_derin: dict[tuple[int, int], float] = {}
        for a, b, d in rap.kayit:
            if d < esik:
                k = (min(a, b), max(a, b))
                en_derin[k] = min(en_derin.get(k, 0.0), d)
        yay_etiket = {}
        for y in self.yaylar.values():
            for e in y.etiketler:
                yay_etiket[e] = y.pid
        rijit_bildirim = {}
        yay_bildirim: dict[tuple[str, str], float] = {}
        for (a, b), d in en_derin.items():
            if (a, b) in self.dislama or (a, b) in self._komsu_dislama or (b, a) in self._komsu_dislama:
                continue
            self.dislama.add((a, b))
            ya, yb = yay_etiket.get(a), yay_etiket.get(b)
            if ya and yb:
                continue  # aynı yayın kendi telleri: bilgi gerekmez
            if ya or yb:
                ypid = ya or yb
                diger = b if ya else a
                ad = self._etiket_adi(diger)
                yay_bildirim[(ypid, ad)] = min(yay_bildirim.get((ypid, ad), 0), d)
            else:
                rijit_bildirim[(self._etiket_adi(a), self._etiket_adi(b))] = d
        for (x, y_), d in rijit_bildirim.items():
            self.uyarilar.append(
                f"{x} ile {y_} başlangıçta iç içe ({abs(d) * 1000:.2f} mm); aralarındaki temas kapatıldı.")
        for (ypid, ad), d in yay_bildirim.items():
            if ad == self.parca[ypid].name:
                continue
            # kaynaklı uçta doğal: bildirmeye gerek yok, değilse bildir
            self.uyarilar.append(
                f"{self.parca[ypid].name}: {ad} ile başlangıçta iç içe ({abs(d) * 1000:.2f} mm); "
                "o bölgedeki tel teması kapatıldı.")

    def _etiket_adi(self, etiket: int) -> str:
        for g in self.govdeler.values():
            for p, e in g.parca_etiket.items():
                if e == etiket and g.anahtar is None:
                    return self.parca[p].name
            if g.etiket == etiket:
                if g.anahtar is None:
                    return "Sabit parçalar"
                return " + ".join(self.parca[p].name for p in g.parcalar[:2]) + ("…" if len(g.parcalar) > 2 else "")
        for y in self.yaylar.values():
            if etiket in y.etiketler:
                return self.parca[y.pid].name
        return f"#{etiket}"

    def _aileleri_ata(self):
        """Dışlanan çiftleri çarpışma aileleriyle ayır; artanı geri çağrıyla."""
        kenarlar = set(self.dislama)
        komsu: dict[int, set] = {}
        for a, b in kenarlar:
            komsu.setdefault(a, set()).add(b)
            komsu.setdefault(b, set()).add(a)
        aile: dict[int, int] = {}
        kalan = {k: set(v) for k, v in komsu.items()}
        while len(aile) < _AILE_SAYISI:
            aday = max(kalan.items(), key=lambda kv: len(kv[1]), default=None)
            if aday is None or not aday[1]:
                break
            v = aday[0]
            aile[v] = len(aile) + 1
            for u in list(kalan[v]):
                kalan[u].discard(v)
            kalan[v] = set()
        maske: dict[int, int] = {}
        artan = set()
        for a, b in kenarlar:
            if a in aile:
                maske[b] = maske.get(b, 0x7FFF) & ~(1 << aile[a])
            elif b in aile:
                maske[a] = maske.get(a, 0x7FFF) & ~(1 << aile[b])
            else:
                artan.add((a, b))
        for e, f in aile.items():
            body = self.etiket_govde[e]
            body.GetCollisionModel().SetFamily(f)
        for e, m in maske.items():
            body = self.etiket_govde[e]
            if body.GetCollisionModel() is not None:
                body.GetCollisionModel().SetFamilyMask(int(m))
        artan |= {(min(a, b), max(a, b)) for a, b in self._komsu_dislama}
        self._artan_dislama = artan
        self._cb = None
        if artan:
            self._cb = _DislamaCB(artan)
            self.sys.GetContactContainer().RegisterAddContactCallback(self._cb)
        self.aile_sayisi = len(aile)

    # --------------------------------------------------------- ayarlar

    def yercekimi_ayarla(self, acik: bool):
        self.yercekimi = bool(acik)
        g = -9.81 * self.up if self.yercekimi else np.zeros(3)
        self.sys.SetGravitationalAcceleration(_vek(g))
        for y in getattr(self, "yaylar", {}).values():
            self._denge_uygula(y)
        for gv in getattr(self, "govdeler", {}).values():
            self._denge_uygula(gv)

    def _denge_uygula(self, y):
        g = 9.81 * self.up if self.yercekimi else np.zeros(3)
        for bd, idx, dm in getattr(y, "denge", ()):
            bd.EmptyAccumulator(idx)
            if self.yercekimi:
                # kütle merkezinden: ChBodyAuxRef'te GetPos referans çerçevesidir, KM değil
                km = bd.GetFrameCOMToAbs().GetPos() if hasattr(bd, "GetFrameCOMToAbs") else bd.GetPos()
                bd.AccumulateForce(idx, _vek(g * dm), km, False)

    @property
    def zaman(self) -> float:
        return float(self.sys.GetChTime())

    # --------------------------------------------------------- sürücüler

    def _govde_bul(self, pid):
        """Parça id -> (ChBody, _Govde|None, _Yay|None)."""
        if pid in self.body_of:
            k = self.body_of[pid]
            g = self.govdeler[k]
            return g.body, g, None
        if pid in self.yaylar:
            return None, None, self.yaylar[pid]
        return None, None, None

    def surucu_ekle(self, d: dict) -> dict:
        d = dict(d)
        if not d.get("id"):
            self._surucu_sayac += 1
            d["id"] = f"d{self._surucu_sayac}"
            while d["id"] in self.suruculer:
                self._surucu_sayac += 1
                d["id"] = f"d{self._surucu_sayac}"
        else:
            try:
                self._surucu_sayac = max(self._surucu_sayac, int(str(d["id"]).lstrip("d")))
            except ValueError:
                pass
        kind = d.get("kind", "motor")
        mode = d.get("mode") or ("speed" if kind == "motor" else "force")
        d["mode"] = mode
        d.setdefault("enabled", True)
        d.setdefault("value", 30.0 if mode == "speed" else 1.0)
        pid = d.get("part")
        body, gv, yy = self._govde_bul(pid)
        kayit = {"veri": d, "link": None, "fn": None, "idx": None, "acilis": self.zaman}
        J = None
        if d.get("joint") and d["joint"] in self.mafsallar:
            J = self.mafsallar[d["joint"]][0]
        elif kind == "motor" and gv is not None and gv.anahtar is not None:
            # mafsal verilmediyse: bu gövdenin döner/silindirik mafsalı (zemine olan önce)
            adaylar = []
            for jid, (Jx, _) in self.mafsallar.items():
                if Jx.kind in ("revolute", "cylindrical") and gv.anahtar in (Jx.a, Jx.b):
                    diger_x = Jx.b if Jx.a == gv.anahtar else Jx.a
                    sira = (0 if diger_x is None else 1, 0 if Jx.kind == "revolute" else 1)
                    adaylar.append((sira, jid, Jx))
            if adaylar:
                _, d["joint"], J = min(adaylar, key=lambda a: a[0])
        if kind == "motor":
            if gv is None or gv.anahtar is None:
                raise ValueError("Motor yalnız hareketli bir rijit parçaya eklenebilir.")
            diger = None
            if J is not None:
                eks = J.axis if J.axis is not None else J.rot[:, 2]
                d["point"] = [float(x) for x in J.origin]
                d["dir"] = [float(x) for x in eks]
                diger = J.b if J.a == gv.anahtar else J.a
            nokta = np.asarray(d.get("point") or _dizi(gv.body.GetPos()), float)
            yon = np.asarray(d.get("dir") or [0, 0, 1], float)
            yon = yon / max(np.linalg.norm(yon), 1e-12)
            d["point"], d["dir"] = nokta.tolist(), yon.tolist()
            gd = self.govdeler.get(diger, self.zemin)
            if mode == "torque":
                L = ch.ChLinkMotorRotationTorque()
                fn = ch.ChFunctionConst(0.0)
                L.SetTorqueFunction(fn)
            else:
                L = ch.ChLinkMotorRotationSpeed()
                fn = ch.ChFunctionConst(0.0)
                L.SetSpeedFunction(fn)
                L.AvoidAngleDrift(False)
            L.SetSpindleConstraint(ch.ChLinkMotorRotation.SpindleConstraint_FREE)
            L.Initialize(gv.body, gd.body, ch.ChFramed(_vek(nokta), _chq(mat_quat(z_cercevesi(yon)))))
            self.sys.Add(L)
            kayit.update(link=L, fn=fn, govde=gv)
        elif kind == "force":
            if yy is not None:
                nokta = np.asarray(d.get("point"), float)
                body = self._en_yakin_tel(yy, nokta)
            elif gv is None or gv.anahtar is None:
                raise ValueError("Kuvvet yalnız hareketli bir parçaya uygulanabilir.")
            nokta = np.asarray(d.get("point") or _dizi(body.GetPos()), float)
            yon = np.asarray(d.get("dir") or (-self.up), float)
            yon = yon / max(np.linalg.norm(yon), 1e-12)
            d["point"], d["dir"] = nokta.tolist(), yon.tolist()
            idx = body.AddAccumulator()
            kayit.update(body=body, idx=idx, yerel=self._yerel_nokta(body, nokta), ilk=nokta.copy())
        else:
            raise ValueError(f"Bilinmeyen sürücü türü: {kind}")
        d.setdefault("label", ("Motor " if kind == "motor" else "Kuvvet ") + d["id"].lstrip("d"))
        self.suruculer[d["id"]] = kayit
        self._surucu_uygula(kayit, zorla=True)
        return d

    def surucu_guncelle(self, sid: str, **degisim) -> dict:
        k = self.suruculer.get(sid)
        if k is None:
            raise KeyError(sid)
        d = dict(k["veri"])
        eski_mod = d.get("mode")
        acik_onceki = d.get("enabled", True)
        for a in ("value", "mode", "enabled", "label", "dir", "point"):
            if a in degisim and degisim[a] is not None:
                d[a] = degisim[a]
        if d.get("mode") != eski_mod or "dir" in degisim or "point" in degisim:
            self.surucu_sil(sid)
            return self.surucu_ekle(d)
        k["veri"] = d
        if d.get("enabled", True) and not acik_onceki:
            k["acilis"] = self.zaman
        self._surucu_uygula(k, zorla=True)
        return d

    def surucu_sil(self, sid: str):
        k = self.suruculer.pop(sid, None)
        if k is None:
            return
        if k.get("link") is not None:
            self.sys.RemoveLink(k["link"])
        if k.get("idx") is not None:
            k["body"].EmptyAccumulator(k["idx"])

    def _surucu_uygula(self, k, zorla=False):
        d = k["veri"]
        t = self.zaman
        rampa = min(1.0, max(0.0, (t - k["acilis"]) / _RAMPA))
        if not zorla and rampa >= 1.0 and k.get("_tam") and k.get("kind_force") is False:
            return
        acik = bool(d.get("enabled", True))
        v = float(d.get("value") or 0.0) * rampa if acik else 0.0
        if k.get("link") is not None:
            k["kind_force"] = False
            L = k["link"]
            if d["mode"] == "speed":
                L.SetDisabled(not acik)
                k["fn"].SetConstant(v * 2 * math.pi / 60.0)
            else:
                k["fn"].SetConstant(v)
            k["_tam"] = rampa >= 1.0
        else:
            k["kind_force"] = True
            b = k["body"]
            b.EmptyAccumulator(k["idx"])
            if acik and v != 0.0:
                p = self._dunya_nokta(b, k["yerel"])
                b.AccumulateForce(k["idx"], _vek(np.asarray(d["dir"]) * v), _vek(p), False)

    def _suruculeri_uygula(self):
        for k in self.suruculer.values():
            if k.get("link") is not None and k.get("_tam"):
                continue
            self._surucu_uygula(k)

    @staticmethod
    def _yerel_nokta(body, p):
        fr = body.GetFrameRefToAbs() if hasattr(body, "GetFrameRefToAbs") else body.GetFrameCOMToAbs()
        R = quat_mat(_qdizi(fr.GetRot()))
        return R.T @ (np.asarray(p, float) - _dizi(fr.GetPos()))

    @staticmethod
    def _dunya_nokta(body, yerel):
        fr = body.GetFrameRefToAbs() if hasattr(body, "GetFrameRefToAbs") else body.GetFrameCOMToAbs()
        R = quat_mat(_qdizi(fr.GetRot()))
        return R @ yerel + _dizi(fr.GetPos())

    def _en_yakin_tel(self, yy: _Yay, p):
        en, sec = float("inf"), yy.parcalar[0]
        for b in yy.parcalar:
            d = np.linalg.norm(_dizi(b.GetPos()) - p)
            if d < en:
                en, sec = d, b
        return sec

    def surucu_olcum(self) -> dict:
        out = {}
        for sid, k in self.suruculer.items():
            d = k["veri"]
            try:
                if k.get("link") is not None:
                    if d["mode"] == "speed":
                        out[sid] = {"value": float(k["link"].GetMotorTorque()), "unit": "N·m"}
                    else:
                        out[sid] = {"value": float(k["link"].GetMotorAngleDt()) * 60 / (2 * math.pi),
                                    "unit": "dev/dk"}
                else:
                    p = self._dunya_nokta(k["body"], k["yerel"])
                    out[sid] = {"value": float(np.dot(p - k["ilk"], d["dir"])) * 1000, "unit": "mm"}
            except Exception:
                pass
        return out

    # ------------------------------------------------------- fare ile çekme

    def surukle_basla(self, pid: str, nokta) -> bool:
        """Parçayı tutulan noktasından bir "el"e (yay + sönümleyici) bağlar.

        El, fareyi sınırlı hızla izler (SURUKLE_HIZ) ve parçaya en çok
        F_max kadar kuvvet uygular. Eskiden kuvvet sınırı yay sertliğinden
        türetiliyordu (örnekte 23 g'lık dişliye ~380 N): dişler birbirine
        geçip model patlıyordu. F_max artık temasın o hassasiyette
        taşıyabileceği kuvvetle sınırlı (bkz. _surukle_kuvvet_siniri).
        """
        self._surukle_kaldir()
        nokta = np.asarray(nokta, float)
        body, gv, yy = self._govde_bul(pid)
        if yy is not None:
            body = self._en_yakin_tel(yy, nokta)
            m = yy.kutle
        elif gv is not None and gv.anahtar is not None:
            m = gv.kutle
        else:
            return False
        F = self._surukle_kuvvet_siniri()
        if yy is not None:
            F = min(F, self._tel_kuvvet_siniri(yy))
        k = max(F / (SURUKLE_GERILME * self.L), m * (2 * math.pi * 8.0) ** 2)
        c = 2.0 * math.sqrt(k * m)
        self.fare.SetPos(_vek(nokta))
        self.fare.SetPosDt(ch.ChVector3d(0, 0, 0))
        yuk = ch.ChLoadContainer()
        ld = ch.ChLoadBodyBodyBushingSpherical(body, self.fare, ch.ChFramed(_vek(nokta)),
                                               ch.ChVector3d(k, k, k), ch.ChVector3d(c, c, c))
        yuk.Add(ld)
        self.sys.Add(yuk)
        self.surukle = {"body": body, "yerel": self._yerel_nokta(body, nokta), "hedef": nokta.copy(),
                        "capa": nokta.copy(), "yuk": yuk, "k": k, "F": F, "dmax": F / k,
                        "hiz": SURUKLE_HIZ * self.L}
        return True

    def _surukle_kuvvet_siniri(self) -> float:
        """Elin en büyük kuvveti (N).

        Hertz temasında belli bir iz derinliğini (model boyuna oranla) aşmadan
        taşınan kuvvet ~ E·L² ile ölçeklenir: hassasiyet arttıkça temas sertleşir,
        el de güçlenir. Ayrıca insan elinin makul sınırı (ağır mekanizmada
        ağırlığın birkaç katı) aşılmaz.
        """
        olcek = (self.L / 0.1) ** 2
        F_temas = SURUKLE_F_TEMAS * (float(self.A.temas_E) / 1e7) * olcek
        m_top = sum(g.kutle for k, g in self.govdeler.items() if k is not None)
        F_el = max(SURUKLE_F_EL * olcek, 5.0 * m_top * 9.81)
        return float(min(F_temas, F_el))

    def _tel_kuvvet_siniri(self, yy) -> float:
        """Yay teli tutulunca el kuvveti: telin temasının taşıyabileceği kadar.

        İnce tel (ör. 0,8 mm) kaba hassasiyette 30 N ile çekilince karşı parçanın
        içinden geçip patlıyordu (ölçüldü). Hertz: ~SURUKLE_TEL_KURE küre, her biri
        tel yarıçapının yarısı kadar ezilince taşıdığı kuvvet.
        """
        r = max(0.5 * float(yy.tel_d or 0.0), 1e-6)
        nu2 = 1 - 0.3 ** 2
        E_t = float(self.A.temas_E)
        E_eff = 1.0 / (nu2 / (E_t * YAY_TEMAS_E_ORAN) + nu2 / E_t)
        return float(SURUKLE_TEL_KURE * (4.0 / 3.0) * E_eff * math.sqrt(r) * (0.5 * r) ** 1.5)

    def surukle_tasi(self, hedef):
        if self.surukle is not None and "birak_t" not in self.surukle:
            self.surukle["hedef"] = np.asarray(hedef, float)

    def surukle_bitir(self, yumusak: bool = True):
        """Fare bırakıldı: el kuvveti SURUKLE_BIRAKMA içinde sıfıra iner, sonra kalkar."""
        s = self.surukle
        if s is None:
            return
        if yumusak and SURUKLE_BIRAKMA > 0:
            if "birak_t" not in s:
                s["birak_t"], s["birak_F"] = self.zaman, s["F"]
            return
        self._surukle_kaldir()

    def _surukle_kaldir(self):
        if self.surukle is not None:
            try:
                self.sys.RemoveOtherPhysicsItem(self.surukle["yuk"])
            except Exception:
                self.sys.Remove(self.surukle["yuk"])
            self.fare.SetPosDt(ch.ChVector3d(0, 0, 0))
            self.surukle = None

    def _surukle_uygula(self, dt: float):
        """Eli bir adım ilerlet: hedefe sınırlı hızla yürü, parçadan F_max/k'dan uzaklaşma."""
        s = self.surukle
        p = self._dunya_nokta(s["body"], s["yerel"])
        if "birak_t" in s:
            oran = 1.0 - (self.zaman - s["birak_t"]) / SURUKLE_BIRAKMA
            if oran <= 0.0:
                self._surukle_kaldir()
                return
            s["F"] = s["birak_F"] * oran
            s["dmax"] = s["F"] / s["k"]
            s["hedef"] = p
        a0 = s["capa"]
        d = s["hedef"] - a0
        n = float(np.linalg.norm(d))
        adim = s["hiz"] * dt
        if n > adim:
            d *= adim / n
        a = a0 + d
        e = a - p
        n = float(np.linalg.norm(e))
        if n > s["dmax"]:
            a = p + e * (s["dmax"] / n)
        s["capa"] = a
        self.fare.SetPos(_vek(a))
        # elin hızı: sönüm göreli hıza etki etsin (yoksa parça hareket ederken frenlenir)
        self.fare.SetPosDt(_vek((a - a0) / max(dt, 1e-12)))

    def _surukle_sifirla(self):
        """Geri dönüşten sonra: eli parçanın üstüne koy, kuvveti yarıya indir."""
        s = self.surukle
        if s is None:
            return
        if "birak_t" in s:
            self._surukle_kaldir()
            return
        p = self._dunya_nokta(s["body"], s["yerel"])
        s["capa"] = p.copy()
        s["F"] *= 0.5
        s["dmax"] = s["F"] / s["k"]
        self.fare.SetPos(_vek(p))
        self.fare.SetPosDt(ch.ChVector3d(0, 0, 0))

    # --------------------------------------------------------- adımlama

    def ilerle(self, sim_sure: float, duvar_butce: float = 0.03) -> float:
        """En çok sim_sure kadar benzetim zamanı, en çok duvar_butce saniye.

        Dönen: ilerlenen benzetim zamanı.
        """
        if self.durdu:
            return 0.0
        t0 = time.perf_counter()
        t_basla = self.zaman
        hedef = t_basla + sim_sure
        sayac = 0
        while self.zaman < hedef - 1e-12:
            self._suruculeri_uygula()
            if self.surukle is not None:
                self._surukle_uygula(self.dt)
            self.sys.DoStepDynamics(self.dt)
            self.adim_sayisi += 1
            sayac += 1
            if self._cerr.hata != self._cerr_say:
                # LU ayrıştırması başarısız (tekil matris): QR'ye geç, son sağlam ana dön
                self._cerr_say = self._cerr.hata
                if self._qr_gec():
                    return self.zaman - t_basla
            if sayac % 50 == 0 and not self._saglikli():
                self._kurtar()
                return self.zaman - t_basla
            if self._qr_bitis is not None and self.zaman >= self._qr_bitis:
                self._lu_don()
            if time.perf_counter() - t0 > duvar_butce:
                break
        if not self._saglikli():
            self._kurtar()
        elif self.zaman - self._son_anlik_t >= 0.05:
            self._anlik_al()
            # kararsızlık geçtiyse adımı kademe kademe geri büyüt (yoksa bir kez
            # sarsılan model sonsuza dek yavaş kalıyordu)
            if self.dt < self.A.dt and self.zaman - self._kucultme_t >= DT_TOPARLANMA:
                self.dt = min(self.A.dt, self.dt * 2.0)
                self._kucultme_t = self.zaman
        return self.zaman - t_basla

    def adim(self):
        """Tek bir zaman adımı (adım adım ilerletme düğmesi için)."""
        return self.ilerle(self.dt * 0.999, 1.0)

    def _saglikli(self) -> bool:
        vmax = max(20.0, 200.0 * self.L)
        sinir = 20.0 * self.L
        for b, p0 in zip(self.hareketli, self._baslangic_konum):
            p = b.GetPos()
            v = b.GetPosDt()
            x, y, z = p.x, p.y, p.z
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                return False
            if abs(x - p0[0]) > sinir or abs(y - p0[1]) > sinir or abs(z - p0[2]) > sinir:
                return False
            if not (abs(v.x) < vmax and abs(v.y) < vmax and abs(v.z) < vmax):
                return False
        return True

    def _anlik_al(self, zorla=False):
        veri = []
        for b in self.hareketli:
            veri.append((ch.ChVector3d(b.GetPos()), ch.ChQuaterniond(b.GetRot()),
                         ch.ChVector3d(b.GetPosDt()), ch.ChVector3d(b.GetAngVelLocal())))
        self._anliklar.append((self.zaman, self.adim_sayisi, veri))
        self._anliklar = self._anliklar[-3:]
        self._son_anlik_t = self.zaman

    def _cozucu_kur(self, tur: str):
        self.cozucu = tur
        self.sys.SetSolver(ch.ChSolverSparseLU() if tur == "lu" else ch.ChSolverSparseQR())

    def _qr_gec(self) -> bool:
        """LU şüpheli: seyrek QR'ye geç, en son sağlam ana dön (adım küçülmez).

        Dönen: geçiş yapıldıysa True (zaten QR'deyse False).
        """
        if self.cozucu != "lu":
            return False
        log.info("LU çözücüsü başarısız/kararsız (t=%.4f); seyrek QR'ye geçildi", self.zaman)
        self._cozucu_kur("qr")
        self._lu_deneme += 1
        self._qr_bitis = None if self._lu_deneme >= 3 else self.zaman + 0.5
        self._geri_don(self._anliklar[-1] if self._anliklar else None, yari=False)
        return True

    def _lu_don(self):
        self._qr_bitis = None
        self._cozucu_kur("lu")

    def _kurtar(self):
        """Kararsızlık: son sağlam ana dön, adımı yarıya indir.

        LU çözücüsündeysek önce QR'ye geçmek yeter (tekil matriste LU çöp
        çözüm verebiliyor); adım yalnız QR'de de bozulursa küçülür.
        """
        if self._qr_gec():
            return
        an = None
        if self._anliklar:
            an = self._anliklar[0] if len(self._anliklar) > 1 else self._anliklar[-1]
        self._geri_don(an, yari=True)

    def _geri_don(self, an, yari: bool):
        if an is None:
            self.durdu = True
            self._olaylar.append(("error", "Model kararsız; durduruldu."))
            return
        t, n, veri = an
        for b, (p, q, v, w) in zip(self.hareketli, veri):
            b.SetPos(p)
            b.SetRot(q)
            b.SetPosDt(v)
            b.SetAngVelLocal(w)
            b.SetPosDt2(ch.ChVector3d(0, 0, 0))
            b.SetAngAccLocal(ch.ChVector3d(0, 0, 0))
        self.sys.SetChTime(t)
        # Kısıt ihlalleri, Jacobian'lar ve yük çerçeveleri Update'te hesaplanır ve
        # bir sonraki adım bunları kullanır. Güncellenmezse patlamış durumdan kalan
        # bayat değerler geri dönülen sağlam anı da bozar (ölçüldü).
        self.sys.ForceUpdate()
        _sistem_guncelle(self.sys, t)
        self.adim_sayisi = n
        self._anliklar = [an]
        self._surukle_sifirla()
        if not yari:
            return
        self.dt *= 0.5
        self._kucultme_t = self.zaman
        if self.dt < self.A.dt / 64:
            self.durdu = True
            self._olaylar.append(("error", "Model kararlı çözülemiyor; durduruldu. Hassasiyeti artırmayı "
                                           "ya da başlangıçta iç içe geçen parçaları düzeltmeyi deneyin."))
        else:
            self._olaylar.append(("warn", "Kararsızlık algılandı, adım küçültüldü "
                                          f"({self.dt * 1e6:.0f} µs)."))

    def olaylari_al(self) -> list[tuple[str, str]]:
        o, self._olaylar = self._olaylar, []
        return o

    # --------------------------------------------------------- çıktı

    def kare(self) -> dict:
        bodies = {}
        ref_cache = {}
        for pid, (k, qp, tp) in self._parca_poz.items():
            if k is None:
                q, p = qp, tp
            else:
                if k not in ref_cache:
                    fr = self.govdeler[k].body.GetFrameRefToAbs()
                    ref_cache[k] = (_qdizi(fr.GetRot()), _dizi(fr.GetPos()))
                qr, pr = ref_cache[k]
                q = quat_carp(qr, qp)
                p = pr + quat_mat(qr) @ tp
            bodies[pid] = [round(float(x), 7) for x in (*p, *q)]
        springs = {}
        for pid, y in self.yaylar.items():
            springs[pid] = self.yay_durum(y)
        return {"t": "frame", "time": self.zaman, "step": self.adim_sayisi, "bodies": bodies,
                "springs": springs, "drivers": self.surucu_olcum(),
                "contacts": int(self.sys.GetNumContacts())}

    def yay_noktalari(self, y: _Yay) -> np.ndarray:
        n = len(y.parcalar)
        C = np.empty((n, 3))
        X = np.empty((n, 3))
        for i, b in enumerate(y.parcalar):
            p = b.GetPos()
            C[i] = (p.x, p.y, p.z)
            ax = b.GetRot().GetAxisX()
            X[i] = (ax.x, ax.y, ax.z)
        h = (y.boylar / 2)[:, None]
        a = C - X * h
        bb = C + X * h
        pts = np.empty((n + 1, 3))
        pts[0] = a[0]
        pts[1:-1] = 0.5 * (bb[:-1] + a[1:])
        pts[-1] = bb[-1]
        return pts

    def yay_durum(self, y: _Yay) -> dict:
        pts = self.yay_noktalari(y)
        out = {"pts": np.round(pts, 7).tolist(), "radius": y.cizim_r}
        kuv = None
        eksen = None
        if y.rol == "coil_spring":
            try:
                m = yay.coil_metrics(pts, y.tel_d, y.eksen)
                out.update(length=float(m["length"]), inner_d=float(m["inner_d"]),
                           outer_d=float(m["outer_d"]))
            except Exception:
                pass
            eksen = pts[-1] - pts[0]
            n = np.linalg.norm(eksen)
            eksen = eksen / n if n > 1e-12 else y.eksen
        # tel kesitindeki bileşke kuvvet: statikte her kesitte aynı (= uç yükü)
        fs = []
        bl = getattr(y, "baglar", None) or []
        secili = ()
        if bl:
            # kaynaklı ölü sarımların içindeki bağlar yük taşımaz: ilk etkin bağı oku
            i0 = min(max(y.olu_kaynakli.get("start", 1) - 1, 0), len(bl) - 1)
            i1 = max(min(len(bl) - y.olu_kaynakli.get("end", 1), len(bl) - 1), 0)
            secili = (bl[i0], bl[i1])
        for bg in secili:
            try:
                f = bg.GetForce()
                fw = bg.GetAbsoluteFrameA().GetRot().Rotate(f)
                fs.append(np.array([fw.x, fw.y, fw.z]))
            except Exception:
                pass
        if fs:
            fo = sum(fs) / len(fs)
            if eksen is not None:
                kuv = float(np.dot(fo, eksen))       # + basma, - çekme
            else:
                kuv = float(np.linalg.norm(fo))
        if kuv is not None and math.isfinite(kuv):
            out["force"] = kuv
        return out

    def ozet(self) -> dict:
        """Arayüze giden model bilgisinin fizikten gelen kısmı."""
        joints = []
        for jid, (J, _) in self.mafsallar.items():
            a = self.anahtar_parca.get(J.a)
            b = self.anahtar_parca.get(J.b) if J.b is not None else None
            joints.append({"id": jid, "a": a, "b": b, "kind": J.kind, "label": J.label,
                           "origin": [float(x) for x in J.origin],
                           "axis": None if J.axis is None else [float(x) for x in J.axis],
                           "mates": list(J.mates)})
        yaylar = {}
        for pid, y in self.yaylar.items():
            yaylar[pid] = {"k": y.k, "attach": dict(y.uc_baglanti), "segments": len(y.parcalar),
                           "free_length": y.serbest_boy}
        return {"joints": joints, "skipped_mates": list(self.birlesim.skipped),
                "warnings": list(self.uyarilar), "springs": yaylar, "roles": dict(self.roller),
                "dof": getattr(self.birlesim, "dof", None), "dt": self.dt,
                "families": self.aile_sayisi, "callback_pairs": len(self._artan_dislama)}


# ---------------------------------------------------------------- geometri

def _kutu_agi(x0, x1, t, b) -> ch.ChTriangleMeshConnected:
    """x0..x1 boyunca, y kalınlık t, z genişlik b kutusu (12 üçgen)."""
    y, z = t / 2, b / 2
    V = [(x0, -y, -z), (x1, -y, -z), (x1, y, -z), (x0, y, -z),
         (x0, -y, z), (x1, -y, z), (x1, y, z), (x0, y, z)]
    F = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (3, 7, 6), (3, 6, 2), (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5)]
    tm = ch.ChTriangleMeshConnected()
    cv = tm.GetCoordsVertices()
    ci = tm.GetIndicesVertexes()
    for v in V:
        cv.push_back(ch.ChVector3d(*map(float, v)))
    for f in F:
        ci.push_back(ch.ChVector3i(*f))
    return tm


def _yol_boyu(pts) -> float:
    pts = np.asarray(pts, float)
    return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())


def _yeniden_ornekle(pts, seg) -> np.ndarray:
    pts = np.asarray(pts, float)
    d = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(d)])
    L = s[-1]
    n = max(int(math.ceil(L / max(seg, 1e-12))), 2)
    u = np.linspace(0, L, n + 1)
    return np.column_stack([np.interp(u, s, pts[:, i]) for i in range(3)])


def _uyarlamali_ornekle(pts, teta_max, s_min, s_max) -> np.ndarray:
    """Eğrilik uyarlamalı örnekleme: kıvrımlarda kısa, düz bacaklarda uzun parça."""
    pts = np.asarray(pts, float)
    L = _yol_boyu(pts)
    if L <= 0:
        return pts
    P = _yeniden_ornekle(pts, min(s_min / 4, L / 200))
    T = np.diff(P, axis=0)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-300)
    don = np.arccos(np.clip(np.einsum("ij,ij->i", T[:-1], T[1:]), -1.0, 1.0))
    cikti = [P[0]]
    uz = 0.0
    aci = 0.0
    for i in range(1, len(P)):
        uz += float(np.linalg.norm(P[i] - P[i - 1]))
        if i - 1 < len(don):
            aci += float(don[i - 1])
        if (uz >= s_min and aci >= teta_max) or uz >= s_max:
            cikti.append(P[i])
            uz = 0.0
            aci = 0.0
    if np.linalg.norm(cikti[-1] - P[-1]) > 1e-12:
        if uz < 0.4 * s_min and len(cikti) > 2:
            cikti[-1] = P[-1]
        else:
            cikti.append(P[-1])
    return np.asarray(cikti)


def _ideal_helis(eksen_n, eksen_y, Dm, n, Lf, d, eski=None, el=1) -> np.ndarray:
    a = np.asarray(eksen_y, float)
    a = a / np.linalg.norm(a)
    o = np.asarray(eksen_n, float)
    if eski is not None and len(eski):
        s = (np.asarray(eski) - o) @ a
        o = o + a * float(s.min() - d / 2)
        r0 = np.asarray(eski[0]) - o
        r0 = r0 - a * float(r0 @ a)
        u = r0 / np.linalg.norm(r0) if np.linalg.norm(r0) > 1e-12 else _herhangi_dik(a)
    else:
        u = _herhangi_dik(a)
    v = np.cross(a, u) * (1 if (el or 1) >= 0 else -1)
    N = max(int(n * 48), 16)
    th = np.linspace(0, 2 * math.pi * n, N + 1)
    z = d / 2 + (Lf - d) * th / th[-1]
    R = Dm / 2
    return o + np.outer(np.cos(th) * R, u) + np.outer(np.sin(th) * R, v) + np.outer(z, a)


def _serit_genislik_yonu(Vw, pts) -> np.ndarray:
    """Şerit ağı ve orta çizgiden genişlik yönü (orta çizgiye dik, en uzun yayılım)."""
    pts = np.asarray(pts, float)
    t = pts[-1] - pts[0]
    if np.linalg.norm(t) < 1e-12:
        t = pts[1] - pts[0]
    t = t / np.linalg.norm(t)
    X = np.asarray(Vw, float) - np.asarray(Vw, float).mean(0)
    X = X - np.outer(X @ t, t)
    _, _, Vt = np.linalg.svd(X[:: max(1, len(X) // 4000)], full_matrices=False)
    return Vt[0]
