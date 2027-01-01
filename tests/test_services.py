from unittest.mock import Mock

from calculon.controllers.sidebar import DIRECTORY, PINNED, SECTION, SidebarController
from calculon.documents import EXTERNAL
from calculon.repositories.files import ExternalFiles
from calculon.repositories.sheets import SheetStore
from calculon.services.file_sync import Action, Decision, FileSyncService
from calculon.services.settings import COLOUR_SCHEMES, Settings, WindowState
from calculon.services.workspace import Workspace


def test_heading_keeps_destination_across_rename_and_trash(tmp_path):
    workspace = Workspace(SheetStore(tmp_path))
    sidebar = SidebarController.for_store(workspace.store, workspace.creation)
    work = workspace.create_directory("", "Work")
    key = workspace.create_sheet(work, "Budget")
    sidebar.select(PINNED, key)
    sidebar.select(SECTION, PINNED)
    workspace.rename(work, "Renamed")
    assert workspace.new_note().directory == "Renamed"
    assert workspace.new_note("").directory == ""
    sidebar.select(DIRECTORY, "Renamed")
    workspace.trash("Renamed")
    assert workspace.new_note().directory == ""
    assert workspace.create_sheet(None, "Tasks") == "Tasks.txt"


def test_external_save_preserves_original_line_endings_and_checks_disk_text(tmp_path):
    files = Mock(spec=ExternalFiles)
    workspace = Workspace(SheetStore(tmp_path), external=files)
    path = tmp_path / "Budget.md"
    original = "\ufeffone\r\ntwo"
    files.read.return_value = original
    files.exists.return_value = True
    files.is_file.return_value = True
    files.writable.return_value = True
    doc = workspace.open_path(path)
    assert doc.kind == EXTERNAL
    assert workspace.reopen(doc, set())
    sync = FileSyncService(workspace)
    assert not sync.mark_synced(doc, "one\ntwo", original)
    result = sync.sync(doc, "one\nthree", Action.SAVE, None, lambda: None)
    assert result.decision == Decision.WRITE
    files.write.assert_called_once_with(path, "\ufeffone\r\nthree", original)


def test_window_state_and_preferences_preserve_each_other(tmp_path):
    from PySide6.QtCore import QSettings

    from calculon.repositories.settings import SettingsRepository
    from calculon.ui.theme import PALETTES

    store = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    repository = SettingsRepository(store)
    store.setValue("unrelated", "unchanged")
    assert set(COLOUR_SCHEMES) == set(PALETTES)
    state = WindowState(b"geometry", b"splitter", False, True)
    for colour in COLOUR_SCHEMES:
        preferences = Settings(colours=colour, font_size=22, vim_mode=True)
        preferences.save(repository)
        state.save(repository)
        assert Settings.load(repository) == preferences
        assert WindowState.load(repository) == state
        assert store.value("unrelated") == "unchanged"
