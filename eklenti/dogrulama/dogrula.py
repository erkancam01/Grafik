"""Bir .swanaliz paketini docs/TASARIM.md §1 sozlesmesine gore denetler.

    python3 dogrula.py PAKET.swanaliz            # her paket (gercek aktarim da)
    python3 dogrula.py PAKET.swanaliz --ornek    # + PaketDeneme ornegine ozgu degerler

Yalniz standart kutuphane ile bicimi denetler; numpy ve uygulama/swanaliz
varsa paketi bir de uygulamanin kendi okuyucusuyla (paket.load) acar.
Cikis kodu: 0 temiz, 1 hata var.
"""
from __future__ import annotations

import json
import math
import struct
import sys
import zipfile
from pathlib import Path

UST = {"format", "version", "source", "units", "up", "parts", "mates", "warnings"}
KAYNAK = {"assembly", "path", "solidworks", "exported_at", "exporter"}
PARCA = {"id", "name", "file", "config", "mesh", "transform", "fixed", "hidden", "mass", "com",
         "inertia", "material", "color", "group", "hints"}
MALZEME = {"name", "density", "E", "nu"}
IPUCU = {"sweep_paths", "helix", "sheet_thickness", "name_says_spring"}
HELIS = {"diameter", "pitch", "turns", "axis_point", "axis_dir"}
ILISKI = {"id", "name", "type", "swtype", "suppressed", "alignment", "value", "min", "max",
          "ratio", "entities"}
VARLIK = {"part", "kind", "point", "dir", "radius", "radius2"}
TURLER = {"coincident", "concentric", "perpendicular", "parallel", "tangent", "distance", "angle",
          "lock", "gear", "rack_pinion", "screw", "hinge", "slot", "width", "symmetric", "cam",
          "path", "universal", "linear_coupler", "profile_center", "unknown"}
CINSLER = {"point", "line", "plane", "cylinder", "cone", "sphere", "circle", "other"}
HIZALAMA = {"aligned", "anti_aligned", "closest", None}

hatalar: list[str] = []


def bak(kosul: bool, ne: str) -> None:
    if not kosul:
        hatalar.append(ne)


def sayi(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def sayilar(x, n: int) -> bool:
    return isinstance(x, list) and len(x) == n and all(sayi(v) for v in x)


def stl_denetle(ad: str, veri: bytes) -> int:
    if len(veri) < 84:
        bak(False, f"{ad}: STL 84 bayttan kisa")
        return 0
    n = struct.unpack_from("<I", veri, 80)[0]
    bak(len(veri) == 84 + 50 * n, f"{ad}: ikili STL boyu {len(veri)} != 84 + 50*{n}")
    if len(veri) != 84 + 50 * n:
        return n
    kotu_normal = 0
    for i in range(n):
        v = struct.unpack_from("<12f", veri, 84 + 50 * i)
        if not all(math.isfinite(c) for c in v):
            bak(False, f"{ad}: ucgen {i} sonlu degil")
            break
        nx, ny, nz = v[0:3]
        if abs(math.sqrt(nx * nx + ny * ny + nz * nz) - 1) > 1e-3:
            kotu_normal += 1
    bak(kotu_normal <= n * 0.01, f"{ad}: {kotu_normal}/{n} normal birim degil")
    return n


def parca_denetle(p: dict, zip_adlari: set[str]) -> None:
    pid = p.get("id", "?")
    bak(set(p) == PARCA, f"parca {pid}: anahtarlar {sorted(set(p) ^ PARCA)} fazla/eksik")
    bak(isinstance(p.get("id"), str) and p["id"], f"parca {pid}: id")
    bak(p.get("mesh") in zip_adlari, f"parca {pid}: ag '{p.get('mesh')}' zip icinde yok")
    t = p.get("transform")
    bak(sayilar(t, 16), f"parca {pid}: transform 16 sayi olmali")
    if sayilar(t, 16):
        bak(t[12:] == [0, 0, 0, 1], f"parca {pid}: transform son satiri 0 0 0 1 degil: {t[12:]}")
        R = [t[0:3], t[4:7], t[8:11]]
        for i in range(3):
            for j in range(3):
                d = sum(R[k][i] * R[k][j] for k in range(3))
                bak(abs(d - (1 if i == j else 0)) < 1e-6,
                    f"parca {pid}: transform donmesi dik-birim degil (olcek?)")
        bak(max(abs(t[3]), abs(t[7]), abs(t[11])) < 50, f"parca {pid}: oteleme metre degil gibi")
    bak(isinstance(p.get("fixed"), bool) and isinstance(p.get("hidden"), bool), f"parca {pid}: fixed/hidden")
    bak(p.get("mass") is None or (sayi(p["mass"]) and p["mass"] > 0), f"parca {pid}: mass")
    bak(p.get("com") is None or sayilar(p["com"], 3), f"parca {pid}: com")
    bak(p.get("inertia") is None or sayilar(p["inertia"], 6), f"parca {pid}: inertia")
    if sayilar(p.get("inertia"), 6):
        ixx, iyy, izz = p["inertia"][:3]
        bak(min(ixx, iyy, izz) >= 0, f"parca {pid}: asal atalet negatif")
        s = ixx + iyy + izz
        bak(ixx <= iyy + izz + 1e-9 * s and iyy <= ixx + izz + 1e-9 * s and izz <= ixx + iyy + 1e-9 * s,
            f"parca {pid}: atalet ucgen esitsizligi bozuk")
    mal = p.get("material")
    bak(mal is None or (isinstance(mal, dict) and set(mal) == MALZEME), f"parca {pid}: material")
    bak(sayilar(p.get("color"), 3) and all(0 <= c <= 1 for c in p["color"]), f"parca {pid}: color")
    bak(p.get("group") is None or isinstance(p["group"], str), f"parca {pid}: group")
    h = p.get("hints")
    bak(isinstance(h, dict) and set(h) == IPUCU, f"parca {pid}: hints anahtarlari")
    if not isinstance(h, dict):
        return
    bak(isinstance(h.get("name_says_spring"), bool), f"parca {pid}: name_says_spring")
    bak(h.get("sheet_thickness") is None or sayi(h["sheet_thickness"]), f"parca {pid}: sheet_thickness")
    hx = h.get("helix")
    bak(hx is None or (isinstance(hx, dict) and set(hx) == HELIS), f"parca {pid}: helix anahtarlari")
    for k, yol in enumerate(h.get("sweep_paths") or []):
        bak(isinstance(yol, dict) and set(yol) == {"points", "profile"}, f"parca {pid}: sweep_paths[{k}]")
        pts = yol.get("points") or []
        bak(len(pts) >= 2 and all(sayilar(q, 3) for q in pts), f"parca {pid}: sweep_paths[{k}].points")
        pr = yol.get("profile")
        bak(pr is None or (isinstance(pr, dict) and pr.get("shape") in ("circle", "rect")),
            f"parca {pid}: sweep_paths[{k}].profile")


def iliski_denetle(m: dict, pids: set[str]) -> None:
    mid = m.get("id", "?")
    bak(set(m) == ILISKI, f"iliski {mid}: anahtarlar {sorted(set(m) ^ ILISKI)} fazla/eksik")
    bak(m.get("type") in TURLER, f"iliski {mid}: bilinmeyen type '{m.get('type')}'")
    bak(isinstance(m.get("swtype"), int), f"iliski {mid}: swtype tamsayi olmali")
    bak(isinstance(m.get("suppressed"), bool), f"iliski {mid}: suppressed")
    bak(m.get("alignment") in HIZALAMA, f"iliski {mid}: alignment '{m.get('alignment')}'")
    for k in ("value", "min", "max", "ratio"):
        bak(m.get(k) is None or sayi(m[k]), f"iliski {mid}: {k}")
    for e in m.get("entities") or []:
        bak(set(e) == VARLIK, f"iliski {mid}: varlik anahtarlari {sorted(set(e) ^ VARLIK)}")
        bak(e.get("part") is None or e["part"] in pids, f"iliski {mid}: bilinmeyen parca '{e.get('part')}'")
        bak(e.get("kind") in CINSLER, f"iliski {mid}: kind '{e.get('kind')}'")
        bak(sayilar(e.get("point"), 3), f"iliski {mid}: point")
        d = e.get("dir")
        bak(d is None or (sayilar(d, 3) and abs(math.hypot(*d) - 1) < 1e-6), f"iliski {mid}: dir birim degil")
        for k in ("radius", "radius2"):
            bak(e.get(k) is None or (sayi(e[k]) and e[k] > 0), f"iliski {mid}: {k}")


def ornek_denetle(js: dict) -> None:
    """PaketDeneme'nin yazdigi ornege ozgu degerler."""
    p = {q["id"]: q for q in js["parts"]}
    bak(js["source"]["assembly"] == "Deneme Mekanizması.SLDASM", "ornek: Turkce montaj adi bozuk")
    bak(p["c3"]["mesh"] == p["c4"]["mesh"], "ornek: ayni parca+yapilandirma tek STL paylasmali")
    bak(p["c1"]["fixed"] is True and p["c1"]["group"] is None, "ornek: govde sabit")
    bak(p["c4"]["hidden"] is True, "ornek: c4 gizli")
    bak(p["c5"]["group"] == p["c6"]["group"] == "g1", "ornek: rijit alt montaj grubu")
    bak(p["c6"]["hints"]["name_says_spring"] is True, "ornek: name_says_spring")
    bak(p["c5"]["hints"]["sheet_thickness"] == 0.0015, "ornek: sheet_thickness")
    bak(p["c5"]["hints"]["sweep_paths"][0]["profile"] == {"shape": "rect", "width": 0.004, "height": 0.0015},
        f"ornek: dikdortgen profil {p['c5']['hints']['sweep_paths'][0]['profile']}")
    bak(p["c5"]["hints"]["sweep_paths"][0]["points"] == [[-0.015, 0, 0], [0.015, 0, 0]], "ornek: dogru yol 2 nokta")
    hx = p["c6"]["hints"]["helix"]
    bak(hx == {"diameter": 0.008, "pitch": 0.003, "turns": 10, "axis_point": [0, 0, 0], "axis_dir": [0, 1, 0]},
        f"ornek: helix {hx}")
    yol = p["c6"]["hints"]["sweep_paths"][0]
    bak(yol["profile"] == {"shape": "circle", "diameter": 0.001}, f"ornek: profil {yol['profile']}")
    aralik = max(math.dist(a, b) for a, b in zip(yol["points"], yol["points"][1:]))
    bak(aralik <= 0.0002, f"ornek: yol araligi {aralik} > 0.2 mm")
    t = p["c2"]["transform"]
    bak(abs(t[0] - math.cos(0.3)) < 1e-12 and abs(t[4] - math.sin(0.3)) < 1e-12 and t[7] == 0.02,
        "ornek: c2 transform satir oncelikli / sutun vektoru degil")
    bak(p["c1"]["material"] == {"name": "AISI 1020", "density": 7900, "E": 2e11, "nu": 0.29}, "ornek: material")
    bak(p["c2"]["material"] is None and p["c2"]["mass"] is None and p["c2"]["inertia"] is None,
        "ornek: bilinmeyenler null olmali")
    bak(p["c3"]["color"] == [0.9, 0.7, 0.1], "ornek: renk")
    m = {q["id"]: q for q in js["mates"]}
    bak(m["m2"]["entities"][0]["part"] is None, "ornek: zemin varligi part=null")
    bak((m["m2"]["value"], m["m2"]["min"], m["m2"]["max"]) == (0.3, -0.5, 1.2), "ornek: aci degerleri")
    bak(m["m3"]["suppressed"] is True and m["m3"]["ratio"] == -2.5, "ornek: disli")
    bak(m["m3"]["entities"][1]["dir"] is None, "ornek: yonsuz varlik dir=null")
    bak(m["m4"]["alignment"] is None and m["m4"]["entities"][0]["radius2"] == 0.001, "ornek: koni radius2")
    bak(js["warnings"] == ['Deneme uyarısı: "tırnak" ve ters\\bölü'], f"ornek: warnings {js['warnings']}")


def uygulama_ile_ac(yol: Path) -> None:
    kok = Path(__file__).resolve().parents[2] / "uygulama"
    if not (kok / "swanaliz" / "paket.py").exists():
        print("  uygulama      : uygulama/swanaliz/paket.py yok, atlandi")
        return
    try:
        import numpy  # noqa: F401
    except ImportError:
        print("  uygulama      : numpy yok, atlandi")
        return
    sys.path.insert(0, str(kok))
    try:
        from swanaliz import paket  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        print(f"  uygulama      : swanaliz.paket yuklenemedi ({exc}), atlandi")
        return
    try:
        model = paket.load(yol)
    except Exception as exc:  # noqa: BLE001
        bak(False, f"uygulama paket.load hatasi: {exc}")
        return
    for p in model.parts:
        try:
            V, F = paket.part_mesh(model, p)
            bak(len(F) > 0, f"uygulama: {p.id} agi bos")
        except Exception as exc:  # noqa: BLE001
            bak(False, f"uygulama: {p.id} agi okunamadi: {exc}")
    print(f"  uygulama      : paket.load TAMAM ({len(model.parts)} parca, {len(model.mates)} iliski,"
          f" okuyucu uyarisi {len(model.warnings)})")
    for w in model.warnings:
        print(f"                  - {w}")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    yol = Path(argv[0])
    ornek = "--ornek" in argv[1:]
    with zipfile.ZipFile(yol) as z:
        adlar = {n for n in z.namelist() if not n.endswith("/")}
        bak("model.json" in adlar, "model.json zip kokunde yok")
        ham = z.read("model.json")
        bak(not ham.startswith(b"\xef\xbb\xbf"), "model.json BOM ile basliyor (BOM'suz olmali)")
        try:
            js = json.loads(ham.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(f"  HATA: model.json gecerli UTF-8 JSON degil: {exc}")
            return 1
        ucgen = 0
        for n in sorted(adlar):
            if n.lower().endswith(".stl"):
                bak(n.startswith("meshes/"), f"{n}: meshes/ altinda degil")
                ucgen += stl_denetle(n, z.read(n))
    bak(set(js) == UST, f"ust anahtarlar {sorted(set(js) ^ UST)} fazla/eksik")
    bak(js.get("format") == "swanaliz" and js.get("version") == 1, "format/version")
    bak(isinstance(js.get("source"), dict) and set(js["source"]) == KAYNAK, "source anahtarlari")
    bak(js.get("units") == "SI" and js.get("up") == [0, 1, 0], "units/up")
    bak(all(isinstance(w, str) for w in js.get("warnings") or []), "warnings metin listesi olmali")
    pids = {p.get("id") for p in js.get("parts") or []}
    bak(len(pids) == len(js.get("parts") or []), "parca kimlikleri benzersiz degil")
    for p in js.get("parts") or []:
        parca_denetle(p, adlar)
    mids = [m.get("id") for m in js.get("mates") or []]
    bak(len(set(mids)) == len(mids), "iliski kimlikleri benzersiz degil")
    for m in js.get("mates") or []:
        iliski_denetle(m, pids)
    if ornek:
        ornek_denetle(js)
    print(f"  bicim         : {len(js.get('parts') or [])} parca, {len(js.get('mates') or [])} iliski,"
          f" {len([n for n in adlar if n.endswith('.stl')])} STL ({ucgen} ucgen),"
          f" {len(js.get('warnings') or [])} uyari")
    uygulama_ile_ac(yol)
    for h in hatalar:
        print("  HATA: " + h)
    print("  PAKET         : " + ("TAMAM" if not hatalar else f"{len(hatalar)} HATA"))
    return 0 if not hatalar else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
