import json
import re
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .files import (
    SheetChangedError,
    StorageError,
    atomic_write,
    create_file,
    read_file,
)

NOTES_DIR = ".notes"


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


class SessionRepository:
    def __init__(self, root: Path, directory: Path):
        name = sha256(str(root.resolve()).encode()).hexdigest()[:20]
        self.path = directory / f"tabs-{name}.json"
        self._notes_dir = root / NOTES_DIR
        self.notes: dict[str, str] = {}
        self.read_error: OSError | UnicodeError | None = None

    def read_layout(self) -> dict:
        try:
            return self._load_layout()
        except OSError as exc:
            self.read_error = exc
            return {}

    def _load_layout(self) -> dict:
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

    def read_notes(self) -> None:
        try:
            paths = list(self.notes_dir.iterdir())
        except FileNotFoundError:
            return
        except OSError as exc:
            self.read_error = exc
            return
        for path in paths:
            if path.suffix != ".txt" or not valid_id(path.stem) or path.is_symlink():
                continue
            try:
                self.notes[path.stem] = read_file(path, external=True)
            except (OSError, UnicodeDecodeError) as exc:
                self.read_error = exc

    def save_note(self, uid: str, text: str) -> str:
        previous = self.notes.get(uid)
        if previous == text:
            return uid
        directory = self.notes_dir
        path = directory / f"{uid}.txt"
        try:
            if previous is None:
                directory.mkdir(exist_ok=True)
                create_file(path, text)
            else:
                atomic_write(path, text, previous)
        except FileExistsError, SheetChangedError:
            replacement = uuid4().hex
            create_file(directory / f"{replacement}.txt", text)
            self.notes.pop(uid, None)
            uid = replacement
        self.notes[uid] = text
        return uid

    def remove_note(self, uid: str) -> None:
        path = self.notes_dir / f"{uid}.txt"
        try:
            if read_file(path, external=True) == self.notes[uid]:
                path.unlink()
        except FileNotFoundError:
            pass
        del self.notes[uid]

    def write_layout(self, layout: dict) -> None:
        atomic_write(self.path, json.dumps(layout, ensure_ascii=False))
