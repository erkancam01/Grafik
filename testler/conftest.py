"""pytest ortak ayarı: `uygulama/` klasörünü içe aktarma yoluna ekler."""
import sys
from pathlib import Path

_UYG = Path(__file__).resolve().parent.parent / "uygulama"
if str(_UYG) not in sys.path:
    sys.path.insert(0, str(_UYG))
