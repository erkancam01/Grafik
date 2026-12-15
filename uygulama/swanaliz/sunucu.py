"""Yerel sunucu: arayüz (web) + WebSocket + fizik iş parçacığı.

Fizik (Chrono) tek bir iş parçacığında koşar; WebSocket iletileri ona komut
kuyruğuyla gider. Kareler en son kare ilkesiyle yollanır: istemci yavaşsa
eski kare atlanır, sıralı iletiler (model, durum, bildirim) hiç atlanmaz.
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import math
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
from aiohttp import WSMsgType, web

from . import paket, yay

SURUM = "1.0.0"
WEB = Path(__file__).resolve().parent.parent / "web"
FPS = 30
YAY_ROLLERI = ("coil_spring", "wire_spring", "leaf_spring")
ROLLER = ("rigid", "fixed", "coil_spring", "wire_spring", "leaf_spring", "ignore")

log = logging.getLogger("swanaliz")


def veri_klasoru() -> Path:
    taban = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share")
    p = Path(taban) / "SwAnaliz"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _json(msg: dict) -> str:
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":"), default=_json_ek)


def _json_ek(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating,)):
        v = float(o)
        return v if math.isfinite(v) else None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o).__name__)


def _temiz(o):
    """JSON'a NaN/inf girmesin."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _temiz(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_temiz(v) for v in o]
    if isinstance(o, np.ndarray):
        return _temiz(o.tolist())
    if isinstance(o, np.floating):
        return _temiz(float(o))
    return o


class Uygulama:
    """Tüm durum burada. Fizikle ilgili her şey `_is` iş parçacığında koşar."""

    def __init__(self, dosya_secici=None):
        self.dosya_secici = dosya_secici          # pywebview varsa masaüstü dosya penceresi
        self.loop: asyncio.AbstractEventLoop | None = None
        self.istemciler: set[web.WebSocketResponse] = set()
        self._sirali: collections.deque[str] = collections.deque()
        self._son_kare: str | None = None
        self._olay: asyncio.Event | None = None
        self._komutlar: queue.Queue = queue.Queue()
        self._dur = threading.Event()
        # durum (yalnız iş parçacığı yazar)
        self.model = None
        self.dosya: str | None = None
        self.roller: dict[str, str] = {}
        self.oto: dict[str, tuple[str, str]] = {}
        self.yay_param: dict[str, dict] = {}
        self.suruculer: list[dict] = []
        self.ayar = {"precision": 50, "gravity": True}
        self.dunya = None
        self.onbellek: dict = {}
        self.durum = "idle"
        self.durum_mesaj = ""
        self.son_model: str | None = None
        self.son_kare_json: str | None = None
        self._rtf = 0.0
        self._ornek_mi = False
        self.is_parcacigi = threading.Thread(target=self._is, name="fizik", daemon=True)

    # ======================================================= iletişim

    def baslat(self, loop):
        self.loop = loop
        self._olay = asyncio.Event()
        self.is_parcacigi.start()

    def durdur(self):
        self._dur.set()
        self._komutlar.put(None)

    def _koy(self, metin: str, kare: bool):
        if kare:
            self._son_kare = metin
        else:
            if metin.startswith('{"t":"model"'):
                self._son_kare = None
            self._sirali.append(metin)
        self._olay.set()

    def yolla(self, msg: dict, kare: bool = False):
        """İş parçacığından güvenle ileti yollar."""
        metin = _json(_temiz(msg))
        if msg.get("t") == "model":
            self.son_model = metin
        elif msg.get("t") == "frame":
            self.son_kare_json = metin
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self._koy, metin, kare)

    async def gonderici(self):
        while True:
            await self._olay.wait()
            self._olay.clear()
            while self._sirali:
                await self._herkese(self._sirali.popleft())
            if self._son_kare is not None:
                k, self._son_kare = self._son_kare, None
                await self._herkese(k)

    async def _herkese(self, metin: str):
        for ws in list(self.istemciler):
            try:
                await ws.send_str(metin)
            except Exception:
                self.istemciler.discard(ws)

    def durum_yolla(self, state, message="", progress=0.0):
        self.durum = state
        self.durum_mesaj = message
        self.yolla({"t": "status", "state": state, "message": message, "progress": float(progress)})

    def bildir(self, text, level="info"):
        self.yolla({"t": "toast", "level": level, "text": text})

    def komut(self, fn, *a, **kw):
        self._komutlar.put((fn, a, kw))

    # ======================================================= iş parçacığı

    def _is(self):
        son = time.perf_counter()
        son_kare = 0.0
        while not self._dur.is_set():
            calisiyor = self.durum == "running" and self.dunya is not None
            try:
                k = self._komutlar.get(timeout=0.0 if calisiyor else 0.05)
            except queue.Empty:
                k = None
            if k is None and self._dur.is_set():
                break
            if k is not None:
                fn, a, kw = k
                try:
                    fn(*a, **kw)
                except Exception as e:  # komut hatası uygulamayı düşürmesin
                    log.exception("komut hatası")
                    self.bildir(f"Hata: {e}", "error")
                    if self.durum == "building":
                        self.durum_yolla("error", f"Kurulum başarısız: {e}")
                son = time.perf_counter()
                continue
            if not calisiyor:
                son = time.perf_counter()
                continue
            simdi = time.perf_counter()
            gecen = min(simdi - son, 0.1)
            son = simdi
            try:
                ilerlenen = self.dunya.ilerle(gecen, duvar_butce=1.0 / FPS)
            except Exception as e:
                log.exception("adım hatası")
                self.bildir(f"Fizik hatası: {e}", "error")
                self.durum_yolla("paused", "Duraklatıldı")
                continue
            if gecen > 0:
                anlik = ilerlenen / max(time.perf_counter() - simdi + 1e-9, gecen)
                self._rtf = 0.8 * self._rtf + 0.2 * min(anlik, 1.0) if self._rtf else min(anlik, 1.0)
            self._olaylari_isle()
            if simdi - son_kare >= 1.0 / FPS * 0.9:
                son_kare = simdi
                self._kare_yolla()
            # gerçek zamandan hızlıysa bekle
            kalan = 1.0 / FPS - (time.perf_counter() - simdi)
            if kalan > 0 and ilerlenen >= gecen * 0.999:
                time.sleep(min(kalan, 1.0 / FPS))

    def _olaylari_isle(self):
        if self.dunya is None:
            return
        for seviye, metin in self.dunya.olaylari_al():
            self.bildir(metin, seviye)
        if self.dunya.durdu and self.durum == "running":
            self.durum_yolla("paused", "Duraklatıldı")

    def _kare_yolla(self):
        if self.dunya is None:
            return
        k = self.dunya.kare()
        k["rtf"] = round(self._rtf, 3)
        self.yolla(k, kare=True)

    # ======================================================= model açma

    def ac(self, yol: str, ornek=False):
        self.durum_yolla("building", "Paket okunuyor…", 0.02)
        self.dunya = None
        model = paket.load(yol)
        self.model = model
        self.dosya = None if ornek else str(yol)
        self._ornek_mi = ornek
        self.onbellek = {}
        self.suruculer = []
        self.roller, self.oto, self.yay_param = {}, {}, {}
        n = max(len(model.parts), 1)
        for i, p in enumerate(model.parts):
            self.durum_yolla("building", f"Parçalar tanınıyor… ({i + 1}/{n})", 0.05 + 0.25 * i / n)
            if p.hidden:
                rol, neden, prm = "ignore", "Montajda gizli", None
            else:
                try:
                    V, F = paket.part_mesh(model, p)
                    rol, neden, prm = yay.auto_role(p, V, F)
                except Exception as e:
                    log.exception("auto_role")
                    rol, neden, prm = ("fixed" if p.fixed else "rigid"), f"Tanınamadı ({e})", None
            if rol not in ROLLER:
                rol = "rigid"
            self.roller[p.id] = rol
            self.oto[p.id] = (rol, neden)
            if prm:
                prm = dict(prm)
                prm.pop("attach", None)      # otomatik uç bağlantısı fizikte bulunur
                self.yay_param[p.id] = prm
        self.yolla({"t": "hello", "version": 1, "app": "SW Analiz", "file": self.dosya})
        for w in getattr(model, "warnings", []) or []:
            self.bildir(w, "warn")
        self._kur()
        if ornek:
            self._ornek_surucu()

    def _ornek_surucu(self):
        """Örnek modelde büyük dişliye hazır bir motor koy."""
        if self.dunya is None:
            return
        hedef = next((p for p in self.model.parts if "büyük" in p.name.lower() or "buyuk" in p.name.lower()), None)
        if hedef is None:
            return
        j = next((J for J, _ in self.dunya.mafsallar.values()
                  if J.kind == "revolute" and hedef.id in (self.dunya.anahtar_parca.get(J.a),
                                                          self.dunya.anahtar_parca.get(J.b))), None)
        d = {"kind": "motor", "part": hedef.id, "joint": j.id if j else None, "mode": "speed",
             "value": 30.0, "enabled": True, "label": "Motor 1"}
        try:
            self.suruculer = [self.dunya.surucu_ekle(d)]
        except Exception as e:
            log.warning("örnek motor: %s", e)
            return
        self._model_yolla()

    def _kur(self, mesaj="Model kuruluyor…"):
        from .fizik import Dunya  # pychrono yüklemesi ağır: ilk kurulumda

        if self.model is None:
            return
        onceki = self.durum
        self.durum_yolla("building", mesaj, 0.3)

        def ilerleme(m, oran):
            self.durum_yolla("building", m, 0.3 + 0.7 * oran)

        eski_suruculer = list(self.suruculer)
        self.dunya = None
        d = Dunya(self.model, self.roller, self.yay_param, suruculer=[],
                  hassasiyet=self.ayar["precision"], yercekimi=self.ayar["gravity"],
                  onbellek=self.onbellek, ilerleme=ilerleme)
        self.roller.update(d.roller)  # kurulamayan yaylar rijite döner
        yeni = []
        for s in eski_suruculer:
            try:
                yeni.append(d.surucu_ekle(s))
            except Exception as e:
                self.bildir(f"{s.get('label', 'Sürücü')} kaldırıldı: {e}", "warn")
        self.suruculer = yeni
        self.dunya = d
        self._rtf = 0.0
        self._model_yolla()
        self._kare_yolla()
        log.info("model kuruldu: %.2f s, %d gövde, %d yay, aile=%d, geri çağrı çifti=%d",
                 d.kurulum_suresi, len(d.govdeler), len(d.yaylar), d.aile_sayisi, len(d._artan_dislama))
        self.durum_yolla("paused" if onceki in ("running", "paused") else "ready", "Hazır", 1.0)

    def _yay_param_doldur(self, pid, rol):
        """Bir parça yay rolüne alınınca yay parametrelerini hazırla."""
        prm = dict(self.yay_param.get(pid) or {})
        p = next(p for p in self.model.parts if p.id == pid)
        V, F = paket.part_mesh(self.model, p)
        if rol == "coil_spring" and not prm.get("mean_d"):
            fit = None
            try:
                fit = yay.fit_coil(np.asarray(V, float), np.asarray(F))
            except Exception:
                fit = None
            if fit:
                prm.update(wire_d=fit["wire_d"], mean_d=fit["mean_d"], turns=fit["turns"],
                           free_length=fit["free_length"], source="mesh_fit")
        if rol == "leaf_spring" and not prm.get("thickness"):
            try:
                st = yay.fit_strip(np.asarray(V, float), np.asarray(F))
            except Exception:
                st = None
            if st:
                prm.update(width=st.get("width"), thickness=st.get("thickness"), source="mesh_fit")
        if rol == "wire_spring" and not prm.get("wire_d"):
            try:
                h = yay.centerline_from_hints(p.hints or {})
            except Exception:
                h = None
            if h is not None:
                prm["wire_d"] = h.get("diameter") if isinstance(h, dict) else h[1]
                prm["source"] = "sw"
        prm.setdefault("material", "yay_celigi")
        self._yay_k(prm, rol)
        self.yay_param[pid] = prm

    @staticmethod
    def _yay_k(prm: dict, rol: str):
        mal = yay.MATERIALS.get(prm.get("material") or "yay_celigi", yay.MATERIALS["yay_celigi"])
        prm["E"], prm["G"], prm["density"] = mal["E"], mal["G"], mal["density"]
        try:
            if rol == "coil_spring" and prm.get("wire_d") and prm.get("mean_d") and prm.get("turns"):
                n = float(prm["turns"])
                n_aktif = float(prm.get("n_active") or (n - 2 if n > 4 else n))
                prm["k"] = yay.coil_rate(prm["G"], prm["wire_d"], prm["mean_d"], max(n_aktif, 0.5))
            elif rol == "wire_spring" and prm.get("wire_d") and prm.get("mean_d") and prm.get("turns"):
                prm["k"] = yay.torsion_rate(prm["E"], prm["wire_d"], prm["mean_d"], prm["turns"])
            elif rol == "leaf_spring" and prm.get("width") and prm.get("thickness") and prm.get("free_length"):
                prm["k"] = yay.leaf_rate(prm["E"], prm["width"], prm["thickness"], prm["free_length"])
        except Exception:
            pass

    def _model_yolla(self):
        m, d = self.model, self.dunya
        oz = d.ozet() if d is not None else {"joints": [], "skipped_mates": [], "warnings": [], "springs": {}}
        parts = []
        for p in m.parts:
            T = np.asarray(p.transform, float).reshape(4, 4)
            try:
                Vw, _ = d._ag(p.id) if d is not None else (None, None)
                if Vw is None:
                    V, _ = paket.part_mesh(m, p)
                    Vw = np.asarray(V) @ T[:3, :3].T + T[:3, 3]
                bbox = [Vw.min(0).tolist(), Vw.max(0).tolist()] if len(Vw) else None
            except Exception:
                bbox = None
            rol = self.roller.get(p.id, "rigid")
            spring = None
            if rol in YAY_ROLLERI:
                spring = dict(self.yay_param.get(p.id) or {})
                ek = oz["springs"].get(p.id)
                if ek:
                    if ek.get("k") and not spring.get("k"):
                        spring["k"] = ek["k"]
                    spring["attach"] = ek.get("attach")
                    spring["segments"] = ek.get("segments")
            oto = self.oto.get(p.id, (rol, ""))
            parts.append({
                "id": p.id, "name": p.name, "file": p.file,
                "mesh_url": "/mesh/" + p.mesh,
                "transform": T.flatten().tolist(),
                "color": list(p.color) if p.color is not None else [0.75, 0.75, 0.78],
                "role": rol, "auto_role": oto[0], "role_reason": oto[1],
                "spring": spring, "bbox": bbox,
            })
        self.yolla({
            "t": "model", "name": m.name, "parts": parts,
            "up": [float(x) for x in np.asarray(getattr(m, "up", (0, 1, 0)), float).ravel()[:3]],
            "joints": oz["joints"],
            "skipped_mates": oz["skipped_mates"], "drivers": self.suruculer,
            "settings": dict(self.ayar), "warnings": oz["warnings"],
            "dof": oz.get("dof"), "file": self.dosya,
        })

    def _suruculeri_yolla(self):
        self.yolla({"t": "drivers", "drivers": [dict(x) for x in self.suruculer]})

    # ======================================================= istemci iletileri

    def isle(self, msg: dict):
        """WebSocket'ten gelen ileti (asyncio tarafında çağrılır)."""
        t = msg.get("t")
        if t == "open_dialog":
            threading.Thread(target=self._dosya_penceresi, daemon=True).start()
            return
        self.komut(self._isle, msg)

    def _dosya_penceresi(self):
        yol = None
        try:
            if self.dosya_secici is not None:
                yol = self.dosya_secici()
            else:
                yol = _tk_dosya_sec()
        except Exception as e:
            log.exception("dosya penceresi")
            self.bildir(f"Dosya penceresi açılamadı ({e}). Dosyayı pencereye sürükleyip bırakın.", "warn")
            return
        if yol:
            self.komut(self.ac, yol)

    def _isle(self, msg: dict):
        t = msg.get("t")
        if t == "open":
            self.ac(str(msg.get("path") or ""))
            return
        if t == "open_demo":
            from . import ornek
            yol = veri_klasoru() / "Ornek.swanaliz"
            ornek.make_demo(str(yol))
            self.ac(str(yol), ornek=True)
            return
        if self.model is None:
            self.bildir("Önce bir model açın.", "warn")
            return
        d = self.dunya
        if t == "set_role":
            pid, rol = msg.get("part"), msg.get("role")
            if rol not in ROLLER or not any(p.id == pid for p in self.model.parts):
                self.bildir("Geçersiz rol isteği.", "error")
                return
            self.roller[pid] = rol
            if rol in YAY_ROLLERI:
                self._yay_param_doldur(pid, rol)
            self._kur("Rol değişti, model yeniden kuruluyor…")
        elif t == "set_spring":
            pid = msg.get("part")
            if self.roller.get(pid) not in YAY_ROLLERI:
                self.bildir("Bu parça yay değil.", "error")
                return
            prm = dict(self.yay_param.get(pid) or {})
            for k, v in (msg.get("params") or {}).items():
                if k in ("wire_d", "mean_d", "turns", "free_length", "width", "thickness", "n_active"):
                    if v is not None and float(v) > 0:
                        prm[k] = float(v)
                elif k == "material" and v in yay.MATERIALS:
                    prm[k] = v
                elif k == "attach" and isinstance(v, dict):
                    prm["attach"] = {u: v.get(u) for u in ("start", "end") if u in v}
                    prm["attach_elle"] = True
            prm["source"] = "user"
            self._yay_k(prm, self.roller[pid])
            self.yay_param[pid] = prm
            self._kur("Yay değişti, model yeniden kuruluyor…")
        elif t == "precision":
            self.ayar["precision"] = int(max(0, min(100, round(float(msg.get("value", 50))))))
            self._kur(f"Hassasiyet {self.ayar['precision']}, model yeniden kuruluyor…")
        elif t == "gravity":
            self.ayar["gravity"] = bool(msg.get("on"))
            if d is not None:
                d.yercekimi_ayarla(self.ayar["gravity"])
            self.bildir("Yerçekimi açık." if self.ayar["gravity"] else "Yerçekimi kapalı.")
        elif t == "play":
            if d is not None and d.durdu:
                self.bildir("Model durduruldu; önce Başa sar.", "warn")
                return
            self.durum_yolla("running", "Çalışıyor")
        elif t == "pause":
            self.durum_yolla("paused", "Duraklatıldı")
            self._kare_yolla()
        elif t == "reset":
            calisiyordu = self.durum == "running"
            self._kur("Başa sarılıyor…")
            self.durum_yolla("paused" if calisiyordu else "ready", "Hazır", 1.0)
        elif t == "step":
            if d is None:
                return
            if self.durum == "running":
                self.durum_yolla("paused", "Duraklatıldı")
            d.ilerle(1.0 / FPS, duvar_butce=10.0)
            self._olaylari_isle()
            self._kare_yolla()
            if self.durum != "paused":
                self.durum_yolla("paused", "Duraklatıldı")
        elif t == "add_driver":
            if d is None:
                return
            dr = dict(msg.get("driver") or {})
            dr.pop("id", None)
            if dr.get("kind") == "motor" and not dr.get("joint"):
                dr["joint"] = self._motor_mafsali(dr.get("part"))
            n_ayni = sum(1 for x in self.suruculer if x.get("kind") == dr.get("kind")) + 1
            dr.setdefault("label", f"{'Motor' if dr.get('kind') == 'motor' else 'Kuvvet'} {n_ayni}")
            try:
                yeni = d.surucu_ekle(dr)
            except Exception as e:
                self.bildir(f"Sürücü eklenemedi: {e}", "error")
                return
            self.suruculer.append(yeni)
            self._suruculeri_yolla()
            ad = next((p.name for p in self.model.parts if p.id == yeni.get("part")), "")
            self.bildir(f"{yeni['label']} eklendi: {ad}")
        elif t == "update_driver":
            sid = msg.get("id")
            i = next((i for i, x in enumerate(self.suruculer) if x["id"] == sid), None)
            if i is None or d is None:
                self.bildir("Sürücü bulunamadı.", "error")
                return
            degisim = {k: msg.get(k) for k in ("value", "mode", "enabled", "label", "dir", "point") if k in msg}
            self.suruculer[i] = d.surucu_guncelle(sid, **degisim)
            self._suruculeri_yolla()
        elif t == "remove_driver":
            sid = msg.get("id")
            if d is not None:
                d.surucu_sil(sid)
            self.suruculer = [x for x in self.suruculer if x["id"] != sid]
            self._suruculeri_yolla()
        elif t == "drag_start":
            if d is None:
                return
            pid = msg.get("part")
            rol = self.roller.get(pid)
            if rol in ("fixed", "ignore") or (pid in d.body_of and d.body_of[pid] is None):
                ad = next((p.name for p in self.model.parts if p.id == pid), pid)
                self.bildir(f"{ad} sabit; sürüklenemez.", "warn")
                return
            if not d.surukle_basla(pid, msg.get("point") or [0, 0, 0]):
                self.bildir("Bu parça sürüklenemez.", "warn")
        elif t == "drag_move":
            if d is not None and msg.get("target") is not None:
                d.surukle_tasi(msg["target"])
        elif t == "drag_end":
            if d is not None:
                d.surukle_bitir()
        else:
            log.info("bilinmeyen ileti: %s", t)

    def _motor_mafsali(self, pid):
        d = self.dunya
        if d is None or pid not in d.body_of:
            return None
        k = d.body_of[pid]
        for jid, (J, _) in d.mafsallar.items():
            if J.kind in ("revolute", "cylindrical") and k in (J.a, J.b):
                return jid
        return None


def _tk_dosya_sec() -> str | None:
    """Tarayıcı kipinde dosya penceresi: ayrı süreçte tkinter (iş parçacığı derdi yok)."""
    kod = ("import tkinter as tk; from tkinter import filedialog; r=tk.Tk(); r.withdraw(); "
           "r.attributes('-topmost', True); "
           "p=filedialog.askopenfilename(title='SW Analiz paketi aç', "
           "filetypes=[('SW Analiz paketi','*.swanaliz'),('Tüm dosyalar','*.*')]); print(p or '')")
    cikti = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, timeout=600)
    yol = cikti.stdout.strip()
    return yol or None


# =========================================================== HTTP

def uygulama_olustur(uyg: Uygulama, acilis: str | None = None, ornek: bool = False) -> web.Application:
    app = web.Application(client_max_size=1024 * 1024 * 1024)

    async def ws_isle(request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=64 * 1024 * 1024)
        await ws.prepare(request)
        uyg.istemciler.add(ws)
        await ws.send_str(_json({"t": "hello", "version": 1, "app": "SW Analiz", "file": uyg.dosya}))
        if uyg.son_model and uyg.durum != "building":
            await ws.send_str(uyg.son_model)
            if uyg.son_kare_json:
                await ws.send_str(uyg.son_kare_json)
        await ws.send_str(_json({"t": "status", "state": uyg.durum, "message": uyg.durum_mesaj,
                                 "progress": 1.0 if uyg.model else 0.0}))
        try:
            async for m in ws:
                if m.type == WSMsgType.TEXT:
                    try:
                        uyg.isle(json.loads(m.data))
                    except Exception as e:
                        log.exception("ileti")
                        await ws.send_str(_json({"t": "toast", "level": "error", "text": f"Hata: {e}"}))
        finally:
            uyg.istemciler.discard(ws)
        return ws

    async def mesh_isle(request):
        yol = request.match_info["yol"]
        m = uyg.model
        if m is None or yol not in m.meshes:
            raise web.HTTPNotFound()
        return web.Response(body=m.meshes[yol], content_type="application/octet-stream",
                            headers={"Cache-Control": "no-cache"})

    async def yukle(request):
        okuyucu = await request.multipart()
        alan = await okuyucu.next()
        while alan is not None and alan.name != "file":
            alan = await okuyucu.next()
        if alan is None:
            return web.json_response({"ok": False, "error": "file alanı yok"}, status=400)
        ad = Path(alan.filename or "model.swanaliz").name
        hedef = veri_klasoru() / "Yuklenen"
        hedef.mkdir(parents=True, exist_ok=True)
        yol = hedef / ad
        with open(yol, "wb") as f:
            while True:
                parca = await alan.read_chunk(1 << 20)
                if not parca:
                    break
                f.write(parca)
        uyg.komut(uyg.ac, str(yol))
        return web.json_response({"ok": True})

    async def ac_api(request):
        """Çalışan uygulamaya dışarıdan (ikinci başlatma) dosya açtırır."""
        veri = await request.json()
        yol = veri.get("path")
        if not yol:
            return web.json_response({"ok": False}, status=400)
        uyg.komut(uyg.ac, str(yol))
        on = request.app.get("one_getir")
        if on:
            try:
                on()
            except Exception:
                pass
        return web.json_response({"ok": True})

    async def kok(request):
        return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    async def saglik(request):
        return web.json_response({"app": "SW Analiz", "version": SURUM, "pid": os.getpid()})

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
    app.router.add_post("/api/open", ac_api)
    app.router.add_get("/api/health", saglik)
    app.router.add_get("/", kok)
    app.router.add_static("/", WEB, show_index=False)

    async def basla(app_):
        uyg.baslat(asyncio.get_running_loop())
        app_["gonderici"] = asyncio.ensure_future(uyg.gonderici())
        if acilis:
            uyg.komut(uyg.ac, acilis)
        elif ornek:
            uyg.isle({"t": "open_demo"})

    async def dur(app_):
        uyg.durdur()
        app_["gonderici"].cancel()

    app.on_startup.append(basla)
    app.on_cleanup.append(dur)
    return app
