from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..storage import Node, SheetStore


@dataclass
class TrashEntry:
    name: str
    original: str
    key: str | None = None
    is_dir: bool = True
    expanded: bool = False
    children: list[TrashEntry] = field(default_factory=list)


@dataclass
class Contents:
    tree: Node
    pinned: list[Node]
    trash: list[TrashEntry]
    trash_count: int


class SidebarService:
    def __init__(self, repository: SheetStore):
        self.repository = repository

    def contents(self, watch: Callable[[Path], None], reload_meta: bool) -> Contents:
        store = self.repository
        watch(store.root)
        if reload_meta:
            store.reload()
        tree = store.tree(before_scan=watch)
        if store.trash_dir.is_dir():
            watch(store.trash_dir)
        trashed = store.trashed()
        return Contents(tree, store.pinned(), self._trash_tree(trashed), len(trashed))

    def _trash_tree(self, trashed: list[tuple[str, str]]) -> list[TrashEntry]:
        roots = []
        parents: dict[str, TrashEntry] = {}

        def add_node(entries: list[TrashEntry], original: str, node: Node) -> None:
            entry = parents.get(original) if node.is_dir else None
            if entry is not None and entry.key is None:
                entry.key = node.rel
            else:
                entry = TrashEntry(node.name, original, node.rel, node.is_dir)
                entries.append(entry)
                if node.is_dir:
                    parents.setdefault(original, entry)
            for child in node.children:
                child_name = child.rel.rpartition("/")[2]
                add_node(entry.children, f"{original}/{child_name}", child)

        for name, original in trashed:
            entries = roots
            parts = original.split("/")
            for index, part in enumerate(parts[:-1], 1):
                path = "/".join(parts[:index])
                if path not in parents:
                    parents[path] = TrashEntry(part, path, expanded=True)
                    entries.append(parents[path])
                entries = parents[path].children
            add_node(entries, original, self.repository.trash_node(name, original))
        return roots

    def search(self, query: str) -> list[Node]:
        return [
            Node(self.repository.display_name(rel), rel, False)
            for rel in self.repository.search(query)
        ]

    def set_pinned(
        self, rel: str, pinned: bool, *, target: str | None = None, after: bool = False
    ) -> None:
        if not pinned:
            self.repository.unpin(rel)
            return
        index = None
        if target is not None:
            pins = self.repository.meta["pinned"]
            index = pins.index(target) + int(after)
            if rel in pins and pins.index(rel) < index:
                index -= 1
        self.repository.pin(rel, index)

    def move_index(self, rel: str, directory: str, target: str, *, after: bool) -> int | None:
        node = self.repository.tree()
        if directory:
            for part in directory.split("/"):
                node = next((c for c in node.children if c.is_dir and c.name == part), node)
        siblings = [child.rel for child in node.children if child.rel != rel]
        return siblings.index(target) + int(after) if target in siblings else None
