"""yay.py testleri: formüller, ağdan yay tanıma, ipuçları, her-kare ölçüleri, otomatik rol."""
import math
import time

import numpy as np
import pytest
import trimesh

from swanaliz import yay
from swanaliz.paket import Part

MM = 1e-3


def _rot(axis, ang):
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(ang) * K + (1 - math.cos(ang)) * K @ K


def _par(a, b):
    return abs(float(np.dot(a, b) / np.linalg.norm(a) / np.linalg.norm(b)))


# ---------------------------------------------------------------------------
# formüller ve malzemeler
# ---------------------------------------------------------------------------
def test_materials_table():
    assert yay.MATERIALS["yay_celigi"]["E"] == 2.06e11
    assert yay.MATERIALS["yay_celigi"]["G"] == 7.93e10
    assert yay.MATERIALS["yay_celigi"]["density"] == 7850
    assert yay.MATERIALS["paslanmaz"]["G"] == 6.9e10
    assert set(yay.MATERIALS) >= {"yay_celigi", "paslanmaz", "pirinc", "fosfor_bronz", "pom"}


def test_rate_formulas():
    # k = G d^4 / (8 D^3 n)
    assert yay.coil_rate(7.93e10, 1 * MM, 8 * MM, 4) == pytest.approx(7.93e10 * 1e-12 / (8 * 512e-9 * 4))
    assert yay.coil_rate(7.93e10, 1 * MM, 8 * MM, 4) == pytest.approx(4840.1, rel=1e-4)
    # k = E d^4 / (64 D n)
    assert yay.torsion_rate(2.06e11, 0.8 * MM, 5 * MM, 3) == pytest.approx(0.0878933, rel=1e-5)
    # k = 3 E I / L^3, I = b t^3 / 12
    assert yay.leaf_rate(2.06e11, 5 * MM, 0.3 * MM, 30 * MM) == pytest.approx(257.5, rel=1e-4)


def test_material_key():
    assert yay.material_key(Part("a", "a")) == "yay_celigi"
    assert yay.material_key(Part("a", "a", material={"name": "AISI 302"})) == "paslanmaz"
    assert yay.material_key(Part("a", "a", material={"name": "Pirinç CuZn37"})) == "pirinc"
    assert yay.material_key(Part("a", "a", material={"name": "Delrin"})) == "pom"
    assert yay.material_key(Part("a", "a", material={"name": "1.1231 Ck67"})) == "yay_celigi"


# ---------------------------------------------------------------------------
# çoklu çizgi yardımcıları
# ---------------------------------------------------------------------------
def test_resample_keeps_ends_and_spacing():
    P = np.array([[0, 0, 0], [1, 0, 0], [1, 2, 0], [1, 2, 0]], float)   # yinelenen nokta
    Q = yay.resample(P, 0.25)
    assert np.allclose(Q[0], P[0]) and np.allclose(Q[-1], P[-1])
    seg = np.linalg.norm(np.diff(Q, axis=0), axis=1)
    assert np.allclose(seg, 0.25)
    assert yay.polyline_length(Q) == pytest.approx(3.0)
    assert len(yay.resample(P[:1], 0.1)) == 1


def test_helix_axis_rotated_and_closed_ends():
    R = _rot([1, 2, 0.5], 0.9)
    P = yay.coil_centerline(8 * MM, 1 * MM, 6, free_length=20 * MM, closed_ends=True) @ R.T + [0.01, -0.02, 0.03]
    c, a = yay.helix_axis(P)
    assert _par(a, R[:, 2]) > 1 - 1e-6
    # eksen noktası gerçek eksen üzerinde
    true_c = np.array([0.01, -0.02, 0.03])
    w = c - true_c
    assert np.linalg.norm(w - R[:, 2] * (w @ R[:, 2])) < 0.02 * MM


# ---------------------------------------------------------------------------
# coil_metrics (her kare)
# ---------------------------------------------------------------------------
def test_coil_metrics_accuracy_and_deformation():
    P = yay.coil_centerline(8 * MM, 1 * MM, 6, free_length=20 * MM, closed_ends=True, n_per_turn=50)[:300]
    R = _rot([0, 1, 1], 0.4)
    Pw = P @ R.T + [0.1, 0.2, 0.3]
    cm = yay.coil_metrics(Pw, 1 * MM)
    span = P[:, 2].max() - P[:, 2].min()
    assert cm["length"] == pytest.approx(span + 1 * MM, abs=0.02 * MM)
    assert cm["mean_d"] == pytest.approx(8 * MM, rel=2e-3)
    assert cm["inner_d"] == pytest.approx(7 * MM, rel=5e-3)
    assert cm["outer_d"] == pytest.approx(9 * MM, rel=5e-3)
    assert _par(cm["axis"], R[:, 2]) > 1 - 1e-6
    # %30 sıkıştırılmış yay: boy kısalır, çap aynı kalır
    Pc = P.copy()
    Pc[:, 2] *= 0.7
    cm2 = yay.coil_metrics(Pc @ R.T, 1 * MM, axis_hint=cm["axis"])
    assert cm2["length"] == pytest.approx(0.7 * span + 1 * MM, abs=0.02 * MM)
    assert cm2["mean_d"] == pytest.approx(8 * MM, rel=2e-3)


def test_coil_metrics_speed_300_points():
    P = yay.coil_centerline(8 * MM, 1 * MM, 6, free_length=20 * MM, closed_ends=True, n_per_turn=50)[:300]
    assert len(P) == 300
    yay.coil_metrics(P, 1 * MM)
    best = float("inf")
    for _ in range(5):
        t = time.perf_counter()
        for _ in range(200):
            yay.coil_metrics(P, 1 * MM)
        best = min(best, (time.perf_counter() - t) / 200)
    assert best < 0.3e-3, f"coil_metrics {best * 1e3:.3f} ms"


# ---------------------------------------------------------------------------
# ağdan helezon
# ---------------------------------------------------------------------------
def _compression_mesh():
    P = yay.coil_centerline(8 * MM, 1 * MM, 6, free_length=20 * MM, closed_ends=True)
    return yay.tube_mesh(P, 0.5 * MM, 12)


def test_tube_mesh_is_watertight():
    V, F = _compression_mesh()
    m = trimesh.Trimesh(V, F, process=False)
    assert m.is_watertight and m.volume > 0


def test_fit_coil_compression_closed_ends():
    V, F = _compression_mesh()
    fc = yay.fit_coil(V, F)
    assert fc is not None
    assert fc["mean_d"] == pytest.approx(8 * MM, rel=0.01)
    assert fc["wire_d"] == pytest.approx(1 * MM, rel=0.03)
    assert fc["turns"] == pytest.approx(6.0, abs=0.1)
    assert fc["free_length"] == pytest.approx(20 * MM, rel=0.01)
    assert fc["closed_ends"] is True
    assert fc["handedness"] == "right"
    assert _par(fc["axis_dir"], [0, 0, 1]) > 1 - 1e-4
    assert fc["score"] > 0.7
    assert fc["centerline"].shape[1] == 3 and len(fc["centerline"]) > 50


def test_auto_role_compression_spring_mesh():
    V, F = _compression_mesh()
    role, why, sp = yay.auto_role(Part("y", "Parça-7"), V, F)
    assert role == "coil_spring", why
    assert "kapalı uçlar" in why
    assert sp["source"] == "mesh_fit" and sp["kind"] == "compression"
    assert sp["n_active"] == pytest.approx(sp["turns"] - 2)
    assert sp["k"] == pytest.approx(yay.coil_rate(7.93e10, sp["wire_d"], sp["mean_d"], sp["n_active"]))
    assert sp["k"] == pytest.approx(4840, rel=0.06)
    for key in ("wire_d", "mean_d", "turns", "free_length", "width", "thickness", "material",
                "E", "G", "density", "k", "source", "attach"):
        assert key in sp


def test_fit_coil_tight_left_hand_rotated():
    # çekme yayı gibi sıkı sarım (adım = tel çapı), sol el, eğik ve ötelenmiş
    R = _rot([1, 0, 0], math.radians(37))
    P = yay.coil_centerline(6 * MM, 0.8 * MM, 10, pitch=0.8 * MM, handedness="left")
    V, F = yay.tube_mesh(P, 0.4 * MM, 10)
    V = V @ R.T + [0.01, 0.02, -0.03]
    fc = yay.fit_coil(V, F)
    assert fc is not None
    assert fc["mean_d"] == pytest.approx(6 * MM, rel=0.01)
    assert fc["wire_d"] == pytest.approx(0.8 * MM, rel=0.04)
    assert fc["turns"] == pytest.approx(10.0, abs=0.1)
    assert fc["handedness"] == "left"
    assert _par(fc["axis_dir"], R[:, 2]) > 1 - 1e-4
    role, why, sp = yay.auto_role(Part("y", "Çekme yayı"), V, F)
    assert role == "coil_spring" and sp["turns"] == pytest.approx(10.0, abs=0.1)


def test_straight_pin_is_rigid():
    pin = trimesh.creation.cylinder(radius=1.5 * MM, height=10 * MM, sections=32)
    assert yay.fit_coil(pin.vertices, pin.faces) is None
    role, why, sp = yay.auto_role(Part("p", "Pim"), pin.vertices, pin.faces)
    assert role == "rigid" and sp is None
    # adında "yay" geçse de geometri yoksa rijit + açıklama
    role, why, sp = yay.auto_role(Part("p", "Yay pimi"), pin.vertices, pin.faces)
    assert role == "rigid" and "yay" in why.lower() and sp is None


def test_fixed_part_and_empty_mesh():
    role, why, sp = yay.auto_role(Part("t", "Taban", fixed=True), None, None)
    assert role == "fixed" and sp is None
    role, why, sp = yay.auto_role(Part("t", "Boş"), np.zeros((0, 3)), np.zeros((0, 3), int))
    assert role == "rigid"


# ---------------------------------------------------------------------------
# burulma (mandal) yayı
# ---------------------------------------------------------------------------
def _torsion_path():
    return yay.torsion_centerline(5 * MM, 0.8 * MM, 3, 12 * MM, 10 * MM, pitch=1 * MM)


def test_torsion_spring_via_sweep_hints():
    P = _torsion_path()
    n = len(P)
    i0, i1 = n // 5, 4 * n // 5
    # yol üç parçaya bölünmüş ve biri ters: zincirleme sınanır
    hints = {"sweep_paths": [
        {"points": P[i0:i1 + 1].tolist(), "profile": {"shape": "circle", "diameter": 0.8 * MM}},
        {"points": P[:i0 + 1][::-1].tolist(), "profile": {"shape": "circle", "diameter": 0.8 * MM}},
        {"points": P[i1:].tolist()},
    ]}
    C, d = yay.centerline_from_hints(hints)
    assert d == pytest.approx(0.8 * MM)
    assert len(C) == n
    assert yay.polyline_length(C) == pytest.approx(yay.polyline_length(P), rel=1e-9)
    part = Part("m", "Mandal yayı", material={"name": "AISI 302"}, hints=hints)
    role, why, sp = yay.auto_role(part, None, None)
    assert role == "wire_spring", why
    assert sp["source"] == "sw" and sp["kind"] == "torsion"
    assert sp["turns"] == pytest.approx(3.0, abs=0.15)
    assert sp["mean_d"] == pytest.approx(5 * MM, rel=0.02)
    assert sp["material"] == "paslanmaz"
    assert sp["k"] == pytest.approx(yay.torsion_rate(1.93e11, 0.8 * MM, sp["mean_d"], sp["turns"]))
    geo = yay.spring_geometry(part, None, None, "wire_spring")
    assert geo["wire_d"] == pytest.approx(0.8 * MM) and len(geo["centerline"]) == n


def test_torsion_spring_from_mesh_only():
    V, F = yay.tube_mesh(_torsion_path(), 0.4 * MM, 10)
    role, why, sp = yay.auto_role(Part("m", "Parça"), V, F)
    assert role == "wire_spring", why
    assert sp["mean_d"] == pytest.approx(5 * MM, rel=0.02)
    assert sp["wire_d"] == pytest.approx(0.8 * MM, rel=0.05)
    assert sp["turns"] == pytest.approx(3.0, abs=0.3)


def test_pure_helix_sweep_is_coil_spring():
    P = yay.coil_centerline(8 * MM, 1 * MM, 6, free_length=20 * MM, closed_ends=True)
    hints = {"sweep_paths": [{"points": P.tolist(), "profile": {"shape": "circle", "diameter": 1 * MM}}]}
    role, why, sp = yay.auto_role(Part("y", "Basma", hints=hints), None, None)
    assert role == "coil_spring" and sp["source"] == "sw"
    assert sp["turns"] == pytest.approx(6.0, abs=0.1)
    assert sp["closed_ends"] is True and sp["n_active"] == pytest.approx(sp["turns"] - 2)
    assert sp["free_length"] == pytest.approx(20 * MM, rel=0.01)


def test_helix_feature_hint():
    P = yay.coil_centerline(8 * MM, 1 * MM, 5, pitch=3 * MM)
    V, F = yay.tube_mesh(P, 0.5 * MM, 12)
    part = Part("y", "Y", hints={"helix": {"diameter": 8 * MM, "pitch": 3 * MM, "turns": 5}})
    role, why, sp = yay.auto_role(part, V, F)
    assert role == "coil_spring" and sp["source"] == "sw"
    assert sp["mean_d"] == pytest.approx(8 * MM) and sp["turns"] == 5
    assert sp["wire_d"] == pytest.approx(1 * MM, rel=0.05)


def test_hints_rect_profile_and_garbage():
    pts = [[0, 0, 0], [0.01, 0, 0], [0.02, 0.002, 0]]
    h = {"sweep_paths": [{"points": pts, "profile": {"shape": "rectangle", "width": 5 * MM, "height": 0.3 * MM}}]}
    assert yay.centerline_from_hints(h) is None
    info = yay.sweep_info(h)
    assert info["shape"] == "rect" and info["width"] == pytest.approx(5 * MM)
    role, why, sp = yay.auto_role(Part("l", "Yaprak yay", hints=h), None, None)
    assert role == "leaf_spring" and sp["thickness"] == pytest.approx(0.3 * MM)
    for bad in ({}, {"sweep_paths": "x"}, {"sweep_paths": [{"points": [[1, 2]]}]},
                {"sweep_paths": [{"points": [[0, 0, 0], [1, 0, 0]], "profile": {"shape": "circle"}}]}):
        assert yay.centerline_from_hints(bad) is None


# ---------------------------------------------------------------------------
# yaprak yay
# ---------------------------------------------------------------------------
def _bent_strip():
    s1 = np.column_stack([np.linspace(-10 * MM, 0, 11), np.zeros(11), np.zeros(11)])
    th = np.linspace(0, np.pi / 2, 31)[1:]
    arc = np.column_stack([8 * MM * np.sin(th), 8 * MM * (1 - np.cos(th)), np.zeros(30)])
    s2 = np.column_stack([np.full(8, 8 * MM), 8 * MM + np.linspace(0, 8 * MM, 9)[1:], np.zeros(8)])
    P = np.vstack([s1, arc, s2])
    V, F = yay.strip_mesh(P, 5 * MM, 0.3 * MM, [0, 0, 1])
    return P, V, F


def test_fit_strip_bent():
    P, V, F = _bent_strip()
    R = _rot([1, 1, 1], 0.7)
    fs = yay.fit_strip(V @ R.T + [0.1, 0, 0], F)
    assert fs is not None
    assert fs["width"] == pytest.approx(5 * MM, rel=0.03)
    assert fs["thickness"] == pytest.approx(0.3 * MM, rel=0.05)
    assert fs["length"] == pytest.approx(yay.polyline_length(P), rel=0.02)
    assert _par(fs["width_dir"], R[:, 2]) > 0.999
    # orta çizgi gerçeğe yakın
    mid = (fs["midline"] - [0.1, 0, 0]) @ R
    from swanaliz.yay import _dist_to_polyline_2d
    assert _dist_to_polyline_2d(mid[:, :2], P[:, :2]).max() < 0.3 * MM


def test_auto_role_leaf_spring_named_and_unnamed():
    P, V, F = _bent_strip()
    role, why, sp = yay.auto_role(Part("l", "Yaprak Yay-1"), V, F)
    assert role == "leaf_spring", why
    assert sp["kind"] == "leaf" and sp["source"] == "mesh_fit"
    assert sp["k"] == pytest.approx(yay.leaf_rate(2.06e11, sp["width"], sp["thickness"], sp["free_length"]))
    role, why, sp = yay.auto_role(Part("l", "Braket"), V, F)
    assert role == "rigid"
    role, why, sp = yay.auto_role(Part("l", "Braket", hints={"sheet_thickness": 0.3 * MM}), V, F)
    assert role == "rigid" and "sac" in why


def test_fit_strip_rejects_non_strips():
    pin = trimesh.creation.cylinder(radius=1.5 * MM, height=10 * MM)
    cube = trimesh.creation.box([10 * MM] * 3)
    assert yay.fit_strip(pin.vertices, pin.faces) is None
    assert yay.fit_strip(cube.vertices, cube.faces) is None
    V, F = _compression_mesh()
    assert yay.fit_strip(V, F) is None


def test_spring_geometry_mesh_fit():
    V, F = _compression_mesh()
    g = yay.spring_geometry(Part("y", "Yay"), V, F, "coil_spring")
    assert g["source"] == "mesh_fit" and g["wire_d"] == pytest.approx(1 * MM, rel=0.03)
    P, Vs, Fs = _bent_strip()
    g = yay.spring_geometry(Part("l", "Yay"), Vs, Fs, "leaf_spring")
    assert g["width"] == pytest.approx(5 * MM, rel=0.03)
