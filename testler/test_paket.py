"""paket.py testleri: .swanaliz okuma/yazma, STL, hoşgörülü ayrıştırma."""
import io
import json
import zipfile

import numpy as np
import pytest

from swanaliz import paket
from swanaliz.paket import Entity, Mate, Model, Part


# ---------------------------------------------------------------------------
# yardımcılar
# ---------------------------------------------------------------------------
def _box(lx=0.02, ly=0.01, lz=0.005):
    V = np.array([[x, y, z] for x in (0, lx) for y in (0, ly) for z in (0, lz)], float)
    F = np.array([[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4],
                  [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]])
    return V, F


def _ascii_stl(V, F):
    lines = ["solid test"]
    for f in F:
        lines.append("  facet normal 0 0 0\n    outer loop")
        for i in f:
            lines.append("      vertex {:.9e} {:.9e} {:.9e}".format(*V[i]))
        lines.append("    endloop\n  endfacet")
    lines.append("endsolid test")
    return "\n".join(lines).encode()


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for k, v in files.items():
            zf.writestr(k, v if isinstance(v, bytes) else json.dumps(v))
    return buf.getvalue()


def _model():
    V, F = _box()
    T = np.eye(4)
    T[:3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
    T[:3, 3] = [0.1, 0.2, 0.3]
    parts = [
        Part("p1", "Taban-1", file="Taban.SLDPRT", mesh="meshes/p1.stl", fixed=True,
             mass=0.5, com=np.array([0.01, 0.0, 0.0]),
             inertia=np.array([1e-4, 2e-4, 3e-4, 0, 0, 0]),
             material={"name": "AISI 304", "E": 1.93e11}, color=(0.2, 0.3, 0.4)),
        Part("p2", "Yay-1", file="Yay.SLDPRT", mesh="meshes/p2.stl", transform=T,
             hints={"helix": {"diameter": 0.008, "pitch": 0.003, "turns": 6.0}}),
    ]
    mates = [Mate("m1", "Eş Merkezli1", "concentric", swtype=1, alignment="aligned",
                  entities=[Entity("p1", "cylinder", np.array([0, 0, 0.01]), np.array([0, 0, 1.0]), 0.002),
                            Entity("p2", "cylinder", np.array([0, 0, 0.02]), np.array([0, 0, 1.0]), 0.002)]),
             Mate("m2", "Mesafe1", "distance", value=0.005, min=0.001, max=0.01, suppressed=True,
                  entities=[Entity("p1", "plane", np.array([0, 0, 0.0]), np.array([0, 0, 1.0])),
                            Entity(None, "plane", np.array([0, 0, 0.005]), np.array([0, 0, -1.0]))])]
    m = Model("Deneme", source={"assembly": "Deneme.SLDASM"}, parts=parts, mates=mates)
    m.meshes["meshes/p1.stl"] = paket.write_stl(V, F)
    m.meshes["meshes/p2.stl"] = paket.write_stl(V * 0.5, F)
    return m


# ---------------------------------------------------------------------------
# STL
# ---------------------------------------------------------------------------
def test_write_read_binary_stl_welds():
    V, F = _box()
    data = paket.write_stl(V, F, "kutu")
    assert len(data) == 84 + 50 * len(F)
    V2, F2 = paket.read_stl(data)
    assert len(V2) == 8 and len(F2) == 12
    assert np.allclose(np.sort(V2, axis=0), np.sort(V, axis=0), atol=1e-7)
    # yeniden kurulan üçgenler aynı alanı vermeli
    a1 = np.linalg.norm(np.cross(V[F][:, 1] - V[F][:, 0], V[F][:, 2] - V[F][:, 0]), axis=1).sum()
    a2 = np.linalg.norm(np.cross(V2[F2][:, 1] - V2[F2][:, 0], V2[F2][:, 2] - V2[F2][:, 0]), axis=1).sum()
    assert a1 == pytest.approx(a2, rel=1e-5)


def test_read_ascii_stl():
    V, F = _box()
    V2, F2 = paket.read_stl(_ascii_stl(V, F))
    assert len(V2) == 8 and len(F2) == 12


def test_binary_stl_starting_with_solid_header():
    # Bazı dışa aktarıcılar ikili STL başlığına "solid" yazar.
    V, F = _box()
    V2, F2 = paket.read_stl(paket.write_stl(V, F, "solid aldatıcı başlık"))
    assert len(V2) == 8 and len(F2) == 12


def test_read_stl_without_weld_and_degenerate_faces():
    V, F = _box()
    Vn, Fn = paket.read_stl(paket.write_stl(V, F), weld_vertices=False)
    assert len(Vn) == 36 and len(Fn) == 12
    # yozlaşmış üçgen atılmalı
    Fd = np.vstack([F, [[0, 0, 1]]])
    V2, F2 = paket.read_stl(paket.write_stl(V, Fd))
    assert len(F2) == 12


def test_weld_merges_float_noise():
    V, F = _box()
    tri = V[F].reshape(-1, 3)
    tri = tri + np.random.default_rng(1).normal(0, 2e-10, tri.shape)
    Vw, Fw = paket.weld(tri, np.arange(len(tri)).reshape(-1, 3))
    assert len(Vw) == 8 and len(Fw) == 12


def test_read_stl_garbage_raises_valueerror():
    with pytest.raises(ValueError):
        paket.read_stl(b"bu bir stl degil")


# ---------------------------------------------------------------------------
# kaydet / yükle
# ---------------------------------------------------------------------------
def test_save_load_roundtrip(tmp_path):
    m = _model()
    path = tmp_path / "alt" / "deneme.swanaliz"
    paket.save(m, path)
    assert path.exists()
    assert not [p for p in path.parent.iterdir() if p.name.endswith(".tmp")]
    m2 = paket.load(path)
    assert m2.name == "Deneme"
    assert m2.warnings == []
    assert [p.id for p in m2.parts] == ["p1", "p2"]
    p1, p2 = m2.parts
    assert p1.fixed and not p2.fixed
    assert p1.mass == pytest.approx(0.5)
    assert np.allclose(p1.com, [0.01, 0, 0])
    assert np.allclose(p1.inertia, [1e-4, 2e-4, 3e-4, 0, 0, 0])
    assert p1.material["name"] == "AISI 304"
    assert p1.color == pytest.approx((0.2, 0.3, 0.4))
    assert np.allclose(p2.transform, m.parts[1].transform)
    assert p2.hints["helix"]["turns"] == 6.0
    assert np.allclose(m2.up, [0, 1, 0])
    mt = {x.id: x for x in m2.mates}
    assert mt["m1"].type == "concentric" and mt["m1"].swtype == 1
    assert mt["m1"].alignment == "aligned"
    assert mt["m1"].entities[0].radius == pytest.approx(0.002)
    assert np.allclose(mt["m1"].entities[1].dir, [0, 0, 1])
    assert mt["m2"].suppressed and mt["m2"].value == pytest.approx(0.005)
    assert mt["m2"].min == pytest.approx(0.001) and mt["m2"].max == pytest.approx(0.01)
    assert mt["m2"].entities[1].part is None
    # ağ
    V, F = paket.part_mesh(m2, p2)
    assert len(V) == 8 and len(F) == 12
    assert V.max() == pytest.approx(0.01)
    Vw, _ = paket.part_mesh_world(m2, p2)
    assert np.allclose(Vw, p2.to_world(V))
    bb = paket.part_bbox_world(m2, p1)
    assert np.allclose(bb, [[0, 0, 0], [0.02, 0.01, 0.005]])


def test_save_bytes_and_filelike_load():
    m = _model()
    m2 = paket.load(io.BytesIO(paket.save_bytes(m)))
    assert len(m2.parts) == 2 and len(m2.mates) == 2


def test_load_directory_and_json(tmp_path):
    m = _model()
    d = tmp_path / "acik"
    (d / "meshes").mkdir(parents=True)
    (d / "model.json").write_text(json.dumps(paket.model_to_dict(m)), encoding="utf-8")
    for k, v in m.meshes.items():
        (d / k).write_bytes(v)
    for src in (d, d / "model.json"):
        m2 = paket.load(src)
        V, _ = paket.part_mesh(m2, m2.parts[0])
        assert len(V) == 8


def test_model_json_in_subfolder_and_backslash_paths():
    m = _model()
    d = paket.model_to_dict(m)
    d["parts"][0]["mesh"] = "meshes\\p1.stl"
    data = _zip({"kok/model.json": d, "kok/meshes/p1.stl": m.meshes["meshes/p1.stl"]})
    m2 = paket.load(io.BytesIO(data))
    V, _ = paket.part_mesh(m2, m2.parts[0])
    assert len(V) == 8


def test_part_mesh_cache_and_missing_mesh():
    m = _model()
    p1 = m.parts[0]
    a = paket.part_mesh(m, p1)
    b = paket.part_mesh(m, p1)
    assert a[0] is b[0]
    q = Part("p3", "Hayalet", mesh="meshes/yok.stl")
    m.parts.append(q)
    V, F = paket.part_mesh(m, q)
    assert V.shape == (0, 3) and F.shape == (0, 3)
    assert any("Hayalet" in w for w in m.warnings)
    assert paket.part_bbox_world(m, q) is None


def test_part_mesh_millimetre_autoscale():
    m = _model()
    V, F = _box(40.0, 20.0, 10.0)        # mm ile yazılmış ağ
    m.meshes["meshes/p1.stl"] = paket.write_stl(V, F)
    V2, _ = paket.part_mesh(m, m.parts[0])
    assert V2.max() == pytest.approx(0.04)
    assert any("milimetre" in w for w in m.warnings)


def test_corrupt_mesh_does_not_crash():
    m = _model()
    m.meshes["meshes/p1.stl"] = b"x" * 10
    V, F = paket.part_mesh(m, m.parts[0])
    assert len(V) == 0
    assert any("okunamadı" in w for w in m.warnings)


# ---------------------------------------------------------------------------
# hoşgörülü ayrıştırma ve hatalar
# ---------------------------------------------------------------------------
def test_tolerant_parsing():
    data = {
        "format": "swanaliz", "version": 7, "units": "SI", "up": [0, 0, 5],
        "source": {"assembly": "Kilit.SLDASM"},
        "parts": [
            {"id": "a", "transform": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
             "mass": "nan", "color": [255, 0, 128], "fixed": "true"},
            {"id": "a", "name": "Kopya", "transform": "bozuk"},
            {"id": "b", "name": "Eğik", "transform": [2, 0, 0, 0.1, 0, 2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 1],
             "inertia": [[1, 0, 0], [0, 2, 0], [0, 0, 3]]},
            "çöp",
        ],
        "mates": [
            {"id": "m", "type": "swMateCONCENTRIC",
             "entities": [{"part": "a", "kind": "cylindrical", "point": [0, 0, 0], "dir": [0, 0, 2],
                           "radius": -0.001},
                          {"part": "zzz", "kind": "axis", "point": {"x": 0, "y": 0, "z": 1}, "dir": [0, 0, 0]},
                          "bozuk varlık"]},
            {"id": "m", "swtype": 22},
            {"type": "rack-pinion", "ratio": "12.5"},
            {"type": "garip"},
        ],
    }
    m = paket.model_from_dict(data)
    assert m.name == "Kilit"
    assert np.allclose(m.up, [0, 0, 1])
    assert [p.id for p in m.parts] == ["a", "a_2", "b"]
    a, a2, b = m.parts
    assert a.fixed and a.mass is None
    assert a.color == pytest.approx((1.0, 0.0, 128 / 255))
    assert np.allclose(a2.transform, np.eye(4))
    assert np.allclose(b.R.T @ b.R, np.eye(3), atol=1e-9)
    assert np.allclose(b.inertia, [1, 2, 3, 0, 0, 0])
    assert [x.type for x in m.mates] == ["concentric", "hinge", "rack_pinion", "unknown"]
    assert [x.id for x in m.mates][:2] == ["m", "m_2"]
    e0, e1, e2 = m.mates[0].entities
    assert e0.kind == "cylinder" and e0.radius == pytest.approx(0.001)
    assert np.allclose(e0.dir, [0, 0, 1])
    assert e1.kind == "line" and e1.dir is None and np.allclose(e1.point, [0, 0, 1])
    assert e2.kind == "other"
    assert m.mates[2].ratio == pytest.approx(12.5)
    w = " ".join(m.warnings)
    for frag in ("Yinelenen", "dönüşüm", "zzz", "sürüm"):
        assert frag in w, frag


def test_units_mm_and_mm_guess():
    d = {"format": "swanaliz", "units": "mm",
         "parts": [{"id": "a", "transform": [1, 0, 0, 10, 0, 1, 0, 20, 0, 0, 1, 30, 0, 0, 0, 1],
                    "hints": {"helix": {"diameter": 8, "pitch": 2}}}],
         "mates": [{"type": "distance", "value": 5,
                    "entities": [{"part": "a", "kind": "plane", "point": [0, 0, 5], "dir": [0, 0, 1]}]},
                   {"type": "angle", "value": 0.5}]}
    m = paket.model_from_dict(d)
    assert np.allclose(m.parts[0].t, [0.01, 0.02, 0.03])
    assert m.parts[0].hints["helix"]["diameter"] == pytest.approx(0.008)
    assert m.mates[0].value == pytest.approx(0.005)
    assert np.allclose(m.mates[0].entities[0].point, [0, 0, 0.005])
    assert m.mates[1].value == pytest.approx(0.5)          # açı ölçeklenmez
    d2 = {"format": "swanaliz",
          "parts": [{"id": "a", "transform": [1, 0, 0, 150, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]}]}
    m2 = paket.model_from_dict(d2)
    assert m2.parts[0].t[0] == pytest.approx(0.15)
    assert any("milimetre" in w for w in m2.warnings)


@pytest.mark.parametrize("payload, frag", [
    (b"PK\x03\x04bozuk", "geçerli"),
    (_zip({"baska.txt": b"merhaba"}), "model.json yok"),
    (_zip({"model.json": b"{bozuk json"}), "bozuk JSON"),
    (_zip({"model.json": {"format": "baska"}}), "swanaliz modeli değil"),
    (_zip({"model.json": [1, 2, 3]}), "JSON nesnesi"),
    (_zip({"model.json": {"format": "swanaliz", "parts": 5}}), "liste"),
])
def test_load_errors_are_turkish_valueerrors(payload, frag):
    with pytest.raises(ValueError, match=frag):
        paket.load(io.BytesIO(payload))


def test_load_missing_file(tmp_path):
    with pytest.raises(ValueError, match="bulunamadı"):
        paket.load(tmp_path / "yok.swanaliz")


def test_minimal_model_without_format_warns():
    m = paket.model_from_dict({"parts": [{"name": "Tek"}]})
    assert m.parts[0].id == "p1" and m.parts[0].name == "Tek"
    assert m.mates == []
    assert any("format" in w for w in m.warnings)


def test_normalizers():
    assert paket.normalize_mate_type("CONCENTRIC") == "concentric"
    assert paket.normalize_mate_type("swMateRACKPINION") == "rack_pinion"
    assert paket.normalize_mate_type("Linear Coupler") == "linear_coupler"
    assert paket.normalize_mate_type(None, 17) == "screw"
    assert paket.normalize_mate_type("???") == "unknown"
    assert paket.normalize_entity_kind("Vertex") == "point"
    assert paket.normalize_entity_kind("circular_edge") == "circle"
    assert paket.normalize_entity_kind(None) == "other"
