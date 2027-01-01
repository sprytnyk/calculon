import contextlib
import os
import shutil
import stat
import tempfile
import time
from pathlib import Path

_REPLACE_ATTEMPTS = 6


class StorageError(OSError):
    pass


class NotRegularFile(StorageError):
    pass


class SheetChangedError(StorageError):
    def __init__(self, disk_text: str | None):
        super().__init__("sheet changed on disk")
        self.disk_text = disk_text


def read_file(path: Path, *, external: bool = False) -> str:
    if not stat.S_ISREG(path.stat().st_mode):
        raise NotRegularFile(str(path))
    return path.read_text(encoding="utf-8", newline="" if external else None)


def writable(path: Path) -> bool:
    return bool(path.stat().st_mode & 0o222) and os.access(path, os.W_OK)


def create_file(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            output.write(text)
        if os.name == "nt":
            os.rename(tmp, path)
        else:
            os.link(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def _check_for_changes(path: Path, expected_text: str, *, external: bool) -> None:
    try:
        disk_text = read_file(path, external=external)
    except FileNotFoundError, UnicodeDecodeError:
        disk_text = None
    if disk_text != expected_text:
        raise SheetChangedError(disk_text)
    if not writable(path):
        raise PermissionError(f"Read-only file: {path}")


def atomic_write(
    path: Path, text: str, expected_text: str | None = None, *, external: bool = False
) -> None:
    if expected_text is None:
        path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if external:
            shutil.copymode(path, tmp)
        for attempt in range(_REPLACE_ATTEMPTS):
            try:
                if expected_text is not None:
                    _check_for_changes(path, expected_text, external=external)
                os.replace(tmp, path)
                break
            except PermissionError as exc:
                if (
                    getattr(exc, "winerror", None) not in (5, 32, 33)
                    or attempt == _REPLACE_ATTEMPTS - 1
                ):
                    raise
                time.sleep(0.01 * 2**attempt)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


class ExternalFiles:
    def exists(self, path: Path, *, strict: bool = False) -> bool:
        if not strict:
            return path.exists()
        try:
            path.stat()
        except FileNotFoundError:
            return False
        return True

    def is_file(self, path: Path) -> bool:
        return path.is_file()

    def writable(self, path: Path) -> bool:
        return writable(path)

    def read(self, path: Path) -> str:
        return read_file(path, external=True)

    def create(self, path: Path, text: str) -> None:
        create_file(path, text)

    def write(self, path: Path, text: str, expected: str) -> None:
        atomic_write(path, text, expected, external=True)
