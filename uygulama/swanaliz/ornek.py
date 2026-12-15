"""Örnek `.swanaliz` modelleri (gerçekçi mm ölçekli geometri, birimler metre).

``make_demo(path)``: taban plakası, birbirini TEMASLA döndüren iki düz dişli (dişli ilişkisi
YOK), büyük dişliye bağlı krank kolu, biyel, kızakta kayan sürgü, sürgünün duvara bastırdığı
helezon basma yayı ve pim üzerindeki kolu dayamaya iten bacaklı mandal (burulma) yayı.

``make_simple(path)``: sabit gövde + tek kayar mafsallı sürgü + aralarında basma yayı
(hızlı testler için).

Geometri trimesh + shapely ile kurulur, birleşimler manifold3d ile yapılır (yoksa ağlar
yalnızca birleştirilir). Koordinatlar: +Y yukarı (SOLIDWORKS varsayılanı); mekanizma
düzlemi XZ; tüm dönme eksenleri +Y.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from . import paket, yay

MM = 1e-3
_RM = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])   # ekstrüzyon (X,Y,Z) -> dünya (X,Z,-Y)

COLORS = {
    "Taban": (0.56, 0.58, 0.62), "Büyük dişli": (0.86, 0.60, 0.18), "Küçük dişli": (0.20, 0.50, 0.86),
    "Krank kolu": (0.78, 0.22, 0.22), "Biyel": (0.24, 0.66, 0.36), "Sürgü": (0.55, 0.36, 0.78),
    "Basma yayı": (0.92, 0.84, 0.28), "Mandal yayı": (0.28, 0.78, 0.82), "Kol": (0.95, 0.50, 0.62),
    "Dayama": (0.32, 0.33, 0.36), "Gövde": (0.56, 0.58, 0.62),
}
MATS = {
    "celik": {"name": "AISI 1020", "density": 7900.0, "E": 2.0e11, "nu": 0.29},
    "pirinc": {"name": "Pirinç (CuZn39Pb3)", "density": 8500.0, "E": 1.03e11, "nu": 0.34},
    "pom": {"name": "POM (Delrin)", "density": 1410.0, "E": 2.8e9, "nu": 0.35},
    "aluminyum": {"name": "6061 Alaşımı", "density": 2700.0, "E": 6.9e10, "nu": 0.33},
    "yay_celigi": {"name": "Yay çeliği (ASTM A228)", "density": 7850.0, "E": 2.06e11, "nu": 0.30},
    "paslanmaz": {"name": "AISI 302", "density": 7920.0, "E": 1.93e11, "nu": 0.25},
}


# ---------------------------------------------------------------------------
# 2B / 3B yardımcılar (mm)
# ---------------------------------------------------------------------------
def _shp():
    try:
        import shapely.geometry as sg
        import shapely.ops as so
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Örnek model için 'shapely' gerekli.") from exc
    return sg, so


def _poly_plan(pts_xz):
    """Plan (x, z) noktalarından shapely çokgeni (ekstrüzyon koordinatı (x, -z))."""
    sg, _ = _shp()
    return sg.Polygon([(float(x), -float(z)) for x, z in pts_xz])


def _circle(cx, cz, r, n=48):
    sg, _ = _shp()
    return sg.Point(cx, -cz).buffer(r, quad_segs=max(4, n // 4))


def _stadium(p1, p2, r, n=48):
    sg, _ = _shp()
    return sg.LineString([(p1[0], -p1[1]), (p2[0], -p2[1])]).buffer(r, quad_segs=max(4, n // 4))


def _rect(x0, x1, z0, z1):
    return _poly_plan([(x0, z0), (x1, z0), (x1, z1), (x0, z1)])


def _prism(poly, y0, y1):
    """Plan çokgenini y0..y1 arasında ekstrüde eder (trimesh)."""
    import trimesh
    m = trimesh.creation.extrude_polygon(poly, height=float(y1 - y0))
    V = np.asarray(m.vertices) @ _RM.T
    V[:, 1] += y0
    return trimesh.Trimesh(V, np.asarray(m.faces), process=True)


def _cyl(cx, cz, r, y0, y1, n=48):
    return _prism(_circle(cx, cz, r, n), y0, y1)


def _union(meshes):
    import trimesh
    meshes = [m for m in meshes if m is not None]
    if len(meshes) == 1:
        return meshes[0]
    try:
        out = trimesh.boolean.union(meshes, engine="manifold")
        if out is not None and len(out.faces):
            return out
    except Exception:  # noqa: BLE001 - manifold yoksa ağları yalnız birleştir
        pass
    return trimesh.util.concatenate(meshes)


def _ry(alpha):
    c, s = math.cos(alpha), math.sin(alpha)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _T(R=None, t=(0, 0, 0)):
    T = np.eye(4)
    if R is not None:
        T[:3, :3] = R
    T[:3, 3] = t
    return T


def gear_outline(z, m, n_inv=7, n_tip=3, n_root=4, thin=0.0):
    """Evolvent düz dişli dış hattı (plan x,z; mm), 0 numaralı diş +x yönünde.

    Basınç açısı 20°, baş yüksekliği m, taban 1,25 m. ``thin``: diş başına toplam incelme (mm).
    """
    rp = m * z / 2.0
    ra = rp + m
    rf = rp - 1.25 * m
    alpha = math.radians(20.0)
    rb = rp * math.cos(alpha)

    def inv(a):
        return math.tan(a) - a

    psi_p = math.pi / (2 * z) - thin / (2 * rp)
    psi_b = psi_p + inv(alpha)

    def psi(r):
        if r <= rb:
            return psi_b
        a = math.acos(rb / r)
        return psi_p + inv(alpha) - inv(a)

    r0 = max(rb, rf)
    rs = np.linspace(r0, ra, n_inv)
    pts = []
    pitch = 2 * math.pi / z
    for i in range(z):
        c = i * pitch
        flank1 = [(r, c - psi(r)) for r in rs]
        if rf < rb:
            flank1 = [(rf, c - psi_b)] + flank1
        tip_a = np.linspace(c - psi(ra), c + psi(ra), n_tip + 2)[1:-1]
        flank2 = [(r, c + psi(r)) for r in rs[::-1]]
        if rf < rb:
            flank2 = flank2 + [(rf, c + psi_b)]
        root = np.linspace(c + psi_b, c + pitch - psi_b, n_root + 2)[1:-1]
        seq = flank1 + [(ra, t) for t in tip_a] + flank2 + [(rf, t) for t in root]
        pts.extend(seq)
    return [(r * math.cos(t), r * math.sin(t)) for r, t in pts]


# ---------------------------------------------------------------------------
# Paket kurucu
# ---------------------------------------------------------------------------
class _Builder:
    def __init__(self, name, up=(0.0, 1.0, 0.0)):
        self.name = name
        self.up = up
        self.parts = []
        self.mates = []
        self.meshes = {}
        self._pid = {}

    def part(self, name, V_mm, F, T_mm=None, fixed=False, mat=None, hints=None, file=None):
        """V_mm parça-yerel (mm); T_mm: dönme + öteleme (mm)."""
        import trimesh
        pid = f"c{len(self.parts) + 1}"
        self._pid[name] = pid
        V = np.asarray(V_mm, float) * MM
        F = np.asarray(F, np.int64)
        fname = file or (_ascii(name) + ".SLDPRT")
        mesh_path = f"meshes/{_ascii(name)}__Varsayilan.stl"
        self.meshes[mesh_path] = paket.write_stl(V, F, name=name)
        T = np.eye(4) if T_mm is None else np.array(T_mm, float)
        T[:3, 3] *= MM
        material = dict(MATS[mat]) if mat else None
        mass = com = inertia = None
        if material:
            tm = trimesh.Trimesh(V, F, process=False)
            if tm.is_volume:
                tm.density = material["density"]
                mass = float(tm.mass)
                com = np.asarray(tm.center_mass, float)
                I = np.asarray(tm.moment_inertia, float)
                inertia = np.array([I[0, 0], I[1, 1], I[2, 2], I[0, 1], I[0, 2], I[1, 2]])
        h = {"sweep_paths": [], "helix": None, "sheet_thickness": None, "name_says_spring": False}
        h.update(hints or {})
        self.parts.append(paket.Part(
            id=pid, name=f"{name}-1", file=fname, config="Varsayılan", mesh=mesh_path, transform=T,
            fixed=fixed, hidden=False, mass=mass, com=com, inertia=inertia, material=material,
            color=COLORS.get(name, (0.7, 0.7, 0.72)), group=None, hints=h))
        return pid

    def mate(self, name, mtype, ents, value=None, vmin=None, vmax=None, suppressed=False,
             alignment=None, swtype=None):
        """ents: (part_adı | None, kind, point_mm, dir, radius_mm)"""
        es = []
        for pname, kind, p, d, r in ents:
            es.append(paket.Entity(
                part=None if pname is None else self._pid[pname], kind=kind,
                point=None if p is None else np.asarray(p, float) * MM,
                dir=None if d is None else np.asarray(d, float) / np.linalg.norm(d),
                radius=None if r is None else r * MM))
        mid = f"m{len(self.mates) + 1}"
        self.mates.append(paket.Mate(
            id=mid, name=name, type=mtype, swtype=swtype, suppressed=suppressed,
            alignment=alignment, value=value, min=vmin, max=vmax, ratio=None, entities=es))
        return mid

    def model(self) -> paket.Model:
        return paket.Model(
            name=self.name,
            source={"assembly": f"{self.name}.SLDASM", "path": None, "solidworks": None,
                    "exported_at": None, "exporter": "SwAnaliz.ornek"},
            up=np.array(self.up, float), parts=self.parts, mates=self.mates,
            meshes=self.meshes, warnings=[])


_TR = str.maketrans("çğıöşüÇĞİÖŞÜ ", "cgiosuCGIOSU_")


def _ascii(s):
    return s.translate(_TR)


def _VF(m):
    return np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------
def build_demo() -> paket.Model:
    """Demo modelini bellekte kurar (``make_demo`` bunu kaydeder)."""
    sg, so = _shp()
    b = _Builder("Ornek_Mekanizma")
    Y = (0, 1, 0)

    # yerleşim (mm, plan x-z)
    G1 = np.array([-14.0, -10.0])          # büyük dişli (30 diş)
    G2 = np.array([-14.0, 15.2])           # küçük dişli (20 diş); merkez mesafesi 25,2 (boşluk)
    rc = 5.0                               # krank yarıçapı
    C0 = G1 + [-rc, 0.0]                   # krank pimi (başlangıç açısı 180°)
    S0 = C0 + [30.0, 0.0]                  # sürgü pimi (biyel boyu 30)
    LOC = G1 + [2.8, 0.0]                  # krank kolu konum deliği
    PL = np.array([28.0, 14.0])            # kol pimi
    POST = np.array([34.0, 14.6])          # mandal yayı bacak dayanağı
    PEG = np.array([20.0, 14.9])           # kol üzerindeki tırnak
    m_mod = 1.0

    # --- Taban (sabit) ---
    plate = _prism(_rect(-42, 42, -30, 30), -4.0, 0.0)
    pieces = [plate]
    for g in (G1, G2):
        pieces.append(_cyl(g[0], g[1], 3.0, 0.0, 1.0))
        pieces.append(_cyl(g[0], g[1], 1.5, 0.5, 6.8))
    pieces.append(_prism(_rect(3, 33, -18, -15), 0.0, 6.0))       # kızak A (iç yüz z=-15)
    pieces.append(_prism(_rect(3, 33, -4.9, -1.9), 0.0, 6.0))     # kızak B (0,1 mm boşluk)
    pieces.append(_prism(_rect(37, 40, -16, -4), 0.0, 12.0))      # yay duvarı (yüz x=37)
    pieces.append(_cyl(PL[0], PL[1], 1.5, -0.5, 9.0))             # kol pimi
    pieces.append(_cyl(POST[0], POST[1], 1.5, -0.5, 9.0))         # bacak dayanağı
    taban = _union(pieces)
    b.part("Taban", *_VF(taban), fixed=True, mat="celik")

    # --- Dişliler (yerel: merkez orijinde, eksen +Y, 0. diş +x) ---
    def gear_mesh(z, holes):
        poly = _poly_plan(gear_outline(z, m_mod))
        poly = poly.buffer(0)
        for (hx, hz, hr) in holes:
            poly = poly.difference(_circle(hx, hz, hr, 32))
        return _prism(poly, 0.0, 4.0)

    phi1 = math.radians(96.0)    # büyük dişli: G2 yönünde (90°) diş boşluğu ortalanır
    phi2 = math.radians(-90.0)   # küçük dişli: G1 yönünde (-90°) diş ortalanır
    loc_local = _ry(-phi1).T @ np.array([LOC[0] - G1[0], 0.0, LOC[1] - G1[1]])
    g1 = gear_mesh(30, [(0, 0, 1.55), (loc_local[0], loc_local[2], 0.6)])
    g2 = gear_mesh(20, [(0, 0, 1.55)])
    b.part("Büyük dişli", *_VF(g1), T_mm=_T(_ry(-phi1), (G1[0], 1.0, G1[1])), mat="pirinc")
    b.part("Küçük dişli", *_VF(g2), T_mm=_T(_ry(-phi2), (G2[0], 1.0, G2[1])), mat="pom")

    # --- Krank kolu (dünya koordinatında modellenmiş, birim dönüşüm) ---
    arm = _stadium(G1 + [1.0, 0.0], C0, 3.5).difference(_circle(G1[0], G1[1], 1.6, 32))
    arm = arm.difference(_circle(LOC[0], LOC[1], 0.6, 24))
    krank = _union([_prism(arm, 5.0, 7.0), _cyl(C0[0], C0[1], 2.5, 7.0, 11.0),
                    _cyl(C0[0], C0[1], 1.5, 10.5, 14.5)])
    b.part("Krank kolu", *_VF(krank), mat="celik")

    # --- Biyel ---
    rod = _stadium(C0, S0, 3.0).difference(_circle(C0[0], C0[1], 1.55, 32)).difference(
        _circle(S0[0], S0[1], 1.55, 32))
    b.part("Biyel", *_VF(_prism(rod, 11.0, 13.0)), mat="celik")

    # --- Sürgü ---
    slider = _union([_prism(_rect(S0[0] - 6, S0[0] + 6, -15, -5), 0.0, 10.0),
                     _cyl(S0[0], S0[1], 1.5, 9.5, 14.5)])
    b.part("Sürgü", *_VF(slider), mat="celik")
    x_face = S0[0] + 6.0                      # sürgünün yaya bakan yüzü (x = 17)

    # --- Basma yayı (yerel +Z ekseni; dünyada +X) ---
    wire, Dm, turns, L0 = 1.0, 8.0, 6.0, 20.0
    cl = yay.coil_centerline(Dm, wire, turns, free_length=L0, closed_ends=True, n_per_turn=36)
    Vs, Fs = yay.tube_mesh(cl, wire / 2, 14)
    Rs = np.array([[0.0, 0, 1], [1, 0, 0], [0, 1, 0]])       # yerel z -> dünya x
    ax_y, ax_z = 5.5, S0[1]
    pitch_mid = float(np.median(np.diff(cl[len(cl) // 3: 2 * len(cl) // 3, 2]))) * 36
    b.part("Basma yayı", Vs, Fs, T_mm=_T(Rs, (x_face, ax_y, ax_z)), mat="yay_celigi", hints={
        "sweep_paths": [{"points": (cl * MM).tolist(), "profile": {"shape": "circle", "diameter": wire * MM}}],
        "helix": {"diameter": Dm * MM, "pitch": pitch_mid * MM, "turns": turns,
                  "axis_point": [0, 0, 0], "axis_dir": [0, 0, 1]},
        "name_says_spring": True})

    # --- Mandal yayı (yerel +Z = dünya +Y; yerel x -> dünya z; yerel y -> dünya x) ---
    tw, tD, tturns, tpitch = 0.8, 5.0, 3.0, 1.0
    tcl = yay.torsion_centerline(tD, tw, tturns, leg1=12.0, leg2=10.0, pitch=tpitch, n_per_turn=36)
    Vt, Ft = yay.tube_mesh(tcl, tw / 2, 12)
    Rt = np.array([[0.0, 1, 0], [0, 0, 1], [1, 0, 0]])
    t_origin = (PL[0], 4.0, PL[1])
    coil_pts = yay.coil_centerline(tD, tw, tturns, pitch=tpitch, n_per_turn=36)
    i0 = int(np.argmin(np.linalg.norm(tcl - coil_pts[0], axis=1)))
    i1 = i0 + len(coil_pts) - 1
    paths = [tcl[: i0 + 1], tcl[i0: i1 + 1], tcl[i1:]]          # bacak 1, helis, bacak 2
    b.part("Mandal yayı", Vt, Ft, T_mm=_T(Rt, t_origin), mat="paslanmaz", hints={
        "sweep_paths": [{"points": (p * MM).tolist(), "profile": {"shape": "circle", "diameter": tw * MM}}
                        for p in paths],
        "helix": {"diameter": tD * MM, "pitch": tpitch * MM, "turns": tturns,
                  "axis_point": [0, 0, 0], "axis_dir": [0, 0, 1]},
        "name_says_spring": True})
    leg2_y = 4.0 + tw / 2 + tpitch * tturns          # 7,4
    leg_z = PL[1] + tD / 2                           # 16,5

    # --- Kol ---
    lever = _stadium(PL, PL + [-20.0, 0.0], 2.5).difference(_circle(PL[0], PL[1], 1.55, 32))
    kol = _union([_prism(lever, 1.0, 3.5), _cyl(PEG[0], PEG[1], 1.2, 3.0, 7.0)])
    b.part("Kol", *_VF(kol), mat="aluminyum")

    # --- Dayama (sabit) ---
    b.part("Dayama", *_VF(_prism(_rect(9, 13, 8.5, 11.5), 0.0, 5.0)), fixed=True, mat="celik")

    # ---------------- İlişkiler (dünya, mm) ----------------
    T, P = "Taban", None
    k = 0

    def nm(base):
        nonlocal k
        k += 1
        return f"{base}{k}"

    for gname, g in (("Büyük dişli", G1), ("Küçük dişli", G2)):
        b.mate(nm("Eş Merkezli"), "concentric", [
            (gname, "cylinder", (g[0], 3.0, g[1]), Y, 1.55),
            (T, "cylinder", (g[0], 4.0, g[1]), Y, 1.5)], alignment="aligned", swtype=1)
        b.mate(nm("Çakışık"), "coincident", [
            (gname, "plane", (g[0] + 2.3, 1.0, g[1]), (0, -1, 0), None),
            (T, "plane", (g[0] + 2.2, 1.0, g[1] + 0.5), Y, None)], alignment="anti_aligned", swtype=0)
    # krank kolu -> büyük dişli (sabit bağlantı: iki eş merkezli + çakışık)
    b.mate(nm("Eş Merkezli"), "concentric", [
        ("Krank kolu", "cylinder", (G1[0], 6.0, G1[1]), Y, 1.6),
        ("Büyük dişli", "cylinder", (G1[0], 3.0, G1[1]), Y, 1.55)], swtype=1)
    b.mate(nm("Çakışık"), "coincident", [
        ("Krank kolu", "plane", (G1[0] - 4.0, 5.0, G1[1]), (0, -1, 0), None),
        ("Büyük dişli", "plane", (G1[0] - 6.0, 5.0, G1[1] + 2.0), Y, None)], swtype=0)
    b.mate(nm("Eş Merkezli"), "concentric", [
        ("Krank kolu", "cylinder", (LOC[0], 6.0, LOC[1]), Y, 0.6),
        ("Büyük dişli", "cylinder", (LOC[0], 3.0, LOC[1]), Y, 0.6)], swtype=1)
    # biyel
    b.mate(nm("Eş Merkezli"), "concentric", [
        ("Biyel", "cylinder", (C0[0], 12.0, C0[1]), Y, 1.55),
        ("Krank kolu", "cylinder", (C0[0], 12.5, C0[1]), Y, 1.5)], swtype=1)
    b.mate(nm("Çakışık"), "coincident", [
        ("Biyel", "plane", (C0[0] + 2.0, 11.0, C0[1]), (0, -1, 0), None),
        ("Krank kolu", "plane", (C0[0] + 1.8, 11.0, C0[1]), Y, None)], swtype=0)
    b.mate(nm("Eş Merkezli"), "concentric", [
        ("Biyel", "cylinder", (S0[0], 12.0, S0[1]), Y, 1.55),
        ("Sürgü", "cylinder", (S0[0], 12.5, S0[1]), Y, 1.5)], swtype=1)
    # sürgü kızağı: iki çakışık -> kayar
    b.mate(nm("Çakışık"), "coincident", [
        ("Sürgü", "plane", (S0[0], 0.0, S0[1]), (0, -1, 0), None),
        (T, "plane", (S0[0] + 1.0, 0.0, S0[1] + 1.0), Y, None)], swtype=0)
    b.mate(nm("Çakışık"), "coincident", [
        ("Sürgü", "plane", (S0[0], 5.0, -15.0), (0, 0, -1), None),
        (T, "plane", (S0[0] + 3.0, 3.0, -15.0), (0, 0, 1), None)], swtype=0)
    b.mate(nm("Sınır Mesafe"), "distance", [
        ("Sürgü", "plane", (x_face, 5.0, S0[1]), (1, 0, 0), None),
        (T, "plane", (37.0, 6.0, S0[1]), (-1, 0, 0), None)],
        value=0.020, vmin=0.009, vmax=0.0205, swtype=5)
    # basma yayı uçları
    b.mate(nm("Çakışık"), "coincident", [
        ("Basma yayı", "plane", (x_face, ax_y, ax_z), (-1, 0, 0), None),
        ("Sürgü", "plane", (x_face, 5.0, ax_z), (1, 0, 0), None)], swtype=0)
    b.mate(nm("Çakışık"), "coincident", [
        ("Basma yayı", "plane", (x_face + L0, ax_y, ax_z), (1, 0, 0), None),
        (T, "plane", (37.0, 6.0, ax_z), (-1, 0, 0), None)], swtype=0)
    # kol: eş merkezli + mesafe (1 mm) -> döner
    b.mate(nm("Eş Merkezli"), "concentric", [
        ("Kol", "cylinder", (PL[0], 2.0, PL[1]), Y, 1.55),
        (T, "cylinder", (PL[0], 4.0, PL[1]), Y, 1.5)], swtype=1)
    b.mate(nm("Mesafe"), "distance", [
        ("Kol", "plane", (PL[0] - 8.0, 1.0, PL[1]), (0, -1, 0), None),
        (T, "plane", (PL[0] - 8.0, 0.0, PL[1]), Y, None)], value=0.001, swtype=5)
    b.mate(nm("Paralel"), "parallel", [
        ("Kol", "plane", (PL[0] - 8.0, 2.0, PL[1] - 2.5), (0, 0, -1), None),
        (T, "plane", (0.0, 0.0, -30.0), (0, 0, -1), None)], suppressed=True, swtype=3)
    # mandal yayı: 2. bacak dayanağa teğet (yay ucu zemine kaynak)
    b.mate(nm("Teğet"), "tangent", [
        ("Mandal yayı", "cylinder", (POST[0], leg2_y, leg_z), (1, 0, 0), tw / 2),
        (T, "cylinder", (POST[0], leg2_y, POST[1]), Y, 1.5)], swtype=4)
    # dayama tabana oturur (ikisi de sabit -> atlanır)
    b.mate(nm("Çakışık"), "coincident", [
        ("Dayama", "plane", (11.0, 0.0, 10.0), (0, -1, 0), None),
        (T, "plane", (11.0, 0.0, 10.0), Y, None)], swtype=0)
    return b.model()


def make_demo(path) -> None:
    """Demo `.swanaliz` paketini yazar."""
    paket.save(build_demo(), path)


def build_simple() -> paket.Model:
    """Sabit gövde + kayar sürgü + aralarında basma yayı."""
    b = _Builder("Basit_Kizak")
    Y = (0, 1, 0)
    body = _union([_prism(_rect(0, 60, -13, 10), -3.0, 0.0),     # plaka
                   _prism(_rect(0, 5, -13, 10), 0.0, 15.0),       # duvar (yüz x=5)
                   _prism(_rect(0, 60, -13, -10), 0.0, 6.0)])     # yan kızak (iç yüz z=-10)
    b.part("Gövde", *_VF(body), fixed=True, mat="celik")
    sl = _prism(_rect(30, 40, -10, 10), 0.0, 12.0)
    b.part("Sürgü", *_VF(sl), mat="celik")
    wire, Dm, turns, L0 = 1.2, 10.0, 6.0, 25.0
    cl = yay.coil_centerline(Dm, wire, turns, free_length=L0, closed_ends=True, n_per_turn=32)
    Vs, Fs = yay.tube_mesh(cl, wire / 2, 12)
    Rs = np.array([[0.0, 0, 1], [1, 0, 0], [0, 1, 0]])
    b.part("Basma yayı", Vs, Fs, T_mm=_T(Rs, (5.0, 7.0, 0.0)), mat="yay_celigi", hints={
        "sweep_paths": [{"points": (cl * MM).tolist(), "profile": {"shape": "circle", "diameter": wire * MM}}],
        "name_says_spring": True})
    b.mate("Çakışık1", "coincident", [("Sürgü", "plane", (35, 0, 0), (0, -1, 0), None),
                                       ("Gövde", "plane", (20, 0, 0), Y, None)])
    b.mate("Çakışık2", "coincident", [("Sürgü", "plane", (35, 6, -10), (0, 0, -1), None),
                                       ("Gövde", "plane", (20, 3, -10), (0, 0, 1), None)])
    b.mate("Çakışık3", "coincident", [("Basma yayı", "plane", (5, 7, 0), (-1, 0, 0), None),
                                       ("Gövde", "plane", (5, 7, 0), (1, 0, 0), None)])
    b.mate("Çakışık4", "coincident", [("Basma yayı", "plane", (30, 7, 0), (1, 0, 0), None),
                                       ("Sürgü", "plane", (30, 7, 0), (-1, 0, 0), None)])
    return b.model()


def make_simple(path) -> None:
    """Basit test modelini yazar."""
    paket.save(build_simple(), path)


if __name__ == "__main__":  # pragma: no cover
    import sys
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "ornek.swanaliz")
    make_demo(out)
    print(f"Yazıldı: {out}")
