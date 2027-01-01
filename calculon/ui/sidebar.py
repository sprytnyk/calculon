from pathlib import Path

from PySide6.QtCore import (
    QFileSystemWatcher,
    QPoint,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDropEvent,
    QFont,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStyle,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from ..controllers.sidebar import DIRECTORY, PINNED, SECTION, TRASH, Move, SidebarController
from ..documents import HELP, SHEET, TRASH_DIR, TRASHED, display_name
from ..services.sidebar import Contents, TrashEntry
from . import icons
from .find_bar import search_field

ROLE = Qt.ItemDataRole.UserRole
TRASHED_DIR = "trashed_dir"
TRASH_PATH = "trash_path"


class SheetTree(QTreeWidget):
    dropped = Signal(object, object, int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.open_item: QTreeWidgetItem | None = None
        self.setObjectName("sheetTree")
        self.setHeaderHidden(True)
        self.setMouseTracking(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setIndentation(14)
        self.setAnimated(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

    def toggle_current_section(self) -> bool:
        item = self.currentItem()
        if item is None:
            return False
        data = item.data(0, ROLE)
        if not data or data[0] != SECTION:
            return False
        item.setExpanded(not item.isExpanded())
        return True

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.toggle_current_section():
            return
        super().keyPressEvent(event)

    def drawRow(self, painter: QPainter, option, index) -> None:
        focused = self.hasFocus()
        selected = focused and self.selectionModel().isSelected(index)
        opened = not focused and self.itemFromIndex(index) is self.open_item
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or opened or hovered:
            role = QPalette.ColorRole.Highlight if selected else QPalette.ColorRole.AlternateBase
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(self.palette().color(role))
            rect = QRectF(option.rect).adjusted(2, 1, -2, -1)
            rect.setLeft(2)
            if selected:
                ring = QColor(self.palette().color(QPalette.ColorRole.Link))
                ring.setAlpha(70)
                painter.setPen(QPen(ring, 1))
                rect.adjust(0.5, 0.5, -0.5, -0.5)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 7, 7)
            painter.restore()
        super().drawRow(painter, option, index)

    def dropEvent(self, event: QDropEvent) -> None:
        dragged = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        if dragged is None:
            event.ignore()
            return
        pos = self.dropIndicatorPosition()
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.dropped.emit(
            dragged.data(0, ROLE),
            target.data(0, ROLE) if target else None,
            int(pos.value),
        )


class Sidebar(QWidget):
    open_sheet = Signal(str)
    preview_sheet = Signal(str)
    open_help = Signal()
    open_trashed = Signal(str)
    new_note = Signal(str)
    new_sheet = Signal(str)
    new_directory = Signal(str)
    rename = Signal(str)
    move_requested = Signal(str, str, object, bool)
    trash = Signal(str)
    restore = Signal(str)
    delete_forever = Signal(str)
    empty_trash = Signal()
    show_in_directory = Signal(str)
    changed = Signal()

    def __init__(
        self,
        controller: SidebarController,
        tr,
        parent: QWidget | None = None,
        *,
        expanded: set[str] | None = None,
        populate: bool = True,
    ):
        super().__init__(parent)
        self.controller = controller
        self.tr_ = tr
        self._contents: Contents | None = None
        self.controller.expanded.update(expanded or ())
        self._collapsed_sections: set[str] = set()
        self.current: tuple[str, str] | None = None
        self._last_row: tuple[str, str] | None = None
        self._move_source: tuple[str, str] | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 4)
        layout.setSpacing(6)
        self.search = search_field("search")
        self.search.textChanged.connect(lambda: self.rebuild())
        layout.addWidget(self.search)
        self.move_notice = QLabel()
        self.move_notice.setWordWrap(True)
        self.move_notice.hide()
        layout.addWidget(self.move_notice)
        self.tree = SheetTree()
        self.tree.currentItemChanged.connect(self._row_changed)
        self.tree.itemClicked.connect(lambda item: self._clicked(item, preview=True))
        self.tree.itemActivated.connect(self._clicked)
        self.tree.itemExpanded.connect(lambda it: self._remember(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._remember(it, False))
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.dropped.connect(self._dropped)
        layout.addWidget(self.tree, 1)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        self.btn_sheet = QToolButton()
        self.btn_sheet.setObjectName("sidebarButton")
        self.btn_sheet.clicked.connect(lambda: self.new_sheet.emit(self.current_directory()))
        self.btn_directory = QToolButton()
        self.btn_directory.setObjectName("sidebarButton")
        self.btn_directory.clicked.connect(
            lambda: self.new_directory.emit(self.current_directory())
        )
        buttons.addWidget(self.btn_sheet)
        buttons.addWidget(self.btn_directory)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._rename_action = QAction(self)
        self._rename_action.setShortcut(QKeySequence(Qt.Key.Key_F2))
        self._rename_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._rename_action.triggered.connect(self.rename_current)
        self._delete_action = QAction(self)
        self._delete_action.setShortcut(QKeySequence(QKeySequence.StandardKey.Delete))
        self._delete_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._delete_action.triggered.connect(self._trash_selected)
        self.tree.addAction(self._rename_action)
        self.tree.addAction(self._delete_action)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _p: self._debounce.start())
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._disk_changed)
        if populate:
            self.retranslate()

    def focusNextPrevChild(self, forward: bool) -> bool:
        if forward and self.search.hasFocus():
            first = self.tree.topLevelItem(0)
            if first is not None and first.flags() & Qt.ItemFlag.ItemIsSelectable:
                self._show_current(first)
                self.tree.setFocus(Qt.FocusReason.TabFocusReason)
                return True
        return super().focusNextPrevChild(forward)

    def t(self, key: str, **kw) -> str:
        return self.tr_(key, **kw)

    def retranslate(self) -> None:
        self.search.setPlaceholderText(self.t("search"))
        self.btn_sheet.setToolTip(self.t("new_sheet"))
        self.btn_directory.setToolTip(self.t("new_directory"))
        self.btn_sheet.setIcon(icons.icon("new_sheet"))
        self.btn_directory.setIcon(icons.icon("new_directory"))
        size = QSize(icons.ICON_SIZE, icons.ICON_SIZE)
        self.btn_sheet.setIconSize(size)
        self.btn_directory.setIconSize(size)
        self.tree.setIconSize(size)
        self.rebuild()

    @property
    def expanded(self) -> set[str]:
        return self.controller.expanded

    def set_controller(self, controller: SidebarController) -> None:
        self.cancel_move()
        self._debounce.stop()
        with QSignalBlocker(self.search):
            self.search.clear()
        self.clear_current()
        self.controller = controller
        self._last_row = None
        self._collapsed_sections.clear()
        self.rebuild()

    def _read_contents(self, *, reload_meta: bool = False) -> Contents:
        watched = set(self.watcher.directories())
        scanned_paths: set[str] = set()

        def watch(directory: Path) -> bool:
            path = str(directory)
            new = path not in watched and path not in scanned_paths
            if new:
                self.watcher.addPath(path)
            scanned_paths.add(path)
            return new

        contents = self.controller.service.contents(watch, reload_meta, self.search.text().strip())
        obsolete_watches = watched - scanned_paths
        if obsolete_watches:
            self.watcher.removePaths(list(obsolete_watches))
        return contents

    def _disk_changed(self) -> None:
        contents = self._read_contents(reload_meta=True)
        if contents != self._contents:
            self._render(contents)
        self.changed.emit()

    def _item(self, text: str, kind: str, key: str, icon: QIcon | None = None) -> QTreeWidgetItem:
        it = QTreeWidgetItem([text])
        it.setData(0, ROLE, (kind, key))
        if icon is not None:
            it.setIcon(0, icon)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if kind in (SHEET, PINNED, DIRECTORY):
            flags |= Qt.ItemFlag.ItemIsDragEnabled
        if kind in (DIRECTORY, SECTION):
            flags |= Qt.ItemFlag.ItemIsDropEnabled
        if kind == SECTION:
            f = QFont(self.tree.font())
            f.setBold(True)
            f.setPointSizeF(f.pointSizeF() * 0.8)
            it.setFont(0, f)
        it.setFlags(flags)
        if kind in (SHEET, PINNED):
            it.setToolTip(0, key)
        return it

    def rebuild(self, *, selection: tuple[str, str] | None = None) -> None:
        if selection is not None:
            self.controller.select(*selection)
        self._render(self._read_contents(), selection=selection)

    def _render(self, contents: Contents, *, selection: tuple[str, str] | None = None) -> None:
        tree = self.tree
        selected_row = selection or self._selected()
        scroll = tree.verticalScrollBar().value()
        tree.setAnimated(False)
        tree.blockSignals(True)
        for index in range(tree.topLevelItemCount() - 1, -1, -1):
            tree.takeTopLevelItem(index)
        sheet_icon = icons.icon("sheet")
        pin_icon = icons.icon("pin")
        directory_icon = icons.icon("directory")
        if contents.hits is not None:
            hits = contents.hits
            for node in hits:
                directory = node.rel.rpartition("/")[0]
                label = f"{node.name}  ·  {directory}" if directory else node.name
                tree.addTopLevelItem(self._item(label, SHEET, node.rel, sheet_icon))
            if not hits:
                empty = QTreeWidgetItem([self.t("no_results")])
                empty.setFlags(Qt.ItemFlag.NoItemFlags)
                tree.addTopLevelItem(empty)
        else:
            pinned = contents.pinned
            if pinned:
                sec = self._item(self.t("pinned").upper(), SECTION, PINNED)
                tree.addTopLevelItem(sec)
                for node in pinned:
                    it = self._item(node.name, PINNED, node.rel, pin_icon)
                    sec.addChild(it)
                sec.setExpanded(self._section_expanded(PINNED))
            sec = self._item(self.t("sheets").upper(), SECTION, "")
            tree.addTopLevelItem(sec)

            def add(parent: QTreeWidgetItem, nodes) -> None:
                for node in nodes:
                    if node.is_dir:
                        it = self._item(node.name, DIRECTORY, node.rel, directory_icon)
                        parent.addChild(it)
                        add(it, node.children)
                        it.setExpanded(node.rel in self.expanded)
                    else:
                        it = self._item(node.name, SHEET, node.rel, sheet_icon)
                        parent.addChild(it)

            add(sec, contents.tree.children)
            sec.setExpanded(self._section_expanded(""))
            help_item = self._item(
                self.t("help"),
                HELP,
                "",
                icons.icon("help"),
            )
            tree.addTopLevelItem(help_item)
            count = contents.trash_count
            trash = self._item(
                f"{self.t('trash')} ({count})" if count else self.t("trash"),
                TRASH,
                "",
                icons.icon("trash"),
            )
            tree.addTopLevelItem(trash)

            def add_trash(parent: QTreeWidgetItem, entries: list[TrashEntry]) -> None:
                for entry in sorted(entries, key=lambda entry: not entry.is_dir):
                    kind = TRASHED_DIR if entry.is_dir else TRASHED
                    if entry.key is None:
                        kind = TRASH_PATH
                    icon = directory_icon if entry.is_dir else sheet_icon
                    item = self._item(entry.name, kind, entry.key or entry.original, icon)
                    parent.addChild(item)
                    if entry.key and "/" not in entry.key:
                        item.setToolTip(0, entry.original)
                    add_trash(item, entry.children)
                    if entry.expanded:
                        item.setExpanded(True)

            add_trash(trash, contents.trash)
            trash.setExpanded(TRASH_DIR in self.expanded)
            self._show_move_destinations(self.moving)
        tree.open_item = self._find(*self.current) if self.current else None
        selected = self._find(*selected_row) if selected_row else None
        if selected is None:
            selected = tree.open_item
        tree.blockSignals(False)
        if selected is not None:
            self._show_current(selected)
        if selection is None:
            tree.verticalScrollBar().setValue(scroll)
        QTimer.singleShot(0, tree, lambda: tree.setAnimated(True))
        self._contents = contents

    def _section_expanded(self, key: str) -> bool:
        return key not in self._collapsed_sections or (self.moving and key == "")

    def _show_current(self, item: QTreeWidgetItem) -> None:
        parents = []
        parent = item.parent()
        while parent is not None:
            parents.append(parent)
            parent = parent.parent()
        for parent in reversed(parents):
            kind, key = parent.data(0, ROLE)
            if kind == SECTION and not self._section_expanded(key):
                item = parent
                break
            if not parent.isExpanded():
                parent.setExpanded(True)
            self._remember(parent, True)
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)

    def _remember(self, item: QTreeWidgetItem, expanded: bool) -> None:
        data = item.data(0, ROLE)
        if not data:
            return
        kind, key = data
        if kind == SECTION and not self.moving:
            if expanded:
                self._collapsed_sections.discard(key)
            else:
                self._collapsed_sections.add(key)
        elif kind in (DIRECTORY, TRASH):
            key = TRASH_DIR if kind == TRASH else key
            (self.expanded.add if expanded else self.expanded.discard)(key)

    def clear_current(self) -> None:
        self._last_row = self._selected() or self._last_row
        self.current = None
        self.tree.open_item = None
        self.tree.setCurrentItem(None)
        self.tree.clearSelection()

    def focus_tree(self) -> None:
        tree = self.tree
        if tree.currentItem() is None:
            item = self._find(*self._last_row) if self._last_row else None
            if item is None or tree.visualItemRect(item).isEmpty():
                item = tree.topLevelItem(0)
                if item and item.isExpanded() and item.childCount():
                    item = item.child(0)
            if item and item.flags() & Qt.ItemFlag.ItemIsSelectable:
                tree.setCurrentItem(item)
        tree.setFocus(Qt.FocusReason.OtherFocusReason)

    def select(self, kind: str, key: str) -> None:
        kind = SHEET if kind == PINNED else kind
        self.current = (kind, key)
        item = None
        if kind == SHEET and not self._section_expanded("") and self._section_expanded(PINNED):
            item = self._find(PINNED, key)
        if item is None:
            item = self._find(kind, key)
        if item is None or self.search.text().strip():
            self.rebuild(selection=self.current)
            return
        self.controller.select(kind, key)
        tree = self.tree
        tree.open_item = item
        tree.blockSignals(True)
        self._show_current(item)
        tree.blockSignals(False)

    def _find(self, kind: str, key: str) -> QTreeWidgetItem | None:
        it = QTreeWidgetItemIterator(self.tree)
        pinned = None
        while item := it.value():
            data = item.data(0, ROLE)
            if data and data[1] == key:
                if data[0] == kind:
                    return item
                if kind == SHEET and data[0] == PINNED and pinned is None:
                    pinned = item
            it += 1
        return pinned

    def directory_neighbor(self, key: str) -> tuple[str, str] | None:
        item = self._find(DIRECTORY, key)
        if item is None:
            return None
        parent = item.parent()
        index = parent.indexOfChild(item)
        if index + 1 < parent.childCount():
            return parent.child(index + 1).data(0, ROLE)
        if index > 0:
            return parent.child(index - 1).data(0, ROLE)
        parent_row = parent.data(0, ROLE)
        return parent_row if parent_row[0] == DIRECTORY else None

    def reveal_directory(self, rel: str) -> None:
        self._collapsed_sections.discard("")
        self.expanded.add(rel)
        if self.search.text():
            self.search.clear()
        else:
            self.rebuild()
        item = self._find(DIRECTORY, rel)
        if item is not None:
            self._show_current(item)

    def _row_changed(self, item: QTreeWidgetItem | None) -> None:
        if item is not None and not self.moving:
            data = item.data(0, ROLE)
            if data:
                self.controller.select(*data)

    def current_directory(self) -> str:
        return self.controller.creation.directory

    def _clicked(self, item: QTreeWidgetItem, *, preview: bool = False) -> None:
        if self.moving:
            return
        data = item.data(0, ROLE)
        if not data:
            return
        kind, key = data
        if kind in (SHEET, PINNED):
            (self.preview_sheet if preview else self.open_sheet).emit(key)
        elif kind == HELP:
            self.open_help.emit()
        elif kind == TRASHED:
            self.open_trashed.emit(key)
        elif kind in (DIRECTORY, TRASH, TRASHED_DIR, TRASH_PATH):
            item.setExpanded(not item.isExpanded())

    def open_current(self) -> bool:
        item = self.tree.currentItem()
        if item is None or self.moving:
            return False
        if self.tree.toggle_current_section():
            return False
        data = item.data(0, ROLE)
        self._clicked(item)
        return bool(data) and data[0] in (SHEET, PINNED, HELP, TRASHED)

    def _selected(self) -> tuple[str, str] | None:
        it = self.tree.currentItem()
        return it.data(0, ROLE) if it else None

    def rename_current(self) -> None:
        data = self._selected()
        if data and data[0] in (SHEET, PINNED, DIRECTORY):
            self.rename.emit(data[1])

    def pin_current(self) -> None:
        data = self._selected()
        if data and data[0] in (SHEET, PINNED) and self._contents:
            self._set_pinned(data[1], not self._contents.is_pinned(data[1]))

    def show_current_in_directory(self) -> None:
        data = self._selected()
        if data and data[0] in (SHEET, PINNED, DIRECTORY):
            self.show_in_directory.emit(data[1])

    @property
    def moving(self) -> bool:
        return self._move_source is not None

    def _show_move_destinations(self, moving: bool) -> None:
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            data = item.data(0, ROLE)
            if data and (tuple(data) == (SECTION, PINNED) or data[0] in (HELP, TRASH)):
                item.setHidden(moving)

    def start_move(self) -> None:
        data = self._selected()
        if not data or data[0] not in (SHEET, PINNED, DIRECTORY):
            return
        self._move_source = tuple(data)
        self._delete_action.setEnabled(False)
        self._rename_action.setEnabled(False)
        self.btn_sheet.setEnabled(False)
        self.btn_directory.setEnabled(False)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.move_notice.setText(self.t("vim_move_notice", name=display_name(data[1])))
        self.move_notice.show()
        if self.search.text():
            self.search.clear()
        self.search.setEnabled(False)
        if data[0] == PINNED:
            item = self._find(SHEET, data[1])
            if item is not None:
                self._show_current(item)
        self._show_move_destinations(True)
        root = self._find(SECTION, "")
        if root is not None:
            root.setExpanded(True)

    def cancel_move(self) -> None:
        source, self._move_source = self._move_source, None
        if source is None:
            return
        self._delete_action.setEnabled(True)
        self._rename_action.setEnabled(True)
        self.btn_sheet.setEnabled(True)
        self.btn_directory.setEnabled(True)
        self.search.setEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.move_notice.hide()
        self._show_move_destinations(False)
        restore_source = self._selected() == (SECTION, "")
        root = self._find(SECTION, "")
        if root is not None:
            expanded = self._section_expanded("")
            root.setExpanded(expanded)
            restore_source = restore_source or not expanded
        if restore_source:
            item = self._find(*source)
            if item is not None:
                self._show_current(item)
        self._row_changed(self.tree.currentItem())

    def finish_move(self) -> None:
        data = self._selected()
        if self._move_source is None or not data:
            return
        kind, destination = data
        if kind != DIRECTORY and (kind, destination) != (SECTION, ""):
            return
        source = self._move_source[1]
        self.cancel_move()
        self.move_requested.emit(source, destination, None, False)

    def _trash_selected(self) -> None:
        data = self._selected()
        if data and data[0] in (SHEET, PINNED, DIRECTORY):
            self.trash.emit(data[1])
        elif data and data[0] in (TRASHED, TRASHED_DIR) and "/" not in data[1]:
            self.delete_forever.emit(data[1])

    def delete_current(self) -> None:
        data = self._selected()
        if data and data[0] == TRASH:
            if self._contents and self._contents.trash_count:
                self.empty_trash.emit()
        else:
            self._trash_selected()

    def restore_current(self) -> None:
        data = self._selected()
        if data and data[0] in (TRASHED, TRASHED_DIR) and "/" not in data[1]:
            self.restore.emit(data[1])

    def _menu(self, pos: QPoint) -> None:
        if self.moving:
            return
        item = self.tree.itemAt(pos)
        data = item.data(0, ROLE) if item else None
        kind, key = data or (SECTION, "")
        menu = QMenu(self)
        actions = {}

        def add(name: str, slot, icon_name: str | None = None) -> None:
            action = menu.addAction(icons.icon(icon_name or name), self.t(name))
            actions[action] = slot

        if kind in (SHEET, PINNED, DIRECTORY, SECTION):
            directory = self.controller.context_directory(kind, key)
            add("new_note", lambda: self.new_note.emit(directory))
            add("new_sheet", lambda: self.new_sheet.emit(directory))
            add("new_directory", lambda: self.new_directory.emit(directory))
        if kind in (SHEET, PINNED, DIRECTORY):
            menu.addSeparator()
            add("rename", lambda: self.rename.emit(key))
            if kind in (SHEET, PINNED):
                if self._contents and self._contents.is_pinned(key):
                    add("unpin", lambda: self._set_pinned(key, False))
                else:
                    add("pin", lambda: self._set_pinned(key, True))
            add("show_in_directory", lambda: self.show_in_directory.emit(key), "open_directory")
            menu.addSeparator()
            add("move_to_trash", lambda: self.trash.emit(key), "trash")
        elif kind in (TRASHED, TRASHED_DIR) and "/" not in key:
            add("restore", lambda: self.restore.emit(key))
            add("delete_forever", lambda: self.delete_forever.emit(key))
        elif kind == TRASH and self._contents and self._contents.trash_count:
            add("empty_trash", self.empty_trash.emit)
        if not menu.isEmpty():
            icons.show_in_menu(menu)
            chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
            if chosen in actions:
                QTimer.singleShot(0, self, actions[chosen])

    def _set_pinned(self, rel: str, pinned: bool) -> None:
        self.controller.service.set_pinned(rel, pinned)
        self.rebuild()

    def _dropped(self, dragged, target, position: int) -> None:
        if not dragged:
            return
        command = self.controller.drop(dragged, target, position)
        if isinstance(command, Move):
            self.move_requested.emit(command.rel, command.directory, command.index, command.unpin)
        elif isinstance(command, str):
            self.trash.emit(command)
        else:
            self.rebuild()
            self.changed.emit()
