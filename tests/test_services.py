from unittest.mock import Mock

from PySide6.QtCore import QSettings

from calculon.controllers.sidebar import DIRECTORY, PINNED, SECTION, SidebarController
from calculon.engine import RateTable
from calculon.file_sync import Action, Decision, FileSyncService
from calculon.rates import STALE_AFTER, RatesService
from calculon.repositories.files import ExternalFiles
from calculon.repositories.rates import RateCache
from calculon.repositories.settings import SettingsRepository
from calculon.settings import COLOUR_SCHEMES, Settings, WindowState
from calculon.storage import SheetStore
from calculon.ui.theme import PALETTES
from calculon.workspace import EXTERNAL, Document, Workspace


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
    doc = Document(EXTERNAL, str(path), disk_text=original, editor_text="one\ntwo")
    sync = FileSyncService(workspace)
    result = sync.sync(doc, "one\nthree", Action.SAVE, None, lambda: None)
    assert result.decision == Decision.WRITE
    files.write.assert_called_once_with(path, "\ufeffone\r\nthree", original)


def test_rates_retry_uses_injected_clock_and_cache(app):
    cache = Mock(spec=RateCache)
    cache.load.return_value = RateTable(), 10
    clock = Mock(return_value=10 + STALE_AFTER)
    fetch = Mock()
    service = RatesService(["first", "second"], cache=cache, clock=clock, fetch=fetch)
    service.refresh_if_stale()
    fetch.assert_not_called()
    clock.return_value += 1
    service.refresh_if_stale()
    fetch.call_args.args[2](None, "offline")
    assert [call.args[1] for call in fetch.call_args_list] == ["first", "second"]
    cache.save.assert_not_called()
    table = RateTable()
    fetch.call_args.args[2](table, "")
    cache.save.assert_called_once_with(table, clock.return_value)
    assert service.table is table
    assert not service.busy and not service.error


def test_window_state_and_preferences_preserve_each_other(tmp_path):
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
