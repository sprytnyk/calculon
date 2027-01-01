from collections.abc import Callable
from pathlib import Path

from ..documents import EXTERNAL, FILES, HELP, NOTE, SHEET, Document
from ..services.file_sync import Action, Conflict, FileSyncService, SyncResult
from ..services.sessions import Session
from ..services.settings import Settings
from ..services.workspace import Workspace
from .sidebar import DIRECTORY, SidebarController


class WorkspaceController:
    def __init__(
        self, workspace: Workspace, session: Session, read_help: Callable[[str, str], str]
    ):
        self.workspace = workspace
        self.session = session
        self.read_help = read_help
        self.sidebar = SidebarController.for_store(workspace.store, workspace.creation)
        self.files = FileSyncService(workspace)
        self.dirty = False
        self.conflict: Conflict | None = None

    @property
    def current(self) -> tuple[str, str]:
        active = self.workspace.active
        return active.identity if active else ("", "")

    @property
    def active_file(self) -> Path | None:
        doc = self.workspace.active
        return self.workspace.path(doc) if doc and doc.kind in FILES else None

    def remember_position(self, position: int, scroll: int) -> None:
        if doc := self.workspace.active:
            doc.position, doc.scroll = position, scroll

    def restore_session(self, sheets: list[str]) -> Document | None:
        active = self.session.restore(self.workspace, sheets)
        if self.session.expanded is not None:
            self.sidebar.expanded = self.session.expanded.copy()
        return active

    def save_session(self, closing: Document | None) -> None:
        self.session.save(self.workspace, self.sidebar.expanded, closing=closing)

    def read_tab(self, doc: Document, settings: Settings, *, already_open: bool) -> str | None:
        if doc.kind == HELP:
            try:
                return self.read_help(settings.language, settings.number_style)
            except OSError:
                return ""
        try:
            return self.workspace.read(doc)
        except FileNotFoundError:
            if doc.kind == EXTERNAL and already_open:
                return None
            raise

    def activate(self, doc: Document, text: str | None, history_index: int | None) -> None:
        self.workspace.activate(doc, history_index=history_index)
        self.dirty = False
        self.conflict = None
        if doc.kind not in FILES:
            doc.disk_text = text if doc.kind != NOTE else None

    def keep(self, doc: Document) -> bool:
        if not doc.preview:
            return False
        doc.preview = False
        return True

    def edit(self, read_text: Callable[[], str]) -> bool:
        doc = self.workspace.active
        if doc is None:
            return False
        if doc.kind == NOTE:
            doc.note = read_text()
            return True
        if doc.kind not in FILES or (doc.preview and read_text() == doc.editor_text):
            return False
        self.dirty = True
        self.keep(doc)
        return True

    def close_tab(self, doc: Document, activate: Callable[[Document], bool]) -> None:
        workspace = self.workspace
        if doc is workspace.active:
            for neighbor in workspace.neighbors(doc):
                if activate(neighbor):
                    break
                if neighbor.kind in FILES and not workspace.is_file(neighbor):
                    workspace.remove(neighbor)
            else:
                if doc.kind == HELP or not activate(workspace.help_sheet()):
                    return
        workspace.remove(doc)

    def fallback_sheet(self) -> str | None:
        return next(iter(self.workspace.store.all_sheets()), None)

    def rename(self, rel: str, name: str) -> str:
        new = self.workspace.rename(rel, name)
        self.sidebar.relocate(rel, new)
        return new

    def move_item(
        self, rel: str, directory: str, index: int | None, *, unpin: bool
    ) -> tuple[str, str]:
        kind = DIRECTORY if self.workspace.store.is_directory(rel) else SHEET
        new = self.workspace.move_item(rel, directory, index, unpin=unpin)
        if new != rel:
            self.sidebar.relocate(rel, new)
        if directory:
            self.sidebar.expanded.add(directory)
        return kind, new

    def trash(self, rel: str) -> None:
        self.workspace.trash(rel)
        self.sidebar.relocate(rel, None)

    def sync(self, text: str, action: Action, watch: Callable[[], None]) -> SyncResult:
        doc = self.workspace.active
        assert doc and doc.kind in FILES
        self.dirty = text != doc.editor_text
        previous = self.conflict
        try:
            result = self.files.sync(doc, text, action, previous, watch)
        except OSError as exc:
            if self.dirty:
                self.conflict = Conflict(None, str(exc))
            raise
        self.conflict = result.next_conflict(previous)
        return result

    def mark_synced(self, text: str, disk: str | None) -> bool:
        doc = self.workspace.active
        assert doc and doc.kind in FILES
        self.dirty = False
        self.conflict = None
        return self.files.mark_synced(doc, text, disk)

    def remove_missing_sheet(self, save_current: Callable[[], bool]) -> bool:
        kind, key = self.current
        if kind != SHEET or self.workspace.store.exists(key):
            return False
        if not save_current():
            return False
        self.workspace.remove(self.workspace.active)
        return True
