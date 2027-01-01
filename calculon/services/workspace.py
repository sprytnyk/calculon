from pathlib import Path

from ..documents import (
    EXT,
    EXTERNAL,
    HELP,
    NOTE,
    SHEET,
    TRASHED,
    Document,
    inside,
    sheet_file_text,
)
from ..repositories.files import ExternalFiles
from ..repositories.sheets import SheetStore
from .creation import CreationService

WELCOME = (
    "# My first sheet\n"
    "// Type a line, get an answer on the right. Help is in the sidebar.\n"
    "\n"
    "groceries = $45\n"
    "rent = €900 in USD\n"
    "20% off $80\n"
    "total\n"
)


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

    def prepare_sheets(self) -> list[str]:
        sheets = self.store.all_sheets()
        if not sheets and not self.store.trashed() and not self.store.has_order:
            sheets = [self.create_sheet("", "Welcome", WELCOME)]
        return sheets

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
        if path and path.parent.is_relative_to(self.root):
            directory = path.parent.relative_to(self.root).as_posix()
            if self.store.is_directory(directory):
                doc.directory = "" if directory == "." else directory
        doc.key = doc.id

    def _release_targets(self, destination: Path) -> None:
        for doc in self.documents:
            path = doc.target
            if (
                doc.kind == NOTE
                and path
                and path.is_relative_to(destination)
                and self.external.exists(path)
            ):
                self._detach_note(doc)

    def reopen(self, doc: Document, sheets: set[str]) -> bool:
        if doc.kind == NOTE:
            if target := doc.target:
                path = target.resolve()
                doc.key = str(path)
                if self.external.exists(path) or self.owner(path):
                    self._detach_note(doc)
            else:
                doc.key = doc.id
        elif doc.kind == SHEET:
            if doc.key not in sheets:
                return False
            doc.preview = doc.preview and self._preview() is None
        elif doc.kind == EXTERNAL:
            target = doc.target
            if not target or not self.external.is_file(target):
                return False
            doc.kind, doc.key = self.file_identity(target.resolve())
        elif doc.kind == TRASHED:
            if not self.store.has_trashed_file(doc.key):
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
        if doc and doc.kind == NOTE and self.store.is_file(rel):
            self._detach_note(doc)
            doc = None
        return doc or Document(SHEET, self.store.rel(path), preview=preview)

    def open_path(self, path: Path) -> Document:
        path = path.resolve()
        if doc := self.owner(path):
            return doc
        if not self.external.exists(path, strict=True):
            return Document(NOTE, str(path))
        kind, key = self.file_identity(path)
        return Document(kind, key)

    def is_file(self, doc: Document) -> bool:
        if doc.kind == EXTERNAL:
            return self.external.is_file(Path(doc.key))
        return self.store.is_file(doc.key)

    def writable(self, doc: Document) -> bool:
        if doc.kind == EXTERNAL:
            return self.external.writable(Path(doc.key))
        return self.store.writable(doc.key)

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
            start = self.history_index
            if self.active and self.active.kind == SHEET:
                start -= 1
            indices = range(start, -1, -1)
        for index in indices:
            key = self.history[index]
            if self.active and self.active.identity == (SHEET, key):
                continue
            if self.store.is_file(key):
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
        if rel.endswith(EXT) and self.store.is_file(rel):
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
