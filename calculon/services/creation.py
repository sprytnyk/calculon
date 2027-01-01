from pathlib import Path

from ..documents import inside
from ..repositories.sheets import SheetStore


class CreationService:
    def __init__(self, repository: SheetStore):
        self.repository = repository
        self.select_directory("")

    def select_directory(self, path: str) -> None:
        self._path = path
        self._is_sheet = False

    def select_sheet(self, path: str) -> None:
        self._path = path
        self._is_sheet = True

    @property
    def directory(self) -> str:
        return self._path.rpartition("/")[0] if self._is_sheet else self._path

    def relocate(self, old: str, new: str | None) -> None:
        if not inside(self._path, old):
            return
        if new is None:
            self.select_directory(old.rpartition("/")[0])
        else:
            self._path = new + self._path[len(old) :]

    def destination(self, directory: str | None = None) -> str:
        if directory is None:
            directory = self.directory
        return directory if directory and self.repository.is_directory(directory) else ""

    def create_sheet(self, directory: str | None, name: str, text: str, reserved: set[Path]) -> str:
        return self.repository.create_sheet(self.destination(directory), name, text, reserved)

    def create_directory(self, parent: str | None, name: str) -> str:
        if parent is None:
            parent = self.destination()
        path = self.repository.create_directory(parent, name)
        self.select_directory(path)
        return path
