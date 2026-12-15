"""SOLIDWORKS ilişkilerini (mate) en az sayıda, FAZLALIKSIZ mafsala çevirir.

Neden: fizik katmanı doğrudan seyrek çözücü kullanır; aynı serbestliği iki kez kilitleyen
kısıtlar (ör. eş merkezli + çakışık iki ayrı bağlantı olarak) matrisi tekil yapar.

Yöntem
------
1. Her ilişki, o anki (çözülmüş) dünya konumunda **kısıt satırlarına** çevrilir:
   * öteleme satırı ``("T", d, p)``: p noktasının d yönündeki göreli hızı sıfır;
   * dönme satırı  ``("R", e)``: e ekseni etrafındaki göreli açısal hız sıfır.
2. Satırlar cisim çiftine göre (sırasız) gruplanır; her çift için bir O referans noktası
   (öteleme noktalarının ortalaması) ve karakteristik boy L seçilir. Satırlar 6-vektör
   (burgu/ "wrench") olarak yazılır: öteleme ``[d, ((p-O)/L) x d]``, dönme ``[0, e]``.
   Boyutsuz olduğu için mm ölçeğindeki parçalarda da tolerans doğru çalışır.
3. SVD ile kısıt uzayı C (rank r) bulunur. C'yi tek bir çerçevede eksen-hizalı yazmak
   (Chrono ``ChLinkMateGeneric`` bayrakları) için kuvvet yönleri alt uzayı ile saf tork
   alt uzayı ortak bir dik tabana oturtulur ve tüm kuvvetlerin geçtiği ortak P noktası
   en küçük kareler ile çözülür. Başarılıysa bayrak desenine göre tür adı verilir
   (döner, kayar, silindirik, düzlemsel, küresel, sabit, paralel, genel).
   Başaramazsa (ör. aykırı doğrular) her ilişki kendi çerçevesinde ayrı bağlantı olur ve
   daha önce kabul edilen satırlara bağımlı bayraklar atılır (yine fazlalıksız).
4. Kapalı döngüler (dört çubuk, krank-biyel) için tüm bağlantılardan küresel Jacobian
   kurulur; köprü olmayan (döngüdeki) bağlantıların satırları ve varsa eşleşmeler (dişli
   vb.) incelenir. Fazla satırlar, sol sıfır uzayı kullanılarak hareketliliği değiştirmeden
   açgözlü biçimde serbest bırakılır (ör. döner -> küresel, döner -> silindirik).

Uzunluklar metre, açılar radyan. Bu modül pychrono İÇE AKTARMAZ.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .paket import Entity, Mate, Model

# Tekil değer toleransı (satırlar ~1 normlu, boyutsuz). 1e-4: CAD verisindeki ~1e-4 rad'a
# kadar "neredeyse paralel" eksenler fazlalık sayılır (daha küçüğü mekanizmayı kilitler).
RANK_TOL = 1e-4
ALIGN_TOL = 1e-3          # alt uzay hizalama / ortak nokta artığı toleransı (boyutsuz)
PAR_WARN = math.radians(0.5)   # eksenler bundan fazla paralel değilse uyarı

KIND_TR = {
    "revolute": "Döner", "prismatic": "Kayar", "cylindrical": "Silindirik",
    "planar": "Düzlemsel", "spherical": "Küresel", "fixed": "Sabit",
    "parallel": "Paralel öteleme", "generic": "Genel",
}
MATE_TR = {
    "coincident": "Çakışık", "concentric": "Eş merkezli", "perpendicular": "Dik",
    "parallel": "Paralel", "tangent": "Teğet", "distance": "Mesafe", "angle": "Açı",
    "lock": "Kilit", "gear": "Dişli", "rack_pinion": "Kremayer-pinyon", "screw": "Vida",
    "hinge": "Menteşe", "slot": "Yuva", "width": "Genişlik", "symmetric": "Simetrik",
    "cam": "Kam", "path": "Yol", "universal": "Kardan", "linear_coupler": "Doğrusal bağlayıcı",
    "profile_center": "Profil merkezi", "unknown": "Bilinmeyen",
}
FLAG_NAMES = ("x", "y", "z", "rx", "ry", "rz")
COUPLING_TYPES = ("gear", "rack_pinion", "screw", "linear_coupler")
_KIND_BY_FLAGS = {
    (True, True, True, True, True, False): "revolute",
    (True, True, False, True, True, True): "prismatic",
    (True, True, False, True, True, False): "cylindrical",
    (False, False, True, True, True, False): "planar",
    (True, True, True, False, False, False): "spherical",
    (True, True, True, True, True, True): "fixed",
    (False, False, False, True, True, True): "parallel",
}
_SKIP_REASONS = {
    "symmetric": "Simetrik ilişkisi desteklenmiyor; parçalar ilişkisiz kabul edildi.",
    "cam": "Kam ilişkisi desteklenmiyor; kam teması çarpışmayla çözülür.",
    "path": "Yol ilişkisi desteklenmiyor.",
    "unknown": "Bilinmeyen ilişki türü.",
}


# ---------------------------------------------------------------------------
# Sonuç veri sınıfları
# ---------------------------------------------------------------------------
@dataclass
class Joint:
    """Fizikte tek bir ``ChLinkMateGeneric`` olacak bağlantı.

    ``rot`` sütunları dünya koordinatında çerçevenin x, y, z eksenleri; ``constrained``
    (x, y, z, rx, ry, rz) bu çerçevede. Her iki cisme de AYNI dünya çerçevesi o anki
    konumda bağlanır (değerler zaten sağlanmış durumda).
    """
    id: str
    a: str
    b: str | None
    kind: str
    origin: np.ndarray
    rot: np.ndarray
    constrained: tuple
    axis: np.ndarray | None
    mates: list[str]
    label: str
    relaxed: list[str] = field(default_factory=list)   # döngü için serbest bırakılan bayraklar
    orig_kind: str | None = None                        # gevşetmeden önceki tür
    mate_names: list[str] = field(default_factory=list)

    def rows(self, O=None, L: float = 1.0) -> list[np.ndarray]:
        """Bu bağlantının kısıt satırları (B'nin A'ya göre burgusu, O etrafında, boyutsuz)."""
        O = np.zeros(3) if O is None else np.asarray(O, float)
        out = []
        x = (np.asarray(self.origin, float) - O) / L
        for i, on in enumerate(self.constrained):
            if not on:
                continue
            r = self.rot[:, i % 3]
            out.append(np.r_[r, np.cross(x, r)] if i < 3 else np.r_[np.zeros(3), r])
        return out


@dataclass
class CombineResult:
    joints: list[Joint]
    couplings: list[dict]
    spring_attach: dict[str, list[dict]]
    skipped: list[dict]
    limits: list[dict]
    warnings: list[str]
    dof: int
    suppressed: int = 0
    bodies: list = field(default_factory=list)
    free_bodies: list = field(default_factory=list)
    relaxed_rows: int = 0


class _Skip(Exception):
    """İlişki satır üretmedi; sebep Türkçe."""


# ---------------------------------------------------------------------------
# Geometri yardımcıları
# ---------------------------------------------------------------------------
def _unit(v):
    if v is None:
        return None
    v = np.asarray(v, float)
    n = float(np.linalg.norm(v))
    if not math.isfinite(n) or n < 1e-12:
        return None
    return v / n


def _perp_pair(a):
    """a'ya dik iki birim vektör (u, v) — sağ el: u x v = a."""
    a = _unit(a)
    ref = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = _unit(np.cross(a, ref))
    v = np.cross(a, u)
    return u, v


def _angle(a, b) -> float:
    """İki doğrultu arasındaki açı (yönden bağımsız, 0..pi/2)."""
    c = abs(float(np.dot(a, b)))
    return math.acos(min(1.0, c))


def _proj_on_line(p, c, d):
    return c + d * float(np.dot(p - c, d))


def _closest_points(c1, d1, c2, d2):
    """İki doğrunun en yakın noktaları (paralelse c2'nin d1'e izdüşümü)."""
    w = c1 - c2
    a, b, c = 1.0, float(d1 @ d2), 1.0
    d, e = float(d1 @ w), float(d2 @ w)
    den = a * c - b * b
    if den < 1e-12:
        return _proj_on_line(c2, c1, d1), c2.copy()
    s = (b * e - c * d) / den
    t = (a * e - b * d) / den
    return c1 + s * d1, c2 + t * d2


def _skew(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]], float)


def _T(d, p, slide=None):
    """Öteleme satırı. slide: ("plane", n) -> p düzlem içinde, ("line", a) -> p eksen boyunca
    kaydırılabilir (aynı ilişkinin dönme satırları sayesinde kısıt değişmez)."""
    return ("T", _unit(d), np.asarray(p, float), slide)


def _R(e):
    return ("R", _unit(e), None, None)


def _rows_point(p):
    return [_T((1, 0, 0), p), _T((0, 1, 0), p), _T((0, 0, 1), p)]


def _rows_point_on_axis(a, p):
    u, v = _perp_pair(a)
    return [_T(u, p), _T(v, p)]


def _rows_par(a):
    u, v = _perp_pair(a)
    return [_R(u), _R(v)]


def _rows_axis(a, p):
    u, v = _perp_pair(a)
    sl = ("line", _unit(a))
    return [_T(u, p, sl), _T(v, p, sl)] + _rows_par(a)


def _rows_plane(n, p):
    return [_T(n, p, ("plane", _unit(n)))] + _rows_par(n)


# ---------------------------------------------------------------------------
# Varlık normalleştirme
# ---------------------------------------------------------------------------
@dataclass
class _E:
    part: str | None
    kind: str
    p: np.ndarray | None
    d: np.ndarray | None
    r: float | None
    cat: str            # plane | axis | circle | point | sphere | other | bad
    body: str | None = None


_AX = ("axis", "circle")       # yönlü eksen taşıyanlar
_PT = ("point", "sphere")      # nokta gibi davrananlar


def _clean_entity(e: Entity) -> _E:
    p = None if e.point is None else np.asarray(e.point, float)
    if p is not None and (p.shape != (3,) or not np.isfinite(p).all()):
        p = None
    d = _unit(e.dir) if e.dir is not None else None
    if d is not None and not np.isfinite(d).all():
        d = None
    r = e.radius if (e.radius is not None and math.isfinite(e.radius)) else None
    k = (e.kind or "other").lower()
    if k == "plane":
        cat = "plane" if (p is not None and d is not None) else "bad"
    elif k in ("line", "cylinder", "cone"):
        cat = "axis" if (p is not None and d is not None) else "bad"
    elif k == "circle":
        cat = "circle" if (p is not None and d is not None) else ("point" if p is not None else "bad")
    elif k == "sphere":
        cat = "sphere" if p is not None else "bad"
    elif k == "point":
        cat = "point" if p is not None else "bad"
    else:
        cat = "other"
    return _E(e.part, k, p, d, r, cat)


def _dir_of(e: _E):
    """('n', normal) düzlem; ('a', eksen) doğru/silindir/daire."""
    if e.cat == "plane":
        return "n", e.d
    if e.cat in _AX:
        return "a", e.d
    return None, None


# ---------------------------------------------------------------------------
# İlişki türü -> satırlar
# ---------------------------------------------------------------------------
class _Ctx:
    def __init__(self, mate: Mate, warnings: list[str]):
        self.mate = mate
        self.warnings = warnings

    def warn(self, msg: str):
        self.warnings.append(f"'{self.mate.name}': {msg}")


_ORDER = {"plane": 0, "axis": 1, "circle": 2, "sphere": 3, "point": 3}


def _sorted2(a: _E, b: _E):
    if _ORDER.get(a.cat, 9) > _ORDER.get(b.cat, 9):
        return b, a
    return a, b


def _check_bad(*ents):
    for e in ents:
        if e.cat == "bad":
            raise _Skip(f"Varlık geometrisi eksik ({e.kind}: nokta/yön yok).")


def _h_concentric(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    A, B = a.cat in _AX, b.cat in _AX
    if A and B:
        ang = _angle(a.d, b.d)
        if ang > PAR_WARN:
            ctx.warn(f"eksenler paralel değil ({math.degrees(ang):.2f}°); ilk eksen kullanıldı.")
        p = _proj_on_line(b.p, a.p, a.d)
        return _rows_axis(a.d, p)
    if A and b.cat in _PT:
        return _rows_point_on_axis(a.d, b.p)
    if B and a.cat in _PT:
        return _rows_point_on_axis(b.d, a.p)
    if a.cat in _PT and b.cat in _PT:
        return _rows_point((a.p + b.p) / 2)
    raise _Skip(f"Eş merkezli: desteklenmeyen geometri ({a.kind}–{b.kind}).")


def _h_coincident(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    a, b = _sorted2(a, b)
    ca, cb = a.cat, b.cat
    if ca == "plane":
        n = a.d
        if cb == "plane":
            if _angle(a.d, b.d) > PAR_WARN:
                ctx.warn("düzlemler paralel değil; ilk düzlem kullanıldı.")
            return _rows_plane(n, b.p)
        if cb in _PT:
            return [_T(n, b.p)]
        if cb == "axis":
            l = b.d
            e = np.cross(n, l)
            if np.linalg.norm(e) < 1e-6:
                ctx.warn("doğru düzleme dik; yalnız nokta-düzlem kısıtı uygulandı.")
                return [_T(n, b.p)]
            if abs(float(n @ l)) > math.sin(PAR_WARN):
                ctx.warn("doğru düzlemde değil; en yakın yorum kullanıldı.")
            return [_T(n, b.p), _R(e)]
        if cb == "circle":
            return _rows_plane(n, b.p)
    elif ca == "axis":
        if cb == "axis":
            if _angle(a.d, b.d) > PAR_WARN:
                ctx.warn("doğrular paralel değil; ilk doğru kullanıldı.")
            return _rows_axis(a.d, _proj_on_line(b.p, a.p, a.d))
        if cb == "circle":
            ctx.warn("doğru–daire çakışıklığı: daire merkezi doğru üzerinde kabul edildi.")
            return _rows_point_on_axis(a.d, b.p)
        if cb in _PT:
            return _rows_point_on_axis(a.d, b.p)
    elif ca == "circle":
        if cb == "circle":
            return _rows_point(b.p) + _rows_par(a.d)
        if cb in _PT:
            w = b.p - a.p
            rad = w - a.d * float(w @ a.d)
            rr = a.r or float(np.linalg.norm(rad))
            if np.linalg.norm(rad) < 1e-3 * max(rr, 1e-9):
                return _rows_point(b.p)
            return [_T(a.d, b.p), _T(rad, b.p)]
    elif ca in _PT and cb in _PT:
        return _rows_point((a.p + b.p) / 2)
    raise _Skip(f"Çakışık: desteklenmeyen geometri ({a.kind}–{b.kind}).")


def _h_parallel(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    ta, da = _dir_of(a)
    tb, db = _dir_of(b)
    if da is None or db is None:
        raise _Skip(f"Paralel: yön taşımayan varlık ({a.kind}–{b.kind}).")
    if ta == tb or "circle" in (a.cat, b.cat):
        return _rows_par(da)
    n, l = (da, db) if ta == "n" else (db, da)
    e = np.cross(n, l)
    if np.linalg.norm(e) < 1e-6:
        raise _Skip("Paralel: doğru düzleme dik duruyor (geometri tutarsız).")
    return [_R(e)]


def _h_perpendicular(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    ta, da = _dir_of(a)
    tb, db = _dir_of(b)
    if da is None or db is None:
        raise _Skip(f"Dik: yön taşımayan varlık ({a.kind}–{b.kind}).")
    if ta != tb and "circle" not in (a.cat, b.cat):
        # doğru düzleme dik => doğru normale paralel
        if _angle(da, db) > PAR_WARN:
            ctx.warn("doğru düzleme tam dik değil.")
        return _rows_par(da)
    e = np.cross(da, db)
    if np.linalg.norm(e) < 1e-6:
        raise _Skip("Dik: yönler paralel duruyor (geometri tutarsız).")
    return [_R(e)]


def _h_angle(a: _E, b: _E, ctx: _Ctx, limit: bool):
    _check_bad(a, b)
    ta, da = _dir_of(a)
    tb, db = _dir_of(b)
    if da is None or db is None:
        raise _Skip(f"Açı: yön taşımayan varlık ({a.kind}–{b.kind}).")
    e = np.cross(da, db)
    if limit:
        return []
    if ta != tb and "circle" not in (a.cat, b.cat) and np.linalg.norm(e) < 1e-6:
        return _rows_par(da)    # doğru normale paralel (90°)
    if np.linalg.norm(e) < 1e-6:
        ctx.warn("açı 0°/180°; paralel gibi uygulandı.")
        return _rows_par(da)
    return [_R(e)]


def _as_point(e: _E) -> _E:
    if e.cat in ("circle", "sphere"):
        return _E(e.part, e.kind, e.p, None, e.r, "point", e.body)
    return e


def _h_distance(a: _E, b: _E, ctx: _Ctx, limit: bool):
    _check_bad(a, b)
    a, b = _sorted2(_as_point(a) if a.cat == "circle" else a, _as_point(b) if b.cat == "circle" else b)
    ca, cb = a.cat, b.cat
    if ca == "plane":
        n = a.d
        if cb == "plane":
            return (_rows_par(n) if limit else _rows_plane(n, b.p))
        if cb in _PT:
            return [] if limit else [_T(n, b.p)]
        if cb == "axis":
            e = np.cross(n, b.d)
            if np.linalg.norm(e) < 1e-6:
                return [] if limit else [_T(n, b.p)]
            return [_R(e)] if limit else [_T(n, b.p), _R(e)]
    if ca == "axis" and cb == "axis":
        par = _angle(a.d, b.d) < PAR_WARN
        pa, pb = _closest_points(a.p, a.d, b.p, b.d)
        if par:
            w = pb - pa
            if np.linalg.norm(w) < 1e-12:
                rows = _rows_point_on_axis(a.d, pb)
            else:
                rows = [_T(w, pb)]
            rot = _rows_par(a.d) if (a.kind == "cylinder" and b.kind == "cylinder") else []
            return rot if limit else rows + rot
        return [] if limit else [_T(np.cross(a.d, b.d), pb)]
    if ca == "axis" and cb in _PT:
        w = b.p - _proj_on_line(b.p, a.p, a.d)
        if limit:
            return []
        if np.linalg.norm(w) < 1e-12:
            return _rows_point_on_axis(a.d, b.p)
        return [_T(w, b.p)]
    if ca in _PT and cb in _PT:
        if limit:
            return []
        w = b.p - a.p
        if np.linalg.norm(w) < 1e-12:
            return _rows_point(b.p)
        return [_T(w, b.p)]
    raise _Skip(f"Mesafe: desteklenmeyen geometri ({a.kind}–{b.kind}).")


def _h_tangent(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    a, b = _sorted2(a, b)
    ka, kb = a.kind, b.kind
    if "cone" in (ka, kb) or "other" in (a.cat, b.cat):
        raise _Skip("Teğet: bu yüzey türü desteklenmiyor (temas çarpışmayla çözülür).")
    if a.cat == "plane":
        n = a.d
        if b.cat == "axis":           # silindir/doğru düzleme teğet: eksen düzleme paralel
            e = np.cross(b.d, n)
            if np.linalg.norm(e) < 1e-6:
                raise _Skip("Teğet: silindir ekseni düzleme dik (geometri tutarsız).")
            if abs(float(b.d @ n)) > math.sin(PAR_WARN):
                ctx.warn("silindir ekseni düzleme tam paralel değil.")
            return [_T(n, b.p), _R(e)]
        if b.cat in ("sphere", "point"):
            return [_T(n, b.p)]
        if b.cat == "circle":
            return [_T(n, b.p)]
        if b.cat == "plane":
            return _rows_plane(n, b.p)
    if a.cat == "axis" and b.cat == "axis":
        pa, pb = _closest_points(a.p, a.d, b.p, b.d)
        if _angle(a.d, b.d) < PAR_WARN:
            w = pb - pa
            if np.linalg.norm(w) < 1e-12:
                raise _Skip("Teğet: eksenler çakışık (geometri tutarsız).")
            rows = [_T(w, (pa + pb) / 2)]
            if ka == "cylinder" and kb == "cylinder":
                rows += _rows_par(a.d)
            return rows
        return [_T(np.cross(a.d, b.d), (pa + pb) / 2)]
    if a.cat == "axis" and b.cat in _PT:
        w = b.p - _proj_on_line(b.p, a.p, a.d)
        if np.linalg.norm(w) < 1e-12:
            raise _Skip("Teğet: küre merkezi eksen üzerinde (geometri tutarsız).")
        return [_T(w, b.p)]
    if a.cat in _PT and b.cat in _PT:
        w = b.p - a.p
        if np.linalg.norm(w) < 1e-12:
            raise _Skip("Teğet: merkezler çakışık.")
        return [_T(w, b.p)]
    raise _Skip(f"Teğet: desteklenmeyen geometri ({ka}–{kb}).")


def _h_universal(ents: list[_E], ctx: _Ctx):
    axes = [e for e in ents if e.cat in _AX]
    pts = [e for e in ents if e.cat in _PT]
    if len(axes) < 2:
        raise _Skip("Kardan: iki eksen bulunamadı.")
    a, b = axes[0], axes[1]
    if pts:
        c = pts[0].p
    else:
        pa, pb = _closest_points(a.p, a.d, b.p, b.d)
        c = (pa + pb) / 2
    e = np.cross(a.d, b.d)
    if np.linalg.norm(e) < 1e-6:
        e = a.d
    ctx.warn("kardan mafsalı küresel + bir dönme kilidi olarak yaklaşıklandı.")
    return _rows_point(c) + [_R(e)]


def _h_profile_center(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    if a.cat == "plane" and b.cat == "plane":
        p = (a.p + b.p) / 2
        return _rows_point(p) + _rows_par(a.d)
    if a.cat in _AX and b.cat in _AX:
        return _rows_point((a.p + b.p) / 2) + _rows_par(a.d)
    raise _Skip("Profil merkezi: desteklenmeyen geometri.")


def _h_width(ents: list[_E], ctx: _Ctx):
    groups: dict = {}
    for e in ents:
        groups.setdefault(e.body, []).append(e)
    if len(groups) != 2:
        raise _Skip("Genişlik: iki cisim bulunamadı.")
    g1, g2 = list(groups.values())
    planes = [g for g in (g1, g2) if len(g) >= 2 and all(e.cat == "plane" for e in g[:2])]
    if not planes:
        raise _Skip("Genişlik: düzlem çifti bulunamadı.")
    ref = planes[0]
    n = ref[0].d
    other = g2 if ref is g1 else g1
    if len(other) >= 2 and all(e.cat == "plane" for e in other[:2]):
        p = (other[0].p + other[1].p) / 2
        return _rows_plane(n, p)
    ax = [e for e in other if e.cat in _AX or e.cat in _PT]
    if ax:
        return [_T(n, ax[0].p)]
    raise _Skip("Genişlik: desteklenmeyen geometri.")


def _h_slot(a: _E, b: _E, ctx: _Ctx):
    _check_bad(a, b)
    for pin, sl in ((a, b), (b, a)):
        if sl.cat == "axis" and sl.kind == "line":
            if pin.cat in _PT:
                return _rows_point_on_axis(sl.d, pin.p)
            if pin.cat in _AX:
                e = np.cross(sl.d, pin.d)
                if np.linalg.norm(e) > 1e-6:
                    return [_T(e, pin.p)]
    raise _Skip("Yuva ilişkisi desteklenmiyor; pim–yuva teması çarpışmayla çözülür.")


def _mate_rows(mtype: str, ents: list[_E], ctx: _Ctx, limit: bool, fallback_point):
    """Bir ilişkinin satırları. ``ents`` en az iki farklı cisme ait varlıklar."""
    two = len(ents) >= 2
    a, b = (ents[0], ents[1]) if two else (None, None)
    if mtype == "lock":
        pts = [e.p for e in ents if e.p is not None]
        p = np.mean(pts, axis=0) if pts else fallback_point()
        return _rows_point(p) + [_R((1, 0, 0)), _R((0, 1, 0)), _R((0, 0, 1))]
    if mtype == "universal":
        return _h_universal(ents, ctx)
    if mtype == "width":
        return _h_width(ents, ctx)
    if not two:
        raise _Skip("İlişkide iki varlık yok.")
    if mtype == "concentric":
        return _h_concentric(a, b, ctx)
    if mtype == "coincident":
        return _h_coincident(a, b, ctx)
    if mtype == "parallel":
        return _h_parallel(a, b, ctx)
    if mtype == "perpendicular":
        return _h_perpendicular(a, b, ctx)
    if mtype == "angle":
        return _h_angle(a, b, ctx, limit)
    if mtype == "distance":
        return _h_distance(a, b, ctx, limit)
    if mtype == "tangent":
        return _h_tangent(a, b, ctx)
    if mtype == "hinge":
        rows = _h_concentric(a, b, ctx)
        if len(ents) >= 4:
            c, d = ents[2], ents[3]
            rows = rows + _h_coincident(c, d, ctx)
        else:
            ctx.warn("menteşede düzlem çifti yok; yalnız eş merkezli uygulandı.")
        return rows
    if mtype == "profile_center":
        return _h_profile_center(a, b, ctx)
    if mtype == "slot":
        return _h_slot(a, b, ctx)
    raise _Skip(_SKIP_REASONS.get(mtype, f"'{mtype}' ilişkisi desteklenmiyor."))


# ---------------------------------------------------------------------------
# Çerçeve hizalama
# ---------------------------------------------------------------------------
def _canon_x(z):
    ref = np.array([1.0, 0.0, 0.0])
    if abs(float(ref @ z)) > 0.9:
        ref = np.array([0.0, 1.0, 0.0])
    return _unit(ref - z * float(ref @ z))


def _normal2(S):
    return _unit(np.cross(S[:, 0], S[:, 1]))


def _aligned_basis(A: np.ndarray, B: np.ndarray, tol: float = ALIGN_TOL):
    """A (kuvvet yönleri) ve B (tork eksenleri) alt uzaylarını AYNI dik tabanda koordinat
    alt uzayı yapan sağ-el R (sütunlar x,y,z) ya da None.

    z kuralı (Chrono kalıplarıyla uyumlu): 2 boyutlu tork alt uzayının normali; yoksa 2
    boyutlu kuvvet alt uzayının normali; yoksa 1 boyutlu kuvvet/tork yönü.
    """
    ka, kb = A.shape[1], B.shape[1]
    if kb == 2:
        z = _normal2(B)
    elif ka == 2:
        z = _normal2(A)
    elif ka == 1:
        z = _unit(A[:, 0])
    elif kb == 1:
        z = _unit(B[:, 0])
    else:
        z = np.array([0.0, 0.0, 1.0])
    cands = []
    for S in (A, B):
        k = S.shape[1]
        if k == 1:
            v = _unit(S[:, 0])
            c = abs(float(v @ z))
            if c > 1 - tol:
                continue
            if c < tol:
                cands.append(_unit(v - z * float(v @ z)))
            else:
                return None
        elif k == 2:
            n = _normal2(S)
            c = abs(float(n @ z))
            if c > 1 - tol:
                continue
            if c < tol:
                cands.append(_unit(np.cross(n, z)))
            else:
                return None
    if not cands:
        x = _canon_x(z)
    else:
        x = cands[0]
        for c in cands[1:]:
            d = abs(float(c @ x))
            if tol <= d <= 1 - tol:
                return None
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def _membership(S: np.ndarray, R: np.ndarray, tol: float = ALIGN_TOL):
    """R sütunlarının S alt uzayında olup olmadığı; ara değer varsa None."""
    out = []
    for i in range(3):
        if S.shape[1] == 0:
            out.append(False)
            continue
        pn = float(np.linalg.norm(S.T @ R[:, i]))
        if pn > 1 - 10 * tol:
            out.append(True)
        elif pn < 10 * tol:
            out.append(False)
        else:
            return None
    return out


def _aligned_frame(Bc: np.ndarray):
    """Kısıt uzayı tabanı Bc (6 x r, boyutsuz) -> (R, flags, x) ya da None.

    x: çerçeve orijininin (P - O) / L değeri (en küçük normlu çözüm = O'ya en yakın nokta).
    """
    r = Bc.shape[1]
    if r == 0:
        return None
    Fp = Bc[:3, :]
    U, s, Vt = np.linalg.svd(Fp, full_matrices=True)
    smax = max(1.0, float(s[0])) if len(s) else 1.0
    kt = int(np.sum(s > RANK_TOL * smax))
    A = U[:, :kt]
    Y = Vt[kt:, :].T
    Tq = Bc[3:, :] @ Y
    if Tq.shape[1]:
        Ut, st, _ = np.linalg.svd(Tq, full_matrices=False)
        kr = int(np.sum(st > RANK_TOL))
        Bt = Ut[:, :kr]
    else:
        Bt = np.zeros((3, 0))
    if kt + Bt.shape[1] != r:
        return None
    R = _aligned_basis(A, Bt)
    if R is None:
        return None
    ft = _membership(A, R)
    fr = _membership(Bt, R)
    if ft is None or fr is None or sum(ft) != kt or sum(fr) != Bt.shape[1]:
        return None
    Q = np.eye(3) - Bt @ Bt.T
    rowsA, rhs = [], []
    pinv = Vt[:kt].T @ np.diag(1.0 / s[:kt]) @ U[:, :kt].T if kt else None
    for i in range(3):
        if not ft[i]:
            continue
        ri = R[:, i]
        y = pinv @ ri
        m = Bc[3:, :] @ y
        rowsA.append(Q @ (-_skew(ri)))
        rhs.append(Q @ m)
    if rowsA:
        Am = np.vstack(rowsA)
        bm = np.concatenate(rhs)
        x, *_ = np.linalg.lstsq(Am, bm, rcond=1e-10)
        res = float(np.linalg.norm(Am @ x - bm))
        if res > ALIGN_TOL * max(1.0, float(np.linalg.norm(bm))):
            return None
    else:
        x = np.zeros(3)
    return R, tuple(ft) + tuple(fr), x


def _row_vec(row, O, L):
    if row[0] == "T":
        return np.r_[row[1], np.cross((row[2] - O) / L, row[1])]
    return np.r_[np.zeros(3), row[1]]


def _rank_basis(M: np.ndarray):
    """Satır uzayının dik tabanı (6 x r)."""
    if M.shape[0] == 0:
        return np.zeros((6, 0))
    _, s, Vt = np.linalg.svd(M, full_matrices=False)
    tol = RANK_TOL * max(1.0, float(s[0]))
    r = int(np.sum(s > tol))
    return Vt[:r].T


def _kind_from_flags(flags) -> str:
    return _KIND_BY_FLAGS.get(tuple(bool(f) for f in flags), "generic")


def _orient(R, up):
    """z eksenini deterministik yöne çevirir (yukarıyla aynı yön; yukarıya dikse en büyük
    bileşeni pozitif); sağ-el korunur (x de çevrilir)."""
    z = R[:, 2]
    if up is not None and abs(float(z @ up)) > 1e-3:
        ref = up
    else:
        ref = np.zeros(3)
        k = int(np.argmax(np.abs(z)))
        ref[k] = 1.0
    if float(z @ ref) < 0:
        R = R.copy()
        R[:, 2] *= -1
        R[:, 0] *= -1
    return R


def _short_names(names: list[str], n: int = 4) -> str:
    if len(names) <= n:
        return " + ".join(names)
    return " + ".join(names[:n]) + f" + {len(names) - n} ilişki daha"


def _label(kind: str, names: list[str], suffix: str = "") -> str:
    s = f"{KIND_TR.get(kind, kind)} ({_short_names(names)}{suffix})"
    return s


# ---------------------------------------------------------------------------
# Ana fonksiyon
# ---------------------------------------------------------------------------
def body_map_from_roles(model: Model, roles: dict[str, str]):
    """Rollerden (part id -> rol) ``combine`` girdilerini kurar.

    Dönüş: (body_of, spring_parts, ignored_parts). Rijit parçalar ``group`` kimliğini
    paylaşıyorsa aynı cisim olur; grupta sabit bir parça varsa tüm grup zemindir (None).
    """
    body_of: dict = {}
    springs, ignored = set(), set()
    fixed_groups = set()
    for p in model.parts:
        r = roles.get(p.id, "rigid")
        if r == "fixed" and p.group:
            fixed_groups.add(p.group)
    for p in model.parts:
        r = roles.get(p.id, "rigid")
        if r in ("coil_spring", "wire_spring", "leaf_spring"):
            springs.add(p.id)
        elif r == "ignore":
            ignored.add(p.id)
        elif r == "fixed" or (p.group and p.group in fixed_groups):
            body_of[p.id] = None
        else:
            body_of[p.id] = f"g:{p.group}" if p.group else p.id
    return body_of, springs, ignored


def combine(model: Model, body_of: dict, spring_parts: set = frozenset(),
            ignored_parts: set = frozenset(), *, relax: bool = True) -> CombineResult:
    """İlişkileri fazlalıksız mafsallara çevirir (modül açıklamasına bakın).

    body_of: parça id -> rijit cisim anahtarı (aynı gruptakiler aynı anahtar; sabit -> None).
    spring_parts: yay rolündeki parçalar (ilişkileri ``spring_attach``'e gider).
    ignored_parts: hesaba katılmayan parçalar (ilişkileri atılır).
    relax: kapalı döngü fazlalığını gevşet (test için kapatılabilir).
    """
    spring_parts = set(spring_parts or ())
    ignored_parts = set(ignored_parts or ())
    warnings: list[str] = []
    skipped: list[dict] = []
    limits: list[dict] = []
    couplings: list[dict] = []
    spring_attach: dict[str, list[dict]] = {}
    n_supp = 0
    pmap = model.part_map()
    up = _unit(model.up) if model.up is not None else None

    def skip(m: Mate, reason: str):
        skipped.append({"id": m.id, "name": m.name, "type": m.type, "reason": reason})

    def part_origin(pid):
        p = pmap.get(pid)
        return p.t.copy() if p is not None else np.zeros(3)

    pairs: dict = {}          # (a, b) -> list of (mate, rows)
    pair_order: list = []

    for m in model.mates:
        try:
            if m.suppressed:
                n_supp += 1
                continue
            ents = [_clean_entity(e) for e in m.entities]
            if not ents:
                skip(m, "İlişkide varlık yok.")
                continue
            missing = [e.part for e in ents if e.part is not None and e.part not in pmap]
            if missing:
                skip(m, f"Bilinmeyen parça: {', '.join(sorted(set(missing)))}.")
                continue
            if any(e.part in ignored_parts for e in ents if e.part is not None):
                skip(m, "Hesaba katılmayan parçaya bağlı.")
                continue
            sp = [e for e in ents if e.part in spring_parts]
            if sp:
                _spring_mate(m, ents, sp, body_of, spring_parts, spring_attach, skip)
                continue
            undefined = [e.part for e in ents if e.part is not None and e.part not in body_of]
            if undefined:
                skip(m, f"Parçanın cismi tanımsız: {', '.join(sorted(set(undefined)))}.")
                continue
            for e in ents:
                e.body = body_of.get(e.part) if e.part is not None else None
            bodies = []
            for e in ents:
                if e.body not in bodies:
                    bodies.append(e.body)
            if len(bodies) == 1:
                skip(m, "İki taraf da aynı rijit cisimde (grup/zemin); gerekmiyor.")
                continue
            if len(bodies) > 2:
                skip(m, "İkiden fazla cisme bağlı ilişki desteklenmiyor.")
                continue
            if m.type in COUPLING_TYPES:
                c = _coupling(m, ents)
                if c is None:
                    skip(m, f"{MATE_TR.get(m.type, m.type)}: eksen bilgisi yok.")
                else:
                    couplings.append(c)
                continue
            is_limit = m.min is not None or m.max is not None
            # 2 varlıklı ilişkilerde varlıklar farklı cisimlerde olmalı
            use = ents
            if m.type not in ("lock", "universal", "width", "hinge") and len(ents) > 2:
                use = [ents[0]] + [e for e in ents[1:] if e.body != ents[0].body][:1]
            if m.type == "hinge" and len(ents) >= 4:
                use = _order_hinge(ents)
            ctx = _Ctx(m, warnings)
            rows = _mate_rows(m.type, use, ctx, is_limit,
                              lambda: part_origin(next((e.part for e in ents if e.part), None)))
            key = _pair_key(bodies[0], bodies[1])
            if is_limit:
                limits.append(_limit_info(m, use, key))
            if not rows:
                if not is_limit:
                    skip(m, "İlişki kısıt üretmedi.")
                continue
            if key not in pairs:
                pairs[key] = []
                pair_order.append(key)
            epts = [e.p for e in use if e.p is not None]
            pairs[key].append((m, rows, epts))
        except _Skip as exc:
            skip(m, str(exc))
        except Exception as exc:  # noqa: BLE001 - tek ilişki tüm içe aktarmayı düşürmesin
            skip(m, f"İşlenemedi: {exc}")
            warnings.append(f"'{m.name}' ilişkisi işlenirken hata: {exc}")

    joints: list[Joint] = []
    for key in pair_order:
        try:
            joints.extend(_analyze_pair(key, pairs[key], up, warnings, skip))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Cisim çifti {key} çözümlenemedi: {exc}")
            for m, *_ in pairs[key]:
                skip(m, f"Çözümlenemedi: {exc}")
    for i, j in enumerate(joints):
        j.id = f"j{i + 1}"

    # limitlere bağlantı kimliği
    for lim in limits:
        k = lim.pop("_key", None)
        lim["joint"] = next((j.id for j in joints if _pair_key(j.a, j.b) == k), None)

    bodies = sorted({v for k, v in body_of.items()
                     if v is not None and k not in spring_parts and k not in ignored_parts} |
                    {j.a for j in joints if j.a is not None} |
                    {j.b for j in joints if j.b is not None}, key=str)
    dof, n_relaxed = _global_analysis(joints, couplings, bodies, warnings, relax)
    connected = set()
    for j in joints:
        connected.update(x for x in (j.a, j.b) if x is not None)
    for c in couplings:
        connected.update(x for x in (c["a"], c["b"]) if x is not None)
    free = [b for b in bodies if b not in connected]
    return CombineResult(joints=joints, couplings=couplings, spring_attach=spring_attach,
                         skipped=skipped, limits=limits, warnings=warnings, dof=dof,
                         suppressed=n_supp, bodies=bodies, free_bodies=free,
                         relaxed_rows=n_relaxed)


def _pair_key(a, b):
    if a is None:
        return (b, None)
    if b is None:
        return (a, None)
    return tuple(sorted((a, b), key=str))


def _order_hinge(ents: list[_E]) -> list[_E]:
    """Menteşe: (eksen A, eksen B, düzlem A, düzlem B) sırasına getirir."""
    ax = [e for e in ents if e.cat in _AX]
    pl = [e for e in ents if e.cat == "plane"]
    if len(ax) >= 2 and len(pl) >= 2:
        a1 = ax[0]
        a2 = next((e for e in ax[1:] if e.body != a1.body), ax[1])
        p1 = pl[0]
        p2 = next((e for e in pl[1:] if e.body != p1.body), pl[1])
        return [a1, a2, p1, p2]
    return ents


def _spring_mate(m, ents, sp, body_of, spring_parts, spring_attach, skip):
    others = [e for e in ents if e.part not in spring_parts]
    if not others:
        skip(m, "İki yay parçası arasında ilişki; yok sayıldı.")
        return
    oth = others[0]
    if oth.part is not None and oth.part not in body_of:
        skip(m, f"Parçanın cismi tanımsız: {oth.part}.")
        return
    other_body = body_of.get(oth.part) if oth.part is not None else None
    for e in sp:
        p = e.p if e.p is not None else oth.p
        if p is None:
            skip(m, "Yay bağlantısı için nokta yok.")
            continue
        spring_attach.setdefault(e.part, []).append(
            {"other": other_body, "point": np.asarray(p, float).copy(), "mate": m.id})


def _coupling(m: Mate, ents: list[_E]):
    def ax(e):
        if e.d is not None and e.p is not None:
            return e.d, e.p
        return None
    if len(ents) < 2:
        return None
    A, B = ents[0], next((e for e in ents[1:] if e.body != ents[0].body), ents[1])
    if m.type == "rack_pinion":
        # kremayer: doğrusal varlık; pinyon: silindir/daire
        lin = [e for e in (A, B) if e.kind in ("line", "plane")]
        rot = [e for e in (A, B) if e.kind in ("cylinder", "circle", "cone")]
        if lin and rot and lin[0] is not rot[0]:
            A, B = lin[0], rot[0]
    xa, xb = ax(A), ax(B)
    if xa is None or xb is None:
        return None
    ratio = m.ratio if m.ratio is not None else m.value
    if ratio is None and m.type == "gear" and A.r and B.r:
        ratio = A.r / B.r
    return {"kind": m.type, "a": A.body, "b": B.body, "ratio": ratio,
            "axis_a": xa[0].copy(), "point_a": xa[1].copy(),
            "axis_b": xb[0].copy(), "point_b": xb[1].copy(),
            "mate": m.id, "name": m.name, "alignment": m.alignment,
            "radius_a": A.r, "radius_b": B.r, "redundant": False}


def _limit_info(m: Mate, ents: list[_E], key) -> dict:
    a = ents[0] if ents else None
    b = ents[1] if len(ents) > 1 else None
    d = None
    p = None
    if a is not None and b is not None:
        if m.type == "angle" and a.d is not None and b.d is not None:
            d = _unit(np.cross(a.d, b.d))
        elif a.cat == "plane":
            d = a.d
        elif b.cat == "plane":
            d = b.d
        elif a.p is not None and b.p is not None:
            d = _unit(b.p - a.p)
        p = b.p if b.p is not None else a.p
    return {"mate": m.id, "name": m.name, "type": m.type, "a": key[0], "b": key[1],
            "min": m.min, "max": m.max, "value": m.value,
            "dir": None if d is None else d.copy(), "point": None if p is None else p.copy(),
            "_key": key}


# ---------------------------------------------------------------------------
# Çift çözümlemesi
# ---------------------------------------------------------------------------
def _analyze_pair(key, items, up, warnings, skip) -> list[Joint]:
    a, b = key
    all_rows = [r for _, rows, _ in items for r in rows]
    trows = [r for r in all_rows if r[0] == "T"]
    if trows:
        fixed = [r[2] for r in trows if r[3] is None]
        O0 = np.mean(fixed if fixed else [r[2] for r in trows], axis=0)
        all_rows = [_slide_to(r, O0) for r in all_rows]
        items = [(m, [_slide_to(r, O0) for r in rows], ep) for m, rows, ep in items]
    tpts = np.array([r[2] for r in all_rows if r[0] == "T"]) if trows else np.zeros((0, 3))
    if len(tpts):
        O = tpts.mean(axis=0)
        L = float(np.linalg.norm(tpts - O, axis=1).max())
        if L < 1e-12:
            L = 1e-3
    else:
        O = np.zeros(3)
        L = 1.0
    M = np.array([_row_vec(r, O, L) for r in all_rows])
    Bc = _rank_basis(M)
    names = [m.name for m, _, _ in items]
    mids = [m.id for m, _, _ in items]
    if Bc.shape[1] == 0:
        for m, _, _ in items:
            skip(m, "İlişki kısıt üretmedi (yozlaşmış geometri).")
        return []
    fr = _aligned_frame(Bc)
    if fr is not None:
        R, flags, x = fr
        if len(tpts) == 0:
            O = _items_center(items)
        P = O + L * x
        kind = _kind_from_flags(flags)
        R = _orient(R, up)
        axis = R[:, 2].copy() if kind in ("revolute", "prismatic", "cylindrical", "planar") else None
        if kind in ("revolute", "cylindrical"):
            P = _origin_on_face(P, axis, all_rows)
        return [Joint("", a, b, kind, P, R, flags, axis, mids, _label(kind, names),
                      mate_names=list(names))]

    # Tek çerçeveye sığmadı: ilişki başına bağlantı, bağımlı bayraklar atılır.
    warnings.append(
        f"{_short_names(names)}: kısıtlar tek bir çerçevede ifade edilemedi; ilişkiler ayrı "
        f"bağlantılar olarak uygulandı (büyük harekette fazlalık oluşabilir).")
    basis = np.zeros((0, 6))
    out = []
    for m, rows, _ in items:
        Mm = np.array([_row_vec(r, O, L) for r in rows])
        Bm = _rank_basis(Mm)
        frames = []
        fm = _aligned_frame(Bm) if Bm.shape[1] else None
        if fm is not None:
            frames.append(fm)
        else:   # satır satır
            for r in rows:
                fr1 = _aligned_frame(_rank_basis(np.array([_row_vec(r, O, L)])))
                if fr1 is not None:
                    frames.append(fr1)
        for R, flags, x in frames:
            P = O + L * x
            keep = []
            for i, on in enumerate(flags):
                if not on:
                    keep.append(False)
                    continue
                rv = R[:, i % 3]
                v = np.r_[rv, np.cross(x, rv)] if i < 3 else np.r_[np.zeros(3), rv]
                res = v - basis.T @ (basis @ v) if len(basis) else v
                if np.linalg.norm(res) > RANK_TOL * 10:
                    basis = np.vstack([basis, res / np.linalg.norm(res)])
                    keep.append(True)
                else:
                    keep.append(False)
            if not any(keep):
                continue
            keep = tuple(keep)
            kind = _kind_from_flags(keep)
            axis = R[:, 2].copy() if kind in ("revolute", "prismatic", "cylindrical", "planar") else None
            out.append(Joint("", a, b, kind, P, R, keep, axis, [m.id], _label(kind, [m.name]),
                             mate_names=[m.name]))
    return out


def _slide_to(row, O0):
    """Kaydırılabilir öteleme satırının noktasını O0'a en yakın eşdeğer noktaya taşır."""
    if row[0] != "T" or row[3] is None:
        return row
    kind, v = row[3]
    p = row[2]
    if kind == "plane":
        q = O0 - v * float((O0 - p) @ v)
    else:
        q = p + v * float((O0 - p) @ v)
    return ("T", row[1], q, row[3])


def _origin_on_face(P, axis, rows):
    """Döner/silindirik: eksene dik bir düzlem satırı varsa orijini eksen–düzlem kesişimine al."""
    for r in rows:
        if r[0] == "T" and r[3] is not None and r[3][0] == "plane" and abs(float(r[1] @ axis)) > 1 - 1e-6:
            s = float((r[2] - P) @ r[1]) / float(axis @ r[1])
            return P + s * axis
    return P


def _items_center(items):
    pts = [p for _, _, epts in items for p in epts]
    return np.mean(pts, axis=0) if pts else np.zeros(3)


# ---------------------------------------------------------------------------
# Küresel (döngü) çözümlemesi
# ---------------------------------------------------------------------------
_G = "__zemin__"

# tür başına tercih edilen gevşetmeler (bayrak indisleri)
_RELAX_PREF = {
    "revolute": [(3, 4), (2,), (2, 3, 4)],
    "cylindrical": [(3, 4)],
    "prismatic": [(3, 4)],
    "spherical": [(2,)],
}
_KIND_RANK = {"revolute": 0, "cylindrical": 1, "spherical": 2, "planar": 3, "generic": 4,
              "prismatic": 5, "parallel": 6, "fixed": 7}


def _bridges(nodes, edges):
    """Çoklu çizgede köprü kenar indisleri. edges: list of (u, v)."""
    adj = {n: [] for n in nodes}
    for ei, (u, v) in enumerate(edges):
        adj[u].append((v, ei))
        adj[v].append((u, ei))
    disc, low = {}, {}
    bridges = set()
    t = 0
    for root in nodes:
        if root in disc:
            continue
        disc[root] = low[root] = t
        t += 1
        stack = [(root, -1, iter(adj[root]))]
        while stack:
            u, pe, it = stack[-1]
            adv = False
            for v, ei in it:
                if ei == pe:
                    continue
                if v not in disc:
                    disc[v] = low[v] = t
                    t += 1
                    stack.append((v, ei, iter(adj[v])))
                    adv = True
                    break
                low[u] = min(low[u], disc[v])
            if adv:
                continue
            stack.pop()
            if stack:
                p = stack[-1][0]
                low[p] = min(low[p], low[u])
                if low[u] > disc[p]:
                    bridges.add(pe)
    return bridges


def _coupling_row(c, O, L):
    """Eşleşme satırı (yalnız rank/SD sayımı için; ölçek önemsiz)."""
    ka, kb = c["kind"], c["b"]
    aa, ab = _unit(c["axis_a"]), _unit(c["axis_b"])
    pa, pb = np.asarray(c["point_a"]), np.asarray(c["point_b"])
    k = c.get("ratio") or 1.0
    k = float(k) if math.isfinite(float(k)) and abs(float(k)) > 1e-12 else 1.0
    rot_a = np.r_[np.zeros(3), aa]
    rot_b = np.r_[np.zeros(3), ab]
    lin_a = np.r_[aa, np.cross((pa - O) / L, aa)]
    lin_b = np.r_[ab, np.cross((pb - O) / L, ab)]
    if ka == "gear":
        return rot_a, k * rot_b
    if ka == "rack_pinion":
        return lin_a, rot_b
    if ka == "screw":
        return lin_a + rot_a, -(lin_b + k * rot_b)
    return lin_a, k * lin_b    # linear_coupler


def _global_analysis(joints: list[Joint], couplings: list[dict], bodies: list, warnings,
                     relax: bool):
    """SD sayısını hesaplar; gerekirse döngü fazlalığını gevşetir. (dof, gevşetilen satır)"""
    nodes = [_G] + list(bodies)
    edges = [(j.a if j.a is not None else _G, j.b if j.b is not None else _G) for j in joints]
    for u, v in edges:
        for n in (u, v):
            if n not in nodes:
                nodes.append(n)
    br = _bridges(nodes, edges)
    n_bodies = len(bodies)
    if couplings:
        sel = list(range(len(joints)))
    else:
        sel = [i for i in range(len(joints)) if i not in br]
    bridge_rows = sum(sum(joints[i].constrained) for i in range(len(joints)) if i not in sel)
    if not sel and not couplings:
        return max(0, 6 * n_bodies - bridge_rows), 0
    cols_bodies = []
    for i in sel:
        for x in (joints[i].a, joints[i].b):
            if x is not None and x not in cols_bodies:
                cols_bodies.append(x)
    for c in couplings:
        for x in (c["a"], c["b"]):
            if x is not None and x not in cols_bodies:
                cols_bodies.append(x)
    col = {b: k for k, b in enumerate(cols_bodies)}
    pts = [joints[i].origin for i in sel] + [c["point_a"] for c in couplings]
    O = np.mean(pts, axis=0) if pts else np.zeros(3)
    L = float(np.max(np.linalg.norm(np.array(pts) - O, axis=1))) if pts else 1.0
    if L < 1e-12:
        L = 1e-3
    rows, info = [], []
    for i in sel:
        j = joints[i]
        x = (np.asarray(j.origin) - O) / L
        for f, on in enumerate(j.constrained):
            if not on:
                continue
            r = j.rot[:, f % 3]
            v = np.r_[r, np.cross(x, r)] if f < 3 else np.r_[np.zeros(3), r]
            row = np.zeros(6 * len(cols_bodies))
            if j.b is not None:
                row[6 * col[j.b]: 6 * col[j.b] + 6] += v
            if j.a is not None:
                row[6 * col[j.a]: 6 * col[j.a] + 6] -= v
            rows.append(row / max(np.linalg.norm(row), 1e-300))
            info.append(("j", i, f))
    for ci, c in enumerate(couplings):
        try:
            va, vb = _coupling_row(c, O, L)
        except Exception:  # noqa: BLE001
            continue
        row = np.zeros(6 * len(cols_bodies))
        if c["a"] is not None:
            row[6 * col[c["a"]]: 6 * col[c["a"]] + 6] += va
        if c["b"] is not None:
            row[6 * col[c["b"]]: 6 * col[c["b"]] + 6] += vb
        nrm = np.linalg.norm(row)
        if nrm < 1e-12:
            c["redundant"] = True
            warnings.append(f"'{c['name']}' eşleşmesi iki sabit cisim arasında; etkisiz.")
            continue
        rows.append(row / nrm)
        info.append(("c", ci, None))
    if not rows:
        return max(0, 6 * n_bodies - bridge_rows), 0
    J = np.array(rows)
    U, s, _ = np.linalg.svd(J, full_matrices=True)
    tol = RANK_TOL * max(1.0, float(s[0]))
    r = int(np.sum(s > tol))
    dof = max(0, 6 * n_bodies - bridge_rows - r)
    m = J.shape[0]
    if r == m or not relax:
        if r < m:
            warnings.append(f"Kısıtlarda {m - r} fazlalık var (gevşetme kapalı).")
        return dof, 0
    N = U[:, r:]                 # sol sıfır uzayı (m x k)
    row_of = {(t, a, f): k for k, (t, a, f) in enumerate(info)}
    removed: set = set()
    relaxed_count = {i: 0 for i in sel}

    def removable(idx):
        sub = N[idx, :]
        if sub.shape[1] < len(idx):
            return False
        sv = np.linalg.svd(sub, compute_uv=False)
        return len(sv) >= len(idx) and sv[len(idx) - 1] > 1e-6

    def apply(idx):
        nonlocal N
        sub = N[idx, :]
        _, sv, Vt = np.linalg.svd(sub, full_matrices=True)
        N = N @ Vt[len(idx):].T
        N[idx, :] = 0.0

    n_removed = 0
    while N.shape[1] > 0:
        k = N.shape[1]
        order = sorted(
            [i for i in sel],
            key=lambda i: (relaxed_count[i],
                           (10 if joints[i].b is None or joints[i].a is None else 0)
                           + _KIND_RANK.get(joints[i].orig_kind or joints[i].kind, 4),
                           -i))
        done = False
        for i in order:
            j = joints[i]
            avail = [f for f in range(6) if j.constrained[f] and (("j", i, f) not in removed)]
            prefs = [p for p in _RELAX_PREF.get(j.orig_kind or j.kind, []) if all(f in avail for f in p)]
            prefs += [(f,) for f in avail]
            for S in prefs:
                if len(S) > k:
                    continue
                idx = [row_of[("j", i, f)] for f in S]
                if removable(idx):
                    apply(idx)
                    for f in S:
                        removed.add(("j", i, f))
                    _relax_joint(j, S, warnings)
                    relaxed_count[i] += len(S)
                    n_removed += len(S)
                    done = True
                    break
            if done:
                break
        if not done:
            # kalan fazlalık yalnız eşleşmelerde
            for (t, ci, _), nrow in zip(info, N):
                if t == "c" and np.linalg.norm(nrow) > 1e-6 and not couplings[ci]["redundant"]:
                    couplings[ci]["redundant"] = True
                    warnings.append(
                        f"'{couplings[ci]['name']}' eşleşmesi mafsallarla çakışan (fazla) kısıt "
                        f"oluşturuyor; fizik katmanı atlamalı.")
            break
    return dof, n_removed


def _relax_joint(j: Joint, S, warnings):
    if j.orig_kind is None:
        j.orig_kind = j.kind
    fl = list(j.constrained)
    for f in S:
        fl[f] = False
        j.relaxed.append(FLAG_NAMES[f])
    j.constrained = tuple(fl)
    old = j.label
    j.kind = _kind_from_flags(fl)
    if j.kind not in ("revolute", "prismatic", "cylindrical", "planar"):
        j.axis = None if j.kind != "generic" else j.axis
    j.label = _label(j.kind, j.mate_names or j.mates, "; döngü için gevşetildi")
    warnings.append(
        f"Kapalı döngü fazla kısıt içeriyor: '{old.split('; döngü')[0].rstrip(')') + ')'}' bağlantısında "
        f"{', '.join(FLAG_NAMES[f] for f in S)} serbest bırakıldı (artık {KIND_TR.get(j.kind, j.kind)}).")


# ---------------------------------------------------------------------------
# Özet
# ---------------------------------------------------------------------------
def describe_dof(result: CombineResult) -> str:
    """Türkçe SD özeti."""
    parts = []
    dof = result.dof
    if dof == 0:
        parts.append("Mekanizma kilitli: serbestlik derecesi 0 (hareket edemez).")
    else:
        parts.append(f"Mekanizmanın serbestlik derecesi: {dof}.")
    if result.joints:
        cnt: dict = {}
        for j in result.joints:
            cnt[j.kind] = cnt.get(j.kind, 0) + 1
        desc = ", ".join(f"{n} {KIND_TR.get(k, k).lower()}" for k, n in
                         sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0])))
        parts.append(f"{len(result.joints)} bağlantı ({desc}).")
    else:
        parts.append("Hiç bağlantı yok.")
    if result.couplings:
        parts.append(f"{len(result.couplings)} dişli/vida/bağlayıcı eşleşmesi.")
    if result.free_bodies:
        n = len(result.free_bodies)
        parts.append(f"{n} cisim hiçbir ilişkiyle bağlı değil (her biri 6 SD; yalnız temasla tutulur).")
    nrel = sum(1 for j in result.joints if j.relaxed)
    if nrel:
        parts.append(f"Kapalı döngüler için {nrel} bağlantı gevşetildi.")
    if result.spring_attach:
        parts.append(f"{len(result.spring_attach)} yay parçası ilişkilerle bağlı.")
    if result.skipped:
        parts.append(f"{len(result.skipped)} ilişki atlandı.")
    if result.suppressed:
        parts.append(f"{result.suppressed} bastırılmış ilişki yok sayıldı.")
    return " ".join(parts)
