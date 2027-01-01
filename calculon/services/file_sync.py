import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

from ..documents import Document
from ..repositories.files import SheetChangedError
from .workspace import Workspace

log = logging.getLogger(__name__)


class Action(Enum):
    WATCH = auto()
    SAVE = auto()
    RELOAD = auto()
    OVERWRITE = auto()


class Decision(Enum):
    SYNCED = auto()
    WRITE = auto()
    RELOAD = auto()
    CONFLICT = auto()
    CHANGED_AGAIN = auto()
    WAIT = auto()


@dataclass(frozen=True)
class Conflict:
    disk_text: str | None
    error: str = ""

    @property
    def readable(self) -> bool:
        return self.disk_text is not None


def decide(
    doc: Document, text: str, disk: str | None, action: Action, conflict: Conflict | None
) -> Decision:
    edited = text != doc.editor_text
    if not edited and disk in (None, doc.disk_text):
        return Decision.SYNCED
    if disk == doc.file_text(text, disk):
        return Decision.SYNCED
    if action == Action.OVERWRITE:
        if disk is not None and conflict and conflict.disk_text == disk:
            return Decision.WRITE
        return Decision.CHANGED_AGAIN
    if disk is None:
        return Decision.CONFLICT
    if not edited or action == Action.RELOAD:
        return Decision.RELOAD
    if disk != doc.disk_text:
        return Decision.CONFLICT
    return Decision.WRITE if action == Action.SAVE else Decision.WAIT


@dataclass(frozen=True)
class SyncResult:
    decision: Decision
    disk: str | None
    read_error: OSError | UnicodeDecodeError | None = None

    def next_conflict(self, previous: Conflict | None) -> Conflict | None:
        if self.decision == Decision.CHANGED_AGAIN:
            return Conflict(self.disk)
        if self.decision != Decision.CONFLICT:
            return None
        readable = self.disk is not None
        if previous and previous.readable == readable:
            return previous
        return Conflict(self.disk)


class FileSyncService:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def sync(
        self,
        sheet: Document,
        text: str,
        action: Action,
        conflict: Conflict | None,
        watch: Callable[[], None],
    ) -> SyncResult:
        error = None
        try:
            disk = self.workspace.read(sheet)
        except (FileNotFoundError, UnicodeDecodeError) as exc:
            error = exc
            disk = None
        watch()
        decision = decide(sheet, text, disk, action, conflict)
        if decision != Decision.WRITE:
            return SyncResult(decision, disk, error)
        file_text = sheet.file_text(text, disk)
        try:
            self.workspace.write(sheet, text, disk)
        except SheetChangedError as exc:
            if exc.disk_text != file_text:
                return SyncResult(Decision.CHANGED_AGAIN, exc.disk_text)
        except OSError:
            log.exception("could not save sheet %s", sheet.key)
            raise
        return SyncResult(Decision.WRITE, file_text)

    def mark_synced(self, sheet: Document, text: str, disk: str | None) -> bool:
        sheet.disk_text = disk
        sheet.editor_text = text
        try:
            return disk is not None and not self.workspace.writable(sheet)
        except OSError:
            return True
