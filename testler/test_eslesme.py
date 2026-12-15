"""eslesme.py testleri: ilişki -> fazlalıksız mafsal dönüşümü."""
import math

import numpy as np
import pytest

from swanaliz.eslesme import (CombineResult, body_map_from_roles, combine, describe_dof)
from swanaliz.paket import Entity, Mate, Model, Part

MM = 1e-3
FLAGS = {
    "revolute": (True, True, True, True, True, False),
    "prismatic": (True, True, False, True, True, True),
    "cylindrical": (True, True, False, True, True, False),
    "planar": (False, False, True, True, True, False),
    "spherical": (True, True, True, False, False, False),
    "fixed": (True,) * 6,
    "parallel": (False, False, False, True, True, True),
}


# ---------------------------------------------------------------------------
# kurucu yardımcılar
# ---------------------------------------------------------------------------
def E(part, kind, p=None, d=None, r=None):
    return Entity(part, kind, None if p is None else np.asarray(p, float),
                  None if d is None else np.asarray(d, float) / np.linalg.norm(d), r)


_ids = iter(range(10 ** 6))


def M(mtype, *ents, name=None, **kw):
    i = next(_ids)
    return Mate(f"m{i}", name or f"{mtype}{i}", mtype, entities=list(ents), **kw)


def rev(a, b, p, axis=(0, 0, 1), r=1 * MM):
    """Döner mafsal = eş merkezli (silindir–silindir) + çakışık (eksene dik düzlemler)."""
    p = np.asarray(p, float)
    ax = np.asarray(axis, float) / np.linalg.norm(axis)
    u = np.cross(ax, [1, 0, 0] if abs(ax[0]) < 0.9 else [0, 1, 0])
    u /= np.linalg.norm(u)
    return [M("concentric", E(a, "cylinder", p + 3 * MM * ax, ax, r), E(b, "cylinder", p - 2 * MM * ax, -ax, r)),
            M("coincident", E(a, "plane", p + 2 * MM * u, -ax), E(b, "plane", p + 5 * MM * u, ax))]


def model(parts, mates, up=(0, 0, 1)):
    ps = [Part(pid, pid, fixed=(pid == "g")) for pid in parts]
    return Model("test", parts=ps, mates=list(mates), up=np.asarray(up, float))


def bodies_for(parts, ground=("g",)):
    return {p: (None if p in ground else p) for p in parts}


def global_check(res: CombineResult):
    """Bağımsız denetim: tüm bağlantı satırlarından Jacobian; tam satır ranklı mı, SD tutuyor mu."""
    bodies = list(res.bodies)
    col = {b: i for i, b in enumerate(bodies)}
    pts = [j.origin for j in res.joints] or [np.zeros(3)]
    O = np.mean(pts, axis=0)
    L = max(1e-3, float(np.max(np.linalg.norm(np.array(pts) - O, axis=1))))
    rows = []
    for j in res.joints:
        for v in j.rows(O, L):
            row = np.zeros(6 * max(1, len(bodies)))
            if j.b is not None:
                row[6 * col[j.b]:6 * col[j.b] + 6] += v
            if j.a is not None:
                row[6 * col[j.a]:6 * col[j.a] + 6] -= v
            rows.append(row)
    if not rows:
        return 0, 0
    J = np.array(rows)
    J /= np.linalg.norm(J, axis=1, keepdims=True)
    s = np.linalg.svd(J, compute_uv=False)
    rank = int(np.sum(s > 1e-6 * s[0]))
    return rank, len(rows)


def assert_frame_ok(j):
    R = j.rot
    assert np.allclose(R.T @ R, np.eye(3), atol=1e-9)
    assert np.linalg.det(R) == pytest.approx(1.0)
    assert j.constrained == FLAGS.get(j.kind, j.constrained)


# ---------------------------------------------------------------------------
# tek çift türleri
# ---------------------------------------------------------------------------
def test_revolute_from_concentric_and_coincident():
    mates = rev("k", "g", [10 * MM, 5 * MM, 2 * MM])
    res = combine(model(["g", "k"], mates), bodies_for(["g", "k"]))
    assert len(res.joints) == 1 and res.dof == 1
    j = res.joints[0]
    assert j.kind == "revolute" and j.b is None and j.a == "k"
    assert_frame_ok(j)
    assert np.allclose(np.abs(j.axis), [0, 0, 1], atol=1e-9)
    assert j.axis[2] > 0                                  # 'up' yönüne çevrilir
    assert np.allclose(j.origin, [10 * MM, 5 * MM, 2 * MM], atol=1e-9)
    assert sorted(j.mates) == sorted(m.id for m in mates)
    assert j.label.startswith("Döner (")
    assert res.warnings == [] and res.skipped == []


def test_prismatic_from_two_plane_pairs():
    mates = [M("coincident", E("s", "plane", [0, 0, 0], [0, 0, -1]), E("g", "plane", [5 * MM, 1 * MM, 0], [0, 0, 1])),
             M("coincident", E("s", "plane", [0, -3 * MM, 1 * MM], [0, -1, 0]), E("g", "plane", [2 * MM, -3 * MM, 4 * MM], [0, 1, 0]))]
    res = combine(model(["g", "s"], mates), bodies_for(["g", "s"]))
    (j,) = res.joints
    assert j.kind == "prismatic" and res.dof == 1
    assert_frame_ok(j)
    assert np.allclose(np.abs(j.axis), [1, 0, 0], atol=1e-9)


def test_cylindrical_planar_spherical_fixed_parallel():
    cases = {
        "cylindrical": [M("concentric", E("b", "cylinder", [0, 0, 0], [1, 1, 0]), E("g", "line", [1 * MM, 1 * MM, 0], [1, 1, 0]))],
        "planar": [M("coincident", E("b", "plane", [0, 0, 0], [0, 1, 0]), E("g", "plane", [3 * MM, 0, 2 * MM], [0, -1, 0]))],
        "spherical": [M("concentric", E("b", "sphere", [1 * MM, 2 * MM, 3 * MM], r=2 * MM), E("g", "sphere", [1 * MM, 2 * MM, 3 * MM], r=2 * MM))],
        "fixed": [M("lock", E("b", "point", [0, 0, 0]), E("g", "point", [1 * MM, 0, 0]))],
        "parallel": [M("parallel", E("b", "plane", [0, 0, 0], [0, 0, 1]), E("g", "plane", [0, 0, 5 * MM], [0, 0, 1])),
                     M("perpendicular", E("b", "plane", [0, 0, 0], [1, 0, 0]), E("g", "plane", [0, 0, 5 * MM], [0, 1, 0]))],
    }
    dofs = {"cylindrical": 2, "planar": 3, "spherical": 3, "fixed": 0, "parallel": 3}
    for kind, mates in cases.items():
        res = combine(model(["g", "b"], mates), bodies_for(["g", "b"]))
        assert len(res.joints) == 1, kind
        j = res.joints[0]
        assert j.kind == kind, (kind, j.kind, j.constrained)
        assert_frame_ok(j)
        assert res.dof == dofs[kind], kind
    # silindirik ekseni (1,1,0) doğrultusunda
    res = combine(model(["g", "b"], cases["cylindrical"]), bodies_for(["g", "b"]))
    assert abs(float(res.joints[0].axis @ np.array([1, 1, 0]) / math.sqrt(2))) == pytest.approx(1.0)


def test_redundant_mates_on_one_pair_are_merged():
    # İki eş merkezli (aynı eksende iki silindir) + iki çakışık düzlem çifti (aynı düzlem) + paralel
    p = np.array([4 * MM, -2 * MM, 0])
    mates = rev("k", "g", p) + [
        M("concentric", E("k", "cylinder", p + [0, 0, 8 * MM], [0, 0, 1], 2 * MM), E("g", "cylinder", p + [0, 0, 9 * MM], [0, 0, 1], 2 * MM)),
        M("coincident", E("k", "plane", p + [7 * MM, 0, 0], [0, 0, -1]), E("g", "plane", p + [-5 * MM, 1 * MM, 0], [0, 0, 1])),
        M("parallel", E("k", "plane", p, [0, 0, 1]), E("g", "plane", p + [0, 0, 1 * MM], [0, 0, 1])),
    ]
    res = combine(model(["g", "k"], mates), bodies_for(["g", "k"]))
    assert [j.kind for j in res.joints] == ["revolute"]
    assert len(res.joints[0].mates) == 5
    rank, n = global_check(res)
    assert rank == n == 5 and res.dof == 1


def test_mm_scale_and_cad_noise_tolerance():
    # Çok küçük parça (0.2 mm) ve 2e-5 rad eksen gürültüsü: yine tek döner mafsal.
    rng = np.random.default_rng(3)
    ax1 = np.array([0, 0, 1.0]) + rng.normal(0, 2e-5, 3)
    ax2 = np.array([0, 0, 1.0]) + rng.normal(0, 2e-5, 3)
    p = np.array([0.1 * MM, 0.05 * MM, 0])
    mates = [M("concentric", E("k", "cylinder", p, ax1, 0.05 * MM), E("g", "cylinder", p + [1e-9, 0, 0.1 * MM], ax2, 0.05 * MM)),
             M("coincident", E("k", "plane", p + [0.1 * MM, 0, 0], [0, 0, 1]), E("g", "plane", p + [0, 0.07 * MM, 1e-9], ax2))]
    res = combine(model(["g", "k"], mates), bodies_for(["g", "k"]))
    assert [j.kind for j in res.joints] == ["revolute"]
    assert res.dof == 1
    assert not res.warnings


def test_generic_aligned_point_on_plane():
    mates = [M("coincident", E("b", "point", [1 * MM, 2 * MM, 0]), E("g", "plane", [0, 0, 0], [0, 0, 1]))]
    res = combine(model(["g", "b"], mates), bodies_for(["g", "b"]))
    (j,) = res.joints
    assert j.kind == "generic" and sum(j.constrained) == 1 and res.dof == 5
    assert not res.warnings


def test_skew_constraints_fall_back_to_per_mate_joints_with_warning():
    # İki nokta-düzlem kısıtı: etki doğruları aykırı (kesişmiyor) -> tek çerçeve yok.
    mates = [M("coincident", E("b", "point", [0, 0, 0]), E("g", "plane", [0, 0, 0], [0, 0, 1])),
             M("coincident", E("b", "point", [0, 10 * MM, 0]), E("g", "plane", [0, 10 * MM, 0], [1, 0, 0]))]
    res = combine(model(["g", "b"], mates), bodies_for(["g", "b"]))
    assert len(res.joints) == 2
    assert all(sum(j.constrained) == 1 for j in res.joints)
    assert any("tek bir çerçevede" in w for w in res.warnings)
    rank, n = global_check(res)
    assert rank == n == 2 and res.dof == 4


def test_hinge_and_profile_center_and_universal():
    p = np.array([0, 0, 0])
    hinge = M("hinge", E("k", "cylinder", p, [0, 1, 0], 1 * MM), E("g", "cylinder", p, [0, 1, 0], 1 * MM),
              E("k", "plane", [2 * MM, 0, 0], [0, 1, 0]), E("g", "plane", [0, 0, 3 * MM], [0, -1, 0]))
    res = combine(model(["g", "k"], [hinge], up=(0, 1, 0)), bodies_for(["g", "k"]))
    assert [j.kind for j in res.joints] == ["revolute"]
    assert np.allclose(res.joints[0].axis, [0, 1, 0], atol=1e-9)
    uni = M("universal", E("k", "line", [0, 0, 0], [1, 0, 0]), E("g", "line", [0, 0, 0], [0, 1, 0]))
    res = combine(model(["g", "k"], [uni]), bodies_for(["g", "k"]))
    assert res.dof == 2 and any("kardan" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# kapalı döngüler
# ---------------------------------------------------------------------------
def _four_bar():
    A, B, C, D = [0, 0, 0], [0, 15 * MM, 0], [35 * MM, 30 * MM, 0], [40 * MM, 0, 0]
    mates = (rev("k", "g", A) + rev("c", "k", np.add(B, [0, 0, 2 * MM]))
             + rev("r", "c", np.add(C, [0, 0, 4 * MM])) + rev("r", "g", D))
    return model(["g", "k", "c", "r"], mates), bodies_for(["g", "k", "c", "r"])


def _crank_slider():
    mates = (rev("k", "g", [0, 0, 0]) + rev("c", "k", [10 * MM, 0, 2 * MM]) + rev("s", "c", [40 * MM, 0, 4 * MM]) + [
        M("coincident", E("s", "plane", [40 * MM, 0, -1 * MM], [0, 0, -1]), E("g", "plane", [0, 0, -1 * MM], [0, 0, 1])),
        M("coincident", E("s", "plane", [40 * MM, -5 * MM, 0], [0, -1, 0]), E("g", "plane", [0, -5 * MM, 0], [0, 1, 0]))])
    return model(["g", "k", "c", "s"], mates), bodies_for(["g", "k", "c", "s"])


@pytest.mark.parametrize("builder, kinds_before", [
    (_four_bar, ["revolute"] * 4),
    (_crank_slider, ["revolute", "revolute", "revolute", "prismatic"]),
])
def test_closed_loops_relaxed_without_changing_mobility(builder, kinds_before):
    m, bo = builder()
    raw = combine(m, bo, relax=False)
    assert [j.kind for j in raw.joints] == kinds_before
    assert raw.dof == 1
    rank, n = global_check(raw)
    assert rank < n                                   # planar döngü: fazla kısıt var
    assert any("fazlalık" in w for w in raw.warnings)

    res = combine(m, bo)
    assert res.dof == 1
    rank, n = global_check(res)
    assert rank == n, "gevşetmeden sonra fazlalık kalmamalı"
    assert 6 * len(res.bodies) - rank == 1              # hareketlilik korunur
    assert res.relaxed_rows == n_removed_expected(raw)
    relaxed = [j for j in res.joints if j.relaxed]
    assert relaxed and all("döngü için gevşetildi" in j.label for j in relaxed)
    assert all(j.orig_kind in ("revolute", "prismatic") for j in relaxed)
    assert any("Kapalı döngü" in w for w in res.warnings)
    # zemine bağlı ilk krank mafsalı döner kalmalı (sürücü için)
    assert res.joints[0].kind == "revolute" and not res.joints[0].relaxed
    for j in res.joints:
        assert j.kind in ("revolute", "prismatic", "cylindrical", "spherical", "generic", "planar")


def n_removed_expected(raw):
    rank, n = global_check(raw)
    return n - rank


def test_tree_mechanism_is_not_relaxed():
    mates = rev("k", "g", [0, 0, 0]) + rev("c", "k", [10 * MM, 0, 2 * MM])
    res = combine(model(["g", "k", "c"], mates), bodies_for(["g", "k", "c"]))
    assert [j.kind for j in res.joints] == ["revolute", "revolute"]
    assert res.dof == 2 and res.relaxed_rows == 0


# ---------------------------------------------------------------------------
# eşleşmeler, yaylar, limitler, atlamalar
# ---------------------------------------------------------------------------
def test_gear_coupling():
    mates = rev("a", "g", [0, 0, 0]) + rev("b", "g", [30 * MM, 0, 0]) + [
        M("gear", E("a", "cylinder", [0, 0, 0], [0, 0, 1], 20 * MM), E("b", "cylinder", [30 * MM, 0, 0], [0, 0, 1], 10 * MM),
          name="Dişli1")]
    res = combine(model(["g", "a", "b"], mates), bodies_for(["g", "a", "b"]))
    assert [j.kind for j in res.joints] == ["revolute", "revolute"]
    (c,) = res.couplings
    for k in ("kind", "a", "b", "ratio", "axis_a", "point_a", "axis_b", "point_b", "mate"):
        assert k in c
    assert c["kind"] == "gear" and {c["a"], c["b"]} == {"a", "b"}
    assert c["ratio"] == pytest.approx(2.0)                  # yarıçap oranı (değer yoksa)
    assert np.allclose(c["point_b"], [30 * MM, 0, 0])
    assert res.dof == 1 and not c["redundant"]


def test_rack_pinion_and_explicit_ratio():
    mates = rev("p", "g", [0, 0, 0]) + [
        M("coincident", E("r", "plane", [0, -10 * MM, 0], [0, 0, -1]), E("g", "plane", [0, 0, 0], [0, 0, 1])),
        M("coincident", E("r", "plane", [0, -12 * MM, 1 * MM], [0, -1, 0]), E("g", "plane", [0, -12 * MM, 0], [0, 1, 0])),
        M("rack_pinion", E("p", "cylinder", [0, 0, 0], [0, 0, 1], 10 * MM), E("r", "line", [0, -10 * MM, 0], [1, 0, 0]),
          ratio=0.0628)]
    res = combine(model(["g", "p", "r"], mates), bodies_for(["g", "p", "r"]))
    (c,) = res.couplings
    assert c["kind"] == "rack_pinion" and c["a"] == "r" and c["b"] == "p"   # a: kremayer, b: pinyon
    assert c["ratio"] == pytest.approx(0.0628)
    assert res.dof == 1


def test_spring_attachments_and_ignored_and_suppressed():
    mates = [
        M("coincident", E("y", "plane", [0, 0, 0], [0, 0, -1]), E("g", "plane", [0, 0, 0], [0, 0, 1])),
        M("concentric", E("y", "cylinder", [0, 0, 20 * MM], [0, 0, 1], 4 * MM), E("k", "cylinder", [0, 0, 20 * MM], [0, 0, 1], 4 * MM)),
        M("coincident", E("x", "plane", [0, 0, 0], [0, 0, 1]), E("k", "plane", [0, 0, 0], [0, 0, -1])),
        M("coincident", E("k", "plane", [0, 0, 0], [0, 0, 1]), E("g", "plane", [0, 0, 0], [0, 0, -1]), suppressed=True),
    ] + rev("k", "g", [5 * MM, 0, 0])
    m = model(["g", "k", "y", "x"], mates)
    bo = {"g": None, "k": "k"}
    res = combine(m, bo, spring_parts={"y"}, ignored_parts={"x"})
    att = res.spring_attach["y"]
    assert [a["other"] for a in att] == [None, "k"]
    assert np.allclose(att[1]["point"], [0, 0, 20 * MM])
    assert all("mate" in a for a in att)
    assert res.suppressed == 1
    assert any("Hesaba katılmayan" in s["reason"] for s in res.skipped)
    assert [j.kind for j in res.joints] == ["revolute"] and res.dof == 1
    assert "y" not in res.bodies and "x" not in res.bodies


def test_limit_mates_reported_and_do_not_lock():
    mates = [M("coincident", E("s", "plane", [0, 0, 0], [0, 0, -1]), E("g", "plane", [0, 0, 0], [0, 0, 1])),
             M("coincident", E("s", "plane", [0, -3 * MM, 0], [0, -1, 0]), E("g", "plane", [0, -3 * MM, 0], [0, 1, 0])),
             M("distance", E("s", "plane", [10 * MM, 0, 1 * MM], [1, 0, 0]), E("g", "plane", [0, 0, 1 * MM], [-1, 0, 0]),
               value=0.01, min=0.005, max=0.02, name="Mesafe-limit")]
    res = combine(model(["g", "s"], mates), bodies_for(["g", "s"]))
    assert [j.kind for j in res.joints] == ["prismatic"] and res.dof == 1
    (lim,) = res.limits
    assert lim["joint"] == res.joints[0].id
    assert lim["min"] == pytest.approx(0.005) and lim["max"] == pytest.approx(0.02)
    assert np.allclose(np.abs(lim["dir"]), [1, 0, 0])
    # açı limiti de satır eklemez
    mates2 = rev("k", "g", [0, 0, 0]) + [
        M("angle", E("k", "plane", [0, 0, 0], [1, 0, 0]), E("g", "plane", [0, 0, 0], [0, 1, 0]), value=1.0, min=0.2, max=1.4)]
    res2 = combine(model(["g", "k"], mates2), bodies_for(["g", "k"]))
    assert res2.dof == 1 and len(res2.limits) == 1 and res2.limits[0]["type"] == "angle"


def test_bad_input_never_crashes():
    mates = rev("k", "g", [0, 0, 0]) + [
        M("concentric", E("k", "cylinder", None, [0, 0, 1]), E("g", "cylinder", [0, 0, 0], [0, 0, 1])),   # nokta yok
        M("coincident", E("k", "plane", [0, 0, 0], [0, 0, 1]), E("zzz", "plane", [0, 0, 0], [0, 0, 1])),  # bilinmeyen parça
        M("cam", E("k", "other"), E("g", "cylinder", [0, 0, 0], [0, 0, 1])),
        M("unknown", E("k", "point", [0, 0, 0]), E("g", "point", [0, 0, 0])),
        M("coincident"),                                                                                # varlık yok
        M("coincident", E("k", "point", [np.nan, 0, 0]), E("g", "plane", [0, 0, 0], [0, 0, 1])),
        M("gear", E("k", "cylinder", [0, 0, 0], [0, 0, 1])),
        M("distance", E("k", "other"), E("g", "other")),
        M("slot", E("k", "cylinder", [0, 0, 0], [0, 0, 1]), E("g", "plane", [0, 0, 0], [0, 0, 1])),
    ]
    res = combine(model(["g", "k"], mates), bodies_for(["g", "k"]))
    assert [j.kind for j in res.joints] == ["revolute"]
    assert len(res.skipped) == 9
    for s in res.skipped:
        assert s["reason"] and {"id", "name", "type", "reason"} <= set(s)
    assert res.dof == 1


def test_same_body_groups_and_body_map_from_roles():
    parts = [Part("g", "Taban", fixed=True), Part("v", "Vida", group="G0"),
             Part("k1", "Kol", group="K"), Part("k2", "Pim", group="K"),
             Part("y", "Yay"), Part("e", "Etiket"), Part("d", "Dayama")]
    roles = {"g": "fixed", "v": "rigid", "k1": "rigid", "k2": "rigid", "y": "coil_spring",
             "e": "ignore", "d": "fixed"}
    m = Model("t", parts=parts, up=np.array([0, 0, 1.0]))
    bo, springs, ign = body_map_from_roles(m, roles)
    assert bo["g"] is None and bo["d"] is None
    assert bo["k1"] == bo["k2"] == "g:K"
    assert bo["v"] == "g:G0"
    assert springs == {"y"} and ign == {"e"}
    m.parts[1].group = "F"
    m.parts[0].group = "F"
    bo2, _, _ = body_map_from_roles(m, roles)
    assert bo2["v"] is None                          # sabit gruptaki parça zemindir
    m.mates = (rev("k1", "g", [0, 0, 0])
               + [M("lock", E("k1", "point", [0, 0, 0]), E("k2", "point", [0, 0, 0]))]
               + [M("coincident", E("d", "plane", [0, 0, 0], [0, 0, 1]), E("g", "plane", [0, 0, 0], [0, 0, -1]))])
    res = combine(m, bo, springs, ign)
    assert [j.kind for j in res.joints] == ["revolute"]
    assert len(res.skipped) == 2 and all("aynı rijit" in s["reason"] for s in res.skipped)
    assert res.joints[0].a == "g:K"


def test_free_body_and_describe_dof():
    mates = rev("k", "g", [0, 0, 0])
    res = combine(model(["g", "k", "serbest"], mates), bodies_for(["g", "k", "serbest"]))
    assert res.free_bodies == ["serbest"] and res.dof == 7
    txt = describe_dof(res)
    assert "serbestlik derecesi: 7" in txt and "döner" in txt and "hiçbir ilişkiyle" in txt
    locked = combine(model(["g", "k"], [M("lock", E("k", "point", [0, 0, 0]), E("g", "point", [0, 0, 0]))]),
                     bodies_for(["g", "k"]))
    assert locked.dof == 0 and "kilitli" in describe_dof(locked)


def test_combine_speed_many_pairs():
    import time
    parts = ["g"] + [f"b{i}" for i in range(60)]
    mates = []
    for i in range(60):
        mates += rev(f"b{i}", "g" if i == 0 else f"b{i - 1}", [i * 10 * MM, 0, i * MM])
    m = model(parts, mates)
    t = time.perf_counter()
    res = combine(m, bodies_for(parts))
    assert time.perf_counter() - t < 2.0
    assert res.dof == 60 and len(res.joints) == 60
