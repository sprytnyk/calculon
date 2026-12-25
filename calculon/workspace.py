from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from .repositories.files import ExternalFiles
from .services.creation import CreationService
from .storage import (
    EXT,
    SheetStore,
    StorageError,
    sheet_file_text,
)

NOTE = "note"
EXTERNAL = "external"
SHEET = "sheet"
HELP = "help"
TRASHED = "trashed"
FILES = (SHEET, EXTERNAL)


WELCOME = (
    "# My first sheet\n"
    "// Type a line, get an answer on the right. Help is in the sidebar.\n"
    "\n"
    "groceries = $45\n"
    "rent = €900 in USD\n"
    "20% off $80\n"
    "total\n"
)


def inside(key: str, rel: str) -> bool:
    return key == rel or key.startswith(rel + "/")


@dataclass(eq=False)
class Document:
    kind: str
    key: str = ""
    id: str = field(default_factory=lambda: uuid4().hex)
    directory: str = ""
    note: str = ""
    position: int = 0
    scroll: int = 0
    preview: bool = False
    disk_text: str | None = None
    editor_text: str = ""

    def __post_init__(self):
        if self.kind == NOTE and not self.key:
            self.key = self.id

    @property
    def identity(self) -> tuple[str, str]:
        return self.kind, self.key

    @property
    def target(self) -> Path | None:
        if self.kind not in (NOTE, EXTERNAL):
            return None
        path = Path(self.key)
        return path if path.is_absolute() else None

    def file_text(self, text: str, original: str | None) -> str:
        if self.kind == EXTERNAL and original:
            if "\r\n" in original:
                text = text.replace("\n", "\r\n")
            if original.startswith("\ufeff"):
                return "\ufeff" + text
        return sheet_file_text(text)


class Workspace:
    def __init__(self, store: SheetStore, *, external: ExternalFiles | None = None):
        self.store = store
        self.external = external if external is not None else ExternalFiles()
        self.creation = CreationService(store)
        self.root = store.root.resolve()
        self.documents: list[Document] = []
        self.active: Document | None = None
        self.history: list[str] = []
        self.history_index = -1

    @classmethod
    def open(cls, directory: str) -> tuple[Workspace, list[str]]:
        if not directory:
            raise StorageError("no sheets directory chosen")
        workspace = cls(SheetStore(Path(directory).expanduser()))
        store = workspace.store
        sheets = store.all_sheets()
        if not sheets and not store.trashed() and not store.meta["order"]:
            sheets = [workspace.create_sheet("", "Welcome", WELCOME)]
        return workspace, sheets

    def initial_sheet(self, sheets: list[str], last: str) -> tuple[Document, str] | None:
        for attempt in range(2):
            if attempt:
                sheets = self.store.all_sheets()
            if last and last in sheets:
                rel = last
            elif pinned := self.store.pinned():
                rel = pinned[0].rel
            elif sheets:
                rel = sheets[0]
            else:
                break
            try:
                text = self.store.read(rel)
            except FileNotFoundError:
                continue
            return self.sheet(rel), text
        return None

    def find(self, kind: str, key: str) -> Document | None:
        return next((d for d in self.documents if d.identity == (kind, key)), None)

    def path(self, doc: Document) -> Path | None:
        return self.root / doc.key if doc.kind == SHEET else doc.target

    def owner(self, path: Path) -> Document | None:
        return next((d for d in self.documents if self.path(d) == path), None)

    def _preview(self) -> Document | None:
        return next((doc for doc in self.documents if doc.preview), None)

    def file_identity(self, path: Path) -> tuple[str, str]:
        if path.is_relative_to(self.root):
            rel = path.relative_to(self.root)
            if rel.name.endswith(EXT) and not any(part.startswith(".") for part in rel.parts):
                return SHEET, rel.as_posix()
        return EXTERNAL, str(path)

    def _detach_note(self, doc: Document) -> None:
        path = doc.target
        if path and path.is_relative_to(self.root) and path.parent.is_dir():
            doc.directory = (
                path.parent.relative_to(self.root).as_posix() if path.parent != self.root else ""
            )
        doc.key = doc.id

    def _release_targets(self, destination: Path) -> None:
        for doc in self.documents:
            path = doc.target
            if doc.kind == NOTE and path and path.is_relative_to(destination) and path.exists():
                self._detach_note(doc)

    def reopen(self, doc: Document, sheets: set[str]) -> bool:
        if doc.kind == NOTE:
            if target := doc.target:
                path = target.resolve()
                doc.key = str(path)
                if path.exists() or self.owner(path):
                    self._detach_note(doc)
            else:
                doc.key = doc.id
        elif doc.kind == SHEET:
            if doc.key not in sheets:
                return False
            doc.preview = doc.preview and self._preview() is None
        elif doc.kind == EXTERNAL:
            target = doc.target
            if not target or not target.is_file():
                return False
            doc.kind, doc.key = self.file_identity(target.resolve())
        elif doc.kind == TRASHED:
            key = Path(doc.key)
            if key.is_absolute() or ".." in key.parts or not (self.store.trash_dir / key).is_file():
                return False
        elif doc.kind == HELP:
            doc.key = ""
        else:
            return False
        path = self.path(doc)
        if self.find(*doc.identity) or (path and self.owner(path)):
            return False
        self.documents.append(doc)
        return True

    def new_note(self, directory: str | None = None) -> Document:
        return Document(NOTE, directory=self.creation.destination(directory))

    def help_sheet(self) -> Document:
        return self.find(HELP, "") or Document(HELP)

    def trashed_sheet(self, name: str) -> Document:
        return self.find(TRASHED, name) or Document(TRASHED, name)

    def sheet(self, rel: str, *, preview: bool = False) -> Document:
        path = self.store.path(rel)
        doc = self.owner(path)
        if doc and doc.kind == NOTE and path.is_file():
            self._detach_note(doc)
            doc = None
        return doc or Document(SHEET, self.store.rel(path), preview=preview)

    def open_path(self, path: Path) -> Document:
        path = path.resolve()
        if doc := self.owner(path):
            return doc
        try:
            path.stat()
        except FileNotFoundError:
            return Document(NOTE, str(path))
        kind, key = self.file_identity(path)
        return Document(kind, key)

    def read(self, doc: Document) -> str:
        if doc.kind == EXTERNAL:
            return self.external.read(Path(doc.key))
        if doc.kind == TRASHED:
            return self.store.read_trashed(doc.key)
        if doc.kind == NOTE:
            return sheet_file_text(doc.note)
        return self.store.read(doc.key)

    def write(self, doc: Document, text: str, expected: str) -> None:
        if doc.kind == EXTERNAL:
            self.external.write(Path(doc.key), doc.file_text(text, expected), expected)
        else:
            self.store.write(doc.key, text, expected_text=expected)

    def activate(self, doc: Document, *, history_index: int | None = None) -> None:
        if doc not in self.documents:
            preview = self._preview() if doc.preview else None
            if preview is not None:
                self.documents[self.documents.index(preview)] = doc
            else:
                self.documents.append(doc)
        self.active = doc
        if doc.kind == NOTE:
            self.creation.select_directory(doc.directory)
        if doc.kind != SHEET:
            return
        self.creation.select_sheet(doc.key)
        if history_index is not None:
            self.history_index = history_index
        elif self.history_index < 0 or self.history[self.history_index] != doc.key:
            self.history_index += 1
            self.history[self.history_index :] = [doc.key]

    def history_entries(self, forward: bool):
        if forward:
            indices = range(self.history_index + 1, len(self.history))
        else:
            on_sheet = self.active and self.active.kind == SHEET
            indices = range(self.history_index - 1 if on_sheet else self.history_index, -1, -1)
        for index in indices:
            key = self.history[index]
            if self.active and self.active.identity == (SHEET, key):
                continue
            if self.store.path(key).is_file():
                yield index, key

    def move_tab(self, start: int, end: int) -> None:
        self.documents.insert(end, self.documents.pop(start))

    def neighbors(self, doc: Document) -> list[Document]:
        index = self.documents.index(doc)
        return self.documents[index + 1 :] + self.documents[:index][::-1]

    def remove(self, doc: Document) -> None:
        self.documents.remove(doc)
        if self.active is doc:
            self.active = None

    def _remove_under(self, kind: str, rel: str = "") -> None:
        for doc in self.documents.copy():
            if doc.kind == kind and (not rel or inside(doc.key, rel)):
                self.remove(doc)

    def create_sheet(self, directory: str | None, name: str, text: str = "") -> str:
        reserved = {path for d in self.documents if (path := self.path(d))}
        return self.creation.create_sheet(directory, name, text, reserved)

    def create_directory(self, parent: str | None, name: str) -> str:
        rel = self.creation.create_directory(parent, name)
        self._release_targets(self.root / rel)
        return rel

    def save_copy(self, doc: Document, name: str, text: str) -> None:
        directory = doc.key.rpartition("/")[0] if doc.kind == SHEET else ""
        doc.key = self.create_sheet(directory, name, text)
        doc.kind = SHEET
        doc.preview = False
        doc.disk_text = sheet_file_text(text)

    def save_note(self, doc: Document, name: str = "") -> None:
        text = sheet_file_text(doc.note)
        if path := doc.target:
            self.external.create(path, text)
            doc.kind, doc.key = self.file_identity(path)
        else:
            doc.key = self.create_sheet(doc.directory, name, doc.note)
            doc.kind = SHEET
        doc.disk_text = text
        doc.note = doc.directory = ""

    def rename(self, rel: str, name: str) -> str:
        new = self.store.rename(rel, name)
        self._relocate(rel, new)
        return new

    def move_item(
        self, rel: str, directory: str, index: int | None = None, *, unpin: bool = False
    ) -> str:
        new = self.store.move(rel, directory, index, unpin=unpin)
        if new != rel:
            self._relocate(rel, new)
        return new

    def trash(self, rel: str) -> None:
        self.store.trash(rel)
        self._relocate(rel, None)

    def restore(self, name: str) -> str | None:
        rel = self.store.restore(name)
        self._release_targets(self.root / rel)
        active = self.active
        self._remove_under(TRASHED, name)
        if active and active.kind == TRASHED and active.key.startswith(name + "/"):
            return rel + active.key[len(name) :]
        if rel.endswith(EXT) and self.store.path(rel).is_file():
            return rel
        return None

    def delete_forever(self, name: str) -> None:
        self.store.delete_forever(name)
        self._remove_under(TRASHED, name)

    def empty_trash(self) -> None:
        self.store.empty_trash()
        self._remove_under(TRASHED)

    def _relocate(self, rel: str, new: str | None) -> None:
        def moved(key: str) -> str:
            if not inside(key, rel):
                return key
            return new + key[len(rel) :] if new else ""

        self.creation.relocate(rel, new)
        old_path = self.root / rel
        for doc in self.documents.copy():
            if doc.kind == NOTE:
                doc.directory = moved(doc.directory)
            if doc.kind == SHEET and inside(doc.key, rel):
                if new:
                    doc.key = moved(doc.key)
                else:
                    self.remove(doc)
                continue
            target = doc.target
            if target is None or not target.is_relative_to(old_path):
                continue
            if not new:
                if doc.kind == NOTE:
                    self._detach_note(doc)
                else:
                    self.remove(doc)
                continue
            destination = self.root / new / target.relative_to(old_path)
            owner = self.owner(destination)
            doc.key = str(destination)
            if doc.kind == NOTE and owner and owner is not doc:
                self._detach_note(doc)
        if new:
            self.history = [moved(key) for key in self.history]
            self._release_targets(self.root / new)
