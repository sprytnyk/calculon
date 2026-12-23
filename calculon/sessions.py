import json
import re
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .storage import (
    NOTES_DIR,
    SheetChangedError,
    StorageError,
    atomic_write,
    create_file,
    read_file,
)
from .syntax import SyntaxChoice
from .workspace import NOTE, SHEET, Document, Workspace


def _position(value) -> int:
    return value if type(value) is int and 0 <= value < 2**31 else 0


def _valid_id(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


class Session:
    def __init__(self, root: Path, directory: Path):
        name = sha256(str(root.resolve()).encode()).hexdigest()[:20]
        self.path = directory / f"tabs-{name}.json"
        self._notes_dir = root / NOTES_DIR
        self._saved: dict[str, str] = {}
        self.read_error: OSError | UnicodeError | None = None
        self.expanded: set[str] | None = None

    def _layout(self) -> dict:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            state = json.loads(raw)
        except ValueError:
            state = None
        if isinstance(state, dict) and isinstance(state.get("tabs"), list):
            return state
        backup = self.path.with_suffix(f".{uuid4().hex}.bak")
        backup.write_bytes(raw)
        return {}

    @property
    def notes_dir(self) -> Path:
        if self._notes_dir.is_symlink() or self._notes_dir.is_junction():
            raise StorageError(f"Cannot use a link for notes: {self._notes_dir}")
        return self._notes_dir

    def _read_notes(self) -> None:
        try:
            paths = list(self.notes_dir.iterdir())
        except FileNotFoundError:
            return
        except OSError as exc:
            self.read_error = exc
            return
        for path in paths:
            if path.suffix != ".txt" or not _valid_id(path.stem) or path.is_symlink():
                continue
            try:
                self._saved[path.stem] = read_file(path, external=True)
            except (OSError, UnicodeDecodeError) as exc:
                self.read_error = exc

    def _save_note(self, doc: Document) -> None:
        previous = self._saved.get(doc.id)
        if previous == doc.note:
            return
        directory = self.notes_dir
        path = directory / f"{doc.id}.txt"
        try:
            if previous is None:
                directory.mkdir(exist_ok=True)
                create_file(path, doc.note)
            else:
                atomic_write(path, doc.note, previous)
        except FileExistsError, SheetChangedError:
            uid = uuid4().hex
            create_file(directory / f"{uid}.txt", doc.note)
            self._saved.pop(doc.id, None)
            doc.id = uid
            if not doc.target:
                doc.key = uid
        self._saved[doc.id] = doc.note

    def _remove_note(self, uid: str) -> None:
        path = self.notes_dir / f"{uid}.txt"
        try:
            if read_file(path, external=True) == self._saved[uid]:
                path.unlink()
        except FileNotFoundError:
            pass
        del self._saved[uid]

    def _document(self, item: dict, used: set[str]) -> Document | None:
        kind = item.get("kind")
        key = item.get("key", "")
        if not isinstance(key, str) or "\x00" in key:
            return None
        uid = item.get("id", key if kind == NOTE else None)
        if not _valid_id(uid) or uid in used or (kind != NOTE and uid in self._saved):
            uid = uuid4().hex
        doc = Document(kind, key, id=uid)
        doc.position = _position(item.get("position"))
        doc.scroll = _position(item.get("scroll"))
        if isinstance(syntax := item.get("syntax", ""), str):
            doc.syntax = SyntaxChoice(syntax, item.get("syntax_paused") is True)
        doc.preview = kind == SHEET and item.get("preview") is True
        if kind != NOTE:
            return doc

        text = self._saved.get(uid, item.get("note"))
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
        try:
            state = self._layout()
        except OSError as exc:
            self.read_error = exc
            state = {}
        expanded = state.get("expanded")
        if isinstance(expanded, list):
            self.expanded = {key for key in expanded if isinstance(key, str)}
        self._read_notes()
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
        for uid, text in self._saved.items():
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
                self._save_note(doc)
                notes.add(doc.id)
            tabs.append(
                dict(
                    id=doc.id,
                    kind=doc.kind,
                    key=doc.key,
                    directory=doc.directory,
                    position=doc.position,
                    scroll=doc.scroll,
                    syntax=doc.syntax.key,
                    syntax_paused=doc.syntax.paused,
                    preview=doc.preview,
                )
            )
        if not self.read_error:
            layout = {"active": active, "tabs": tabs, "expanded": sorted(expanded)}
            atomic_write(self.path, json.dumps(layout, ensure_ascii=False))
        for uid in self._saved.keys() - notes:
            self._remove_note(uid)
