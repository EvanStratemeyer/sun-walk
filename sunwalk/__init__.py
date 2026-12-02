"""Sun Walk: sunniest walking routes around sunset (Back Bay, Boston prototype)."""
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parent.parent / "data" / "cache" / "mpl"))
