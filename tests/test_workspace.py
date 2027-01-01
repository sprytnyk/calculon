import json
import os
import shutil

import pytest

from calculon.documents import EXTERNAL, HELP, NOTE, SHEET, TRASHED, Document
from calculon.repositories import sessions
from calculon.repositories.files import StorageError, create_file
from calculon.repositories.sheets import SheetStore
from calculon.services.file_sync import Action, Conflict, Decision, decide
from calculon.services.sessions import Session
from calculon.services.workspace import Workspace


def open_session(root, directory):
    return Session(sessions.SessionRepository(root, directory))


@pytest.fixture
def workspace(tmp_path):
    return Workspace(SheetStore(tmp_path / "sheets"))


def test_create_directory_preserves_explicit_parent(workspace):
    assert workspace.create_directory("Work", "Reports") == "Work/Reports"
    assert workspace.create_directory("", "Personal") == "Personal"


def test_path_owner_survives_first_save_and_directory_move(workspace):
    store = workspace.store
    store.create_directory("", "Work")
    target = store.path("Work/Report.txt")
    doc = workspace.open_path(target)
    doc.note = "first"
    workspace.activate(doc)
    uid = doc.id
    assert workspace.open_path(target) is doc
    assert workspace.create_sheet("Work", "Report") == "Work/Report 2.txt"
    workspace.rename("Work", "Home")
    assert doc.target == store.path("Home/Report.txt")
    workspace.save_note(doc)
    assert doc.id == uid
    assert doc.identity == (SHEET, "Home/Report.txt")
    assert workspace.open_path(store.path(doc.key)) is doc
    assert workspace.read(doc) == "first"


def test_preview_replacement_and_independent_equal_files(workspace):
    first = workspace.sheet(workspace.create_sheet("", "A", "same"), preview=True)
    second = workspace.sheet(workspace.create_sheet("", "B", "same"), preview=True)
    workspace.activate(first)
    workspace.activate(second)
    assert workspace.documents == [second]
    second.preview = False
    workspace.activate(first)
    assert workspace.documents == [second, first]
    assert workspace.owner(workspace.store.path(first.key)) is first


def test_legacy_layout_migrates_notes_independently(workspace, tmp_path):
    session = open_session(workspace.root, tmp_path)
    records = [
        {"kind": "note", "key": "old", "note": "first", "position": None, "future": True},
        None,
        {"kind": "note", "key": "../../bad", "note": "second", "scroll": -42, "position": 2},
    ]
    session.path.write_text(json.dumps({"active": 2, "tabs": records}))
    active = session.restore(workspace, [])
    assert [doc.note for doc in workspace.documents] == ["first", "second"]
    assert active.note == "second" and active.position == 2 and active.scroll == 0
    assert workspace.documents[0].position == 0
    workspace.activate(active)
    session.save(workspace, {"Work"})
    assert "second" not in session.path.read_text()
    assert sorted(p.read_text() for p in session.notes_dir.iterdir()) == ["first", "second"]
    again = Workspace(workspace.store)
    reopened = open_session(workspace.root, tmp_path)
    assert reopened.restore(again, []).id == active.id
    assert reopened.expanded == {"Work"}


def test_restore_v1_7_1_tabs_and_draft(workspace, tmp_path):
    sheet = workspace.create_sheet("", "Welcome")
    workspace.create_directory("", "Work")
    session = open_session(workspace.root, tmp_path)
    uid = "1eb78ce313254e089b9e585758ccde22"
    tabs = [
        {"kind": "sheet", "key": "Welcome.txt", "id": "7182464461ad401f90f7eec35e7ac361"},
        {"kind": "note", "key": uid, "id": uid, "directory": "Work"},
    ]
    session.path.write_text(json.dumps({"active": 1, "tabs": tabs, "expanded": ["Work"]}))
    notes = workspace.root / ".notes"
    notes.mkdir()
    text = "Чернетка 📚\n1 + 2"
    (notes / f"{uid}.txt").write_text(text, encoding="utf-8", newline="")

    active = session.restore(workspace, [sheet])
    welcome, draft = workspace.documents
    assert welcome.identity == (SHEET, sheet)
    assert active is draft
    assert draft.note == text
    assert draft.directory == "Work"
    assert session.expanded == {"Work"}


def test_copying_sheets_recovers_notes_without_the_local_layout(workspace, tmp_path):
    session = open_session(workspace.root, tmp_path / "local")
    sheet = workspace.create_sheet("", "Budget")
    workspace.activate(workspace.sheet(sheet))
    workspace.activate(Document(NOTE, note="Train tickets\n2 × 850"))
    session.save(workspace, {"Work"})

    backup = shutil.copytree(workspace.root, tmp_path / "backup")
    restored = Workspace(SheetStore(backup))
    sheets = restored.prepare_sheets()
    other = open_session(restored.root, tmp_path / "other")
    note = other.restore(restored, sheets)
    assert note is not None and note.note == "Train tickets\n2 × 850"
    assert restored.documents == [note]
    assert sheets == [sheet]
    assert restored.store.search("tickets") == []
    assert [node.rel for node in restored.store.tree().children] == [sheet]
    assert (backup / ".notes" / f"{note.id}.txt").read_text(encoding="utf-8") == note.note
    assert session.path.parent == tmp_path / "local"
    assert not list(backup.rglob("tabs-*.json"))
    assert other.expanded is None


def test_notes_stay_inside_the_sheets_directory(workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (workspace.root / ".notes").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Cannot create a directory link")
    other = outside / ("a" * 32 + ".txt")
    other.write_text("other directory")
    session = open_session(workspace.root, tmp_path)
    assert session.restore(workspace, []) is None
    assert isinstance(session.read_error, OSError)
    workspace.activate(Document(NOTE, note="local"))
    with pytest.raises(OSError):
        session.save(workspace, set())
    assert list(outside.iterdir()) == [other]


@pytest.mark.parametrize("action", ["discard", "save", "edit", "clear and edit"])
def test_sync_keeps_a_note_changed_on_another_device(workspace, tmp_path, action):
    session = open_session(workspace.root, tmp_path / "first")
    note = Document(NOTE, note="original")
    workspace.activate(note)
    session.save(workspace, set())
    other = open_session(workspace.root, tmp_path / "second")
    second = Workspace(workspace.store)
    remote = other.restore(second, [])
    assert remote.note == "original"
    remote.note = "other device"
    other.save(second, set())
    if action == "clear and edit":
        note.note = ""
        session.save(workspace, set())
    if action in ("edit", "clear and edit"):
        note.note = "local edit"
    elif action == "save":
        workspace.save_note(note, "Copy")
    session.save(workspace, set(), closing=note if action == "discard" else None)
    recovered = Workspace(workspace.store)
    open_session(workspace.root, tmp_path / "first").restore(
        recovered, workspace.store.all_sheets()
    )
    expected = {"other device"}
    if action in ("edit", "clear and edit"):
        expected.add("local edit")
    assert {doc.note for doc in recovered.documents if doc.kind == NOTE} == expected


def test_reordering_and_closing_only_touch_relevant_notes(workspace, tmp_path, monkeypatch):
    session = open_session(workspace.root, tmp_path)
    for label in ("one", "two"):
        workspace.activate(Document(NOTE, note=label))
    session.save(workspace, set())
    writes = []
    write = sessions.atomic_write

    def record(path, text):
        writes.append(path)
        write(path, text)

    monkeypatch.setattr(sessions, "atomic_write", record)
    workspace.move_tab(0, 1)
    session.save(workspace, set())
    assert writes == [session.path]
    session.save(workspace, set(), closing=workspace.active)
    assert [p.read_text() for p in session.notes_dir.iterdir()] == ["one"]


def test_damaged_layout_keeps_original_bytes_and_recovers_notes(workspace, tmp_path):
    session = open_session(workspace.root, tmp_path)
    workspace.activate(Document(NOTE, note="keep"))
    session.save(workspace, set())
    session.path.write_bytes(b'{"tabs": [')
    restored = Workspace(workspace.store)
    reopened = open_session(workspace.root, tmp_path)
    assert reopened.restore(restored, []).note == "keep"
    reopened.save(restored, set())
    assert [p.read_bytes() for p in tmp_path.glob("*.bak")] == [b'{"tabs": [']


def test_failed_layout_read_prevents_replacement(workspace, tmp_path, monkeypatch):
    def fail(path):
        raise PermissionError("blocked")

    session = open_session(workspace.root, tmp_path)
    session.path.write_text("original")
    with monkeypatch.context() as patch:
        patch.setattr(type(session.path), "read_bytes", fail)
        session.restore(workspace, [])
        assert isinstance(session.read_error, PermissionError)
    workspace.activate(Document(NOTE, note="new"))
    session.save(workspace, set())
    assert session.path.read_text() == "original"
    assert [p.read_text() for p in session.notes_dir.iterdir()] == ["new"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="Requires named pipes")
def test_named_pipe_never_read(workspace, tmp_path, monkeypatch):
    path = tmp_path / "pipe"
    os.mkfifo(path)
    monkeypatch.setattr(type(path), "read_text", lambda *_a, **_kw: pytest.fail("read a pipe"))
    with pytest.raises(StorageError):
        workspace.read(workspace.open_path(path))


def test_first_save_never_publishes_incomplete_data(tmp_path):
    target = tmp_path / "new.txt"
    with pytest.raises(UnicodeEncodeError):
        create_file(target, "invalid\ud800")
    assert not list(tmp_path.iterdir())
    create_file(target, "complete")
    with pytest.raises(FileExistsError):
        create_file(target, "later")
    assert target.read_text() == "complete"


def test_overwrite_applies_only_to_the_offered_version():
    doc = Document(SHEET, "A.txt", disk_text="old", editor_text="old")
    conflict = Conflict("other")
    assert decide(doc, "edit", "other", Action.OVERWRITE, conflict) == Decision.WRITE
    assert decide(doc, "edit", "third", Action.OVERWRITE, conflict) == Decision.CHANGED_AGAIN
    assert decide(doc, "edit", None, Action.OVERWRITE, conflict) == Decision.CHANGED_AGAIN


def test_one_unreadable_note_does_not_hide_the_rest(workspace, tmp_path):
    session = open_session(workspace.root, tmp_path)
    for label in ("damaged", "healthy"):
        workspace.activate(Document(NOTE, note=label))
    session.save(workspace, set())
    damaged = session.notes_dir / f"{workspace.documents[0].id}.txt"
    damaged.write_bytes(b"\xff")
    reopened = open_session(workspace.root, tmp_path)
    restored = Workspace(workspace.store)
    healthy = reopened.restore(restored, [])
    assert healthy.note == "healthy"
    assert isinstance(reopened.read_error, UnicodeDecodeError)
    reopened.save(restored, set(), closing=healthy)
    assert damaged.read_bytes() == b"\xff"
    again = Workspace(workspace.store)
    assert open_session(workspace.root, tmp_path).restore(again, []) is None


def test_rename_directory_with_two_pending_notes(workspace):
    workspace.create_directory("", "A")
    for directory in ("A", "B"):
        note = workspace.open_path(workspace.root / directory / "Report.txt")
        note.note = directory
        workspace.activate(note)
    workspace.rename("A", "B")
    target = workspace.root / "B" / "Report.txt"
    assert workspace.owner(target).note == "B"
    assert [doc.target for doc in workspace.documents].count(target) == 1
    unnamed = next(doc for doc in workspace.documents if not doc.target)
    assert unnamed.directory == "B"
    workspace.save_note(unnamed, "Report")
    workspace.save_note(workspace.owner(target))
    assert {workspace.store.read(rel) for rel in workspace.store.all_sheets()} == {"A", "B"}


def test_restore_frees_pending_note_without_losing_text(workspace, tmp_path):
    rel = workspace.create_sheet("", "Report", "original")
    workspace.trash(rel)
    note = workspace.open_path(workspace.root / rel)
    note.note = "work in progress"
    workspace.activate(note)
    assert workspace.restore(rel) == rel
    assert note.target is None
    original = workspace.sheet(rel)
    assert workspace.read(original) == "original"
    workspace.activate(original)
    open_session(workspace.root, tmp_path).save(workspace, set())
    restored = Workspace(workspace.store)
    active = open_session(workspace.root, tmp_path).restore(restored, [rel])
    assert active.identity == (SHEET, rel)
    assert restored.owner(workspace.root / rel) is active
    assert restored.find(NOTE, note.id).note == "work in progress"


def test_inaccessible_target_keeps_draft_but_direct_open_reports_error(
    workspace, tmp_path, monkeypatch
):
    target = tmp_path / "offline.txt"
    path_type = type(target)
    stat = path_type.stat

    def blocked(path, *args, **kwargs):
        if path == target:
            raise PermissionError("offline")
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(path_type, "stat", blocked)
    with pytest.raises(PermissionError):
        workspace.open_path(target)
    draft = Document(NOTE, str(target), note="keep this")
    assert workspace.reopen(draft, set())
    assert draft.target == target
    assert draft.note == "keep this"


def test_reopen_mixed_tabs_keeps_one_owner_per_file(workspace, tmp_path):
    sheet = workspace.create_sheet("", "Sheet")
    old = workspace.create_sheet("", "Old")
    workspace.trash(old)
    outside = tmp_path / "Outside.txt"
    outside.write_text("external")
    session = open_session(workspace.root, tmp_path)
    records = [
        {"kind": SHEET, "key": sheet},
        {"kind": EXTERNAL, "key": str(workspace.root / sheet)},
        {"kind": SHEET, "key": old},
        {"kind": EXTERNAL, "key": str(outside)},
        {"kind": EXTERNAL, "key": str(tmp_path / "missing")},
        {"kind": TRASHED, "key": old},
        {"kind": TRASHED, "key": "../Sheet.txt"},
        {"kind": HELP},
        {"kind": "unknown"},
    ]
    session.path.write_text(json.dumps({"active": 5, "tabs": records}))
    active = session.restore(workspace, [sheet])
    assert active is workspace.trashed_sheet(old)
    assert [doc.identity for doc in workspace.documents] == [
        (SHEET, sheet),
        (EXTERNAL, str(outside)),
        (TRASHED, old),
        (HELP, ""),
    ]


@pytest.mark.parametrize("restart", [True, False])
def test_sheet_appears_at_an_unsaved_notes_path(workspace, tmp_path, restart):
    target = workspace.root / "Plan.txt"
    note = workspace.open_path(target)
    note.note = "keep this"
    workspace.activate(note)
    open_session(workspace.root, tmp_path).save(workspace, set())
    target.write_text("separate file")
    if restart:
        workspace = Workspace(workspace.store)
        note = open_session(workspace.root, tmp_path).restore(workspace, [target.name])
    sheet = workspace.sheet(target.name)
    workspace.activate(sheet)
    assert note.target is None
    assert note.note == "keep this"
    assert workspace.owner(target) is sheet
    assert workspace.read(sheet) == "separate file"


def test_trash_directory_preserves_pending_notes_and_releases_files(workspace):
    workspace.create_directory("", "Work")
    path = workspace.root / "Work" / "file.md"
    path.write_text("text")
    workspace.activate(workspace.open_path(path))
    note = workspace.open_path(path.with_suffix(".txt"))
    note.note = "keep"
    workspace.activate(note)
    workspace.trash("Work")
    assert workspace.documents == [note]
    assert note.target is None
    workspace.save_note(note, "Plan")
    assert workspace.store.read("Plan.txt") == "keep"
