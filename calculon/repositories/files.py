from pathlib import Path

from ..storage import atomic_write, create_file, read_file


class ExternalFiles:
    def read(self, path: Path) -> str:
        return read_file(path, external=True)

    def create(self, path: Path, text: str) -> None:
        create_file(path, text)

    def write(self, path: Path, text: str, expected: str) -> None:
        atomic_write(path, text, expected, external=True)
