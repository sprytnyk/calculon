import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from PySide6.QtCore import QSettings

    from calculon.repositories.settings import SettingsRepository
    from calculon.services.settings import Settings
    from calculon.ui.main_window import MainWindow


def pytest_addoption(parser):
    parser.addoption("--artifact", metavar="EXE", help="Also check an unpacked Calculon build")


def pytest_ignore_collect(collection_path, config):
    if config.getoption("artifact") is None and collection_path.name == "packaged":
        return True
    return None


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    h = tmp_path_factory.mktemp("home")
    os.environ.update(
        HOME=str(h),
        APPDATA=str(h / "AppData" / "Roaming"),
        XDG_CONFIG_HOME=str(h / ".config"),
        XDG_DATA_HOME=str(h / ".local" / "share"),
        XDG_CACHE_HOME=str(h / ".cache"),
        QT_QPA_PLATFORM="offscreen",
    )
    return h


@pytest.fixture(scope="module")
def app(home: Path, worker_id: str):
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    from calculon import paths

    organization = "calculon-tests" if worker_id == "master" else f"calculon-tests-{worker_id}"
    QCoreApplication.setOrganizationName(organization)
    QCoreApplication.setApplicationName("Calculon")
    paths.old_settings().clear()
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window_settings(app, tmp_path: Path) -> QSettings:
    from calculon.repositories.settings import open_settings

    qs = open_settings()
    qs.clear()
    qs.setValue("sheets_dir", str(tmp_path / "sheets"))
    return qs


@pytest.fixture
def open_window(window_settings):
    from calculon.ui.main_window import MainWindow

    opened: list[MainWindow] = []

    def start(
        settings: Settings | None = None,
        *,
        show: bool = True,
        window_settings: SettingsRepository | None = None,
    ) -> MainWindow:
        w = MainWindow(
            settings, window_settings=window_settings, fetch_rates=lambda url, done: done(None, "")
        )
        opened.append(w)
        if show:
            w.show()
        return w

    yield start
    for w in reversed(opened):
        dispose(w)


@pytest.fixture
def window(open_window, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MainWindow:
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    (sheets / "Sheet.txt").touch()
    w = open_window()
    monkeypatch.setattr(w, "_ask_text", lambda title, default: (default, True))
    return w


def dispose(w: MainWindow) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    w.close()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
