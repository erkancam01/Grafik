"""SW Analiz çekirdeği: SOLIDWORKS montajı (.swanaliz) okuma, ilişki birleştirme, yay geometrisi."""

import os
import sys
import types

# pychrono paketi açılırken (pychrono/__init__.py) bütün alt modüllerini yükler:
# irrlicht, vehicle, sensor (CUDA) ... Biz yalnızca çekirdeği kullanıyoruz.
# Windows'ta Irrlicht.dll -> SDL.dll (sdl12-compat), SDL2.dll'yi bulamayınca
# "Failed loading SDL2 library." penceresi açıp işlemi kullanıcı Tamam'a basana
# kadar bekletiyordu (kurulum "takılmış" görünüyordu). Kullanılmayan modüller
# boş yer tutucuyla önceden kaydedilir; pychrono onları hiç yüklemez, açılış
# da hızlanır.
_KULLANILMAYAN = (
    "vsg3d", "fsi", "cascade", "irrlicht", "vehicle", "postprocess",
    "pardisomkl", "sensor", "robot", "parsers", "ros",
)


def _chrono_hazirla() -> None:
    if os.name == "nt":
        # conda ortamı "activate" edilmeden açıldığında Library\bin PATH'te
        # olmuyor; çalışırken DLL arayan kütüphaneler (SDL, MKL) bulamıyor.
        kok = sys.prefix
        yollar = [kok] + [os.path.join(kok, *p) for p in (
            ("Library", "mingw-w64", "bin"), ("Library", "usr", "bin"),
            ("Library", "bin"), ("Scripts",), ("bin",))]
        mevcut = os.environ.get("PATH", "")
        eksik = [y for y in yollar if os.path.isdir(y)
                 and y.lower() not in mevcut.lower().split(os.pathsep)]
        if eksik:
            os.environ["PATH"] = os.pathsep.join(eksik + [mevcut])
    if "pychrono" in sys.modules:
        return
    for ad in _KULLANILMAYAN:
        sys.modules.setdefault(f"pychrono.{ad}", types.ModuleType(f"pychrono.{ad}"))


_chrono_hazirla()
