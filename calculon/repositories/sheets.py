import contextlib
import json
import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..documents import EXT, TRASH_DIR, display_name, inside, sheet_file_text
from .files import StorageError, atomic_write, read_file, writable

META_FILE = ".calculon.json"


@dataclass
class Node:
    name: str
    rel: str
    is_dir: bool
    children: list[Node] = field(default_factory=list)


class SheetStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=self.root, prefix=".tmp-"):
            pass
        self.meta = self._load_meta()

    def _load_meta(self) -> dict:
        try:
            data = json.loads((self.root / META_FILE).read_text(encoding="utf-8"))
        except OSError, ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("pinned", [])
        data.setdefault("order", {})
        data.setdefault("trash", {})
        return data

    def reload(self) -> None:
        self.meta = self._load_meta()

    def _save_meta(self) -> None:
        atomic_write(self.root / META_FILE, json.dumps(self.meta, indent=1, ensure_ascii=False))

    def path(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise StorageError(f"outside the sheets directory: {rel}")
        return p

    def is_directory(self, rel: str) -> bool:
        return self.path(rel).is_dir()

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.root.resolve()).as_posix()

    def exists(self, rel: str) -> bool:
        return self.path(rel).exists()

    def is_file(self, rel: str) -> bool:
        return self.path(rel).is_file()

    def writable(self, rel: str) -> bool:
        return writable(self.path(rel))

    def has_trashed_file(self, name: str) -> bool:
        key = Path(name)
        return not key.is_absolute() and ".." not in key.parts and (self.trash_dir / key).is_file()

    def tree(self, *, before_scan: Callable[[Path], object] | None = None) -> Node:
        return Node("", "", True, self._children("", before_scan))

    def _entries(self, directory: str) -> list[Node]:
        nodes = []
        try:
            with os.scandir(self.path(directory)) as entries:
                for entry in entries:
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_symlink() or entry.is_junction():
                            continue
                        is_dir = entry.is_dir()
                        if not is_dir and not (entry.is_file() and entry.name.endswith(EXT)):
                            continue
                    except OSError:
                        continue
                    rel = f"{directory}/{entry.name}" if directory else entry.name
                    name = entry.name if is_dir else display_name(rel)
                    nodes.append(Node(name, rel, is_dir))
        except OSError:
            pass
        return nodes

    def _children(
        self, directory: str, before_scan: Callable[[Path], object] | None = None
    ) -> list[Node]:
        if before_scan is not None:
            before_scan(self.root / directory)
        pinned = set(self.meta["pinned"])
        nodes: dict[str, Node] = {}
        for node in self._entries(directory):
            if node.is_dir:
                node.children = self._children(node.rel, before_scan)
            elif node.rel in pinned:
                continue
            nodes[node.rel.rsplit("/", 1)[-1]] = node
        order = [n for n in self.meta["order"].get(directory, []) if n in nodes]
        rest = sorted(
            (n for n in nodes if n not in order),
            key=lambda n: (not nodes[n].is_dir, n.lower()),
        )
        return sorted((nodes[n] for n in order + rest), key=lambda node: not node.is_dir)

    def pinned(self) -> list[Node]:
        return [
            Node(display_name(rel), rel, False) for rel in self.meta["pinned"] if self.is_file(rel)
        ]

    def all_sheets(self) -> list[str]:
        out = []
        directories = [""]
        while directories:
            for node in self._entries(directories.pop()):
                if node.is_dir:
                    directories.append(node.rel)
                else:
                    out.append(node.rel)
        return sorted(out, key=str.lower)

    def search(self, query: str) -> list[str]:
        q = query.lower().strip()
        if not q:
            return []
        hits = []
        for rel in self.all_sheets():
            if q in display_name(rel).lower():
                hits.append(rel)
                continue
            try:
                if q in self.read(rel).lower():
                    hits.append(rel)
            except OSError, UnicodeDecodeError:
                continue
        return hits

    def read(self, rel: str) -> str:
        return read_file(self.path(rel))

    def write(self, rel: str, text: str, *, expected_text: str | None = None) -> None:
        atomic_write(self.path(rel), sheet_file_text(text), expected_text)

    def create_sheet(
        self,
        directory: str = "",
        name: str = "Untitled",
        text: str = "",
        reserved: set[Path] | None = None,
    ) -> str:
        base = self.path(directory) if directory else self.root
        target = _unique(base, _safe(name), EXT, reserved)
        atomic_write(target, sheet_file_text(text))
        return self.rel(target)

    def create_directory(self, parent: str = "", name: str = "New directory") -> str:
        base = self.path(parent) if parent else self.root
        target = _unique(base, _safe(name), "")
        target.mkdir(parents=True)
        return self.rel(target)

    def rename(self, rel: str, new_name: str) -> str:
        src = self.path(rel)
        new_name = _safe(new_name)
        if not new_name:
            raise StorageError("name can't be empty")
        dst_name = new_name + (EXT if not src.is_dir() else "")
        dst = src.with_name(dst_name)
        if dst.name == src.name:
            return rel
        if os.path.lexists(dst) and (dst.name in os.listdir(src.parent) or not src.samefile(dst)):
            raise StorageError(f"{new_name} already exists")
        src.rename(dst)
        new_rel = self.rel(dst)
        self._replace_refs(rel, new_rel)
        directory = _parent(rel)
        order = self.meta["order"].get(directory)
        if order and src.name in order:
            order[order.index(src.name)] = dst.name
        self._save_meta()
        return new_rel

    def move(
        self, rel: str, directory: str, index: int | None = None, *, unpin: bool = False
    ) -> str:
        src = self.path(rel)
        dest_dir = self.path(directory) if directory else self.root
        if src.is_dir() and (dest_dir == src or src in dest_dir.parents):
            raise StorageError("can't move a directory into itself")
        old_directory = _parent(rel)
        if dest_dir != src.parent:
            dst = _destination(dest_dir, src)
            src.rename(dst)
        else:
            dst = src
        new_rel = self.rel(dst)
        if unpin and self.is_pinned(rel):
            self.meta["pinned"].remove(rel)
        self._replace_refs(rel, new_rel)
        old_order = self.meta["order"].get(old_directory, [])
        if src.name in old_order:
            old_order.remove(src.name)
        siblings = [n.rel.rsplit("/", 1)[-1] for n in self._children(directory)]
        siblings = [s for s in siblings if s != dst.name]
        if index is None or index > len(siblings):
            index = len(siblings)
        siblings.insert(index, dst.name)
        self.meta["order"][directory] = siblings
        self._save_meta()
        return new_rel

    def _replace_refs(self, old: str, new: str) -> None:
        def moved(key: str) -> str:
            return new + key[len(old) :] if inside(key, old) else key

        self.meta["pinned"] = [moved(path) for path in self.meta["pinned"]]
        self.meta["order"] = {
            moved(path) if path else path: order for path, order in self.meta["order"].items()
        }

    @property
    def has_order(self) -> bool:
        return bool(self.meta["order"])

    def is_pinned(self, rel: str) -> bool:
        return rel in self.meta["pinned"]

    def pin(self, rel: str, *, target: str | None = None, after: bool = False) -> None:
        pins = self.meta["pinned"]
        index = len(pins) if target is None else pins.index(target) + int(after)
        if rel in pins:
            previous = pins.index(rel)
            pins.pop(previous)
            if previous < index:
                index -= 1
        pins.insert(index, rel)
        self._save_meta()

    def unpin(self, rel: str) -> None:
        if rel in self.meta["pinned"]:
            self.meta["pinned"].remove(rel)
            self._save_meta()

    @property
    def trash_dir(self) -> Path:
        return self.root / TRASH_DIR

    def trash(self, rel: str) -> str:
        src = self.path(rel)
        self.trash_dir.mkdir(exist_ok=True)
        dst = _destination(self.trash_dir, src)
        src.rename(dst)
        self.meta["trash"][dst.name] = rel
        self.meta["pinned"] = [path for path in self.meta["pinned"] if not inside(path, rel)]
        self._save_meta()
        return dst.name

    def trashed(self, *, watch: Callable[[Path], object] | None = None) -> list[tuple[str, str]]:
        if not self.trash_dir.is_dir():
            return []
        if watch is not None:
            watch(self.trash_dir)
        originals = self.meta["trash"]
        entries = sorted(self.trash_dir.iterdir(), key=lambda path: path.name.lower())
        return [(entry.name, originals.get(entry.name, entry.name)) for entry in entries]

    def trash_node(self, key: str, original: str) -> Node:
        path = self.trash_dir / key
        is_dir = path.is_dir() and not path.is_symlink() and not path.is_junction()
        node = Node(original.rsplit("/", 1)[-1] if is_dir else display_name(original), key, is_dir)
        if is_dir:
            try:
                children = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError:
                return node
            for child in children:
                if child.is_symlink() or child.is_junction() or child.name.startswith("."):
                    continue
                if child.is_dir() or (child.is_file() and child.suffix == EXT):
                    node.children.append(self.trash_node(f"{key}/{child.name}", child.name))
        return node

    def read_trashed(self, name: str) -> str:
        root = self.trash_dir.resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise StorageError("outside the trash directory")
        return read_file(path)

    def restore(self, name: str) -> str:
        src = self.trash_dir / _safe_component(name)
        original = self.meta["trash"].get(name, name)
        directory = _parent(original)
        dest_dir = self.path(directory) if directory else self.root
        dest_dir.mkdir(parents=True, exist_ok=True)
        base = Path(original).name
        dst = dest_dir / base
        if not self._discard_restored_empty_directory(src, dst):
            dst = _destination(dest_dir, src, base)
            src.rename(dst)
        self.meta["trash"].pop(name, None)
        restored = self.rel(dst)
        with contextlib.suppress(OSError):
            self._discard_empty_trash_parents(restored)
        self._save_meta()
        return restored

    def _discard_empty_trash_parents(self, restored: str) -> None:
        parents = {p.as_posix() for p in Path(restored).parents}
        for name, original in self.trashed():
            if original in parents and self._discard_restored_empty_directory(
                self.trash_dir / name, self.root / original
            ):
                self.meta["trash"].pop(name, None)

    @staticmethod
    def _discard_restored_empty_directory(src: Path, dst: Path) -> bool:
        if not dst.is_dir() or dst.is_symlink() or dst.is_junction():
            return False
        if src.is_symlink() or src.is_junction():
            return False
        try:
            src.rmdir()
        except OSError:
            return False
        return True

    def delete_forever(self, name: str) -> None:
        target = self.trash_dir / _safe_component(name)
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        self.meta["trash"].pop(name, None)
        self._save_meta()

    def empty_trash(self) -> None:
        for name, _ in self.trashed():
            self.delete_forever(name)


def _parent(rel: str) -> str:
    return rel.rsplit("/", 1)[0] if "/" in rel else ""


def _safe(name: str) -> str:
    bad = '<>:"/\\|?*\0'
    cleaned = "".join("-" if c in bad or ord(c) < 32 else c for c in name).strip().strip(".")
    return cleaned[:120]


def _safe_component(name: str) -> str:
    if "/" in name or "\\" in name or name in ("", ".", ".."):
        raise StorageError(f"bad name: {name}")
    return name


def _destination(directory: Path, source: Path, name: str | None = None) -> Path:
    name = name or source.name
    if source.is_dir():
        return _unique(directory, name, "")
    path = Path(name)
    return _unique(directory, path.stem, path.suffix)


def _unique(directory: Path, stem: str, suffix: str, reserved: set[Path] | None = None) -> Path:
    stem = stem or "Untitled"
    candidate = directory / f"{stem}{suffix}"
    n = 2
    while os.path.lexists(candidate) or (reserved and candidate in reserved):
        candidate = directory / f"{stem} {n}{suffix}"
        n += 1
    return candidate
