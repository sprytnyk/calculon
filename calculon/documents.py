from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

EXT = ".txt"
TRASH_DIR = ".trash"
NOTE = "note"
EXTERNAL = "external"
SHEET = "sheet"
HELP = "help"
TRASHED = "trashed"
FILES = (SHEET, EXTERNAL)


def display_name(rel: str) -> str:
    return rel.rsplit("/", 1)[-1].removesuffix(EXT)


def sheet_file_text(text: str) -> str:
    return "\ufeff" + text if text.startswith("\ufeff") else text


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
