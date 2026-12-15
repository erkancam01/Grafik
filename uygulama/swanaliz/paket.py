"""`.swanaliz` paketini okuma / yazma (docs/TASARIM.md §1).

Paket bir zip dosyasıdır::

    model.json          UTF-8 şema
    meshes/<ad>.stl     ikili STL, metre, parça-yerel koordinat

Okuyucu (``load``) gerçek SOLIDWORKS dışa aktarımlarına karşı hoşgörülüdür: eksik isteğe bağlı
alanlar varsayılanla doldurulur, bozuk sayılar (NaN, metin) ``None`` olur, sorunlar
``Model.warnings`` listesine Türkçe olarak yazılır. Yalnızca dosyanın kendisi okunamıyorsa
(zip değil, model.json yok/bozuk) Türkçe iletili ``ValueError`` atılır.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FORMAT = "swanaliz"
VERSION = 1

MATE_TYPES = (
    "coincident", "concentric", "perpendicular", "parallel", "tangent", "distance", "angle",
    "lock", "gear", "rack_pinion", "screw", "hinge", "slot", "width", "symmetric", "cam", "path",
    "universal", "linear_coupler", "profile_center", "unknown",
)

# swMateType_e -> tür (yalnızca "type" alanı yoksa kullanılır; yaklaşık eşleme)
SW_MATE_TYPE = {
    0: "coincident", 1: "concentric", 2: "perpendicular", 3: "parallel", 4: "tangent",
    5: "distance", 6: "angle", 7: "unknown", 8: "symmetric", 9: "cam", 10: "gear",
    11: "width", 12: "lock", 13: "rack_pinion", 15: "path", 16: "lock", 17: "screw",
    18: "linear_coupler", 19: "universal", 21: "slot", 22: "hinge", 24: "profile_center",
}

_TYPE_ALIASES = {
    "camfollower": "cam", "cam_follower": "cam", "rackpinion": "rack_pinion",
    "rack_and_pinion": "rack_pinion", "universaljoint": "universal", "universal_joint": "universal",
    "linearcoupler": "linear_coupler", "linear_coupling": "linear_coupler",
    "profilecenter": "profile_center", "locktosketch": "lock", "lock_to_sketch": "lock",
    "coincidence": "coincident", "concentricity": "concentric",
}

_KIND_ALIASES = {
    "vertex": "point", "origin": "point", "pt": "point", "sketchpoint": "point",
    "axis": "line", "edge": "line", "linear_edge": "line", "linearedge": "line", "straight": "line",
    "sketchline": "line", "refaxis": "line",
    "cylindrical": "cylinder", "cyl": "cylinder", "conical": "cone", "spherical": "sphere",
    "arc": "circle", "circular_edge": "circle", "circularedge": "circle", "circle_edge": "circle",
    "planar": "plane", "refplane": "plane", "face_plane": "plane",
}
ENTITY_KINDS = ("point", "line", "plane", "cylinder", "cone", "sphere", "circle", "other")

DEFAULT_COLOR = (0.70, 0.70, 0.72)


# ---------------------------------------------------------------------------
# Veri sınıfları
# ---------------------------------------------------------------------------
@dataclass
class Entity:
    """Bir ilişkinin geometrik varlığı (dünya koordinatı, çözülmüş konum)."""
    part: str | None
    kind: str
    point: np.ndarray | None
    dir: np.ndarray | None
    radius: float | None = None
    radius2: float | None = None


@dataclass
class Mate:
    id: str
    name: str
    type: str
    swtype: int | None = None
    suppressed: bool = False
    alignment: str | None = None
    value: float | None = None
    min: float | None = None
    max: float | None = None
    ratio: float | None = None
    entities: list[Entity] = field(default_factory=list)


@dataclass
class Part:
    id: str
    name: str
    file: str = ""
    config: str = ""
    mesh: str = ""
    transform: np.ndarray = field(default_factory=lambda: np.eye(4))   # parça-yerel -> dünya
    fixed: bool = False
    hidden: bool = False
    mass: float | None = None
    com: np.ndarray | None = None
    inertia: np.ndarray | None = None        # (6,) Ixx Iyy Izz Ixy Ixz Iyz
    material: dict | None = None
    color: tuple = DEFAULT_COLOR
    group: str | None = None
    hints: dict = field(default_factory=dict)

    @property
    def R(self) -> np.ndarray:
        """3x3 dönme (parça-yerel -> dünya)."""
        return np.asarray(self.transform, float)[:3, :3]

    @property
    def t(self) -> np.ndarray:
        """Öteleme (m)."""
        return np.asarray(self.transform, float)[:3, 3]

    def to_world(self, pts) -> np.ndarray:
        """Parça-yerel noktaları dünyaya çevirir."""
        return transform_points(self.transform, pts)


@dataclass
class Model:
    name: str
    source: dict = field(default_factory=dict)
    up: np.ndarray = field(default_factory=lambda: np.array([0.0, 1.0, 0.0]))
    parts: list[Part] = field(default_factory=list)
    mates: list[Mate] = field(default_factory=list)
    meshes: dict[str, bytes] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    # ağ önbelleği: mesh yolu -> (V, F); kaydedilmez
    mesh_cache: dict = field(default_factory=dict, repr=False, compare=False)

    def part(self, pid: str) -> Part | None:
        for p in self.parts:
            if p.id == pid:
                return p
        return None

    def part_map(self) -> dict[str, Part]:
        return {p.id: p for p in self.parts}


# ---------------------------------------------------------------------------
# Küçük yardımcılar
# ---------------------------------------------------------------------------
def transform_points(T, pts) -> np.ndarray:
    T = np.asarray(T, float)
    P = np.asarray(pts, float).reshape(-1, 3)
    return P @ T[:3, :3].T + T[:3, 3]


def _num(x) -> float | None:
    """Sayıya çevirir; None/NaN/sonsuz/geçersiz -> None."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        if isinstance(x, str):
            try:
                v = float(x.replace(",", "."))
            except ValueError:
                return None
        else:
            return None
    return v if math.isfinite(v) else None


def _vec(x, n: int = 3) -> np.ndarray | None:
    if x is None:
        return None
    if isinstance(x, dict):
        keys = ("x", "y", "z")[:n]
        if all(k in x for k in keys):
            x = [x[k] for k in keys]
        else:
            return None
    try:
        vals = [_num(v) for v in list(x)]
    except TypeError:
        return None
    if len(vals) != n or any(v is None for v in vals):
        return None
    return np.array(vals, dtype=float)


def _unit(v) -> np.ndarray | None:
    if v is None:
        return None
    n = float(np.linalg.norm(v))
    if not math.isfinite(n) or n < 1e-12:
        return None
    return np.asarray(v, float) / n


def _bool(x, default=False) -> bool:
    if x is None:
        return default
    if isinstance(x, str):
        return x.strip().lower() in ("1", "true", "evet", "yes", "on")
    return bool(x)


def _str(x, default="") -> str:
    if x is None:
        return default
    return str(x)


def _norm_mesh_path(p: str) -> str:
    p = (p or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def normalize_mate_type(t, swtype=None) -> str:
    """'CONCENTRIC', 'swMateCONCENTRIC', 'rack-pinion' ... -> TASARIM türü."""
    if t is None or (isinstance(t, str) and not t.strip()):
        if swtype is not None and int(swtype) in SW_MATE_TYPE:
            return SW_MATE_TYPE[int(swtype)]
        return "unknown"
    s = str(t).strip().lower().replace("-", "_").replace(" ", "_")
    if s.startswith("swmate"):
        s = s[6:]
    s = _TYPE_ALIASES.get(s, s)
    if s not in MATE_TYPES:
        s2 = s.replace("_", "")
        s = _TYPE_ALIASES.get(s2, s)
        for k in MATE_TYPES:
            if k.replace("_", "") == s2:
                s = k
    return s if s in MATE_TYPES else "unknown"


def normalize_entity_kind(k) -> str:
    s = _str(k, "other").strip().lower().replace("-", "_").replace(" ", "_")
    s = _KIND_ALIASES.get(s, s)
    return s if s in ENTITY_KINDS else "other"


# ---------------------------------------------------------------------------
# STL
# ---------------------------------------------------------------------------
_STL_DTYPE = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
_ASCII_VERTEX = re.compile(rb"vertex\s+([^\s]+)\s+([^\s]+)\s+([^\s]+)", re.IGNORECASE)


def weld(V: np.ndarray, F: np.ndarray, tol: float | None = None):
    """Yakın köşeleri birleştirir; yozlaşmış üçgenleri atar.

    tol verilmezse ``max(1e-9, 2e-7 * max|koordinat|)`` (float32 STL çözünürlüğü kadar).
    İki geçiş (kaydırılmış ızgara) yapılır ki hücre sınırındaki çiftler de birleşsin.
    """
    V = np.asarray(V, float).reshape(-1, 3)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if len(V) == 0:
        return V, F
    if tol is None:
        tol = max(1e-9, 2e-7 * float(np.abs(V).max()))
    for shift in (0.0, 0.5):
        q = np.floor(V / tol + shift).astype(np.int64)
        q -= q.min(axis=0)
        dims = q.max(axis=0) + 1
        if np.prod(dims.astype(float)) < 9e18:
            key = (q[:, 0] * dims[1] + q[:, 1]) * dims[2] + q[:, 2]
            _, idx, inv = np.unique(key, return_index=True, return_inverse=True)
        else:  # çok büyük aralık: satır bazlı unique
            _, idx, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
        inv = inv.reshape(-1)
        V = V[idx]
        F = inv[F]
    good = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])
    F = F[good]
    used = np.zeros(len(V), bool)
    used[F.reshape(-1)] = True
    if not used.all():
        remap = -np.ones(len(V), np.int64)
        remap[used] = np.arange(int(used.sum()))
        V = V[used]
        F = remap[F]
    return V, F


def read_stl(data: bytes, weld_vertices: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """İkili ya da ASCII STL -> (V (n,3) float64, F (m,3) int64), köşeler birleştirilmiş."""
    if data is None:
        raise ValueError("STL verisi boş.")
    data = bytes(data)
    tri = None
    if len(data) >= 84:
        n = int(np.frombuffer(data, "<u4", 1, 80)[0])
        if 84 + 50 * n == len(data):
            tri = np.frombuffer(data, _STL_DTYPE, n, 84)["v"].astype(float)
    if tri is None and data.lstrip()[:5].lower() == b"solid":
        vals = _ASCII_VERTEX.findall(data)
        if vals:
            arr = np.array(vals, dtype=float)
            m = len(arr) // 3
            tri = arr[: m * 3].reshape(m, 3, 3)
    if tri is None:
        if len(data) < 84:
            raise ValueError("STL dosyası çok kısa ya da bozuk.")
        n_avail = (len(data) - 84) // 50
        if n_avail <= 0:
            raise ValueError("STL dosyası okunamadı (ne ikili ne ASCII).")
        tri = np.frombuffer(data, _STL_DTYPE, n_avail, 84)["v"].astype(float)
    finite = np.isfinite(tri).all(axis=(1, 2))
    tri = tri[finite]
    V = tri.reshape(-1, 3)
    F = np.arange(len(V), dtype=np.int64).reshape(-1, 3)
    if weld_vertices:
        V, F = weld(V, F)
    return V, F


def write_stl(V, F, name: str = "swanaliz") -> bytes:
    """İkili STL üretir."""
    V = np.asarray(V, float).reshape(-1, 3)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    tri = V[F]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
    rec = np.zeros(len(F), _STL_DTYPE)
    rec["n"] = nrm
    rec["v"] = tri
    header = name.encode("utf-8", "replace")[:80].ljust(80, b" ")
    return header + np.uint32(len(F)).tobytes() + rec.tobytes()


def part_mesh(model: Model, part: Part) -> tuple[np.ndarray, np.ndarray]:
    """Parçanın ağı (parça-yerel, metre). Mesh yoluna göre önbelleklenir.

    Ağ yoksa/bozuksa boş diziler döner ve modele bir uyarı eklenir.
    Ağ açıkça milimetre görünüyorsa (köşegen > 20 m) 1/1000 ölçeklenir (uyarıyla).
    """
    key = _norm_mesh_path(part.mesh)
    cache = model.mesh_cache
    if key in cache:
        return cache[key]
    data = _find_mesh_bytes(model.meshes, key)
    if data is None:
        if key:
            model.warnings.append(f"'{part.name}' parçasının ağı pakette yok: {part.mesh}")
        res = (np.zeros((0, 3)), np.zeros((0, 3), np.int64))
    else:
        try:
            V, F = read_stl(data)
            if len(V):
                diag = float(np.linalg.norm(V.max(0) - V.min(0)))
                if diag > 20.0:
                    V = V * 1e-3
                    model.warnings.append(
                        f"'{part.name}' ağı milimetre görünüyor (köşegen {diag:.0f}); metreye çevrildi.")
            res = (V, F)
        except Exception as exc:  # noqa: BLE001 - tek ağ tüm içe aktarmayı düşürmesin
            model.warnings.append(f"'{part.name}' ağı okunamadı: {exc}")
            res = (np.zeros((0, 3)), np.zeros((0, 3), np.int64))
    cache[key] = res
    return res


def part_mesh_world(model: Model, part: Part) -> tuple[np.ndarray, np.ndarray]:
    V, F = part_mesh(model, part)
    return (part.to_world(V) if len(V) else V), F


def part_bbox_world(model: Model, part: Part) -> np.ndarray | None:
    """[[min], [max]] dünya; ağ yoksa None."""
    V, _ = part_mesh_world(model, part)
    if len(V) == 0:
        return None
    return np.array([V.min(0), V.max(0)])


def _find_mesh_bytes(meshes: dict, key: str):
    if not key:
        return None
    if key in meshes:
        return meshes[key]
    low = key.lower()
    for k, v in meshes.items():
        if _norm_mesh_path(k).lower() == low:
            return v
    base = low.rsplit("/", 1)[-1]
    for k, v in meshes.items():
        if _norm_mesh_path(k).lower().rsplit("/", 1)[-1] == base:
            return v
    return None


# ---------------------------------------------------------------------------
# JSON -> Model
# ---------------------------------------------------------------------------
def _parse_transform(x, warn, pname) -> np.ndarray:
    T = None
    try:
        arr = np.array(x, dtype=float) if x is not None else None
    except (TypeError, ValueError):
        arr = None
    if arr is not None:
        if arr.size == 16:
            T = arr.reshape(4, 4)
        elif arr.size == 12:
            T = np.vstack([arr.reshape(3, 4), [0, 0, 0, 1]])
        elif arr.size == 9:
            T = np.eye(4)
            T[:3, :3] = arr.reshape(3, 3)
    if T is None or not np.isfinite(T).all():
        if x is not None:
            warn(f"'{pname}' dönüşüm matrisi geçersiz; birim matris kullanıldı.")
        return np.eye(4)
    T = T.copy()
    T[3] = [0, 0, 0, 1]
    R = T[:3, :3]
    err = float(np.abs(R.T @ R - np.eye(3)).max())
    if err > 1e-9 or np.linalg.det(R) < 0:
        U, _, Vt = np.linalg.svd(R)
        Rn = U @ Vt
        if np.linalg.det(Rn) < 0:
            U[:, -1] *= -1
            Rn = U @ Vt
        if err > 1e-3 or np.linalg.det(R) < 0:
            warn(f"'{pname}' dönüşümü dik değil (ölçek/ayna?); dik hale getirildi.")
        T[:3, :3] = Rn
    return T


def _parse_inertia(x) -> np.ndarray | None:
    if x is None:
        return None
    try:
        arr = np.array(x, dtype=float).reshape(-1)
    except (TypeError, ValueError):
        return None
    if arr.size == 9:
        m = arr.reshape(3, 3)
        arr = np.array([m[0, 0], m[1, 1], m[2, 2], m[0, 1], m[0, 2], m[1, 2]])
    if arr.size != 6 or not np.isfinite(arr).all():
        return None
    return arr


def _parse_color(x) -> tuple:
    v = _vec(x, 3)
    if v is None:
        try:
            if x is not None and len(x) == 4:
                v = _vec(list(x)[:3], 3)
        except TypeError:
            v = None
    if v is None:
        return DEFAULT_COLOR
    if v.max() > 1.0 + 1e-9:
        v = v / 255.0
    return tuple(float(c) for c in np.clip(v, 0.0, 1.0))


def _parse_entity(d, warn, mname) -> Entity:
    if not isinstance(d, dict):
        warn(f"'{mname}' ilişkisinde geçersiz varlık atlandı.")
        return Entity(None, "other", None, None)
    part = d.get("part")
    part = None if part in (None, "", "null") else str(part)
    kind = normalize_entity_kind(d.get("kind"))
    point = _vec(d.get("point"))
    direc = _unit(_vec(d.get("dir")))
    r = _num(d.get("radius"))
    r2 = _num(d.get("radius2"))
    return Entity(part, kind, point, direc, r if (r is None or r >= 0) else abs(r), r2)


def _parse_part(d, i, warn, seen) -> Part | None:
    if not isinstance(d, dict):
        warn(f"{i + 1}. parça kaydı geçersiz; atlandı.")
        return None
    pid = _str(d.get("id")).strip() or f"p{i + 1}"
    if pid in seen:
        new = f"{pid}_{i + 1}"
        warn(f"Yinelenen parça kimliği '{pid}' -> '{new}'.")
        pid = new
    seen.add(pid)
    name = _str(d.get("name")).strip() or _str(d.get("file")).strip() or pid
    mass = _num(d.get("mass"))
    if mass is not None and mass <= 0:
        mass = None
    material = d.get("material") if isinstance(d.get("material"), dict) else None
    hints = d.get("hints") if isinstance(d.get("hints"), dict) else {}
    grp = d.get("group")
    grp = None if grp in (None, "", "null") else str(grp)
    return Part(
        id=pid,
        name=name,
        file=_str(d.get("file")),
        config=_str(d.get("config")),
        mesh=_str(d.get("mesh")),
        transform=_parse_transform(d.get("transform"), warn, name),
        fixed=_bool(d.get("fixed")),
        hidden=_bool(d.get("hidden")),
        mass=mass,
        com=_vec(d.get("com")),
        inertia=_parse_inertia(d.get("inertia")),
        material=material,
        color=_parse_color(d.get("color")),
        group=grp,
        hints=dict(hints),
    )


def _parse_mate(d, i, warn, seen) -> Mate | None:
    if not isinstance(d, dict):
        warn(f"{i + 1}. ilişki kaydı geçersiz; atlandı.")
        return None
    mid = _str(d.get("id")).strip() or f"m{i + 1}"
    if mid in seen:
        new = f"{mid}_{i + 1}"
        warn(f"Yinelenen ilişki kimliği '{mid}' -> '{new}'.")
        mid = new
    seen.add(mid)
    sw = d.get("swtype")
    try:
        sw = int(sw) if sw is not None else None
    except (TypeError, ValueError):
        sw = None
    name = _str(d.get("name")).strip() or mid
    ents_raw = d.get("entities") or []
    if not isinstance(ents_raw, list):
        ents_raw = []
    al = d.get("alignment")
    al = None if al in (None, "") else str(al).strip().lower().replace("-", "_")
    return Mate(
        id=mid,
        name=name,
        type=normalize_mate_type(d.get("type"), sw),
        swtype=sw,
        suppressed=_bool(d.get("suppressed")),
        alignment=al,
        value=_num(d.get("value")),
        min=_num(d.get("min")),
        max=_num(d.get("max")),
        ratio=_num(d.get("ratio")),
        entities=[_parse_entity(e, warn, name) for e in ents_raw],
    )


def model_from_dict(data: dict, meshes: dict[str, bytes] | None = None,
                    fallback_name: str = "Model") -> Model:
    """model.json içeriğinden Model kurar (hoşgörülü)."""
    if not isinstance(data, dict):
        raise ValueError("model.json bir JSON nesnesi değil.")
    warnings: list[str] = []
    warn = warnings.append
    # eklentinin aktarım uyarıları (TASARIM §1.1, isteğe bağlı üst düzey "warnings")
    for w in data.get("warnings") or []:
        if isinstance(w, str) and w.strip():
            warn(w.strip())
    fmt = data.get("format")
    if fmt is not None and str(fmt).lower() != FORMAT:
        raise ValueError(f"Bu bir .swanaliz modeli değil (format = '{fmt}').")
    if fmt is None:
        warn("model.json içinde 'format' alanı yok; swanaliz varsayıldı.")
    ver = data.get("version")
    try:
        if ver is not None and int(ver) > VERSION:
            warn(f"Paket sürümü {ver}; bu uygulama {VERSION}. Bazı alanlar yok sayılabilir.")
    except (TypeError, ValueError):
        pass
    source = data.get("source") if isinstance(data.get("source"), dict) else {}
    up = _unit(_vec(data.get("up")))
    if up is None:
        up = np.array([0.0, 1.0, 0.0])
    name = _str(data.get("name")).strip()
    if not name:
        asm = _str(source.get("assembly")).strip()
        name = re.sub(r"\.sldasm$", "", asm, flags=re.I) if asm else fallback_name
    parts_raw = data.get("parts") or []
    mates_raw = data.get("mates") or []
    if not isinstance(parts_raw, list):
        raise ValueError("model.json: 'parts' bir liste olmalı.")
    if not isinstance(mates_raw, list):
        warn("model.json: 'mates' bir liste değil; ilişkiler yok sayıldı.")
        mates_raw = []
    seen_p: set = set()
    parts = [p for p in (_parse_part(d, i, warn, seen_p) for i, d in enumerate(parts_raw)) if p]
    seen_m: set = set()
    mates = [m for m in (_parse_mate(d, i, warn, seen_m) for i, d in enumerate(mates_raw)) if m]
    pids = {p.id for p in parts}
    for m in mates:
        for e in m.entities:
            if e.part is not None and e.part not in pids:
                warn(f"'{m.name}' ilişkisi bilinmeyen parçaya ('{e.part}') başvuruyor.")
    model = Model(name=name, source=dict(source), up=up, parts=parts, mates=mates,
                  meshes=dict(meshes or {}), warnings=warnings)
    units = _str(data.get("units"), "SI").strip().lower()
    if units in ("mm", "millimeter", "millimetre", "milimetre"):
        scale_model(model, 1e-3)
        warn("Birimler milimetre; metreye çevrildi.")
    elif units not in ("si", "m", "meter", "metre", ""):
        warn(f"Bilinmeyen birim '{units}'; SI varsayıldı.")
    _guess_mm(model)
    return model


def _guess_mm(model: Model) -> None:
    """Konumlar açıkça mm ise (|x| > 20 m) her şeyi 1/1000 ölçekler."""
    mags = [float(np.abs(p.t).max()) for p in model.parts]
    for m in model.mates:
        for e in m.entities:
            if e.point is not None:
                mags.append(float(np.abs(e.point).max()))
    if mags and max(mags) > 20.0:
        scale_model(model, 1e-3, meshes=False)
        model.warnings.append(
            f"Konumlar milimetre görünüyor (en büyük {max(mags):.0f}); metreye çevrildi.")


def scale_model(model: Model, s: float, meshes: bool = False) -> None:
    """Uzunlukları s ile ölçekler (konumlar, varlıklar, mesafe değerleri, ipuçları, COM, atalet).

    Ağlar (STL baytları) ölçeklenmez; ``part_mesh`` ayrıca mm denetimi yapar.
    """
    for p in model.parts:
        p.transform = np.array(p.transform, float)
        p.transform[:3, 3] *= s
        if p.com is not None:
            p.com = p.com * s
        if p.inertia is not None:
            p.inertia = p.inertia * s * s
        h = p.hints or {}
        for sp in h.get("sweep_paths") or []:
            if isinstance(sp, dict):
                try:
                    sp["points"] = (np.asarray(sp.get("points"), float) * s).tolist()
                except (TypeError, ValueError):
                    pass
                prof = sp.get("profile")
                if isinstance(prof, dict):
                    for k in ("diameter", "width", "height"):
                        if _num(prof.get(k)) is not None:
                            prof[k] = _num(prof[k]) * s
        hx = h.get("helix")
        if isinstance(hx, dict):
            for k in ("diameter", "pitch"):
                if _num(hx.get(k)) is not None:
                    hx[k] = _num(hx[k]) * s
            v = _vec(hx.get("axis_point"))
            if v is not None:
                hx["axis_point"] = (v * s).tolist()
        if _num(h.get("sheet_thickness")) is not None:
            h["sheet_thickness"] = _num(h["sheet_thickness"]) * s
    for m in model.mates:
        for e in m.entities:
            if e.point is not None:
                e.point = e.point * s
            if e.radius is not None:
                e.radius *= s
            if e.radius2 is not None:
                e.radius2 *= s
        if m.type != "angle":
            for k in ("value", "min", "max"):
                if getattr(m, k) is not None:
                    setattr(m, k, getattr(m, k) * s)
    model.mesh_cache.clear()


# ---------------------------------------------------------------------------
# load / save
# ---------------------------------------------------------------------------
def _decode_json(raw: bytes, where: str) -> dict:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{where} UTF-8 değil: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{where} bozuk JSON (satır {exc.lineno}, sütun {exc.colno}): {exc.msg}") from exc


def load(path) -> Model:
    """`.swanaliz` paketini (ya da açılmış klasörü / model.json dosyasını) okur."""
    meshes: dict[str, bytes] = {}
    if hasattr(path, "read"):
        src = path
        fname = getattr(path, "name", "model")
    else:
        p = Path(path)
        fname = p.name
        if not p.exists():
            raise ValueError(f"Dosya bulunamadı: {p}")
        if p.is_dir():
            js = p / "model.json"
            if not js.exists():
                raise ValueError(f"Klasörde model.json yok: {p}")
            data = _decode_json(js.read_bytes(), "model.json")
            md = p / "meshes"
            if md.is_dir():
                for f in md.rglob("*"):
                    if f.is_file():
                        meshes[_norm_mesh_path(str(f.relative_to(p)))] = f.read_bytes()
            return model_from_dict(data, meshes, fallback_name=p.name)
        if p.suffix.lower() == ".json":
            data = _decode_json(p.read_bytes(), p.name)
            md = p.parent / "meshes"
            if md.is_dir():
                for f in md.rglob("*"):
                    if f.is_file():
                        meshes[_norm_mesh_path(str(f.relative_to(p.parent)))] = f.read_bytes()
            return model_from_dict(data, meshes, fallback_name=p.stem)
        src = p
    try:
        zf = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"'{fname}' geçerli bir .swanaliz (zip) dosyası değil: {exc}") from exc
    with zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        cand = [n for n in names if n.replace("\\", "/").rsplit("/", 1)[-1].lower() == "model.json"]
        if not cand:
            raise ValueError(f"'{fname}' içinde model.json yok.")
        js = min(cand, key=lambda n: n.count("/"))
        root = js.replace("\\", "/")[: -len("model.json")]
        try:
            data = _decode_json(zf.read(js), "model.json")
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            raise ValueError(f"model.json okunamadı: {exc}") from exc
        for n in names:
            nn = n.replace("\\", "/")
            if nn == js.replace("\\", "/") or not nn.startswith(root):
                continue
            rel = _norm_mesh_path(nn[len(root):])
            if rel.lower().endswith(".stl"):
                try:
                    meshes[rel] = zf.read(n)
                except Exception:  # noqa: BLE001
                    pass
    stem = re.sub(r"\.swanaliz$", "", str(fname), flags=re.I)
    return model_from_dict(data, meshes, fallback_name=Path(stem).name or "Model")


def _jsonable(x):
    if isinstance(x, np.ndarray):
        return [_jsonable(v) for v in x.tolist()]
    if isinstance(x, (np.floating, float)):
        v = float(x)
        return v if math.isfinite(v) else None
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    return x


def model_to_dict(model: Model) -> dict:
    parts = []
    for p in model.parts:
        parts.append({
            "id": p.id, "name": p.name, "file": p.file, "config": p.config, "mesh": p.mesh,
            "transform": np.asarray(p.transform, float).reshape(-1),
            "fixed": bool(p.fixed), "hidden": bool(p.hidden), "mass": p.mass, "com": p.com,
            "inertia": p.inertia, "material": p.material, "color": list(p.color),
            "group": p.group, "hints": p.hints or {},
        })
    mates = []
    for m in model.mates:
        mates.append({
            "id": m.id, "name": m.name, "type": m.type, "swtype": m.swtype,
            "suppressed": bool(m.suppressed), "alignment": m.alignment, "value": m.value,
            "min": m.min, "max": m.max, "ratio": m.ratio,
            "entities": [{"part": e.part, "kind": e.kind, "point": e.point, "dir": e.dir,
                          "radius": e.radius, "radius2": e.radius2} for e in m.entities],
        })
    return _jsonable({
        "format": FORMAT, "version": VERSION, "name": model.name, "source": model.source or {},
        "units": "SI", "up": model.up, "parts": parts, "mates": mates,
    })


def save(model: Model, path) -> None:
    """Modeli `.swanaliz` zip olarak yazar (önce geçici dosya, sonra yer değiştirme)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(model_to_dict(model), ensure_ascii=False, indent=1).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".swanaliz_", suffix=".tmp", dir=str(p.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("model.json", payload)
            for k, data in model.meshes.items():
                zf.writestr(_norm_mesh_path(k), bytes(data))
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_bytes(model: Model) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("model.json", json.dumps(model_to_dict(model), ensure_ascii=False).encode("utf-8"))
        for k, data in model.meshes.items():
            zf.writestr(_norm_mesh_path(k), bytes(data))
    return buf.getvalue()
