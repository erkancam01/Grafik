"""fizik.py (Chrono çekirdeği) için davranış testleri.

Yavaş testlerdir (her biri birkaç ile birkaç on saniye): gerçek Chrono
benzetimi koşar. pychrono yoksa tümü atlanır.
"""
import math

import numpy as np
import pytest

ch = pytest.importorskip("pychrono")

from swanaliz import fizik, ornek, paket, yay  # noqa: E402


def _roller(m):
    roller, prm = {}, {}
    for p in m.parts:
        V, F = paket.part_mesh(m, p)
        r, _, sp = yay.auto_role(p, V, F)
        roller[p.id] = r
        if sp:
            sp = dict(sp)
            sp.pop("attach", None)
            prm[p.id] = sp
    return roller, prm


def _pid(m, ad):
    return next(p.id for p in m.parts if p.name.startswith(ad))


@pytest.fixture(scope="module")
def basit():
    m = ornek.build_simple()
    roller, prm = _roller(m)
    return m, roller, prm


@pytest.fixture(scope="module")
def demo():
    m = ornek.build_demo()
    roller, prm = _roller(m)
    return m, roller, prm


def test_basma_yayi_sertligi_ve_kuvvet(basit):
    """10 N altında sürgü teorik k ile beklenen kadar çökmeli; okunan yay kuvveti 10 N olmalı."""
    m, roller, prm = basit
    yid, sid = _pid(m, "Basma yayı"), _pid(m, "Sürgü")
    assert roller[yid] == "coil_spring"
    k = prm[yid]["k"]
    w = fizik.Dunya(m, roller, prm, hassasiyet=50, yercekimi=False)
    assert w.yaylar[yid].uc_baglanti["start"] and w.yaylar[yid].uc_baglanti["end"]
    x0 = w.kare()["bodies"][sid][0]
    w.surucu_ekle({"kind": "force", "part": sid, "point": [0.035, 0.006, 0.0], "dir": [-1, 0, 0], "value": 10.0})
    w.ilerle(1.2, 600)
    assert not w.durdu
    kare = w.kare()
    cokme = x0 - kare["bodies"][sid][0]
    beklenen = 10.0 / k
    assert cokme == pytest.approx(beklenen, rel=0.08), (cokme, beklenen)
    assert kare["springs"][yid]["force"] == pytest.approx(10.0, rel=0.05)
    # iç çap çizimi makul (tel 1,2 mm, ortalama çap 10 mm -> iç çap ~8,8 mm)
    assert 0.0083 < kare["springs"][yid]["inner_d"] < 0.0093


def test_surukle_surguyu_tasir(basit):
    m, roller, prm = basit
    sid = _pid(m, "Sürgü")
    w = fizik.Dunya(m, roller, prm, hassasiyet=20, yercekimi=False)
    p0 = np.array(w.kare()["bodies"][sid][:3])
    nokta = p0 + [0.0, 0.003, 0.0]
    assert w.surukle_basla(sid, nokta.tolist())
    w.surukle_tasi((nokta + [0.004, 0.0, 0.0]).tolist())
    w.ilerle(0.4, 300)
    w.surukle_bitir()
    p1 = np.array(w.kare()["bodies"][sid][:3])
    assert p1[0] - p0[0] > 0.002          # sürgü fareyle +x yönüne gitti
    assert abs(p1[2] - p0[2]) < 2e-4      # kızaktan çıkmadı


def test_kararsizlik_korumasi(basit):
    """Patlamada son sağlam ana dönülür: önce LU -> QR, yine olursa adım küçülür; sonra sağlıklı sürer."""
    m, roller, prm = basit
    sid = _pid(m, "Sürgü")
    w = fizik.Dunya(m, roller, prm, hassasiyet=20, yercekimi=False)
    w.ilerle(0.06, 60)
    dt0 = w.dt
    b = w.govdeler[w.body_of[sid]].body

    def patlat():
        b.SetPosDt(ch.ChVector3d(1e6, 0, 0))
        b.SetAngVelLocal(ch.ChVector3d(1e6, 1e6, 0))
        w.ilerle(0.02, 60)

    patlat()
    assert w.cozucu == "qr"              # ilk kurtarma: dayanıklı çözücüye geçiş
    patlat()
    olaylar = w.olaylari_al()
    assert any(t == "warn" for t, _ in olaylar), olaylar
    assert w.dt < dt0                    # ikinci kurtarma: adım yarıya
    w.ilerle(0.05, 120)                  # geri dönülen an gerçekten sağlam olmalı
    assert not w.durdu and w._saglikli()
    p = b.GetPos()
    assert all(math.isfinite(v) for v in (p.x, p.y, p.z))


def test_ornek_mekanizma_kurulum(demo):
    m, roller, prm = demo
    w = fizik.Dunya(m, roller, prm, hassasiyet=50)
    oz = w.ozet()
    turler = sorted(j["kind"] for j in oz["joints"])
    assert turler.count("revolute") >= 2 and "prismatic" in turler
    yid, sid, tid = _pid(m, "Basma yayı"), _pid(m, "Sürgü"), _pid(m, "Taban")
    assert oz["springs"][yid]["attach"] == {"start": sid, "end": tid}
    assert w.aile_sayisi >= 1
    # kapalı uçlu yayda ölü sarımlar kaynaklı
    assert w.yaylar[yid].olu_kaynakli.get("start", 1) > 1


def test_ornek_motor_disli_orani(demo):
    """Büyük dişli 30 dev/dk dönerken küçük dişli temasla 30/20 oranında karşı yöne dönmeli."""
    m, roller, prm = demo
    w = fizik.Dunya(m, roller, prm, hassasiyet=30)
    buyuk, kucuk = _pid(m, "Büyük dişli"), _pid(m, "Küçük dişli")
    w.surucu_ekle({"kind": "motor", "part": buyuk, "mode": "speed", "value": 30.0})
    w.ilerle(0.4, 600)
    assert not w.durdu, w.olaylari_al()
    wb = w.govdeler[w.body_of[buyuk]].body.GetAngVelParent().y
    wk = w.govdeler[w.body_of[kucuk]].body.GetAngVelParent().y
    assert wb == pytest.approx(math.pi, rel=0.02)
    assert wk / wb == pytest.approx(-1.5, rel=0.08)
