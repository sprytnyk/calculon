from dataclasses import dataclass

from ..documents import SHEET, inside
from ..repositories.sheets import SheetStore
from ..services.creation import CreationService
from ..services.sidebar import SidebarService

SECTION = "section"
DIRECTORY = "directory"
PINNED = "pinned"
TRASH = "trash"

_ON_ITEM = 0
_BELOW_ITEM = 2


@dataclass(frozen=True)
class Move:
    rel: str
    directory: str
    index: int | None
    unpin: bool


class SidebarController:
    def __init__(self, service: SidebarService, creation: CreationService):
        self.creation = creation
        self.service = service
        self.expanded: set[str] = set()

    def relocate(self, old: str, new: str | None) -> None:
        for key in self.expanded.copy():
            if inside(key, old):
                self.expanded.remove(key)
                if new:
                    self.expanded.add(new + key[len(old) :])

    @classmethod
    def for_store(
        cls, store: SheetStore, creation: CreationService | None = None
    ) -> SidebarController:
        return cls(
            SidebarService(store), creation if creation is not None else CreationService(store)
        )

    def select(self, kind: str, key: str) -> None:
        if kind == DIRECTORY:
            self.creation.select_directory(key)
        elif kind in (SHEET, PINNED):
            self.creation.select_sheet(key)

    @staticmethod
    def context_directory(kind: str, key: str) -> str:
        if kind == DIRECTORY:
            return key
        if kind in (SHEET, PINNED):
            return key.rpartition("/")[0]
        return ""

    def drop(self, dragged, target, position: int) -> Move | str | None:
        kind, rel = dragged
        target_kind, key = target or (SECTION, "")
        after = position == _BELOW_ITEM
        unpin = kind == PINNED
        if target_kind == PINNED or (target_kind, key) == (SECTION, PINNED):
            if kind in (SHEET, PINNED):
                anchor = key if target_kind == PINNED else None
                try:
                    self.service.set_pinned(rel, True, target=anchor, after=after)
                except OSError:
                    return None
        elif target_kind in (DIRECTORY, SECTION) and position == _ON_ITEM:
            directory = key if target_kind == DIRECTORY else ""
            return Move(rel, directory, None, unpin)
        elif target_kind in (SHEET, DIRECTORY):
            directory = key.rpartition("/")[0]
            try:
                index = self.service.move_index(rel, directory, key, after=after)
            except OSError:
                return None
            return Move(rel, directory, index, unpin)
        elif target_kind == TRASH and kind in (SHEET, PINNED, DIRECTORY):
            return rel
        return None
