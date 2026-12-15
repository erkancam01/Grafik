"""Elle çekme zorlama testi: bir paketteki her hareketli parçayı farklı biçimlerde çeker.

Kullanım:
    python -m swanaliz.zorla PAKET.swanaliz [--hassasiyet 0,44,100] [--sure 0.3] [--paralel 4]
    python -m swanaliz.zorla ornek            (yerleşik örnek mekanizma)

Her parça için: sağa-sola sallama (x ve z), uzağa çapraz çekme ve el titremesi.
Sonuçta her durum için kurtarma (geri dönüş) sayısı, durma ve en büyük hız yazılır.
Kurtarma 0 ve durma yoksa o çekiş sağlamdır. Çıkış kodu: herhangi bir durum
durduysa 1, değilse 0.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

DESENLER = ("salla-x", "salla-z", "uzak-xy", "titre")


def _roller(model):
    from . import paket, yay
    roller, prm = {}, {}
    for p in model.parts:
        V, F = paket.part_mesh(model, p)
        r, _, sp = yay.auto_role(p, V, F)
        roller[p.id] = r
        if sp:
            sp = dict(sp)
            sp.pop("attach", None)
            prm[p.id] = sp
    return roller, prm


def _model(kaynak):
    from . import ornek, paket
    return ornek.build_demo() if kaynak == "ornek" else paket.load(kaynak)


def _yon(desen):
    return {"x": np.array([1.0, 0, 0]), "z": np.array([0, 0, 1.0]),
            "xy": np.array([0.7, 0.7, 0])}.get(desen.split("-")[1] if "-" in desen else "x")


def tek_durum(kaynak: str, hassasiyet: int, pid: str, desen: str, sure: float) -> dict:
    """Bir parçayı bir desenle çeker; sonuç sözlüğü döner."""
    os.cpu_count = lambda: 1  # paralel süreçler iş parçacığı için kavga etmesin
    from . import fizik, paket
    t_duvar = time.perf_counter()
    sonuc = {"parca": pid, "hassasiyet": hassasiyet, "desen": desen}
    try:
        m = _model(kaynak)
        roller, prm = _roller(m)
        if roller.get(pid) in ("fixed", "ignore"):
            sonuc["atlandi"] = "sabit/yok sayılan"
            return sonuc
        parca = next(p for p in m.parts if p.id == pid)
        sonuc["ad"] = parca.name
        w = fizik.Dunya(m, roller, prm, hassasiyet=hassasiyet)
        sayac = {"kurtar": 0}
        asil = w._kurtar

        def kurtar():
            sayac["kurtar"] += 1
            return asil()

        w._kurtar = kurtar
        w.ilerle(0.02, 60)
        V, _ = paket.part_mesh_world(m, parca)
        if len(V) == 0:
            sonuc["atlandi"] = "ağ yok"
            return sonuc
        nokta = V[np.argmax(np.linalg.norm(V - V.mean(0), axis=1))].copy()
        if not w.surukle_basla(pid, nokta.tolist()):
            sonuc["atlandi"] = "tutulamadı"
            return sonuc
        rng = np.random.default_rng(1)
        u, L, t0, vmax = _yon(desen), w.L, w.zaman, 0.0
        while w.zaman - t0 < sure and not w.durdu:
            t = w.zaman - t0
            if desen.startswith("salla"):
                hedef = nokta + 0.4 * L * math.sin(2 * math.pi * 15 * t) * u
            elif desen.startswith("uzak"):
                hedef = nokta + (2 * L if t < sure / 2 else -2 * L) * u
            else:
                hedef = nokta + 0.1 * L * rng.standard_normal(3)
            w.surukle_tasi(hedef.tolist())
            w.ilerle(0.0005, 5.0)
            for b in w.hareketli:
                v = b.GetPosDt()
                vmax = max(vmax, abs(v.x), abs(v.y), abs(v.z))
        w.surukle_bitir()
        t1 = w.zaman
        while w.zaman - t1 < 0.05 and not w.durdu:
            w.ilerle(0.005, 5.0)
        sonuc.update(kurtar=sayac["kurtar"], durdu=bool(w.durdu), vmax=round(vmax, 3),
                     dt_oran=round(w.dt / w.A.dt, 3))
    except Exception as exc:  # noqa: BLE001
        sonuc["hata"] = f"{type(exc).__name__}: {exc}"
    sonuc["sure_s"] = round(time.perf_counter() - t_duvar, 1)
    return sonuc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m swanaliz.zorla", description=__doc__.split("\n")[0])
    ap.add_argument("kaynak", help=".swanaliz paketi ya da 'ornek'")
    ap.add_argument("--hassasiyet", default="0,44,100")
    ap.add_argument("--sure", type=float, default=0.3, help="her çekişin benzetim süresi (s)")
    ap.add_argument("--desen", default=",".join(DESENLER))
    ap.add_argument("--paralel", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--json", action="store_true", help="her sonucu JSON satırı olarak yaz")
    a = ap.parse_args(argv)
    m = _model(a.kaynak)
    roller, _ = _roller(m)
    parcalar = [p.id for p in m.parts if roller.get(p.id) not in ("fixed", "ignore")]
    hlar = [int(x) for x in a.hassasiyet.split(",") if x.strip()]
    desenler = [d for d in a.desen.split(",") if d.strip()]
    isler = [(a.kaynak, h, pid, d, a.sure if h < 100 else min(a.sure, 0.1))
             for h in hlar for pid in parcalar for d in desenler]
    print(f"{len(parcalar)} parça × {len(hlar)} hassasiyet × {len(desenler)} desen = {len(isler)} durum",
          flush=True)
    kotu = 0
    with ProcessPoolExecutor(max_workers=a.paralel) as ex:
        for r in ex.map(tek_durum, *zip(*isler)):
            if a.json:
                print(json.dumps(r, ensure_ascii=False), flush=True)
                continue
            if r.get("atlandi"):
                continue
            durum = "HATA " + r["hata"] if r.get("hata") else (
                "DURDU" if r.get("durdu") else ("sağlam" if r.get("kurtar") == 0 else f"{r['kurtar']} geri dönüş"))
            kotu += bool(r.get("hata") or r.get("durdu"))
            print(f"h={r['hassasiyet']:3d}  {r.get('ad', r['parca'])[:22]:22s} {r['desen']:8s} {durum:16s}"
                  f" vmax={r.get('vmax', 0):6.2f} m/s  ({r['sure_s']} s)", flush=True)
    return 1 if kotu else 0


if __name__ == "__main__":
    sys.exit(main())
