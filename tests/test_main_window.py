"""Main window file actions: outside changes, rename, trash, and the error paths."""

import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices, QGuiApplication, QTextCursor
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QMessageBox
from side_vim import Mode
from side_vim.keys import control_modifier

from calculon.storage import SheetStore
from calculon.ui.editor import sheet_text
from calculon.ui.main_window import MainWindow
from calculon.ui.settings_dialog import SettingsDialog
from calculon.ui.sidebar import DIRECTORY, HELP, PINNED, SHEET


@pytest.fixture
def warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(str(args[-1])))
    return shown


@pytest.fixture
def hidden_sheet_window(open_window, tmp_path):
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    (sheets / "Sheet.txt").touch()
    return open_window(show=False)


def answer(monkeypatch: pytest.MonkeyPatch, button: QMessageBox.StandardButton) -> None:
    monkeypatch.setattr(QMessageBox, "question", lambda *args: button)


def write_later(window: MainWindow, rel: str, text: str) -> str:
    """Change a sheet as another program would. The time is set by hand, since some
    file systems keep it to the second or coarser."""
    path = window.store.path(rel)
    later = path.stat().st_mtime + 10
    path.write_text(text, encoding="utf-8")
    os.utime(path, (later, later))
    return str(path)


def test_outside_change_reloads_a_saved_sheet(window: MainWindow) -> None:
    rel = window.current[1]
    other = window.store.create_sheet("", "Other")
    window._file_changed(str(window.store.path(other)))  # not the open sheet: ignored
    window.editor.setPlainText("1 + 1")
    assert window.save_current()
    path = write_later(window, rel, "2 + 2")
    window._file_changed(path)
    assert window.editor.toPlainText() == "2 + 2"
    assert not window._dirty
    assert window.message_label.text() == window.t("external_change", name="Sheet")
    assert path in window.file_watcher.files()


@pytest.mark.parametrize("via_watcher", [True, False], ids=["watcher", "save"])
def test_sheet_reconciliation_reloads_an_unchanged_editor(hidden_sheet_window, via_watcher) -> None:
    window = hidden_sheet_window
    rel = window.current[1]
    window.editor.setPlainText("1 + 1")
    assert window.save_current()
    path = window.store.path(rel)
    stamp = path.stat().st_mtime_ns
    path.write_text("2 + 2", encoding="utf-8")
    os.utime(path, ns=(stamp, stamp))

    if via_watcher:
        window._file_changed(str(path))
    else:
        assert window.save_current()

    assert window.editor.toPlainText() == "2 + 2"
    assert window.store.read(rel) == "2 + 2"
    assert str(path) in window.file_watcher.files()


@pytest.mark.parametrize("via_watcher", [True, False], ids=["watcher", "save"])
def test_sheet_reconciliation_conflict_blocks_writes_until_reload(window, via_watcher) -> None:
    rel = window.current[1]
    other = window.store.create_sheet(name="Other", text="42")
    window.editor.setPlainText("local edits")
    path = write_later(window, rel, "external edits")

    if via_watcher:
        window._file_changed(path)
    else:
        assert not window.save_current()

    assert window.conflict_notice.isVisible()
    assert not window._save_timer.isActive()
    window.open_sheet(other)
    assert not window.close()
    assert window.current == (SHEET, rel)
    assert window.editor.toPlainText() == "local edits"
    assert window.store.read(rel) == "external edits"

    window.reload_from_disk_button.click()
    assert window.editor.toPlainText() == "external edits"
    assert window.store.read(rel) == "external edits"
    assert not window.conflict_notice.isVisible()
    assert not window.editor.document().isUndoAvailable()
    window.open_sheet(other)
    assert window.current == (SHEET, other)


def test_sheet_reconciliation_overwrite_requires_the_same_disk_version(window) -> None:
    rel = window.current[1]
    window.editor.setPlainText("local edits")
    write_later(window, rel, "external edits")
    assert not window.save_current()
    path = write_later(window, rel, "newer external edits")
    window._file_changed(path)

    window.overwrite_button.click()
    assert window.store.read(rel) == "newer external edits"
    assert window.editor.toPlainText() == "local edits"
    assert window.conflict_notice.isVisible()

    window.overwrite_button.click()
    assert window.store.read(rel) == "local edits"
    assert not window.conflict_notice.isVisible()


def test_sheet_reconciliation_rechecks_disk_before_replacing_file(window, monkeypatch) -> None:
    store = window.store
    rel = window.current[1]
    write = store.write
    window.editor.setPlainText("local edits")

    def edit_before_write(rel, text, **kwargs):
        write(rel, "external edits")
        write(rel, text, **kwargs)

    with monkeypatch.context() as external_edit:
        external_edit.setattr(store, "write", edit_before_write)
        assert not window.save_current()

    assert store.read(rel) == "external edits"
    assert window.editor.toPlainText() == "local edits"
    assert window.conflict_notice.isVisible()


def test_sheet_reconciliation_matching_edits_keep_undo(hidden_sheet_window) -> None:
    window = hidden_sheet_window
    rel = window.current[1]
    window.editor.insertPlainText("matching edits")
    window._file_changed(write_later(window, rel, "matching edits"))
    assert not window._dirty
    assert window.conflict_notice.isHidden()
    window.editor.undo()
    assert window.editor.toPlainText() == ""
    assert window.store.read(rel) == "matching edits"


def test_sheet_reconciliation_resumes_autosave_when_disk_version_is_restored(
    hidden_sheet_window,
) -> None:
    window = hidden_sheet_window
    rel = window.current[1]
    original = window.store.read(rel)
    window.editor.insertPlainText("local edits")
    window._file_changed(write_later(window, rel, original))
    assert window.store.read(rel) == original
    assert window._save_timer.isActive()

    window._file_changed(write_later(window, rel, "external edits"))
    assert not window.conflict_notice.isHidden()
    assert not window._save_timer.isActive()

    window._file_changed(write_later(window, rel, original))
    assert window.conflict_notice.isHidden()
    assert window._save_timer.isActive()
    window._save_timer.timeout.emit()
    assert window.store.read(rel) == "local edits"


def test_sheet_reconciliation_vim_undo_cannot_restore_pre_reload_text(hidden_sheet_window) -> None:
    window = hidden_sheet_window
    rel = window.current[1]
    editor = window.editor
    editor.set_vim(True)
    editor.setPlainText("rent = $900")
    QTest.keyClicks(editor, "A")
    assert editor.vim.mode is Mode.INSERT
    assert window.save_current()
    reloaded = "rent = $700"
    window._file_changed(write_later(window, rel, reloaded))
    assert editor.toPlainText() == reloaded

    if editor.vim.mode is Mode.NORMAL:
        QTest.keyClicks(editor, "A")
    QTest.keyClicks(editor, "123")
    QTest.keyClick(editor, Qt.Key.Key_U, control_modifier())
    assert editor.toPlainText() == reloaded
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    QTest.keyClicks(editor, "u")
    assert window.save_current()
    assert editor.toPlainText() == reloaded
    assert window.store.read(rel) == reloaded


BOM = "\ufeff"


def open_bom_sheet(window: MainWindow, text: str, marks: str = BOM) -> str:
    """Open a sheet that starts with UTF-8 BOMs. Qt drops only the first from the editor."""
    rel = window.store.create_sheet(name="Bom")
    window.store.path(rel).write_text(marks + text, encoding="utf-8")
    window.open_sheet(rel)
    assert window.editor.toPlainText() == marks.removeprefix(BOM) + text
    return rel


@pytest.mark.parametrize("marks", [BOM, BOM * 2], ids=["one BOM", "two BOMs"])
def test_sheet_reconciliation_reloads_a_bom_sheet_after_a_no_op_save(
    hidden_sheet_window, marks
) -> None:
    window = hidden_sheet_window
    rel = open_bom_sheet(window, "rent = $900\n", marks)
    path = window.store.path(rel)
    before = path.read_bytes()
    assert window.save_current()
    assert path.read_bytes() == before

    window._file_changed(write_later(window, rel, marks + "rent = $700\n"))

    assert window.editor.toPlainText() == marks.removeprefix(BOM) + "rent = $700\n"
    assert window.conflict_notice.isHidden()
    assert path.read_text(encoding="utf-8") == marks + "rent = $700\n"


@pytest.mark.parametrize("text", ["", "rent", BOM + "rent", BOM * 2 + "rent"])
def test_saved_sheet_text_opens_unchanged(hidden_sheet_window, text) -> None:
    window = hidden_sheet_window
    rel = window.current[1]
    window.store.write(rel, text)
    doc = window.editor.new_document(window.store.read(rel), window)
    assert sheet_text(doc) == text


def type_at_end(window: MainWindow, text: str) -> None:
    window.editor.moveCursor(QTextCursor.MoveOperation.End)
    window.editor.insertPlainText(text)


@pytest.mark.parametrize("via_watcher", [True, False], ids=["watcher", "save"])
def test_sheet_reconciliation_keeps_its_own_save_of_a_leading_bom(
    hidden_sheet_window, via_watcher
) -> None:
    window = hidden_sheet_window
    rel = open_bom_sheet(window, "rent = $900\n", BOM * 2)
    type_at_end(window, "food = $300\n")
    assert window.save_current()
    path = window.store.path(rel)
    assert path.read_text(encoding="utf-8") == BOM * 2 + "rent = $900\nfood = $300\n"

    if via_watcher:
        window._file_changed(str(path))
    else:
        assert window.save_current()

    assert window.editor.toPlainText() == BOM + "rent = $900\nfood = $300\n"
    assert window.editor.document().isUndoAvailable()
    assert window.conflict_notice.isHidden()


def test_sheet_reconciliation_copy_keeps_a_leading_bom(hidden_sheet_window) -> None:
    window = hidden_sheet_window
    rel = open_bom_sheet(window, "rent = $900\n", BOM * 2)
    type_at_end(window, "food = $300\n")
    window._file_changed(write_later(window, rel, "rent = $700\n"))
    assert not window.conflict_notice.isHidden()

    window.save_copy_button.click()

    copy = window.current[1]
    assert copy != rel
    assert window.editor.toPlainText() == BOM + "rent = $900\nfood = $300\n"
    assert window.store.read(copy) == BOM * 2 + "rent = $900\nfood = $300\n"


SAVED = "rent = $900\n"
EDITED = SAVED + "food = $300\n"
OUTSIDE = "rent = $700\n"


def saved_sheet(window: MainWindow) -> str:
    window.editor.setPlainText(SAVED)
    assert window.save_current()
    return window.current[1]


@pytest.mark.parametrize(
    ("edited", "file", "action", "editor_after", "file_after", "conflict"),
    [
        (False, "same", "save", SAVED, SAVED, False),
        (True, "same", "save", EDITED, EDITED, False),
        (True, "same", "watch", EDITED, SAVED, False),  # autosave writes it later
        (False, "changed", "watch", OUTSIDE, OUTSIDE, False),
        (True, "changed", "save", EDITED, OUTSIDE, True),
        (True, "matching", "watch", EDITED, EDITED, False),
        (False, "missing", "watch", SAVED, None, False),
        (True, "missing", "save", EDITED, None, True),
    ],
    ids=[
        "nothing",
        "edited, save",
        "edited, watcher",
        "file changed",
        "both changed",
        "both made the same edit",
        "file missing",
        "edited, file missing",
    ],
)
def test_sheet_reconciliation_decision_table(
    hidden_sheet_window, edited, file, action, editor_after, file_after, conflict
) -> None:
    window = hidden_sheet_window
    rel = saved_sheet(window)
    path = window.store.path(rel)
    if edited:
        type_at_end(window, "food = $300\n")
    if file == "changed":
        write_later(window, rel, OUTSIDE)
    elif file == "matching":
        write_later(window, rel, EDITED)
    elif file == "missing":
        path.unlink()

    if action == "save":
        window.save_current()
    else:
        window._file_changed(str(path))

    assert window.editor.toPlainText() == editor_after
    assert (path.read_text(encoding="utf-8") if path.exists() else None) == file_after
    assert window.conflict_notice.isHidden() is not conflict


def test_sheet_reconciliation_copy_takes_the_edits_away_from_the_original(
    hidden_sheet_window,
) -> None:
    window = hidden_sheet_window
    rel = saved_sheet(window)
    type_at_end(window, "food = $300\n")
    window._file_changed(write_later(window, rel, OUTSIDE))
    window.save_copy_button.click()
    assert window.current[1] != rel
    write_later(window, rel, SAVED)  # the original goes back to what Calculon saved

    window.open_sheet(rel)
    assert window.editor.toPlainText() == SAVED
    type_at_end(window, "tax = $50\n")
    assert window.save_current()

    assert window.store.read(rel) == SAVED + "tax = $50\n"


def test_sheet_reconciliation_leaves_an_untouched_bom_sheet_unwritten(hidden_sheet_window) -> None:
    window = hidden_sheet_window
    other = window.current[1]
    rel = open_bom_sheet(window, "rent = $900\n")
    before = window.store.path(rel).read_bytes()

    window.open_sheet(other)

    assert window.current == (SHEET, other)
    assert window.store.path(rel).read_bytes() == before


def test_sheet_reconciliation_reloads_an_untouched_bom_sheet(hidden_sheet_window) -> None:
    window = hidden_sheet_window
    rel = open_bom_sheet(window, "rent = $900\n")
    # the second change checks the baseline the first reload recorded
    for text in ("rent = $700\n", "rent = $500\n"):
        window._file_changed(write_later(window, rel, BOM + text))
        assert window.editor.toPlainText() == text
        assert window.conflict_notice.isHidden()
        assert window.store.path(rel).read_text(encoding="utf-8") == BOM + text


def test_sheet_reconciliation_overwrites_a_bom_sheet_after_confirmation(
    hidden_sheet_window,
) -> None:
    window = hidden_sheet_window
    rel = open_bom_sheet(window, "rent = $900\n")
    window.editor.insertPlainText("local edits\n")
    window._file_changed(write_later(window, rel, BOM + "rent = $700\n"))
    assert not window.conflict_notice.isHidden()

    window.overwrite_button.click()

    assert window.store.read(rel) == "local edits\nrent = $900\n"
    assert window.conflict_notice.isHidden()


@pytest.mark.parametrize("marks", [BOM, BOM * 2], ids=["one BOM", "two BOMs"])
def test_sheet_reconciliation_reopening_a_bom_sheet_keeps_undo(hidden_sheet_window, marks) -> None:
    window = hidden_sheet_window
    other = window.current[1]
    rel = open_bom_sheet(window, "rent = $900\n", marks)
    type_at_end(window, "food = $300\n")
    window.open_sheet(other)

    window.open_sheet(rel)

    assert window.editor.toPlainText() == marks.removeprefix(BOM) + "rent = $900\nfood = $300\n"
    assert window.editor.document().isUndoAvailable()


def test_sheet_reconciliation_reopening_a_sheet_changed_outside_reloads_it(
    hidden_sheet_window,
) -> None:
    window = hidden_sheet_window
    other = window.store.create_sheet(name="Other")
    rel = saved_sheet(window)
    type_at_end(window, "food = $300\n")
    window.open_sheet(other)
    assert window.store.read(rel) == EDITED
    write_later(window, rel, OUTSIDE)

    window.open_sheet(rel)

    assert window.current == (SHEET, rel)
    assert window.editor.toPlainText() == OUTSIDE
    assert not window.editor.document().isUndoAvailable()  # the reload replaced the history
    assert window.conflict_notice.isHidden()
    assert window.store.read(rel) == OUTSIDE


UNREADABLE = b"\xff\xfe not utf-8"


@pytest.mark.parametrize("how", ["trash", "new sheets directory"])
def test_dropping_the_shown_sheet_never_strands_the_window(
    hidden_sheet_window, warnings, monkeypatch, tmp_path, how
) -> None:
    window = hidden_sheet_window
    rel = saved_sheet(window)
    if how == "trash":
        unreadable = window.store.create_sheet(name="A unreadable")  # opens first after it
        window.store.path(unreadable).write_bytes(UNREADABLE)
        window.trash(rel)
    else:
        destination = tmp_path / "other-sheets"
        SheetStore(destination).path(rel).write_bytes(UNREADABLE)  # the last sheet opens first

        def accept(dialog):
            dialog.sheets_dir.setText(str(destination))
            return SettingsDialog.DialogCode.Accepted

        monkeypatch.setattr(SettingsDialog, "exec", accept)
        window.open_settings()
    assert any("decode" in warning for warning in warnings)  # the next sheet didn't open

    assert window.editor.isReadOnly()  # the dropped sheet's text can't take edits
    assert window.save_current()
    other = window.store.create_sheet(name="Z readable", text="1 + 1")
    window.open_sheet(other)
    assert window.current == (SHEET, other)
    assert window.editor.toPlainText() == "1 + 1"


def test_outside_delete_leaves_the_open_sheet_alone(window: MainWindow) -> None:
    window.editor.setPlainText("1 + 1")
    assert window.save_current()
    window.store.path(window.current[1]).unlink()
    window._file_changed(str(window.store.path(window.current[1])))
    assert window.editor.toPlainText() == "1 + 1"


def test_deleted_open_sheet_moves_on_to_another_or_help(window: MainWindow) -> None:
    other = window.store.create_sheet("", "Other")
    window.store.path(window.current[1]).unlink()
    window._sidebar_changed()
    assert window.current == (SHEET, other)
    window.store.path(other).unlink()
    window._sidebar_changed()
    assert window.current[0] == HELP


def test_rename_rejects_another_open_sheet_with_different_case(
    window, monkeypatch, warnings
) -> None:
    store = window.store
    first = store.create_sheet("", "Budget", "first")
    if store.path("budget.txt").exists():
        pytest.skip("Requires a case-sensitive file system")
    second = store.create_sheet("", "budget", "second")
    window.open_sheet(second)
    window.open_sheet(first)
    monkeypatch.setattr(window, "_ask_text", lambda *_: ("budget", True))
    window.rename(first)
    assert store.read(second) == "second"
    assert store.read(first) == "first"
    assert window.current == (SHEET, first)
    assert window.workspace.find(SHEET, second) is not window.workspace.active
    assert warnings == ["budget already exists"]


def assert_external_edit_reloads(window: MainWindow, rel: str) -> None:
    changed = QSignalSpy(window.file_watcher.fileChanged)
    write_later(window, rel, "edited elsewhere")
    assert changed.wait(3000)
    assert window.editor.toPlainText() == "edited elsewhere"


def test_drop_open_sheet_keeps_pending_edits_and_undo(window) -> None:
    window.store.create_directory("", "Work")
    window.sidebar.rebuild()
    doc = window.workspace.active
    window.editor.insertPlainText("pending")
    window.sidebar.tree.dropped.emit((SHEET, "Sheet.txt"), (DIRECTORY, "Work"), 0)
    assert window.current == (SHEET, "Work/Sheet.txt")
    assert window.workspace.active is doc
    assert window.store.read("Work/Sheet.txt") == "pending"
    assert window.conflict_notice.isHidden()
    assert list(map(Path, window.file_watcher.files())) == [window.store.path("Work/Sheet.txt")]
    window.editor.undo()
    assert window.editor.toPlainText() == ""
    window.editor.redo()
    assert_external_edit_reloads(window, "Work/Sheet.txt")


def test_drop_directory_updates_inactive_sheet_and_note(window, warnings) -> None:
    store = window.store
    window.open_sheet(store.create_sheet("Work", "Plans", "plans"))
    window.new_note()
    window.editor.insertPlainText("note")
    store.create_directory("", "Archive")
    window.sidebar.rebuild()
    window.sidebar.tree.dropped.emit((DIRECTORY, "Work"), (DIRECTORY, "Archive"), 0)
    assert window.workspace.active.directory == "Archive/Work"
    assert window.workspace.history[-1] == "Archive/Work/Plans.txt"
    window.tabs.setCurrentIndex(1)
    assert window.current == (SHEET, "Archive/Work/Plans.txt")
    assert window.editor.toPlainText() == "plans"
    assert not warnings


def test_drop_with_conflict_keeps_pin_and_both_versions(window) -> None:
    store = window.store
    store.pin("Sheet.txt")
    store.create_directory("", "Work")
    window.sidebar.rebuild()
    window.editor.insertPlainText("mine")
    store.write("Sheet.txt", "theirs")
    window.sidebar.tree.dropped.emit((PINNED, "Sheet.txt"), (DIRECTORY, "Work"), 0)
    assert store.is_pinned("Sheet.txt")
    assert store.read("Sheet.txt") == "theirs"
    assert not store.path("Work/Sheet.txt").exists()
    assert window.editor.toPlainText() == "mine"
    assert window.conflict_notice.isVisible()
    window.reload_from_disk_button.click()


def test_rename_open_sheet_and_its_directory(window: MainWindow, monkeypatch) -> None:
    store = window.store
    names = iter(["Budget", "Home"])
    monkeypatch.setattr(window, "_ask_text", lambda title, default: (next(names), True))
    window.rename(window.current[1])
    assert window.current == (SHEET, "Budget.txt")
    assert store.path("Budget.txt").is_file()
    work = store.create_directory("", "Work")
    plans = store.create_sheet(work, "Plans")
    window.open_sheet(plans)
    window.rename(work)
    assert window.current == (SHEET, "Home/Plans.txt")
    assert window.workspace.history[-1] == "Home/Plans.txt"
    assert_external_edit_reloads(window, "Home/Plans.txt")


def test_rename_to_the_same_name_or_failing_changes_nothing(
    window: MainWindow, monkeypatch, warnings: list[str]
) -> None:
    rel = window.current[1]
    window.rename(rel)  # the fixture's prompt answers with the old name
    monkeypatch.setattr(window, "_ask_text", lambda title, default: ("Budget", True))

    def fail(*args):
        raise OSError("disk is read-only")

    monkeypatch.setattr(window.store, "rename", fail)
    window.rename(rel)
    assert window.current == (SHEET, rel)
    assert warnings == ["disk is read-only"]
    assert_external_edit_reloads(window, rel)


def test_delete_forever_asks_first(window: MainWindow, monkeypatch) -> None:
    store = window.store
    rel = store.create_sheet("", "Old", "5")
    window.trash(rel)
    name = store.trashed()[0][0]
    window.open_trashed(name)
    answer(monkeypatch, QMessageBox.StandardButton.No)
    window.delete_forever(name)
    assert store.trashed()
    answer(monkeypatch, QMessageBox.StandardButton.Yes)
    window.delete_forever(name)
    assert store.trashed() == []
    assert window.current[0] == HELP


def test_empty_trash_asks_first(window: MainWindow, monkeypatch, warnings: list[str]) -> None:
    store = window.store
    for name in ("Old", "Older"):
        window.trash(store.create_sheet("", name))
    window.open_trashed(store.trashed()[0][0])
    answer(monkeypatch, QMessageBox.StandardButton.No)
    window.empty_trash()
    assert len(store.trashed()) == 2
    answer(monkeypatch, QMessageBox.StandardButton.Yes)
    window.empty_trash()
    assert store.trashed() == []
    assert window.current[0] == HELP
    assert warnings == []


def test_failed_file_actions_show_a_warning(
    window: MainWindow, monkeypatch, warnings: list[str]
) -> None:
    store = window.store
    window.trash(store.create_sheet("", "Old"))
    name = store.trashed()[0][0]

    def fail(*args):
        raise OSError("no space left")

    for method in ("create_sheet", "create_directory", "restore", "delete_forever"):
        monkeypatch.setattr(store, method, fail)
    answer(monkeypatch, QMessageBox.StandardButton.Yes)
    window.new_sheet("")
    window.new_directory("")
    window.restore(name)
    window.delete_forever(name)
    assert warnings == ["no space left"] * 4


def test_new_directory_needs_a_name(window: MainWindow, monkeypatch) -> None:
    monkeypatch.setattr(window, "_ask_text", lambda title, default: ("  ", True))
    window.new_directory("")
    assert [n.name for n in window.store.tree().children if n.is_dir] == []


def test_show_in_directory_opens_the_sheets_directory(window: MainWindow, monkeypatch) -> None:
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    window.store.create_directory("", "Work")
    window.show_in_directory(window.current[1])
    window.show_in_directory("Work")
    # resolve both sides: macOS links /var to /private/var, Windows has short names like RUNNER~1
    root = window.store.root.resolve()
    assert [Path(p).resolve() for p in opened] == [root, root / "Work"]


def test_copy_with_results(window: MainWindow) -> None:
    window.editor.setPlainText("2 + 2")
    window.editor.recalculate()
    window._copy_with_results()
    assert QGuiApplication.clipboard().text() == window.editor.text_with_results()
    assert "4" in QGuiApplication.clipboard().text()


def test_rates_label_says_when_rates_are_updating_or_failed(window: MainWindow) -> None:
    rates = window.rates
    rates.busy = True
    window._update_rates_label()
    assert window.rates_label.text() == window.t("rates_updating")
    rates.busy = False
    rates.error = "timed out"
    rates.table.updated = 0
    window._update_rates_label()
    assert window.rates_label.text() == window.t(
        "rates_error", error="timed out", when=window.t("rates_never")
    )


def test_results_width_is_saved(window: MainWindow) -> None:
    window._results_resized(321)
    assert window.settings.results_width == 321
