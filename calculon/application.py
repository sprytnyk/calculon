from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__
from .controllers.workspace import WorkspaceController
from .paths import data_dir
from .repositories.files import StorageError
from .repositories.help import read_help
from .repositories.sessions import SessionRepository
from .repositories.sheets import SheetStore
from .services.sessions import Session
from .services.workspace import Workspace

if TYPE_CHECKING:
    from PySide6.QtCore import QObject

    from .services.updates import Result


def check_for_update(parent: QObject, done: Callable[[Result], None]) -> None:
    from .repositories.releases import fetch_latest
    from .services.updates import read_latest

    fetch_latest(parent, lambda body: done(read_latest(body, __version__)))


def open_store(directory: str) -> SheetStore:
    if not directory:
        raise StorageError("no sheets directory chosen")
    return SheetStore(Path(directory).expanduser())


def open_workspace(directory: str) -> tuple[WorkspaceController, list[str]]:
    store = open_store(directory)
    workspace = Workspace(store)
    sheets = workspace.prepare_sheets()
    session = Session(SessionRepository(store.root, data_dir()))
    return WorkspaceController(workspace, session, read_help), sheets
