from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

from ..paths import config_dir, data_dir, old_settings, uses_old_paths


def default_sheets_dir() -> str:
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return str(Path(docs or Path.home()) / "Calculon")


def open_settings() -> QSettings:
    if uses_old_paths():
        return old_settings()
    return QSettings(str(config_dir() / "settings.ini"), QSettings.Format.IniFormat)


def own_words_file() -> Path:
    return data_dir() / "words.txt"


class SettingsRepository:
    def __init__(self, store: QSettings | None = None):
        self.store = store if store is not None else open_settings()

    def read(self, defaults: dict) -> dict:
        return {name: self.store.value(name, default) for name, default in defaults.items()}

    def write(self, values: dict) -> None:
        for name, value in values.items():
            self.store.setValue(name, value)
        self.store.sync()
