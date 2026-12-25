from ..file_sync import FileSyncService
from ..help_sheet import read_help
from ..paths import data_dir
from ..sessions import Session
from ..settings import Settings
from ..workspace import EXTERNAL, HELP, Document, Workspace
from .sidebar import SidebarController


class WorkspaceController:
    def __init__(self, workspace: Workspace, session: Session):
        self.workspace = workspace
        self.session = session
        self.sidebar = SidebarController.for_store(workspace.store, workspace.creation)
        self.files = FileSyncService(workspace)

    @classmethod
    def open(cls, directory: str) -> tuple[WorkspaceController, list[str]]:
        workspace, sheets = Workspace.open(directory)
        return cls(workspace, Session(workspace.store.root, data_dir())), sheets

    def read_tab(self, doc: Document, settings: Settings, *, already_open: bool) -> str | None:
        if doc.kind == HELP:
            try:
                return read_help(settings.language, settings.number_style)
            except OSError:
                return ""
        try:
            return self.workspace.read(doc)
        except FileNotFoundError:
            if doc.kind == EXTERNAL and already_open:
                return None
            raise
