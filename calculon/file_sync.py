from dataclasses import dataclass
from enum import Enum, auto

from .workspace import Document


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
