import os
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths


def bundle_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


ASSETS = bundle_dir() / "assets"
HELP_DIR = bundle_dir() / "calculon" / "help"
APP_ICON = ASSETS / "icon.png"
FONTS = ASSETS / "fonts"
ICONS = ASSETS / "icons"
ARROWS = ASSETS / "arrows"
FALLBACK_RATES = ASSETS / "rates-fallback.json"


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", "")
        base = Path(xdg) if os.path.isabs(xdg) else Path.home() / ".config"
    return base / QCoreApplication.organizationName() / QCoreApplication.applicationName()


def old_settings() -> QSettings:
    return QSettings()


def uses_old_paths() -> bool:
    qs = old_settings()
    qs.setFallbacksEnabled(False)
    return bool(qs.allKeys())


def data_dir() -> Path:
    if uses_old_paths():
        old = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        return Path(old)
    return config_dir()
