from pathlib import Path
from uuid import uuid4

from .repositories.sessions import SessionRepository, valid_id
from .workspace import NOTE, SHEET, Document, Workspace


def _position(value) -> int:
    return value if type(value) is int and 0 <= value < 2**31 else 0


class Session:
    def __init__(self, root: Path, directory: Path, *, repository: SessionRepository | None = None):
        self.repository = (
            repository if repository is not None else SessionRepository(root, directory)
        )
        self.expanded: set[str] | None = None

    @property
    def notes_dir(self) -> Path:
        return self.repository.notes_dir

    @property
    def path(self) -> Path:
        return self.repository.path

    @property
    def read_error(self) -> OSError | UnicodeError | None:
        return self.repository.read_error

    def _document(self, item: dict, used: set[str]) -> Document | None:
        kind = item.get("kind")
        key = item.get("key", "")
        if not isinstance(key, str) or "\x00" in key:
            return None
        uid = item.get("id", key if kind == NOTE else None)
        if not valid_id(uid) or uid in used or (kind != NOTE and uid in self.repository.notes):
            uid = uuid4().hex
        doc = Document(kind, key, id=uid)
        doc.position = _position(item.get("position"))
        doc.scroll = _position(item.get("scroll"))
        doc.preview = kind == SHEET and item.get("preview") is True
        if kind != NOTE:
            return doc

        text = self.repository.notes.get(uid, item.get("note"))
        if isinstance(text, str):
            doc.note = text
        elif self.read_error:
            return None
        directory = item.get("directory")
        if isinstance(directory, str) and "\x00" not in directory:
            path = Path(directory)
            if not path.is_absolute() and ".." not in path.parts:
                doc.directory = directory
        return doc

    def restore(self, workspace: Workspace, sheets: list[str]) -> Document | None:
        state = self.repository.read_layout()
        expanded = state.get("expanded")
        if isinstance(expanded, list):
            self.expanded = {key for key in expanded if isinstance(key, str)}
        self.repository.read_notes()
        active = None
        available = set(sheets)
        used = set()
        for index, item in enumerate(state.get("tabs", [])):
            if not isinstance(item, dict):
                continue
            doc = self._document(item, used)
            if doc is None or not workspace.reopen(doc, available):
                continue
            used.add(doc.id)
            if index == state.get("active"):
                active = doc
        for uid, text in self.repository.notes.items():
            if uid not in used and text:
                workspace.reopen(Document(NOTE, id=uid, note=text), available)
        return active or next(iter(workspace.documents), None)

    def save(
        self, workspace: Workspace, expanded: set[str], *, closing: Document | None = None
    ) -> None:
        tabs = []
        active = 0
        notes = set()
        for doc in workspace.documents:
            if doc is closing:
                continue
            if doc is workspace.active:
                active = len(tabs)
            if doc.kind == NOTE and doc.note:
                uid = self.repository.save_note(doc.id, doc.note)
                if uid != doc.id:
                    doc.id = uid
                    if not doc.target:
                        doc.key = uid
                notes.add(doc.id)
            tabs.append(
                {
                    "id": doc.id,
                    "kind": doc.kind,
                    "key": doc.key,
                    "directory": doc.directory,
                    "position": doc.position,
                    "scroll": doc.scroll,
                    "preview": doc.preview,
                }
            )
        if not self.read_error:
            layout = {"active": active, "tabs": tabs, "expanded": sorted(expanded)}
            self.repository.write_layout(layout)
        for uid in self.repository.notes.keys() - notes:
            self.repository.remove_note(uid)
