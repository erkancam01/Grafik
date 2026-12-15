#!/usr/bin/env python
"""SW Analiz arayüzü için SAHTE (mock) sunucu.

Gerçek çekirdek (Chrono) yerine, TASARIM.md §3'teki WebSocket protokolünü konuşan ve
basit bir krank-biyel mekanizmasını *kinematik olarak* oynatan bir geliştirme sunucusu.

Çalıştırma:
    python testler/sahte_sunucu.py --port 8765            # boş başlar (karşılama ekranı)
    python testler/sahte_sunucu.py --port 8765 --ornek    # örnek model yüklü başlar

Sunduğu yollar:
    GET  /            -> uygulama/web/index.html
    GET  /<dosya>     -> uygulama/web/ altındaki statik dosyalar
    GET  /mesh/<yol>  -> bellekteki ikili STL'ler (parça-yerel, metre)
    POST /api/upload  -> multipart "file" (zip/.swanaliz); örnek modeli dosya adıyla açar
    GET  /ws          -> WebSocket
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import random
import time
import zipfile
from pathlib import Path

import numpy as np
import trimesh
from aiohttp import WSMsgType, web
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

KOK = Path(__file__).resolve().parents[1]
WEB = KOK / "uygulama" / "web"
MM = 1e-3
FPS = 30.0

# --------------------------------------------------------------------------- geometri


def _y_ekseni(m: trimesh.Trimesh) -> trimesh.Trimesh:
    """+Z yönünde ekstrüde edilmiş ağı +Y yönüne çevirir: (x, y, z) -> (x, z, -y)."""
    m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, [1, 0, 0]))
    return m


def kutu(ex, ey, ez, merkez=(0, 0, 0)) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=[ex * MM, ey * MM, ez * MM])
    m.apply_translation(np.array(merkez) * MM)
    return m


def silindir_y(r, y0, y1, x=0.0, z=0.0, kesit=40) -> trimesh.Trimesh:
    m = trimesh.creation.cylinder(radius=r * MM, height=(y1 - y0) * MM, sections=kesit)
    _y_ekseni(m)
    m.apply_translation([x * MM, (y0 + y1) / 2 * MM, z * MM])
    return m


def disli(dis_sayisi, modul, kalinlik, y0, delik=3.2, krank=None) -> trimesh.Trimesh:
    rp = dis_sayisi * modul / 2
    ra, rf = rp + modul, rp - 1.25 * modul
    n = dis_sayisi * 24
    pts = []
    for i in range(n):
        phi = 2 * math.pi * i / n
        u = (phi * dis_sayisi / (2 * math.pi) + 0.5) % 1.0  # 0.5 = diş ortası
        if u < 0.12 or u > 0.88:
            f = 0.0
        elif u < 0.38:
            f = (u - 0.12) / 0.26
        elif u <= 0.62:
            f = 1.0
        else:
            f = (0.88 - u) / 0.26
        f = 0.5 - 0.5 * math.cos(math.pi * f)
        r = rf + (ra - rf) * f
        pts.append((r * math.cos(phi) * MM, r * math.sin(phi) * MM))
    poly = Polygon(pts).difference(Point(0, 0).buffer(delik * MM, 32))
    m = trimesh.creation.extrude_polygon(poly, kalinlik * MM)
    _y_ekseni(m)
    m.apply_translation([0, y0 * MM, 0])
    parcalar = [m]
    # göbek
    parcalar.append(_halka(delik, delik + 3.5, y0 + kalinlik, y0 + kalinlik + 2))
    if krank:
        kr, ky0, ky1 = krank
        parcalar.append(silindir_y(2.0, ky0, ky1, x=kr, z=0, kesit=28))
    return trimesh.util.concatenate(parcalar)


def _halka(r0, r1, y0, y1) -> trimesh.Trimesh:
    poly = Point(0, 0).buffer(r1 * MM, 48).difference(Point(0, 0).buffer(r0 * MM, 32))
    m = trimesh.creation.extrude_polygon(poly, (y1 - y0) * MM)
    _y_ekseni(m)
    m.apply_translation([0, y0 * MM, 0])
    return m


def biyel(L, kalinlik) -> trimesh.Trimesh:
    govde = unary_union([
        Point(0, 0).buffer(5.5 * MM, 40),
        Point(L * MM, 0).buffer(5.5 * MM, 40),
        Polygon([(0, -3.5 * MM), (L * MM, -3.5 * MM), (L * MM, 3.5 * MM), (0, 3.5 * MM)]),
    ])
    govde = govde.difference(Point(0, 0).buffer(2.2 * MM, 24)).difference(Point(L * MM, 0).buffer(2.2 * MM, 24))
    m = trimesh.creation.extrude_polygon(govde, kalinlik * MM)
    _y_ekseni(m)
    # yerel y: 0..kalınlık
    return m


def boru_agi(pts: np.ndarray, r: float, kesit=12) -> trimesh.Trimesh:
    """Nokta dizisi boyunca boru (yay teli) ağı."""
    n = len(pts)
    t = np.gradient(pts, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    ref = np.array([0.0, 1.0, 0.0]) if abs(t[0][1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    nrm = np.cross(t[0], ref)
    nrm /= np.linalg.norm(nrm)
    verts = []
    for i in range(n):
        nrm = nrm - t[i] * np.dot(nrm, t[i])
        nrm /= np.linalg.norm(nrm)
        b = np.cross(t[i], nrm)
        for k in range(kesit):
            a = 2 * math.pi * k / kesit
            verts.append(pts[i] + r * (math.cos(a) * nrm + math.sin(a) * b))
    faces = []
    for i in range(n - 1):
        for k in range(kesit):
            a, b2 = i * kesit + k, i * kesit + (k + 1) % kesit
            c, d = a + kesit, b2 + kesit
            faces += [[a, c, b2], [b2, c, d]]
    # uç kapakları
    verts.append(pts[0])
    verts.append(pts[-1])
    c0, c1 = len(verts) - 2, len(verts) - 1
    for k in range(kesit):
        faces.append([c0, (k + 1) % kesit, k])
        faces.append([c1, (n - 1) * kesit + k, (n - 1) * kesit + (k + 1) % kesit])
    return trimesh.Trimesh(np.array(verts), np.array(faces), process=False)


# --------------------------------------------------------------------------- dönüşümler


def quat_y(a: float):
    """+Y çevresinde a radyan dönme: [qw, qx, qy, qz]."""
    return [math.cos(a / 2), 0.0, math.sin(a / 2), 0.0]


def mat_poz(p, q) -> np.ndarray:
    w, x, y, z = q
    R = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = p
    return M


def yuvarla(v, n=6):
    return [round(float(x), n) for x in v]


# --------------------------------------------------------------------------- sahte model

# Mekanizma ölçüleri (mm)
G1 = np.array([-40.0, 0.0, 0.0])      # dişli-1 ekseni (krank)
G2 = np.array([-40.0, 0.0, -30.0])    # dişli-2 ekseni
R_KRANK = 12.0
L_BIYEL = 50.0
DUVAR_X = 62.0
SURGU_YARI = 8.0
YAY_Y = 5.0
YAPRAK_ANKRAJ_X = -8.0
YAPRAK_UC_X = -40.0
YAPRAK_Z = -30.0 - 14.4
TETA0 = math.pi / 2
ORAN = 18 / 12  # dişli oranı

MALZEME_G = {"yay_celigi": 79.3e9, "paslanmaz": 69.0e9, "pirinc": 35.0e9, "fosfor_bronz": 41.4e9, "pom": 1.0e9}
MALZEME_E = {"yay_celigi": 206e9, "paslanmaz": 193e9, "pirinc": 100e9, "fosfor_bronz": 103e9, "pom": 2.8e9}
MALZEME_RHO = {"yay_celigi": 7850, "paslanmaz": 7900, "pirinc": 8500, "fosfor_bronz": 8800, "pom": 1410}


def yay_k(p: dict) -> float:
    G = MALZEME_G.get(p.get("material") or "yay_celigi", 79.3e9)
    d, D, n = p.get("wire_d") or 1e-3, p.get("mean_d") or 8e-3, max(p.get("turns") or 1.0, 0.5)
    return G * d ** 4 / (8 * D ** 3 * n)


def krank(teta):
    """Krank açısından (rad) biyel uçları ve sürgü konumu (mm)."""
    p1x = G1[0] + R_KRANK * math.cos(teta)
    p1z = G1[2] - R_KRANK * math.sin(teta)
    xs = p1x + math.sqrt(max(L_BIYEL ** 2 - p1z ** 2, 1e-9))
    return p1x, p1z, xs


def helis_noktalari(x_a, x_b, ortalama_d, tel_d, sarim):
    """x_a..x_b arasında X ekseni boyunca uçları kapalı helezon yay ekseni (mm)."""
    uc = 0.75
    T = sarim + 2 * uc
    n = int(T * 24) + 1
    boy = x_b - x_a
    aktif = max(boy - 2 * uc * tel_d - tel_d, 0.1)
    R = ortalama_d / 2
    pts = []
    for i in range(n):
        u = T * i / (n - 1)
        if u < uc:
            s = u * tel_d
        elif u > T - uc:
            s = boy - tel_d / 2 - (T - u) * tel_d
        else:
            s = uc * tel_d + (u - uc) / sarim * aktif
        s = min(max(s, 0.0), boy)
        a = 2 * math.pi * u
        pts.append((x_a + s + (tel_d / 2 if u < uc else 0), YAY_Y + R * math.cos(a), R * math.sin(a)))
    return np.array(pts)


def yaprak_noktalari(sapma):
    L = YAPRAK_ANKRAJ_X - YAPRAK_UC_X
    pts = []
    for i in range(61):
        s = L * i / 60
        w = sapma * (3 * L * s * s - s ** 3) / (2 * L ** 3)
        pts.append((YAPRAK_ANKRAJ_X - s, 4.0, YAPRAK_Z - w))
    return np.array(pts)


class SahteModel:
    """Örnek mekanizmanın parçaları, ağları ve kinematiği."""

    def __init__(self, ad="Krank-Biyel Mekanizması"):
        self.ad = ad
        self.meshler: dict[str, bytes] = {}
        self.parcalar: list[dict] = []
        self._yerel: dict[str, trimesh.Trimesh] = {}
        self._kur()

    def _ekle(self, pid, ad, dosya, mesh, poz, renk, rol, neden, yay=None):
        url_yol = f"meshes/{Path(dosya).stem}__Varsayilan.stl"
        self.meshler[url_yol] = trimesh.exchange.stl.export_stl(mesh)
        self._yerel[pid] = mesh
        self.parcalar.append({
            "id": pid, "name": ad, "file": dosya, "mesh_url": "/mesh/" + url_yol,
            "_poz0": poz, "color": renk, "role": rol, "auto_role": rol, "role_reason": neden,
            "spring": yay,
        })

    def _kur(self):
        sifir = ([0, 0, 0], [1, 0, 0, 0])
        p1x, p1z, xs = krank(TETA0)
        taban = kutu(160, 6, 90, (2, -3, -15))
        self._ekle("c1", "Taban", "Taban.SLDPRT", taban, sifir, [0.80, 0.82, 0.85], "fixed",
                   "Montajda sabitlenmiş (Sabit)")
        kizak = trimesh.util.concatenate([kutu(78, 6, 3.5, (22, 3, z)) for z in (-8.9, 8.9)])
        self._ekle("c2", "Kızak", "Kizak.SLDPRT", kizak, sifir, [0.55, 0.58, 0.63], "fixed",
                   "Tabana kilitli (Kilit ilişkisi)")
        duvar = kutu(8, 22, 28, (DUVAR_X + 4, 11, 0))
        self._ekle("c3", "Dayama", "Dayama.SLDPRT", duvar, sifir, [0.55, 0.58, 0.63], "fixed",
                   "Tabana kilitli (Kilit ilişkisi)")
        d1 = disli(18, 2.0, 6, 1.0, krank=(R_KRANK, 9.0, 19.0))
        self._ekle("c4", "Dişli-1", "Disli_18Z.SLDPRT", d1, ((G1 * MM).tolist(), quat_y(TETA0)),
                   [0.86, 0.70, 0.38], "rigid", "Mafsallı; ilişkilerle dönebiliyor")
        d2 = disli(12, 2.0, 6, 1.0)
        self._ekle("c5", "Dişli-2", "Disli_12Z.SLDPRT", d2, ((G2 * MM).tolist(), quat_y(-ORAN * TETA0)),
                   [0.62, 0.66, 0.72], "rigid", "Mafsallı; ilişkilerle dönebiliyor")
        by = biyel(L_BIYEL, 4)
        aci = math.atan2(-(0 - p1z), xs - p1x)
        self._ekle("c6", "Biyel", "Biyel.SLDPRT", by, ([p1x * MM, 13 * MM, p1z * MM], quat_y(aci)),
                   [0.30, 0.47, 0.78], "rigid", "İki ucundan mafsallı")
        surgu = trimesh.util.concatenate([kutu(16, 10, 14, (0, 5, 0)), silindir_y(2.0, 10, 18, kesit=28)])
        self._ekle("c7", "Sürgü", "Surgu.SLDPRT", surgu, ([xs * MM, 0, 0], [1, 0, 0, 0]),
                   [0.84, 0.45, 0.30], "rigid", "Kızak boyunca kayabiliyor")
        yay = {"wire_d": 1.2e-3, "mean_d": 10e-3, "turns": 12.0, "free_length": 60e-3,
               "width": None, "thickness": None, "material": "yay_celigi",
               "E": 206e9, "G": 79.3e9, "density": 7850, "k": 0.0, "source": "sw",
               "attach": {"start": "c7", "end": "c3"}}
        yay["k"] = yay_k(yay)
        hp = helis_noktalari(xs + SURGU_YARI, DUVAR_X, 10.0, 1.2, 12.0)
        yay_mesh = boru_agi(hp * MM, 0.6 * MM, 10)
        self._ekle("c8", "Baskı yayı", "Baski_Yayi.SLDPRT", yay_mesh, sifir, [0.42, 0.45, 0.50],
                   "coil_spring", "Adında 'yay' geçiyor ve helis unsuru bulundu", yay)
        yaprak = {"wire_d": None, "mean_d": None, "turns": None, "free_length": 32e-3,
                  "width": 6e-3, "thickness": 0.5e-3, "material": "yay_celigi",
                  "E": 206e9, "G": 79.3e9, "density": 7850, "k": 0.0, "source": "mesh_fit",
                  "attach": {"start": "c10", "end": None}}
        yaprak["k"] = 3 * 206e9 * (6e-3 * 0.5e-3 ** 3 / 12) / (32e-3) ** 3
        ym = kutu(32, 6, 0.5, ((YAPRAK_ANKRAJ_X + YAPRAK_UC_X) / 2, 4, YAPRAK_Z))
        self._ekle("c9", "Mandal yayı", "Mandal_Yayi.SLDPRT", ym, sifir, [0.36, 0.40, 0.44],
                   "leaf_spring", "İnce sac parça (0,5 mm) ve adında 'yay' geçiyor", yaprak)
        tutucu = kutu(6, 12, 8, (YAPRAK_ANKRAJ_X + 3, 6, YAPRAK_Z))
        self._ekle("c10", "Yay tutucu", "Yay_Tutucu.SLDPRT", tutucu, sifir, [0.55, 0.58, 0.63], "fixed",
                   "Tabana kilitli (Kilit ilişkisi)")
        pim = silindir_y(3.0, 0, 9.5)  # aynı dosya -> tek STL, iki örnek
        self._ekle("c11", "Pim-1", "Pim.SLDPRT", pim, ((G1 * MM).tolist(), [1, 0, 0, 0]),
                   [0.70, 0.72, 0.75], "rigid", "Tabana eş merkezli + çakışık; dönebilir")
        self._ekle("c12", "Pim-2", "Pim.SLDPRT", pim, ((G2 * MM).tolist(), [1, 0, 0, 0]),
                   [0.70, 0.72, 0.75], "rigid", "Tabana eş merkezli + çakışık; dönebilir")
        self._ekle("c13", "Etiket", "Etiket.SLDPRT", kutu(0.6, 12, 20, (DUVAR_X + 8.3, 11, 0)), sifir,
                   [0.95, 0.95, 0.95], "ignore", "Montajda gizli parça")
        self.eklemler = [
            {"id": "j1", "a": "c4", "b": "c11", "kind": "revolute", "label": "Döner (Eş Merkezli1 + Çakışık1)",
             "origin": yuvarla(G1 * MM), "axis": [0, 1, 0], "mates": ["m1", "m2"]},
            {"id": "j2", "a": "c5", "b": "c12", "kind": "revolute", "label": "Döner (Eş Merkezli2 + Çakışık2)",
             "origin": yuvarla(G2 * MM), "axis": [0, 1, 0], "mates": ["m3", "m4"]},
            {"id": "j3", "a": "c6", "b": "c4", "kind": "revolute", "label": "Döner (Eş Merkezli3 + Çakışık5)",
             "origin": yuvarla(np.array([p1x, 13, p1z]) * MM), "axis": [0, 1, 0], "mates": ["m5", "m6"]},
            {"id": "j4", "a": "c6", "b": "c7", "kind": "revolute", "label": "Döner (Eş Merkezli4 + Çakışık6)",
             "origin": yuvarla(np.array([xs, 13, 0]) * MM), "axis": [0, 1, 0], "mates": ["m7", "m8"]},
            {"id": "j5", "a": "c7", "b": "c2", "kind": "prismatic", "label": "Kayar (Çakışık7 + Çakışık8 + Paralel1)",
             "origin": [0, 0, 0], "axis": [1, 0, 0], "mates": ["m9", "m10", "m11"]},
            {"id": "j6", "a": "c11", "b": None, "kind": "fixed", "label": "Sabit (Eş Merkezli5 + Çakışık3 + Paralel2)",
             "origin": yuvarla(G1 * MM), "axis": None, "mates": ["m12", "m13", "m14"]},
            {"id": "j7", "a": "c12", "b": None, "kind": "fixed", "label": "Sabit (Eş Merkezli6 + Çakışık4 + Paralel3)",
             "origin": yuvarla(G2 * MM), "axis": None, "mates": ["m15", "m16", "m17"]},
        ]
        self.atlanan = [
            {"id": "m20", "name": "Dişli1", "type": "gear",
             "reason": "Dişli ilişkisi kullanılmadı; dişler temasla kavrar."},
            {"id": "m21", "name": "Mesafe3", "type": "distance", "reason": "Bastırılmış (suppressed) ilişki."},
            {"id": "m22", "name": "Sınır Açısı1", "type": "angle",
             "reason": "Sınır ilişkisi henüz desteklenmiyor; dayama teması kullanılacak."},
        ]

    def yerel(self, pid) -> trimesh.Trimesh:
        return self._yerel[pid]


class Sunucu:
    def __init__(self, ornek: bool):
        self.istemciler: set[web.WebSocketResponse] = set()
        self.model: SahteModel | None = None
        self.dosya = None
        self.durum = "idle"
        self.ayar = {"precision": 50, "gravity": True}
        self.suruculer: list[dict] = []
        self.sayac = 1
        self.kurulum: asyncio.Task | None = None
        self.surukle = None
        self._ilk_ornek = ornek
        self.sifirla_durum()

    # ---------------------------------------------------------------- durum
    def sifirla_durum(self):
        self.t = 0.0
        self.adim = 0
        self.teta = TETA0
        self.omega = 0.0

    def rol(self, pid):
        for p in self.model.parcalar:
            if p["id"] == pid:
                return p["role"]
        return None

    def parca(self, pid):
        return next((p for p in self.model.parcalar if p["id"] == pid), None) if self.model else None

    def kilitli(self):
        return any(self.rol(c) in ("fixed",) for c in ("c4", "c5", "c6", "c7"))

    def rtf(self):
        return max(0.12, 1.6 - 1.4 * self.ayar["precision"] / 100) * (0.94 + 0.12 * random.random())

    # ---------------------------------------------------------------- mesajlar
    async def yayinla(self, msg: dict):
        veri = json.dumps(msg, ensure_ascii=False)
        for ws in list(self.istemciler):
            try:
                await ws.send_str(veri)
            except Exception:  # noqa: BLE001
                self.istemciler.discard(ws)

    async def durum_yolla(self, state, message="", progress=0.0):
        self.durum = state
        await self.yayinla({"t": "status", "state": state, "message": message, "progress": progress})

    async def toast(self, text, level="info"):
        await self.yayinla({"t": "toast", "level": level, "text": text})

    def model_msg(self) -> dict:
        m = self.model
        parts = []
        for p in m.parcalar:
            pos, q = p["_poz0"]
            M = mat_poz(pos, q)
            mesh = m.yerel(p["id"]).copy()
            mesh.apply_transform(M)
            yay = p["spring"] if p["role"] in ("coil_spring", "wire_spring", "leaf_spring") else None
            parts.append({
                "id": p["id"], "name": p["name"], "file": p["file"], "mesh_url": p["mesh_url"],
                "transform": yuvarla(M.flatten(), 7), "color": p["color"],
                "role": p["role"], "auto_role": p["auto_role"], "role_reason": p["role_reason"],
                "spring": yay, "bbox": [yuvarla(mesh.bounds[0]), yuvarla(mesh.bounds[1])],
            })
        return {"t": "model", "name": m.ad, "parts": parts, "joints": m.eklemler,
                "skipped_mates": m.atlanan, "drivers": self.suruculer, "settings": dict(self.ayar),
                "warnings": ["Dişli1 ilişkisi kullanılmadı; dişler temasla kavrayacak.",
                             "Etiket parçası montajda gizli; hesaba katılmadı."]}

    def kare(self) -> dict:
        m = self.model
        teta = self.teta
        p1x, p1z, xs = krank(teta)
        aci = math.atan2(-(0 - p1z), xs - p1x)
        teta2 = -ORAN * teta
        poz = {
            "c4": ((G1 * MM).tolist(), quat_y(teta)),
            "c5": ((G2 * MM).tolist(), quat_y(teta2)),
            "c6": ([p1x * MM, 13 * MM, p1z * MM], quat_y(aci)),
            "c7": ([xs * MM, 0, 0], [1, 0, 0, 0]),
        }
        bodies = {}
        for p in m.parcalar:
            if p["role"] in ("ignore", "coil_spring", "wire_spring", "leaf_spring"):
                continue
            pos, q = poz.get(p["id"], p["_poz0"])
            bodies[p["id"]] = yuvarla(list(pos) + list(q), 7)
        springs = {}
        yay = self.parca("c8")
        if yay and yay["role"] == "coil_spring":
            prm = yay["spring"]
            x_a = xs + SURGU_YARI
            boy = DUVAR_X - x_a
            serbest = prm["free_length"] / MM
            bas = max(serbest - boy, 0)
            D = prm["mean_d"] / MM * (1 + 0.04 * bas / serbest)
            d = prm["wire_d"] / MM
            pts = helis_noktalari(x_a, DUVAR_X, D, d, prm["turns"]) * MM
            springs["c8"] = {"pts": [yuvarla(v) for v in pts], "radius": round(d / 2 * MM, 7),
                             "length": round(boy * MM, 6), "inner_d": round((D - d) * MM, 6),
                             "outer_d": round((D + d) * MM, 6), "force": round(prm["k"] * bas * MM, 3)}
        yaprak = self.parca("c9")
        if yaprak and yaprak["role"] == "leaf_spring":
            u = ((math.pi / 2 - teta2) / (2 * math.pi / 12)) % 1.0
            sapma = 0.25 + 0.9 * (0.5 + 0.5 * math.cos(2 * math.pi * u))
            if self.ayar["gravity"]:
                sapma += 0.05
            pts = yaprak_noktalari(sapma) * MM
            k = yaprak["spring"]["k"]
            springs["c9"] = {"pts": [yuvarla(v) for v in pts], "radius": 0.5e-3,
                             "length": round(abs(pts[-1][0] - pts[0][0]), 6), "inner_d": None, "outer_d": None,
                             "force": round(k * sapma * MM, 3)}
        drivers = {}
        for d in self.suruculer:
            if not d["enabled"]:
                drivers[d["id"]] = {"value": 0.0, "unit": "N·m" if d["kind"] == "motor" else "N"}
            elif d["kind"] == "motor" and d["mode"] == "speed":
                tork = 0.02 + 0.012 * abs(math.sin(teta)) * (1 + random.random() * 0.1)
                drivers[d["id"]] = {"value": round(tork, 4), "unit": "N·m"}
            elif d["kind"] == "motor":
                drivers[d["id"]] = {"value": round(self.omega * 60 / (2 * math.pi), 2), "unit": "dev/dk"}
            else:
                drivers[d["id"]] = {"value": d["value"], "unit": "N"}
        return {"t": "frame", "time": round(self.t, 5), "step": self.adim, "bodies": bodies, "springs": springs,
                "drivers": drivers, "contacts": 6 + int(4 * abs(math.sin(teta * 3))), "rtf": round(self.rtf(), 3)}

    # ---------------------------------------------------------------- benzetim
    def ilerle(self, dt):
        self.t += dt
        self.adim += max(1, int(dt / 2e-4))
        if self.kilitli():
            self.omega = 0.0
            return
        if self.surukle:
            hedef = self._surukle_hedef()
            if hedef is not None:
                fark = math.atan2(math.sin(hedef - self.teta), math.cos(hedef - self.teta))
                adim = max(-0.25, min(0.25, fark * 0.35))
                self.teta += adim
                self.omega = adim / dt if dt > 0 else 0
                return
        omega = 0.0
        for d in self.suruculer:
            if d["kind"] != "motor" or not d["enabled"]:
                continue
            isaret = -1.0 if (d.get("dir") or [0, 1, 0])[1] < 0 else 1.0
            w = d["value"] * 2 * math.pi / 60 if d["mode"] == "speed" else d["value"] * 60.0
            if d["part"] == "c5":
                w = -w / ORAN
            omega += isaret * w
        self.omega = omega
        self.teta += omega * dt

    def _surukle_hedef(self):
        s = self.surukle
        hedef = np.array(s["hedef"]) / MM
        pid = s["part"]
        if pid in ("c4", "c5"):
            merkez = G1 if pid == "c4" else G2
            phi = math.atan2(-(hedef[2] - merkez[2]), hedef[0] - merkez[0])
            t2 = phi - s["yerel_aci"]
            return t2 if pid == "c4" else -t2 / ORAN
        if pid in ("c6", "c7"):
            istenen = min(max(hedef[0] - s["ofset_x"], krank(math.pi)[2]), krank(0)[2])
            en_iyi, en_iyi_puan = self.teta, 1e9
            for i in range(-90, 91):
                t2 = self.teta + i * math.pi / 90
                puan = abs(krank(t2)[2] - istenen) + 0.02 * abs(t2 - self.teta)
                if puan < en_iyi_puan:
                    en_iyi, en_iyi_puan = t2, puan
            return en_iyi
        return None

    async def dongu(self):
        while True:
            t0 = time.perf_counter()
            if self.model and self.durum == "running":
                self.ilerle(self.rtf() / FPS)
                await self.yayinla(self.kare())
            await asyncio.sleep(max(0.0, 1 / FPS - (time.perf_counter() - t0)))

    async def kur(self, ad=None, yeni=False, kisa=False):
        """Modeli (yeniden) kurar: building durumu, ilerleme, model + t=0 karesi."""
        adimlar = ["Paket okunuyor…", "Parçalar hazırlanıyor…", "Çarpışma ağları hazırlanıyor…",
                   "Yaylar kuruluyor…", "Mafsallar kuruluyor…"]
        if kisa:
            adimlar = adimlar[3:]
        for i, mesaj in enumerate(adimlar):
            await self.durum_yolla("building", mesaj, i / len(adimlar))
            await asyncio.sleep(0.12 if kisa else 0.18)
        if yeni or self.model is None:
            self.model = SahteModel(ad or "Krank-Biyel Mekanizması")
            self.suruculer = [{"id": "d1", "kind": "motor", "part": "c4", "joint": "j1",
                               "point": yuvarla(G1 * MM), "dir": [0, 1, 0], "mode": "speed",
                               "value": 30.0, "enabled": True, "label": "Motor 1"}]
            self.sayac = 2
        self.sifirla_durum()
        self.surukle = None
        await self.durum_yolla("building", "Hazırlanıyor…", 1.0)
        await self.yayinla(self.model_msg())
        await self.yayinla(self.kare())
        await self.durum_yolla("ready", "Hazır", 1.0)

    def kur_baslat(self, **kw):
        if self.kurulum and not self.kurulum.done():
            self.kurulum.cancel()
        self.kurulum = asyncio.ensure_future(self.kur(**kw))

    # ---------------------------------------------------------------- istemci iletileri
    async def isle(self, msg: dict):
        t = msg.get("t")
        if t == "open_demo":
            self.dosya = None
            self.kur_baslat(yeni=True)
        elif t == "open_dialog":
            await self.toast("Sahte sunucu: dosya penceresi yok, örnek model açılıyor.")
            self.dosya = "C:\\Projeler\\Ornek.swanaliz"
            self.kur_baslat(ad="Ornek", yeni=True)
        elif t == "open":
            yol = str(msg.get("path") or "")
            self.dosya = yol
            self.kur_baslat(ad=Path(yol.replace("\\", "/")).stem or "Model", yeni=True)
        elif not self.model:
            await self.toast("Önce bir model açın.", "warn")
        elif t == "set_role":
            p = self.parca(msg.get("part"))
            rol = msg.get("role")
            if not p or rol not in ("rigid", "fixed", "coil_spring", "wire_spring", "leaf_spring", "ignore"):
                await self.toast("Geçersiz rol isteği.", "error")
                return
            p["role"] = rol
            if rol in ("coil_spring", "wire_spring", "leaf_spring") and not p["spring"]:
                p["spring"] = {"wire_d": 1e-3, "mean_d": 8e-3, "turns": 6.0, "free_length": 20e-3,
                               "width": None, "thickness": None, "material": "yay_celigi", "E": 206e9,
                               "G": 79.3e9, "density": 7850, "k": 0.0, "source": "mesh_fit",
                               "attach": {"start": None, "end": None}}
                p["spring"]["k"] = yay_k(p["spring"])
            self.kur_baslat(kisa=True)
        elif t == "set_spring":
            p = self.parca(msg.get("part"))
            if not p or not p["spring"]:
                await self.toast("Bu parça yay değil.", "error")
                return
            prm = msg.get("params") or {}
            for k in ("wire_d", "mean_d", "turns", "free_length", "width", "thickness", "material"):
                if prm.get(k) is not None:
                    p["spring"][k] = prm[k]
            p["spring"]["source"] = "user"
            if p["spring"].get("mean_d"):
                p["spring"]["k"] = yay_k(p["spring"])
            self.kur_baslat(kisa=True)
        elif t == "precision":
            self.ayar["precision"] = int(max(0, min(100, msg.get("value", 50))))
            self.kur_baslat(kisa=True)
        elif t == "gravity":
            self.ayar["gravity"] = bool(msg.get("on"))
            await self.toast("Yerçekimi açık." if self.ayar["gravity"] else "Yerçekimi kapalı.")
        elif t == "play":
            await self.durum_yolla("running", "Çalışıyor")
        elif t == "pause":
            await self.durum_yolla("paused", "Duraklatıldı")
        elif t == "reset":
            self.sifirla_durum()
            await self.durum_yolla("ready", "Hazır")
            await self.yayinla(self.kare())
        elif t == "step":
            self.ilerle(self.rtf() / FPS)
            await self.durum_yolla("paused", "Duraklatıldı")
            await self.yayinla(self.kare())
        elif t == "add_driver":
            d = dict(msg.get("driver") or {})
            if not self.parca(d.get("part")):
                await self.toast("Sürücü için parça bulunamadı.", "error")
                return
            n_ayni = sum(1 for x in self.suruculer if x.get("kind") == d.get("kind")) + 1
            d["id"] = f"d{self.sayac}"
            self.sayac += 1
            d.setdefault("enabled", True)
            d.setdefault("mode", "speed" if d.get("kind") == "motor" else "force")
            d.setdefault("value", 30.0 if d.get("kind") == "motor" else 5.0)
            if d.get("kind") == "motor" and not d.get("joint"):
                d["joint"] = next((j["id"] for j in self.model.eklemler
                                   if d["part"] in (j["a"], j["b"]) and j["kind"] == "revolute"), None)
            d["label"] = d.get("label") or f"{'Motor' if d.get('kind') == 'motor' else 'Kuvvet'} {n_ayni}"
            self.suruculer.append(d)
            await self.yayinla(self.model_msg())
            await self.toast(f"{d['label']} eklendi: {self.parca(d['part'])['name']}")
        elif t == "update_driver":
            d = next((x for x in self.suruculer if x["id"] == msg.get("id")), None)
            if not d:
                await self.toast("Sürücü bulunamadı.", "error")
                return
            for k in ("value", "mode", "enabled"):
                if k in msg and msg[k] is not None:
                    d[k] = msg[k]
            await self.yayinla(self.model_msg())
        elif t == "remove_driver":
            self.suruculer = [x for x in self.suruculer if x["id"] != msg.get("id")]
            await self.yayinla(self.model_msg())
        elif t == "drag_start":
            pid = msg.get("part")
            p = self.parca(pid)
            nokta = np.array(msg.get("point") or [0, 0, 0]) / MM
            if not p:
                return
            if p["role"] == "fixed":
                await self.toast(f"{p['name']} sabit; sürüklenemez.", "warn")
                return
            s = {"part": pid, "hedef": (nokta * MM).tolist()}
            if pid in ("c4", "c5"):
                merkez = G1 if pid == "c4" else G2
                aci_dunya = math.atan2(-(nokta[2] - merkez[2]), nokta[0] - merkez[0])
                govde = self.teta if pid == "c4" else -ORAN * self.teta
                s["yerel_aci"] = aci_dunya - govde
            s["ofset_x"] = nokta[0] - krank(self.teta)[2]
            self.surukle = s
        elif t == "drag_move":
            if self.surukle and msg.get("target"):
                self.surukle["hedef"] = msg["target"]
        elif t == "drag_end":
            self.surukle = None


# --------------------------------------------------------------------------- HTTP


def uygulama(ornek: bool) -> web.Application:
    srv = Sunucu(ornek)
    app = web.Application(client_max_size=256 * 1024 * 1024)

    async def ws_isle(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        srv.istemciler.add(ws)
        await ws.send_str(json.dumps({"t": "hello", "version": 1, "app": "SW Analiz", "file": srv.dosya},
                                     ensure_ascii=False))
        if srv.model and srv.durum != "building":
            await ws.send_str(json.dumps(srv.model_msg(), ensure_ascii=False))
            await ws.send_str(json.dumps(srv.kare()))
        await ws.send_str(json.dumps({"t": "status", "state": srv.durum,
                                      "message": "", "progress": 1.0 if srv.model else 0.0}))
        try:
            async for m in ws:
                if m.type == WSMsgType.TEXT:
                    try:
                        await srv.isle(json.loads(m.data))
                    except Exception as e:  # noqa: BLE001
                        await srv.toast(f"Sahte sunucu hatası: {e}", "error")
        finally:
            srv.istemciler.discard(ws)
        return ws

    async def mesh_isle(request):
        yol = request.match_info["yol"]
        if not srv.model or yol not in srv.model.meshler:
            raise web.HTTPNotFound()
        return web.Response(body=srv.model.meshler[yol], content_type="application/octet-stream")

    async def yukle(request):
        okuyucu = await request.multipart()
        alan = await okuyucu.next()
        while alan is not None and alan.name != "file":
            alan = await okuyucu.next()
        if alan is None:
            return web.json_response({"ok": False, "error": "file alanı yok"}, status=400)
        ad = alan.filename or "model.swanaliz"
        veri = await alan.read(decode=False)
        try:
            with zipfile.ZipFile(io.BytesIO(veri)) as z:
                bilgi = json.loads(z.read("model.json")) if "model.json" in z.namelist() else {}
        except zipfile.BadZipFile:
            await srv.toast(f"“{ad}” açılamadı: geçerli bir .swanaliz paketi değil.", "error")
            return web.json_response({"ok": False, "error": "zip değil"}, status=400)
        assembly = (bilgi.get("source") or {}).get("assembly") or ad
        srv.dosya = ad
        await srv.toast(f"“{ad}” yüklendi. (Sahte sunucu örnek mekanizmayı gösteriyor.)")
        srv.kur_baslat(ad=Path(assembly).stem, yeni=True)
        return web.json_response({"ok": True})

    async def kok(request):
        return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @web.middleware
    async def onbellek_yok(request, handler):
        yanit = await handler(request)
        if request.path.endswith((".js", ".css", ".html")):
            yanit.headers["Cache-Control"] = "no-cache"
        return yanit

    app.middlewares.append(onbellek_yok)
    app.router.add_get("/ws", ws_isle)
    app.router.add_get("/mesh/{yol:.*}", mesh_isle)
    app.router.add_post("/api/upload", yukle)
    app.router.add_get("/", kok)
    app.router.add_static("/", WEB, show_index=False)

    async def basla(app_):
        app_["dongu"] = asyncio.ensure_future(srv.dongu())
        if srv._ilk_ornek:
            srv.kur_baslat(yeni=True)

    async def dur(app_):
        app_["dongu"].cancel()

    async def ws_kapat(app_):
        for ws in list(srv.istemciler):
            await ws.close(code=1001, message=b"sunucu kapaniyor")

    app.on_startup.append(basla)
    app.on_shutdown.append(ws_kapat)
    app.on_cleanup.append(dur)
    return app


def main():
    ap = argparse.ArgumentParser(description="SW Analiz sahte sunucu")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--ornek", action="store_true", help="örnek modeli açık başlat")
    a = ap.parse_args()
    print(f"SW Analiz sahte sunucu: http://{a.host}:{a.port}/", flush=True)
    web.run_app(uygulama(a.ornek), host=a.host, port=a.port, print=None)


if __name__ == "__main__":
    main()
