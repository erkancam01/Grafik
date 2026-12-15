"""SW Analiz'i başlatır.

    python -m swanaliz [paket.swanaliz] [--ornek] [--tarayici] [--port N]

Masaüstü penceresi pywebview ile açılır; yoksa Edge/Chrome uygulama
penceresine, o da yoksa varsayılan tarayıcıya düşer. Uygulama zaten
açıksa yeni paket çalışan pencereye gönderilir (ikinci pencere açılmaz).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

from aiohttp import web

from .sunucu import SURUM, Uygulama, uygulama_olustur, veri_klasoru

log = logging.getLogger("swanaliz")


def _gunluk():
    yol = veri_klasoru() / "swanaliz.log"
    try:
        if yol.exists() and yol.stat().st_size > 5 * 1024 * 1024:
            yol.replace(yol.with_suffix(".log.1"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(threadName)s: %(message)s",
        handlers=[logging.FileHandler(yol, encoding="utf-8"), logging.StreamHandler(sys.stderr)],
    )


def _bos_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _kilit() -> Path:
    return veri_klasoru() / "calisan.json"


def _calisan_port() -> int | None:
    try:
        veri = json.loads(_kilit().read_text(encoding="utf-8"))
        port = int(veri["port"])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.8) as r:
            if json.loads(r.read()).get("app") == "SW Analiz":
                return port
    except Exception:
        return None
    return None


def _calisana_gonder(port: int, yol: str) -> bool:
    try:
        istek = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/open", data=json.dumps({"path": yol}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(istek, timeout=3) as r:
            return json.loads(r.read()).get("ok", False)
    except Exception:
        return False


def _sunucu_baslat(app: web.Application, port: int) -> threading.Event:
    hazir = threading.Event()

    def calis():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        site = web.TCPSite(runner, "127.0.0.1", port)
        loop.run_until_complete(site.start())
        hazir.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(runner.cleanup())

    threading.Thread(target=calis, name="sunucu", daemon=True).start()
    return hazir


def _uygulama_penceresi(url: str) -> subprocess.Popen | None:
    """Edge ya da Chrome'u adres çubuksuz uygulama penceresi olarak aç."""
    adaylar = []
    if os.name == "nt":
        for kok in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                    os.environ.get("LOCALAPPDATA")):
            if not kok:
                continue
            adaylar += [Path(kok) / "Microsoft/Edge/Application/msedge.exe",
                        Path(kok) / "Google/Chrome/Application/chrome.exe"]
    for ad in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        y = shutil.which(ad)
        if y:
            adaylar.append(Path(y))
    for exe in adaylar:
        if exe.exists():
            profil = veri_klasoru() / "tarayici-profili"
            try:
                return subprocess.Popen([str(exe), f"--app={url}", f"--user-data-dir={profil}",
                                         "--window-size=1400,900", "--no-first-run"])
            except OSError:
                continue
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="swanaliz", description="SW Analiz — mekanizma benzetimi")
    ap.add_argument("dosya", nargs="?", help=".swanaliz paketi")
    ap.add_argument("--ornek", action="store_true", help="örnek mekanizmayı aç")
    ap.add_argument("--tarayici", action="store_true", help="masaüstü penceresi yerine tarayıcıda aç")
    ap.add_argument("--sunucu", action="store_true", help="yalnız sunucu (pencere açma)")
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args(argv)
    _gunluk()
    log.info("SW Analiz %s başlıyor (python %s)", SURUM, sys.version.split()[0])

    dosya = str(Path(a.dosya).resolve()) if a.dosya else None
    if not a.sunucu:
        port = _calisan_port()
        if port and dosya and _calisana_gonder(port, dosya):
            log.info("açık uygulamaya gönderildi: %s", dosya)
            return 0
        if port and not dosya:
            log.info("uygulama zaten açık (port %d)", port)

    port = a.port or _bos_port()
    pencere = {"w": None}

    def dosya_sec():
        w = pencere["w"]
        if w is None:
            raise RuntimeError("pencere yok")
        import webview
        tur = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        sonuc = w.create_file_dialog(tur, allow_multiple=False,
                                     file_types=("SW Analiz paketi (*.swanaliz)", "Tüm dosyalar (*.*)"))
        if not sonuc:
            return None
        return sonuc[0] if isinstance(sonuc, (list, tuple)) else str(sonuc)

    webview = None
    if not (a.tarayici or a.sunucu):
        try:
            import webview  # noqa: F401
        except Exception as e:
            log.info("pywebview yok (%s); tarayıcı penceresi kullanılacak", e)
            webview = None

    uyg = Uygulama(dosya_secici=dosya_sec if webview else None)
    app = uygulama_olustur(uyg, acilis=dosya, ornek=a.ornek)

    def one_getir():
        w = pencere["w"]
        if w is not None:
            try:
                w.restore()
                w.on_top = True
                w.on_top = False
            except Exception:
                pass

    app["one_getir"] = one_getir
    hazir = _sunucu_baslat(app, port)
    if not hazir.wait(30):
        log.error("sunucu başlamadı")
        return 1
    try:
        _kilit().write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass
    url = f"http://127.0.0.1:{port}/"
    log.info("adres: %s", url)
    print(f"SW Analiz: {url}", flush=True)

    try:
        if a.sunucu:
            threading.Event().wait()
        elif webview is not None:
            try:
                pencere["w"] = webview.create_window("SW Analiz", url, width=1440, height=900,
                                                     min_size=(960, 600), text_select=False)
                webview.start(debug=bool(os.environ.get("SWANALIZ_DEBUG")))
                return 0
            except Exception as e:
                log.exception("pywebview açılamadı: %s", e)
                pencere["w"] = None
                uyg.dosya_secici = None
        if not a.sunucu:
            surec = None if a.tarayici else _uygulama_penceresi(url)
            import time as _t
            basla = _t.monotonic()
            if surec is not None:
                surec.wait()
            # tarayıcı açık bir sürece devrettiyse süreç hemen biter: sunucu açık kalsın
            if surec is None or _t.monotonic() - basla < 5:
                if surec is None:
                    webbrowser.open(url)
                print("SW Analiz çalışıyor. Kapatmak için bu pencereyi kapatın (Ctrl+C).", flush=True)
                threading.Event().wait()
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            veri = json.loads(_kilit().read_text(encoding="utf-8"))
            if veri.get("pid") == os.getpid():
                _kilit().unlink()
        except Exception:
            pass
        uyg.durdur()


if __name__ == "__main__":
    sys.exit(main())
