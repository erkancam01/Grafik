"""fizik.py (Chrono çekirdeği) için davranış testleri.

Yavaş testlerdir (her biri birkaç ile birkaç on saniye): gerçek Chrono
benzetimi koşar. pychrono yoksa tümü atlanır.
"""
import math

import numpy as np
import pytest

import swanaliz  # noqa: F401  (önce: kullanılmayan pychrono modüllerini kapatır, uygulamadaki gibi)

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


def test_hafif_govde_kutle_tabani(demo):
    """Birkaç gramlık parçalar en küçük kütleye çekilir; gerçek kütle saklanır."""
    m, roller, prm = demo
    w = fizik.Dunya(m, roller, prm, hassasiyet=0)
    m_min = w._govde_min_kutle()
    hafif = [g for k, g in w.govdeler.items() if k is not None and g.gercek_kutle < m_min]
    assert hafif, "örnekte hafif parça yok mu?"
    for g in hafif:
        assert g.kutle == pytest.approx(m_min)
        assert g.denge and g.denge[0][2] == pytest.approx(m_min - g.gercek_kutle)


@pytest.mark.parametrize("ad, yon", [("Küçük dişli", (1, 0, 0)), ("Mandal yayı", (0, 0, 1))])
def test_elle_cekme_kaba_hassasiyette_patlamaz(demo, ad, yon):
    """Kullanıcı hatası: motor kapalıyken parçayı kaba ayarda sağa sola çekmek modeli patlatıyordu.

    Küçük dişli: eski el ~380 N uyguluyordu. Mandal yayı (ince serbest tel): tel
    kütle katsayısı 4 iken bu çekişte geri dönüş oluyordu (bkz. YAY_KUTLE_KATSAYI).
    """
    m, roller, prm = demo
    w = fizik.Dunya(m, roller, prm, hassasiyet=0)
    buyuk, pid = _pid(m, "Büyük dişli"), _pid(m, ad)
    d = w.surucu_ekle({"kind": "motor", "part": buyuk, "mode": "speed", "value": 30.0})
    w.ilerle(0.02, 60)
    w.surucu_guncelle(d["id"], enabled=False)
    kurtarma = []
    asil = w._kurtar
    w._kurtar = lambda: (kurtarma.append(w.zaman), asil())[1]
    V, _ = paket.part_mesh_world(m, next(p for p in m.parts if p.id == pid))
    nokta = V[np.argmax(np.linalg.norm(V - V.mean(0), axis=1))]
    assert w.surukle_basla(pid, nokta.tolist())
    assert w.surukle["F"] < 100.0                 # eskiden ~380 N
    u = np.asarray(yon, float)
    t0 = w.zaman
    while w.zaman - t0 < 0.15:
        t = w.zaman - t0
        w.surukle_tasi((nokta + 0.4 * w.L * math.sin(2 * math.pi * 15 * t) * u).tolist())
        w.ilerle(0.0005, 5.0)
    w.surukle_bitir()
    w.ilerle(0.02, 60)
    assert not w.durdu
    assert kurtarma == [], kurtarma
    assert w.cozucu == "lu"


def test_mafsalli_parca_diger_sabit_parcalara_carpar(demo):
    """Kullanıcı hatası: Taban'a mafsallı Kol, Dayama'nın içinden geçiyordu.

    Sabit parçaların hepsi tek gövdeydi; mafsal teması Kol ile bütün sabit
    parçalar arasında kapatılıyordu. Artık yalnız mafsalın bağladığı Taban ile.
    """
    m, roller, prm = demo
    w = fizik.Dunya(m, roller, prm, hassasiyet=0)
    kol, dayama, taban = _pid(m, "Kol"), _pid(m, "Dayama"), _pid(m, "Taban")
    zemin = w.govdeler[None]
    e_kol = w.govdeler[w.body_of[kol]].etiket
    e_day, e_tab = zemin.parca_etiket[dayama], zemin.parca_etiket[taban]
    assert (min(e_kol, e_tab), max(e_kol, e_tab)) in w.dislama
    assert (min(e_kol, e_day), max(e_kol, e_day)) not in w.dislama

    # Kol'u Dayama'ya doğru bastır: alt kenarı Dayama'ya girmemeli
    Vd, _ = paket.part_mesh_world(m, next(p for p in m.parts if p.id == dayama))
    lo, hi = Vd.min(0), Vd.max(0)
    Vk, _ = paket.part_mesh_world(m, next(p for p in m.parts if p.id == kol))
    kb = w.govdeler[w.body_of[kol]].body
    # alt kenar boyunca noktalar (ornek.py: kol y 1..3,5 mm, alt kenar z = 11,5 mm)
    kenar = [w._yerel_nokta(kb, np.array([x, 2.25, 11.5]) * 1e-3) for x in np.arange(6.0, 26.0, 0.25)]
    uc = Vk[np.argmin(Vk[:, 0])]
    hedef = (lo + hi) / 2
    hedef[1] = uc[1]
    w.ilerle(0.02, 60)
    assert w.surukle_basla(kol, uc.tolist())
    en = 0.0
    t0 = w.zaman
    while w.zaman - t0 < 0.15:
        w.surukle_tasi(hedef.tolist())
        w.ilerle(0.005, 5.0)
        V = np.array([w._dunya_nokta(kb, y) for y in kenar])
        ic = np.all((V > lo) & (V < hi), axis=1)
        if ic.any():
            en = max(en, float(np.minimum(V[ic] - lo, hi - V[ic]).min(1).max()))
    assert not w.durdu
    assert en < 0.3e-3, f"Kol Dayama'ya {en * 1000:.2f} mm girdi"


def test_dayamaya_bastirip_birakinca_kol_firlamaz(demo):
    """Kullanıcı hatası: Kol Dayama'ya bastırılıp bırakılınca çok sekiyor, yay tırnaktan çıkıyordu.

    El kuvveti bir anda kalkınca temas ezilmesi boşalıp Kol'u fırlatıyordu
    (ölçüldü: 145°). Artık el yavaşça bırakır (SURUKLE_BIRAKMA).
    """
    m, roller, prm = demo
    w = fizik.Dunya(m, roller, prm, hassasiyet=0)
    kol = _pid(m, "Kol")
    kb = w.govdeler[w.body_of[kol]].body
    # ornek.py: kol pimi (28, 14) mm, uç (5,5, 14) mm; Dayama ucun altında (-z)
    pim = np.array([28.0, 0.0, 14.0]) * 1e-3
    uc0 = np.array([5.5, 2.0, 14.0]) * 1e-3
    uc_yerel = w._yerel_nokta(kb, uc0)

    def aci():
        p = w._dunya_nokta(kb, uc_yerel)
        return math.degrees(math.atan2(-(p[2] - pim[2]), -(p[0] - pim[0])))

    w.ilerle(0.05, 60)
    a0 = aci()
    assert w.surukle_basla(kol, uc0.tolist())
    t0 = w.zaman
    while w.zaman - t0 < 0.15:
        w.surukle_tasi((uc0 + [0, 0, -6e-3]).tolist())
        w.ilerle(0.005, 5.0)
    w.surukle_bitir()
    en = 0.0
    t1 = w.zaman
    while w.zaman - t1 < 0.3:
        w.ilerle(0.005, 5.0)
        en = max(en, abs(aci() - a0))
    assert w.surukle is None                      # el kalktı
    assert not w.durdu
    assert en < 10.0, f"Kol {en:.1f}° savruldu"
