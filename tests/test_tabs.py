import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox, QToolButton

from calculon.repositories import sessions
from calculon.ui.editor import sheet_text
from calculon.ui.settings_dialog import SettingsDialog
from tests.qt_helpers import pump


def press(window, keys):
    QTest.keySequence(window.editor, QKeySequence(keys))


def test_restored_tabs_are_visible_and_arrows_switch_notes(window, open_window, app):
    for _ in range(12):
        window.new_note()
    last = window.current
    assert window.close()

    restored = open_window()
    pump(app)
    bar = restored.tabs
    assert bar.count() == 13
    assert restored.current == last
    assert bar.rect().contains(bar.tabRect(bar.currentIndex()))
    left = bar.findChild(QToolButton, "ScrollLeftButton")
    right = bar.findChild(QToolButton, "ScrollRightButton")
    assert left.accessibleName() == restored.t("previous_tab")
    assert right.accessibleName() == restored.t("next_tab")
    assert left.isVisible() and left.isEnabled()
    assert right.isVisible() and not right.isEnabled()
    restored.editor.insertPlainText("note\nlast")
    QTest.mouseClick(left, Qt.MouseButton.LeftButton)
    assert bar.currentIndex() == 11
    assert restored.editor.toPlainText() == ""
    restored.editor.insertPlainText("note\nprevious")
    pump(app)
    QTest.mouseClick(right, Qt.MouseButton.LeftButton)
    assert restored.current == last
    assert restored.editor.toPlainText() == "note\nlast"
    assert not right.isEnabled()
    QTest.mouseClick(left, Qt.MouseButton.LeftButton)
    assert restored.editor.toPlainText() == "note\nprevious"
    bar.moveTab(bar.currentIndex(), 0)
    pump(app)
    assert not left.isEnabled() and right.isEnabled()
    QTest.mouseClick(right, Qt.MouseButton.LeftButton)
    pump(app)
    assert restored.current == ("sheet", "Sheet.txt")
    assert left.isEnabled()


def test_new_tabs_survive_quit_without_creating_sheets(window, open_window, app, monkeypatch):
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    sheet = window.store.create_sheet("Work", "Budget", "30")
    window.open_sheet(sheet)
    press(window, "Ctrl+N")
    assert window.current[0] == "note"
    assert window.sidebar.tree.selectedItems() == []
    window.editor.insertPlainText("first note\n2+2")
    first = window.current
    assert "first note" in window.tabs.tabText(2)
    press(window, "Ctrl+N")
    window.editor.insertPlainText("second")
    press(window, "Meta+Shift+Tab" if sys.platform == "darwin" else "Ctrl+Shift+Tab")
    assert window.current == first
    assert window.editor.result_text(1) == "4"
    window.editor.undo()
    assert window.editor.toPlainText() == ""
    window.editor.redo()
    press(window, "Meta+Tab" if sys.platform == "darwin" else "Ctrl+Tab")
    assert window.editor.toPlainText() == "second"
    assert window.close()
    assert window.store.all_sheets() == ["Sheet.txt", sheet]
    notes = window.store.root / ".notes"
    assert sorted(path.read_text() for path in notes.iterdir()) == ["first note\n2+2", "second"]
    restored = open_window()
    pump(app)
    assert restored.tabs.count() == 4
    assert restored.editor.toPlainText() == "second"
    restored.tabs.setCurrentIndex(2)
    assert restored.current == first
    assert restored.editor.toPlainText() == "first note\n2+2"
    assert restored.editor.textCursor().position() == 14
    monkeypatch.setattr(restored, "_ask_text", lambda *_: ("Plans", True))
    press(restored, "Ctrl+S")
    assert restored.current == ("sheet", "Work/Plans.txt")
    assert restored.store.read("Work/Plans.txt") == "first note\n2+2"
    assert [path.read_text() for path in notes.iterdir()] == ["second"]
    assert restored.sidebar.tree.currentItem().text(0) == "Plans"
    assert restored.tabs.count() == 4


def test_preview_is_reused_until_edited_or_double_clicked(window, app):
    a, b, c = [window.store.create_sheet("", name, "1+2") for name in "ABC"]
    tree = window.sidebar.tree
    window.sidebar.rebuild()
    pump(app)

    def click(key, double=False):
        item = window.sidebar._find("sheet", key)
        point = tree.visualItemRect(item).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=point)
        if double:
            QTest.mouseDClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=point)

    click(a)
    pump(app)
    assert window.tabs.tabData(window.tabs.currentIndex()).preview
    click(b)
    assert window.tabs.count() == 2
    assert window.current == ("sheet", b)
    window.editor.insertPlainText("keep B")
    click(c, double=True)
    click(a)
    pump(app)
    assert window.tabs.tabData(window.tabs.currentIndex()).preview
    assert window.tabs.count() == 4
    click(b)
    assert window.tabs.count() == 4
    assert window.editor.toPlainText() == "keep B1+2"


def test_note_close_cancel_discard_and_save(window, app):
    window.new_note()
    window.editor.insertPlainText("text")
    labels = []
    clipped = []

    def choose(key=None):
        dialog = app.activeModalWidget()
        role = QMessageBox.ButtonRole.DestructiveRole
        discard = next(b for b in dialog.buttons() if dialog.buttonRole(b) == role)
        labels.append(discard.text().replace("&", ""))
        clipped.extend(b.text() for b in dialog.buttons() if b.width() < b.sizeHint().width())
        if key is None:
            discard.click()
        else:
            QTest.keyClick(dialog, key)

    QTimer.singleShot(0, lambda: choose(Qt.Key.Key_Escape))
    window.close_tab(1)
    assert window.tabs.count() == 2
    assert window.editor.toPlainText() == "text"
    QTimer.singleShot(0, lambda: choose(Qt.Key.Key_Return))
    window.close_tab(1)
    assert window.store.read("Untitled.txt") == "text"
    assert window.tabs.count() == 1
    window.new_note()
    window.editor.insertPlainText("discard me")
    window.set_language("uk")
    QTimer.singleShot(0, choose)
    window.close_tab(1)
    assert labels == ["Discard", "Discard", "Не зберігати"]
    assert not clipped
    assert window.tabs.count() == 1
    assert window.store.all_sheets() == ["Sheet.txt", "Untitled.txt"]


def test_open_path_reuses_tabs_and_saves_in_place(window, tmp_path):
    path = tmp_path / "outside.txt"
    path.write_bytes(b"\xef\xbb\xbfabc\r\n")
    path.chmod(0o644)
    window.open_path(path)
    window.editor.insertPlainText("before ")
    window._save_timer.timeout.emit()
    assert path.read_bytes() == b"\xef\xbb\xbfbefore abc\r\n"
    assert window.sidebar.tree.selectedItems() == []
    window.open_path(window.store.path("Sheet.txt"))
    assert window.tabs.count() == 2
    assert window.sidebar.tree.currentItem().text(0) == "Sheet"
    window.open_path(path)
    assert window.tabs.count() == 2
    window.editor.setPlainText("my edit")
    path.write_text("changed")
    window.tabs.setCurrentIndex(0)
    assert window.conflict_notice.isVisible()
    assert window.tabs.currentIndex() == 1
    assert window.editor.toPlainText() == "my edit"
    assert path.read_text() == "changed"
    window.conflict_notice.reload.click()
    assert window.editor.toPlainText() == "changed"


def test_missing_path_waits_for_explicit_save(window, tmp_path, monkeypatch):
    path = tmp_path / "new.txt"
    window.open_path(path)
    window.editor.insertPlainText("pending")
    window.open_path(path)
    window.tabs.setCurrentIndex(0)
    assert not path.exists()
    assert window.tabs.count() == 2
    window.tabs.setCurrentIndex(1)
    path.write_text("someone else")
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: None)
    window._actions["save"].trigger()
    assert path.read_text() == "someone else"
    assert window.editor.toPlainText() == "pending"
    path.unlink()
    window._actions["save"].trigger()
    assert path.read_text() == "pending"
    window.editor.insertPlainText("!")
    assert window.save_current()
    assert path.read_text() == "pending!"


def test_trash_and_restore_leave_no_stale_tabs(window):
    rel = window.store.create_sheet("Work", "Travel", "tickets")
    window.open_sheet(rel)
    window.trash(rel)
    assert window.tabs.count() == 1
    window.open_trashed("Travel.txt")
    window.restore("Travel.txt")
    assert window.current == ("sheet", rel)
    assert window.tabs.count() == 2


def test_close_button_after_tab_move(window, app):
    window.new_note()
    window.editor.insertPlainText("keep")
    bar = window.tabs
    bar.moveTab(1, 0)
    pump(app)
    QTest.mouseClick(bar.tabButton(1, bar.ButtonPosition.RightSide), Qt.MouseButton.LeftButton)
    assert window.editor.toPlainText() == "keep"
    assert bar.count() == 1


def test_failed_session_write_keeps_the_note_open(window, monkeypatch):
    def fail(*args):
        raise PermissionError("cannot save notes")

    window.new_note()
    window.editor.insertPlainText("unsaved")
    monkeypatch.setattr(sessions, "atomic_write", fail)
    assert not window.close()
    assert window.editor.toPlainText() == "unsaved"
    assert window.message_label.text() == "cannot save notes"


def test_reopen_note_with_a_leading_bom(window, open_window):
    window.new_note()
    window.editor.setPlainText("\ufeff\ufeffnonbreaking\u00a0space")
    assert sheet_text(window.editor.document()) == "\ufeffnonbreaking\u00a0space"
    assert window.close()
    restored = open_window(show=False)
    assert sheet_text(restored.editor.document()) == "\ufeffnonbreaking\u00a0space"


def test_outside_deletion_drops_the_closed_file_tab(window):
    window.store.create_sheet("", "Other")
    window.store.path("Sheet.txt").unlink()
    window._sidebar_changed()
    assert window.current == ("sheet", "Other.txt")
    assert window.tabs.count() == 1


def test_preview_stays_temporary_on_disk_reload(window):
    rel = window.store.create_sheet("", "Preview", "1")
    window.open_sheet(rel, preview=True)
    window.store.write(rel, "2")
    window._file_changed(str(window.store.path(rel)))
    assert window.editor.toPlainText() == "2"
    assert window.workspace.find("sheet", rel).preview


def test_navigation_does_not_change_the_inactive_highlight(window, app):
    tree = window.sidebar.tree
    other = window.store.create_sheet("", "Other", "5")
    window.sidebar.rebuild()
    original = tree.currentItem()
    tree.setFocus()
    tree.setCurrentItem(window.sidebar._find("sheet", other))
    window.editor.setFocus()
    pump(app)
    image = tree.viewport().grab().toImage()
    y = tree.visualItemRect(original).center().y()
    assert image.pixelColor(6, y) == tree.palette().alternateBase().color()


def test_reopen_deleted_external_keeps_document(window, tmp_path):
    path = tmp_path / "outside.txt"
    path.write_text("original")
    window.open_path(path)
    original = window.editor.document()
    window.tabs.setCurrentIndex(0)
    path.unlink()
    window.open_path(path)
    assert window.tabs.count() == 2
    assert window.editor.document() is original
    assert not window.editor.isReadOnly()
    assert window.editor.toPlainText() == "original"
    window.editor.insertPlainText("edited ")
    assert not window.save_current()
    assert not path.exists()
    window.conflict_notice.save_copy.click()
    assert window.store.read(window.current[1]) == "edited original"


def test_discard_skips_missing_sheet(window, monkeypatch):
    window.open_sheet(window.store.create_sheet("", "Gone"))
    window.new_note()
    window.editor.insertPlainText("discard")
    window.store.path("Gone.txt").unlink()
    monkeypatch.setattr(window, "_ask_save_note", lambda _: QMessageBox.ButtonRole.DestructiveRole)
    window.close_tab(2)
    assert window.current == ("sheet", "Sheet.txt")
    assert window.tabs.count() == 1


def test_closing_help_drops_missing_neighbor_from_tab_bar(window):
    window.open_help()
    window.store.path("Sheet.txt").unlink()
    window.close_tab(1)
    assert window.current == ("help", "")
    assert window.tabs.count() == 1
    assert window.tabs.tabData(0) is window.workspace.active


def test_failed_last_close_keeps_editor_attached(window, app, monkeypatch):
    doc = window.editor.document()
    with monkeypatch.context() as patch:
        patch.setattr(window, "_save_session", lambda: False)
        window.close_tab(0)
        assert window.tabs.count() == 1
        pump(app)
        assert window.editor.document() is doc
        window.editor.insertPlainText("still here")
    assert window.save_current()
    assert window.store.read("Sheet.txt").startswith("still here")


def test_protected_external_and_permission_change(window, tmp_path):
    path = tmp_path / "protected.txt"
    path.write_text("original")
    path.chmod(0o444)
    try:
        window.open_path(path)
        assert window.editor.isReadOnly()
        assert window.banner.isVisible()
        path.chmod(0o644)
        window.open_path(path)
        assert not window.editor.isReadOnly()
        window.editor.insertPlainText("edited ")
        path.chmod(0o444)
        assert not window.save_current()
        assert path.read_text() == "original"
        assert window.conflict_notice.save_copy.isVisible()
        window.conflict_notice.save_copy.click()
        assert window.store.read(window.current[1]) == "edited original"
    finally:
        path.chmod(0o644)


def test_deleted_note_directory_is_not_recreated(window, monkeypatch):
    window.open_sheet(window.store.create_sheet("Work", "Old"))
    window.new_note()
    window.editor.insertPlainText("text")
    window.trash("Work")
    monkeypatch.setattr(window, "_ask_text", lambda *_: ("Plans", True))
    assert window._save_explicit()
    assert window.current == ("sheet", "Plans.txt")
    assert not window.store.path("Work").exists()


def test_switch_workspaces_restores_each_layout(window, tmp_path, monkeypatch):
    def switch(root):
        def accept(dialog):
            dialog.sheets_dir.setText(str(root))
            return SettingsDialog.DialogCode.Accepted

        monkeypatch.setattr(SettingsDialog, "exec", accept)
        window.open_settings()
        assert window.store.root == root

    first = window.store.root
    second = tmp_path / "Other"
    window.open_sheet(window.store.create_sheet("Work", "Plans"))
    window.new_note()
    window.editor.insertPlainText("first note")
    window.tabs.moveTab(2, 0)
    window.sidebar._find("section", "").setExpanded(False)
    window.sidebar.search.setText("Plans")
    switch(second)
    assert window.tabs.count() == 1
    assert not window.sidebar.search.text()
    assert not window.sidebar.expanded
    assert window.sidebar._find("section", "").isExpanded()
    window.new_note()
    window.editor.insertPlainText("second note")
    switch(first)
    assert window.editor.toPlainText() == "first note"
    assert window.tabs.currentIndex() == 0
    assert window.tabs.count() == 3
    assert "Work" in window.sidebar.expanded
    switch(second)
    assert window.editor.toPlainText() == "second note"
    assert window.tabs.count() == 2


def test_titles_and_conflict_controls_fit(window, app):
    window.resize(720, 540)
    for directory in ("Work", "Home"):
        window.open_sheet(window.store.create_sheet(directory, "Budget"))
    assert "Home" in window.windowTitle()
    assert "Work" in window.tabs.tabText(1)
    assert "Home" in window.tabs.tabText(2)
    window.set_language("uk")
    window.editor.insertPlainText("local")
    window.store.write(window.current[1], "changed")
    assert not window.save_current()
    pump(app)
    assert window.width() == 720
    buttons = (
        window.conflict_notice.reload,
        window.conflict_notice.overwrite,
        window.conflict_notice.save_copy,
    )
    for button in buttons:
        assert button.isVisible()
        assert button.width() >= button.sizeHint().width()
        assert window.conflict_notice.rect().contains(button.geometry())
    window.conflict_notice.reload.click()


def test_close_skips_invalid_utf8_and_keeps_other_note(window, monkeypatch):
    window.new_note()
    window.editor.insertPlainText("keep")
    window.open_sheet(window.store.create_sheet("", "Bad"))
    window.new_note()
    window.editor.insertPlainText("discard")
    window.store.path("Bad.txt").write_bytes(b"\xff")
    monkeypatch.setattr(window, "_ask_save_note", lambda _: QMessageBox.ButtonRole.DestructiveRole)
    window.close_tab(3)
    assert window.editor.toPlainText() == "keep"
    assert window.tabs.count() == 3
