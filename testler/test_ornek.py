"""ornek.py uçtan uca: demo paketini yaz -> oku -> otomatik rol -> ilişkileri birleştir."""
from collections import Counter

import numpy as np
import pytest

from swanaliz import eslesme, ornek, paket, yay

EXPECTED_ROLES = {
    "Taban": "fixed", "Büyük dişli": "rigid", "Küçük dişli": "rigid", "Krank kolu": "rigid",
    "Biyel": "rigid", "Sürgü": "rigid", "Basma yayı": "coil_spring", "Mandal yayı": "wire_spring",
    "Kol": "rigid", "Dayama": "fixed",
}


def _base(name):
    return name.rsplit("-", 1)[0]


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    path = tmp_path_factory.mktemp("ornek") / "demo.swanaliz"
    ornek.make_demo(path)
    m = paket.load(path)
    roles, params, reasons = {}, {}, {}
    for p in m.parts:
        V, F = paket.part_mesh(m, p)
        r, why, sp = yay.auto_role(p, V, F)
        roles[p.id], params[p.id], reasons[p.id] = r, sp, why
    return m, roles, params, reasons


def _by_name(m):
    return {_base(p.name): p for p in m.parts}


def test_demo_loads_cleanly(demo):
    m, *_ = demo
    assert m.warnings == []
    names = _by_name(m)
    assert set(names) == set(EXPECTED_ROLES)
    assert np.allclose(m.up, [0, 1, 0])
    for p in m.parts:
        V, F = paket.part_mesh(m, p)
        assert len(V) > 0 and len(F) > 0, p.name
        ext = V.max(0) - V.min(0)
        assert 1e-3 < ext.max() < 0.2, p.name               # mm ölçekli gerçekçi boyutlar (m)
        assert p.mass is not None and p.mass > 0, p.name
    assert not any(mt.type == "gear" for mt in m.mates)     # dişliler temasla döner
    assert sum(mt.suppressed for mt in m.mates) == 1


def test_demo_roles(demo):
    m, roles, params, reasons = demo
    names = _by_name(m)
    got = {n: roles[p.id] for n, p in names.items()}
    assert got == EXPECTED_ROLES, reasons
    cs = params[names["Basma yayı"].id]
    assert cs["wire_d"] == pytest.approx(1e-3, rel=0.03)
    assert cs["mean_d"] == pytest.approx(8e-3, rel=0.02)
    assert cs["turns"] == pytest.approx(6.0, abs=0.15)
    assert cs["closed_ends"] is True and cs["k"] > 0
    ws = params[names["Mandal yayı"].id]
    assert ws["kind"] == "torsion" and ws["turns"] == pytest.approx(3.0, abs=0.2)
    assert ws["wire_d"] == pytest.approx(0.8e-3, rel=0.03)
    assert ws["material"] == "paslanmaz"


@pytest.fixture(scope="module")
def combined(demo):
    m, roles, *_ = demo
    bo, springs, ign = eslesme.body_map_from_roles(m, roles)
    return m, eslesme.combine(m, bo, springs, ign), eslesme.combine(m, bo, springs, ign, relax=False)


def test_demo_joints_and_dof(combined):
    m, res, raw = combined
    names = {p.id: _base(p.name) for p in m.parts}
    assert res.dof == 3          # krank-biyel-sürgü döngüsü + küçük dişli + kol
    assert Counter(j.kind for j in res.joints) == Counter(
        {"revolute": 3, "fixed": 1, "spherical": 1, "cylindrical": 1, "prismatic": 1})
    assert Counter(j.kind for j in raw.joints) == Counter(
        {"revolute": 4, "fixed": 1, "cylindrical": 1, "prismatic": 1})
    assert raw.dof == 3
    assert any("fazlalık" in w for w in raw.warnings)
    pair = {frozenset((names.get(j.a), names.get(j.b) if j.b else "zemin")): j for j in res.joints}
    assert pair[frozenset(("Büyük dişli", "zemin"))].kind == "revolute"
    assert pair[frozenset(("Küçük dişli", "zemin"))].kind == "revolute"
    assert pair[frozenset(("Kol", "zemin"))].kind == "revolute"
    assert pair[frozenset(("Krank kolu", "Büyük dişli"))].kind == "fixed"
    assert pair[frozenset(("Sürgü", "zemin"))].kind == "prismatic"
    for j in res.joints:
        if j.kind == "revolute":
            assert np.allclose(j.axis, [0, 1, 0], atol=1e-9)   # tüm dönme eksenleri +Y
        if j.kind == "prismatic":
            assert np.allclose(np.abs(j.axis), [1, 0, 0], atol=1e-9)
    relaxed = [j for j in res.joints if j.relaxed]
    assert len(relaxed) == 1 and relaxed[0].orig_kind == "revolute"
    txt = eslesme.describe_dof(res)
    assert "serbestlik derecesi: 3" in txt


def test_demo_springs_limits_skips(combined):
    m, res, _ = combined
    ids = {_base(p.name): p.id for p in m.parts}
    att = res.spring_attach
    assert set(att) == {ids["Basma yayı"], ids["Mandal yayı"]}
    others = sorted(str(a["other"]) for a in att[ids["Basma yayı"]])
    assert others == sorted([ids["Sürgü"], "None"])
    assert [a["other"] for a in att[ids["Mandal yayı"]]] == [None]
    assert res.suppressed == 1
    assert len(res.skipped) == 1 and "aynı rijit" in res.skipped[0]["reason"]   # Dayama–Taban
    (lim,) = res.limits
    pj = next(j for j in res.joints if j.kind == "prismatic")
    assert lim["joint"] == pj.id
    assert lim["min"] == pytest.approx(0.009) and lim["max"] == pytest.approx(0.0205)
    assert res.free_bodies == []


def test_make_simple(tmp_path):
    path = tmp_path / "basit.swanaliz"
    ornek.make_simple(path)
    m = paket.load(path)
    assert m.warnings == []
    roles = {}
    for p in m.parts:
        V, F = paket.part_mesh(m, p)
        roles[p.id] = yay.auto_role(p, V, F)
    by = {_base(p.name): roles[p.id] for p in m.parts}
    assert by["Gövde"][0] == "fixed" and by["Sürgü"][0] == "rigid"
    assert by["Basma yayı"][0] == "coil_spring" and by["Basma yayı"][2]["source"] == "sw"
    bo, springs, ign = eslesme.body_map_from_roles(m, {k: v[0] for k, v in roles.items()})
    res = eslesme.combine(m, bo, springs, ign)
    assert [j.kind for j in res.joints] == ["prismatic"]
    assert res.dof == 1
    (sp_id,) = res.spring_attach
    assert len(res.spring_attach[sp_id]) == 2
