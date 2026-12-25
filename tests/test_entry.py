"""GUI startup and command-line options."""

import sys
from multiprocessing import get_context
from unittest.mock import Mock, call

import pytest
from PySide6 import QtCore, QtWidgets

from calculon import __main__ as entry
from calculon import __version__, paths
from calculon.instance import Instance
from calculon.ui import directory_dialog
from tests.test_ui import wait_for


def test_desktop_id_is_ready_when_qt_starts(app, monkeypatch: pytest.MonkeyPatch) -> None:
    application = Mock()
    monkeypatch.setattr(QtCore, "QCoreApplication", Mock())
    monkeypatch.setattr(QtWidgets, "QApplication", application)
    monkeypatch.setattr(directory_dialog, "choose_sheets_directory", lambda: None)
    monkeypatch.setattr(sys, "argv", ["calculon"])

    assert entry.main() == 0
    application.assert_has_calls([call.setDesktopFileName("calculon"), call(sys.argv)])


def test_version(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["calculon", "--version"])
    assert entry.main() == 0
    assert capsys.readouterr().out == f"calculon {__version__}\n"


def test_self_test_flag_runs_the_self_test(monkeypatch: pytest.MonkeyPatch) -> None:
    # the real self-test takes over a second; builds run it in CI
    monkeypatch.setattr(sys, "argv", ["calculon", "--self-test"])
    monkeypatch.setattr(entry, "self_test", lambda: 1)
    assert entry.main() == 1


def test_say_without_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", None)  # windowed Windows builds
    entry.say("calculon")


def _run_second_instance(directory, *args):
    paths.config_dir = lambda: directory
    sys.modules["calculon.ui.directory_dialog"] = None
    sys.argv = ["calculon", *args]
    sys.exit(entry.main())


def test_second_launch_opens_paths_in_the_running_window(window, app, tmp_path):
    server = Instance()
    directory = tmp_path / "config"
    assert server.start(directory, [])
    server.requested.connect(window.open_paths)
    server.accept_requests()
    path = tmp_path / "two words.txt"
    path.write_text("test", encoding="utf-8")

    def launch(*args):
        child = get_context("spawn").Process(target=_run_second_instance, args=(directory, *args))
        child.start()
        try:
            wait_for(app, lambda: not child.is_alive())
        finally:
            if child.is_alive():
                child.kill()
            child.join()
        assert child.exitcode == 0

    launch(str(path))
    wait_for(app, lambda: window.editor.toPlainText() == "test")
    assert window.tabs.count() == 2
    window.showMinimized()
    launch()
    wait_for(app, lambda: not window.isMinimized())
    assert window.tabs.count() == 2
    server.close()
    client = Instance()
    assert client.start(directory, [])
    client.close()
