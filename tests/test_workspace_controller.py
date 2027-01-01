from unittest.mock import Mock

from calculon.controllers.workspace import WorkspaceController
from calculon.documents import NOTE
from calculon.repositories.sessions import SessionRepository
from calculon.repositories.sheets import SheetStore
from calculon.services.file_sync import Action, Decision
from calculon.services.sessions import Session
from calculon.services.workspace import Workspace


def open_controller(root):
    store = SheetStore(root / "sheets")
    session = Session(SessionRepository(store.root, root / "state"))
    return WorkspaceController(Workspace(store), session, Mock())


def test_overwrite_confirms_the_version_the_user_saw(tmp_path):
    controller = open_controller(tmp_path)
    workspace = controller.workspace
    key = workspace.create_sheet("", "Budget", "original")
    doc = workspace.sheet(key, preview=True)
    controller.activate(doc, "original", None)
    controller.mark_synced("original", "original")
    assert not controller.edit(lambda: "original")
    assert doc.preview
    assert controller.edit(lambda: "local")
    assert not doc.preview
    watch = Mock()
    workspace.store.write(key, "first")
    controller.sync("local", Action.WATCH, watch)
    workspace.store.write(key, "second")
    controller.sync("local", Action.WATCH, watch)
    assert controller.conflict.disk_text == "first"
    assert controller.sync("local", Action.OVERWRITE, watch).decision == Decision.CHANGED_AGAIN
    assert workspace.store.read(key) == "second"
    assert controller.conflict.disk_text == "second"
    assert controller.sync("local", Action.OVERWRITE, watch).decision == Decision.WRITE
    assert workspace.store.read(key) == "local"
    assert controller.conflict is None


def test_switching_roots_keeps_drafts_and_destinations_separate(tmp_path):
    first, other = tmp_path / "first", tmp_path / "other"
    controller = open_controller(first)
    workspace = controller.workspace
    workspace.create_directory("", "Work")
    controller.activate(workspace.new_note(), "", None)
    controller.edit(lambda: "train tickets")
    controller.remember_position(3, 0)
    controller.sidebar.expanded.add("Work")
    controller.save_session(None)

    second = open_controller(other)
    assert second.restore_session([]) is None
    assert second.workspace.new_note().directory == ""
    reopened = open_controller(first)
    note = reopened.restore_session([])
    assert (note.kind, note.note, note.position) == (NOTE, "train tickets", 3)
    assert reopened.sidebar.expanded == {"Work"}
    reopened.workspace.save_note(note, "Travel")
    assert (first / "sheets" / "Work" / "Travel.txt").read_bytes() == b"train tickets"
    assert second.workspace.store.all_sheets() == []
