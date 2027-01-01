from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..documents import display_name
from ..repositories.sheets import Node, SheetStore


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
    hits: list[Node] | None

    def is_pinned(self, key: str) -> bool:
        return any(node.rel == key for node in self.pinned)


class SidebarService:
    def __init__(self, repository: SheetStore):
        self.repository = repository

    def contents(self, watch: Callable[[Path], bool], reload_meta: bool, query: str) -> Contents:
        store = self.repository
        if watch(store.root) or reload_meta:
            store.reload()
        tree = store.tree(before_scan=watch)
        trashed = store.trashed(watch=watch)
        hits = self.search(query) if query else None
        return Contents(tree, store.pinned(), self._trash_tree(trashed), len(trashed), hits)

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
        return [Node(display_name(rel), rel, False) for rel in self.repository.search(query)]

    def set_pinned(
        self, rel: str, pinned: bool, *, target: str | None = None, after: bool = False
    ) -> None:
        if pinned:
            self.repository.pin(rel, target=target, after=after)
        else:
            self.repository.unpin(rel)

    def move_index(self, rel: str, directory: str, target: str, *, after: bool) -> int | None:
        node = self.repository.tree()
        if directory:
            for part in directory.split("/"):
                node = next((c for c in node.children if c.is_dir and c.name == part), node)
        siblings = [child.rel for child in node.children if child.rel != rel]
        return siblings.index(target) + int(after) if target in siblings else None
