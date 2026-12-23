"""Main window."""

import contextlib
import logging
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QFileSystemWatcher,
    QLibraryInfo,
    QObject,
    QSignalBlocker,
    Qt,
    QTimer,
    QTranslator,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QShowEvent,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..code_languages import default_registry
from ..engine import SheetResult, format_value
from ..engine.format import MONTHS_EN, MONTHS_UK, format_time
from ..file_sync import Action, Conflict, Decision, decide
from ..help_sheet import read_help
from ..paths import FONTS, data_dir
from ..rates import RatesService
from ..sessions import Session
from ..settings import Settings, open_settings, own_words_file, read_bool
from ..spelling import AUTOMATIC_SPELLING, SpellChecker, Status, probe
from ..storage import NotRegularFile, SheetChangedError, SheetStore, writable
from ..syntax import PLAIN, SyntaxRegistry
from ..translations import LANGUAGES, tr
from ..workspace import EXTERNAL, FILES, HELP, NOTE, SHEET, TRASHED, Document, Workspace, inside
from . import icons
from . import theme as themes
from .directory_dialog import directory_error
from .editor import EDIT_MENU, KIND_ORDER, SheetEdit, sheet_text
from .find_bar import FindBar
from .panes import PaneKeys
from .shortcuts_dialog import ShortcutsDialog, key_text
from .sidebar import DIRECTORY, Sidebar
from .syntax_button import SyntaxButton
from .tabs import Tabs, title

log = logging.getLogger(__name__)
FONT_FAMILY = "Fira Code"
SAVE_DELAY_MS = 500


class ClickLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


def load_fonts() -> str:
    family = ""
    for path in sorted(FONTS.glob("*.ttf")):
        font_id = QFontDatabase.addApplicationFont(str(path))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        if families:
            family = families[0]
    return family or QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


class MainWindow(QMainWindow):
    spelling_probed = Signal(object)
    spelling_loaded = Signal(object)  # a SpellChecker, from the thread that loads it

    def __init__(
        self, settings: Settings | None = None, *, syntaxes: SyntaxRegistry | None = None
    ) -> None:
        super().__init__()
        # main() passes what choose_sheets_directory() returned: the settings file may not
        # hold the chosen directory if Calculon can't write to it
        self.settings = settings or Settings.load()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.settings.always_on_top)
        self.theme = themes.resolve(self.settings.theme, self.settings.colours)
        themes.apply(QApplication.instance(), self.theme)
        self.font_family = load_fonts()
        self.workspace, sheets = Workspace.open(self.settings.sheets_dir)
        self.session = Session(self.store.root, data_dir())
        self._views: dict[Document, QTextDocument] = {}
        self._closing: Document | None = None
        self._dirty = False
        self._sheet_conflict: Conflict | None = None
        self._qt_translator: QTranslator | None = None
        self._focus = False
        self._sidebar_before_focus = True  # whether to show the sidebar when focus mode ends

        self.rates = RatesService(self.settings.rates_sources(), self)
        self.rates.changed.connect(self._engine_changed)
        self.rates.status_changed.connect(self._update_rates_label)

        self.sidebar = Sidebar(self.store, self.t, populate=False)
        self.editor = SheetEdit(self.theme, plain_mode=self.settings.plain_mode)
        self.syntaxes = syntaxes if syntaxes is not None else default_registry()
        self.syntax_button = SyntaxButton(self.syntaxes, self.t)
        self.syntax_button.selected.connect(self.select_syntax)
        self.editor.syntax_failed.connect(lambda: self.show_message(self.t("syntax_failed"), 4000))
        self._actions: dict[str, QAction] = {}
        self._editor_focused = False
        self.editor.results_width = self.settings.results_width
        self.session_error = QLabel()
        self.session_error.setWordWrap(True)
        self.session_error.setTextFormat(Qt.TextFormat.PlainText)
        self.session_error.hide()
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setObjectName("banner")
        self.banner.hide()
        self.conflict_notice = QWidget()
        self.conflict_notice.setObjectName("conflictNotice")
        self.conflict_notice.hide()
        conflict = QVBoxLayout(self.conflict_notice)
        self.conflict_text = QLabel()
        self.conflict_text.setWordWrap(True)
        self.conflict_text.setTextFormat(Qt.TextFormat.PlainText)
        conflict.addWidget(self.conflict_text)
        self._conflict_actions = QHBoxLayout()
        conflict.addLayout(self._conflict_actions)
        self.reload_from_disk_button = QPushButton()
        self.reload_from_disk_button.clicked.connect(lambda: self._sync_sheet(Action.RELOAD))
        self._conflict_actions.addWidget(self.reload_from_disk_button)
        self.save_copy_button = QPushButton()
        self.save_copy_button.clicked.connect(self._save_conflict_copy)
        self._conflict_actions.addWidget(self.save_copy_button)
        self.overwrite_button = QPushButton()
        self.overwrite_button.clicked.connect(lambda: self._sync_sheet(Action.OVERWRITE))
        self._conflict_actions.addWidget(self.overwrite_button)
        right = QWidget()
        box = QVBoxLayout(right)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.tabs = Tabs(self.t)
        self.tabs.currentChanged.connect(self._select_tab)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        box.addWidget(self.tabs)
        box.addWidget(self.session_error)
        box.addWidget(self.banner)
        box.addWidget(self.conflict_notice)
        box.addWidget(self.editor, 1)
        self.find_bar = FindBar(self.editor, self.t)
        box.addWidget(self.find_bar)
        self.splitter = QSplitter()
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(1, 1)
        # Only the toggle hides the sidebar. Dragging the divider stops at its minimum width.
        self.splitter.setCollapsible(0, False)
        self.splitter.setSizes([230, 770])
        self.splitter.setHandleWidth(1)
        self.setCentralWidget(self.splitter)

        self.total_label = ClickLabel()
        self.total_label.setObjectName("total")
        self.total_label.clicked.connect(self._copy_total)
        self.rates_label = ClickLabel()
        self.rates_label.setTextFormat(Qt.TextFormat.PlainText)
        self.rates_label.clicked.connect(lambda: self._actions["refresh_rates"].trigger())
        # vim mode: the mode at the far left and unfinished keys at the right, as in vim
        self.vim_mode_label = QLabel()
        self.vim_mode_label.setObjectName("vimMode")
        self.vim_mode_label.hide()
        self.vim_command_bar = None
        self.vim_pending_label = QLabel()
        self.vim_pending_label.setObjectName("vimPending")
        self.vim_pending_label.hide()
        # The total sits in the middle of the window. The two sides get the same width,
        # so the total stays put when the vim labels or the rates text change.
        status = QGridLayout()
        status.setContentsMargins(0, 0, 0, 0)
        # no gaps: the grid drops one beside an empty column, which would move the total
        status.setHorizontalSpacing(0)
        # in the status bar, so you can still click it while the sidebar is hidden
        self.sidebar_button = QToolButton()
        self.sidebar_button.setObjectName("sidebarButton")
        self.sidebar_button.clicked.connect(lambda: self._actions["toggle_sidebar"].trigger())
        left = QHBoxLayout()
        left.addWidget(self.sidebar_button)
        left.addWidget(self.vim_mode_label)
        self._command_layout = QHBoxLayout()
        left.addLayout(self._command_layout, 1)
        left.addStretch()
        status.addWidget(self.total_label, 0, 1)
        # a short note like "Copied $30.00" shows in the total's place for a moment
        self.message_label = QLabel()
        self.message_label.setObjectName("statusMessage")
        self.message_label.hide()
        status.addWidget(self.message_label, 0, 1)
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(self._hide_message)
        right = QHBoxLayout()
        right.addStretch()
        right.addWidget(self.vim_pending_label)
        right.addWidget(self.rates_label)
        right.addWidget(self.syntax_button)
        for column, layout in ((0, left), (2, right)):
            side = QWidget()
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
            side.setLayout(layout)
            # Long side labels may clip, but must never push the total off centre.
            side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            status.addWidget(side, 0, column)
        status.setColumnStretch(0, 1)
        status.setColumnStretch(2, 1)
        status_row = QWidget()
        status_row.setLayout(status)
        self.statusBar().addWidget(status_row, 1)
        self.editor.vim_mode_changed.connect(self._show_vim_mode)
        self.editor.vim_pending_changed.connect(
            lambda text: self._show_vim(self.vim_pending_label, text)
        )
        self.editor.vim_search.connect(lambda forward: self.find_bar.open(backward=not forward))
        self.editor.vim_command.connect(lambda: self._open_vim_command(self.editor))
        self.editor.vim_sheet_history.connect(self._jump_sheet_history)
        self.editor.vim_tab.connect(self._vim_tab)
        self.editor.vim_indent.connect(self.editor.indent_selection)
        # vim mode's Ctrl+W h/l between the sheet list, the sheet and its answers
        self.pane_keys = PaneKeys(self.sidebar, self.editor, self)
        self.pane_keys.command_requested.connect(self._open_vim_command)
        self.pane_keys.pending_changed.connect(
            lambda text: self._show_vim(self.vim_pending_label, text)
        )
        self.statusBar().setSizeGripEnabled(False)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save_current)
        self._session_timer = QTimer(self)
        self._session_timer.setSingleShot(True)
        self._session_timer.setInterval(SAVE_DELAY_MS)
        self._session_timer.timeout.connect(self._save_session)
        self.tabs.tabMoved.connect(self._move_tab)
        self.conflict_notice.installEventFilter(self)
        self.tabs.tabBarDoubleClicked.connect(self._keep_tab)
        self.editor.textChanged.connect(self._text_changed)
        self.editor.evaluated.connect(self._show_total)
        self.editor.copied.connect(self._copy)
        self.editor.results.reference_rejected.connect(
            lambda key: self.show_message(self.t(key), 2000)
        )
        self.editor.results_resized.connect(self._results_resized)
        self.file_watcher = QFileSystemWatcher(self)
        self.file_watcher.fileChanged.connect(self._file_changed)

        s = self.sidebar
        s.open_sheet.connect(self.open_sheet)
        s.preview_sheet.connect(lambda rel: self.open_sheet(rel, preview=True))
        s.open_help.connect(self.open_help)
        s.open_trashed.connect(self.open_trashed)
        s.new_note.connect(self.new_note)
        s.new_sheet.connect(self.new_sheet)
        s.new_directory.connect(self.new_directory)
        s.rename.connect(self.rename)
        s.move_requested.connect(self.move_item)
        s.trash.connect(self.trash)
        s.restore.connect(self.restore)
        s.delete_forever.connect(self.delete_forever)
        s.empty_trash.connect(self.empty_trash)
        s.show_in_directory.connect(self.show_in_directory)
        s.changed.connect(self._sidebar_changed)

        self.spell_status: Status | None = None
        self._spell_probing = False
        self._open_settings_after_probe = False
        self._spell: SpellChecker | None = None
        self._spell_loading = False
        self._spell_closed = False
        self._missing_english_notice: tuple[str, str | None] | None = None
        self.spelling_probed.connect(self._spelling_probed)
        self.spelling_loaded.connect(self._spelling_loaded)

        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        QApplication.instance().focusChanged.connect(self._update_editor_actions)
        self.apply_settings()  # sets the theme first, then builds the menus with its icons
        self._restore_window()
        self._open_initial(sheets)
        self.editor.setFocus()
        if self.settings.spell_check:
            self.editor.viewport().installEventFilter(self)
        QTimer.singleShot(0, self.rates, self.rates.refresh_if_stale)

    def t(self, key: str, **kw) -> str:
        return tr(self.settings.language, key, **kw)

    def _directory_error(self, directory: str, exc: OSError) -> str:
        return directory_error(self.settings.language, directory, exc)

    def _restore_window(self) -> None:
        qs = open_settings()
        geo = qs.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1000, 680)
        state = qs.value("window/splitter")
        if state is not None:
            self.splitter.restoreState(state)
        self.set_sidebar_visible(read_bool(qs.value("window/sidebar", True)))
        self.set_focus_mode(read_bool(qs.value("window/focus", False)))

    def _open_initial(self, sheets: list[str], *, switching: bool = False) -> None:
        active = self.session.restore(self.workspace, sheets)
        if self.session.read_error:
            self._session_failed(self.session.read_error)
        if self.session.expanded is not None:
            self.sidebar.expanded = self.session.expanded
            self.sidebar.rebuild()
        if active and self._activate(active):
            return
        last = "" if switching else self.settings.last_sheet
        for attempt in range(2):
            if attempt:
                sheets = self.store.all_sheets()
            if last and last in sheets:
                rel = last
            elif pinned := self.store.pinned():
                rel = pinned[0].rel
            elif sheets:
                rel = sheets[0]
            else:
                break
            try:
                text = self.store.read(rel)
            except FileNotFoundError:
                continue
            except (OSError, UnicodeDecodeError) as exc:
                QMessageBox.warning(self, self.t("app_name"), str(exc))
                break
            self._load(self.workspace.sheet(rel), text)
            return
        self.open_help()

    # menu text key -> icon name, where they differ
    ICONS = {
        "close_tab": "close",
        "next_tab": "caret_down",
        "previous_tab": "caret_up",
        "toggle_comment": "comment",
        "find_in_sheet": "search",
        "find_next": "caret_down",
        "find_previous": "caret_up",
        "find": "sheet",
        "toggle_sidebar": "sidebar",
        "focus_mode": "focus",
        "plain_mode": "type",
        "toggle_line_numbers": "line_numbers",
        "toggle_spelling": "spell_add",
        "help_sheet": "help",
        "refresh_rates": "refresh",
    }
    CALCULATOR_ACTIONS = (
        "copy_result",
        "copy_with_results",
        "insert_total",
        "insert_reference",
        "refresh_rates",
    )

    def _action(
        self,
        menu,
        key: str,
        slot,
        shortcut=None,
        *,
        checkable: bool = False,
        editor_only: bool = False,
    ) -> QAction:
        act = QAction(self.t(key), menu)
        name = self.ICONS.get(key, key)
        if name in icons.NAMES:
            act.setProperty("icon_name", name)  # the shortcuts window shows it for every item
            # checkable items keep their tick instead: Fusion hides it behind an icon
            if not checkable:
                act.setIcon(icons.icon(name))
        if shortcut is not None:
            if isinstance(shortcut, list):
                act.setShortcuts(shortcut)
            else:
                act.setShortcut(QKeySequence(shortcut))
        act.setCheckable(checkable)
        act.triggered.connect(self.editor.dismiss_cursor_hint)
        act.triggered.connect(slot)
        menu.addAction(act)
        # Register on a widget as well so shortcuts work with the menu bar hidden.
        shortcut_owner = self.editor if editor_only else self
        if editor_only:
            act.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut_owner.addAction(act)
        self._actions[key] = act
        return act

    def build_menus(self) -> None:
        bar = self.menuBar()
        menus = [act.menu() for act in bar.actions()]
        bar.clear()
        for act in self._actions.values():
            self.removeAction(act)
            self.editor.removeAction(act)
        self._actions.clear()
        for menu in menus:
            if menu is not None:
                menu.deleteLater()
        standard_key = QKeySequence.StandardKey
        mac = sys.platform == "darwin"
        m = bar.addMenu(self.t("menu_file"))
        self._action(m, "new_note", lambda: self.new_note(), standard_key.New)
        self._action(m, "new_sheet", lambda: self.new_sheet(self.sidebar.current_directory()))
        self._action(
            m,
            "new_directory",
            lambda: self.new_directory(self.sidebar.current_directory()),
            "Ctrl+Shift+N",
        )
        close_key = "Ctrl+Shift+W" if self.settings.vim_mode and not mac else "Ctrl+W"
        self._action(m, "close_tab", lambda: self.close_tab(self.tabs.currentIndex()), close_key)
        tab_ctrl = "Meta" if mac else "Ctrl"
        self._action(m, "next_tab", lambda: self._step_tab(1), f"{tab_ctrl}+Tab")
        self._action(m, "previous_tab", lambda: self._step_tab(-1), f"{tab_ctrl}+Shift+Tab")
        self._action(m, "open_directory", lambda: self.show_in_directory(""))
        self._action(m, "save", self._save_explicit, standard_key.Save)
        m.addSeparator()
        self._action(m, "settings", self.open_settings, "Ctrl+,")
        m.addSeparator()
        quit_act = self._action(m, "quit", self.close, standard_key.Quit)
        quit_act.setMenuRole(QAction.MenuRole.QuitRole)

        m = bar.addMenu(self.t("menu_edit"))
        ed = self.editor
        self._action(m, "undo", ed.undo, standard_key.Undo, editor_only=True)
        self._action(m, "redo", ed.redo, standard_key.Redo, editor_only=True)
        m.addSeparator()
        self._action(m, "cut", ed.cut, standard_key.Cut, editor_only=True)
        self._action(m, "copy", ed.copy, standard_key.Copy, editor_only=True)
        self._action(m, "paste", ed.paste, standard_key.Paste, editor_only=True)
        self._action(m, "select_all", ed.selectAll, standard_key.SelectAll, editor_only=True)
        m.addSeparator()
        self._action(m, "toggle_comment", ed.toggle_comment, "Ctrl+/", editor_only=True)
        self._action(m, "copy_result", self._copy_current_result, "Ctrl+Shift+C")
        self._action(m, "copy_with_results", self._copy_with_results, "Ctrl+Alt+C")
        m.addSeparator()
        self._action(m, "insert_total", ed.insert_total, "Ctrl+T", editor_only=True)
        self._action(m, "insert_reference", ed.insert_line_reference, "Ctrl+L", editor_only=True)
        m.addSeparator()
        fb = self.find_bar
        self._action(m, "find_in_sheet", lambda: fb.open(), standard_key.Find)
        for key, slot, label in (
            ("find_next", fb.step, "Enter"),
            ("find_previous", lambda: fb.step(backward=True), "Shift+Enter"),
        ):
            act = self._action(m, key, slot)
            act.setProperty("shortcut_label", label)
            act.setText(f"{act.text()}\t{label}")
        self._action(m, "find", self._focus_search, "Ctrl+P")

        m = bar.addMenu(self.t("menu_view"))
        act = self._action(m, "always_on_top", self._toggle_always_on_top, checkable=True)
        act.setChecked(self.settings.always_on_top)
        # The pin shows the state because Fusion draws an icon instead of a tick.
        act.setIcon(icons.icon("pin" if self.settings.always_on_top else "unpin"))
        m.addSeparator()
        sub = m.addMenu(icons.icon("theme"), self.t("theme"))
        group = QActionGroup(sub)
        for key in ("dark", "light", "system"):
            act = self._action(
                sub, f"theme_{key}", lambda _=False, k=key: self.set_theme(k), checkable=True
            )
            act.setChecked(self.settings.theme == key)
            group.addAction(act)
        sub = m.addMenu(icons.icon("colours"), self.t("colours"))
        group = QActionGroup(sub)
        for key in themes.PALETTES:
            act = self._action(
                sub, f"colours_{key}", lambda _=False, k=key: self.set_colours(k), checkable=True
            )
            act.setChecked(self.settings.colours == key)
            group.addAction(act)
        sub = m.addMenu(icons.icon("language"), self.t("language"))
        group = QActionGroup(sub)
        for key, name in LANGUAGES.items():
            act = QAction(name, sub, checkable=True)
            act.setChecked(self.settings.language == key)
            act.triggered.connect(lambda _=False, k=key: self.set_language(k))
            group.addAction(act)
            sub.addAction(act)
        m.addSeparator()
        self._action(
            m,
            "zoom_in",
            lambda: self.zoom(1),
            [QKeySequence(standard_key.ZoomIn), QKeySequence("Ctrl+=")],
        )
        self._action(m, "zoom_out", lambda: self.zoom(-1), standard_key.ZoomOut)
        self._action(m, "zoom_reset", lambda: self.zoom(0), "Ctrl+0")
        m.addSeparator()
        act = self._action(m, "toggle_sidebar", self.set_sidebar_visible, "Ctrl+\\", checkable=True)
        act.setChecked(not self.sidebar.isHidden())
        self.sidebar_button.setIcon(icons.icon("sidebar"))
        keys = key_text(act.shortcut())
        self.sidebar_button.setToolTip(f"{self.t('shortcuts_sidebar')} ({keys})")
        act = self._action(m, "focus_mode", self.set_focus_mode, "Ctrl+Shift+F", checkable=True)
        act.setChecked(self._focus)
        act = self._action(m, "plain_mode", self.set_plain_mode, "Ctrl+Shift+P", checkable=True)
        act.setChecked(self.editor.syntax == PLAIN)
        act = self._action(
            m, "toggle_line_numbers", self._toggle_line_numbers, "Ctrl+Shift+L", checkable=True
        )
        act.setChecked(self.settings.line_numbers)
        self._action(
            m,
            "toggle_spelling",
            self._toggle_spelling,
            "Ctrl+Alt+S" if mac else "F7",
            checkable=True,
        )
        self._update_spelling_action()
        self.editor.menu_actions = {key: self._actions[key] for group in EDIT_MENU for key in group}

        m = bar.addMenu(self.t("menu_help"))
        # Qt maps Ctrl to Command on macOS; Cmd+? belongs to the system Help menu.
        self._action(m, "help_sheet", self.open_help, "Ctrl+Shift+H" if mac else "F1")
        self._action(
            m,
            "shortcuts",
            self.show_shortcuts,
            "Ctrl+Shift+K" if mac else "Shift+F1",
        )
        self._action(m, "refresh_rates", self.rates.refresh, "Ctrl+R" if mac else "F5")
        m.addSeparator()
        about = self._action(m, "about", self.about)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        for menu in bar.findChildren(QMenu):
            menu.installEventFilter(self)
        self._update_calculator_actions()

    def _update_calculator_actions(self) -> None:
        visible = self.editor.calculating
        self._actions["toggle_comment"].setVisible(bool(self.editor.syntax.comment))
        for key in self.CALCULATOR_ACTIONS:
            action = self._actions[key]
            action.setVisible(visible)
            action.setEnabled(visible)
        self._update_editor_actions()

    def _update_editor_actions(self) -> None:
        focus = self.focusWidget()
        # While navigating the menus, use the focus of the pane that opened them.
        if not isinstance(focus, (QMenu, QMenuBar)):
            self._editor_focused = focus is self.editor
        for action in self.editor.actions():
            action.setEnabled(self._editor_focused and action.isVisible())

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowActivate:
            # Focus can move while the window is inactive without emitting focusChanged.
            self._update_editor_actions()
        return super().event(event)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.conflict_notice and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            actions = self._conflict_actions
            buttons = (self.reload_from_disk_button, self.save_copy_button, self.overwrite_button)
            needed = (
                sum(b.sizeHint().width() for b in buttons if not b.isHidden())
                + 2 * actions.spacing()
            )
            narrow = needed > self.conflict_notice.width() - 24
            actions.setDirection(
                actions.Direction.TopToBottom if narrow else actions.Direction.LeftToRight
            )
        if obj is self.vim_command_bar:
            if event.type() == QEvent.Type.Show:
                self.vim_mode_label.hide()
            elif event.type() == QEvent.Type.Hide:
                self.vim_mode_label.setVisible(bool(self.vim_mode_label.text()))
        if event.type() == QEvent.Type.Paint and obj is self.editor.viewport():
            # Start the probe after the editor's first paint.
            obj.removeEventFilter(self)
            QTimer.singleShot(0, self, self._start_spelling_probe)
        # Handle shortcuts here so pressing one while a menu is open also closes it.
        if isinstance(obj, QMenu) and event.type() in (
            QEvent.Type.ShortcutOverride,
            QEvent.Type.KeyPress,
        ):
            assert isinstance(event, QKeyEvent)
            action = self._action_for_key(event)
            if action is not None:
                if event.type() == QEvent.Type.ShortcutOverride:
                    event.accept()
                else:
                    while (popup := QApplication.activePopupWidget()) is not None:
                        popup.close()
                    QTimer.singleShot(0, action, action.trigger)
                return True
        return super().eventFilter(obj, event)

    def _action_for_key(self, event: QKeyEvent) -> QAction | None:
        mods = event.modifiers()
        function_key = Qt.Key.Key_F1.value <= event.key() <= Qt.Key.Key_F35.value
        chord = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        if not (mods & (chord | Qt.KeyboardModifier.MetaModifier) or function_key):
            return None  # plain letters pick menu items by their underlined letter
        pressed = QKeySequence(event.keyCombination())
        for action in self._actions.values():
            if action.isEnabled() and any(
                key.matches(pressed) == QKeySequence.SequenceMatch.ExactMatch
                for key in action.shortcuts()
            ):
                return action
        return None

    def apply_settings(self) -> None:
        s = self.settings
        app = QApplication.instance()
        self.theme = themes.resolve(s.theme, s.colours)
        if isinstance(app, QApplication):
            themes.apply(app, self.theme)
        font = QFont(self.font_family)
        font.setPointSize(s.font_size)
        font.setStyleHint(QFont.StyleHint.Monospace)
        if hasattr(font, "setFeature"):
            tag = QFont.Tag("calt")
            if s.ligatures:
                font.unsetFeature(tag)
            else:
                font.setFeature(tag, 0)
        self.editor.setFont(font)
        self.editor.apply_theme(self.theme)
        self.editor.set_results_width(s.results_width)
        self.editor.set_line_numbers(s.line_numbers)
        self.editor.set_vim(s.vim_mode)
        if not s.vim_mode:
            if self.vim_command_bar:
                self.vim_command_bar.hide()
            self.pane_keys.reset()
        self.sidebar.tree.vim_selection = s.vim_mode
        self.sidebar.tree.viewport().update()
        self._update_save_conflict_notice()
        self.reload_from_disk_button.setText(self.t("reload_from_disk"))
        self.save_copy_button.setText(self.t("save_copy"))
        self.overwrite_button.setText(self.t("overwrite_file"))
        self._engine_changed()
        self._load_qt_translation()
        self.sidebar.tr_ = self.t
        self.sidebar.retranslate()
        self.tabs.retranslate()
        self.tabs.render(self.workspace)
        self.find_bar.retranslate()
        self.editor.kind_labels = {k: self.t(f"kind_{k}") for k in KIND_ORDER}
        self.editor.words = {k: self.t(f"word_{k}") for k in ("total", "prev", "line")}
        self.editor.spell_texts = {k: self.t(f"spell_{k}") for k in ("add", "ignore", "none")}
        self._apply_spelling()
        self.total_label.setToolTip(self.t("total_tip"))
        self._update_rates_label()
        self.setWindowTitle(self._title())
        self.build_menus()
        self._update_syntax_button()

    @staticmethod
    def _show_vim(label: QLabel, text: str) -> None:
        label.setText(text)
        label.setVisible(bool(text))

    def _show_vim_mode(self, text: str) -> None:
        self.vim_mode_label.setText(text)
        bar = self.vim_command_bar
        self.vim_mode_label.setVisible(bool(text) and (bar is None or bar.isHidden()))

    def _open_vim_command(self, source: QWidget) -> None:
        if self.vim_command_bar is None:
            from side_vim import CommandLine

            bar = CommandLine()
            bar.setObjectName("vimCommandBar")
            bar.register("w", lambda args: self._vim_save(args, close=False))
            bar.register("wq", lambda args: self._vim_save(args, close=True))
            bar.register("q", self._vim_quit)
            bar.unknown_command.connect(
                lambda cmd: self.show_message(self.t("vim_unknown_command", command=cmd), 5000)
            )
            bar.installEventFilter(self)
            self._command_layout.addWidget(bar)
            self.vim_command_bar = bar
        self.vim_command_bar.open(source)

    def _load_qt_translation(self) -> None:
        """Qt's own texts (Close, OK, Cancel, Yes, No) in the UI language."""
        app = QApplication.instance()
        if app is None:
            return
        if self._qt_translator is not None:
            app.removeTranslator(self._qt_translator)
            self._qt_translator = None
        if self.settings.language == "en":
            return
        translator = QTranslator(self)
        directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load(f"qtbase_{self.settings.language}", directory):
            app.installTranslator(translator)
            self._qt_translator = translator
        else:
            log.warning("no Qt translation for %s in %s", self.settings.language, directory)

    def _engine_changed(self) -> None:
        s = self.settings
        self.editor.set_engine(self.rates.table, s.engine_config(), s.format_options())

    def open_settings(self) -> None:
        if self._spell_probing:
            self._open_settings_after_probe = True
            return
        self._set_spelling_status(probe())
        self._show_settings()

    def _show_settings(self) -> None:
        from .settings_dialog import SettingsDialog

        self._warn_missing_english_dictionary()
        dlg = SettingsDialog(self.settings, self.t, self)
        try:
            if dlg.exec() != SettingsDialog.DialogCode.Accepted:
                return
            new = dlg.result_settings()
        finally:
            dlg.deleteLater()
        help_changed = (
            new.language != self.settings.language
            or new.number_style != self.settings.number_style
            or new.time_format != self.settings.time_format
        )
        directory_changed = (
            Path(new.sheets_dir).expanduser() != Path(self.settings.sheets_dir).expanduser()
        )
        sheets = None
        if directory_changed:
            if not self.save_current():
                return
            try:
                workspace, sheets = Workspace.open(new.sheets_dir)
            except OSError as exc:
                QMessageBox.warning(
                    self, self.t("settings_title"), self._directory_error(new.sheets_dir, exc)
                )
                new.sheets_dir = self.settings.sheets_dir
                directory_changed = False
            else:
                if not self._save_session():
                    return
                self.workspace = workspace
                self.session = Session(self.store.root, data_dir())
                self.editor.setReadOnly(True)
                self.session_error.hide()
                self.sidebar.set_store(self.store)
        self.settings = new
        self.settings.save()
        self.rates.set_sources(new.rates_sources())
        self.apply_settings()
        if directory_changed:
            self._open_initial(sheets, switching=True)
        elif help_changed and self.current[0] == HELP:
            self.open_help()
        self._warn_missing_english_dictionary()

    def set_theme(self, key: str) -> None:
        self.settings.theme = key
        self.settings.save()
        self.apply_settings()

    def set_colours(self, key: str) -> None:
        self.settings.colours = key
        self.settings.save()
        self.apply_settings()

    def _system_theme_changed(self) -> None:
        if self.settings.theme == "system":
            self.apply_settings()

    def set_language(self, key: str) -> None:
        self.settings.language = key
        self.settings.save()
        self.apply_settings()
        if self.current[0] == HELP:
            self.open_help()

    def zoom(self, step: int) -> None:
        size = 14 if step == 0 else self.settings.font_size + step
        size = max(8, min(size, 40))
        if size == self.settings.font_size:
            return
        self.settings.font_size = size
        self.settings.save()
        self.apply_settings()

    def _results_resized(self, width: int) -> None:
        self.settings.results_width = width
        self.settings.save()

    def set_sidebar_visible(self, visible: bool) -> None:
        self.sidebar.setVisible(visible)
        self._actions["toggle_sidebar"].setChecked(visible)

    def set_focus_mode(self, on: bool) -> None:
        """Hide the menu bar, the sidebar and the rates date, so only the sheet and its total show.
        When focus mode ends, the sidebar comes back if it was open before."""
        if on and not self._focus:
            self._sidebar_before_focus = not self.sidebar.isHidden()
            self.set_sidebar_visible(False)
        elif self._focus and not on:
            self.set_sidebar_visible(self._sidebar_before_focus)
        self._focus = on
        self.menuBar().setHidden(on)
        self.tabs.setHidden(on)
        self._update_calculator_status()
        self._actions["focus_mode"].setChecked(on)

    def set_plain_mode(self, on: bool) -> None:
        tab = self._active
        if not tab:
            return
        choice = self.syntaxes.toggle_plain(
            tab.syntax, tab.target, on=on, plain_default=self.settings.plain_mode
        )
        if choice is not None:
            tab.syntax = choice
            self._session_timer.start()
        else:
            self.settings.plain_mode = on
            self.settings.save()
        self._apply_syntax()

    def select_syntax(self, key: str) -> None:
        if tab := self._active:
            tab.syntax = tab.syntax.select(key)
            self._apply_syntax()
            self._session_timer.start()
            self.editor.setFocus()

    def _update_syntax_button(self) -> None:
        tab = self._active
        choice = tab.syntax.selected if tab else ""
        self.syntax_button.update_selection(self.editor.syntax, choice)

    def _apply_syntax(self) -> None:
        tab = self._active
        if not tab:
            return
        syntax = self.syntaxes.resolve(
            tab.syntax, tab.target, plain_default=self.settings.plain_mode
        )
        self.editor.set_syntax(syntax)
        self._actions["plain_mode"].setChecked(syntax == PLAIN)
        self._update_syntax_button()
        self._update_calculator_actions()
        self._update_calculator_status()
        self._update_spelling_action()

    def _update_calculator_status(self) -> None:
        self.total_label.setVisible(self.editor.calculating and self.message_label.isHidden())
        self.rates_label.setVisible(self.editor.calculating and not self._focus)

    def _toggle_always_on_top(self) -> None:
        self.settings.always_on_top = not self.settings.always_on_top
        self.settings.save()
        visible = self.isVisible()
        active = self.isActiveWindow()
        geometry = self.normalGeometry()
        state = self.windowState()
        focus = self.focusWidget()
        # Changing window flags can hide the widget; preserve its placement and state.
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.settings.always_on_top)
        self.setWindowState(Qt.WindowState.WindowNoState)
        self.setGeometry(geometry)
        self.setWindowState(state)
        if visible:
            attribute = Qt.WidgetAttribute.WA_ShowWithoutActivating
            without_activating = self.testAttribute(attribute)
            self.setAttribute(attribute, without_activating or not active)
            self.show()
            self.setAttribute(attribute, without_activating)
            if active:
                self.activateWindow()
            if focus is not None:
                focus.setFocus(Qt.FocusReason.OtherFocusReason)
        act = self._actions["always_on_top"]
        act.setChecked(self.settings.always_on_top)
        act.setIcon(icons.icon("pin" if self.settings.always_on_top else "unpin"))

    def _toggle_line_numbers(self) -> None:
        self.settings.line_numbers = not self.settings.line_numbers
        self.settings.save()
        self.editor.set_line_numbers(self.settings.line_numbers)

    def _toggle_spelling(self) -> None:
        if not self.settings.spell_check and self.spell_status is None and not self._spell_probing:
            self._set_spelling_status(probe())
        if self.spell_status is not None and not self.spell_status.available:
            return
        self.settings.spell_check = not self.settings.spell_check
        self.settings.save()
        self._update_spelling_action()
        self._apply_spelling()
        self._warn_missing_english_dictionary()

    def _update_spelling_action(self) -> None:
        action = self._actions["toggle_spelling"]
        enabled = self.editor.syntax.highlight is None and (
            self.spell_status is None or self.spell_status.available
        )
        action.setEnabled(enabled)
        action.setChecked(enabled and self.settings.spell_check)

    def _set_spelling_status(self, status: Status) -> None:
        self.spell_status = status
        self._update_spelling_action()
        self._apply_spelling()

    def _start_spelling_probe(self) -> None:
        if not self.settings.spell_check or self.spell_status is not None:
            return
        self._spell_probing = True

        def probe_in_background() -> None:
            try:
                status = probe()
            except Exception:
                log.exception("couldn't check which spelling dictionaries are available")
                status = Status(library=False)
            with contextlib.suppress(RuntimeError):  # Qt may have deleted the window
                self.spelling_probed.emit(status)

        threading.Thread(target=probe_in_background, name="spelling-discovery", daemon=True).start()

    def _spelling_probed(self, status: Status) -> None:
        self._spell_probing = False
        show_settings = self._open_settings_after_probe
        self._open_settings_after_probe = False
        self._set_spelling_status(status)
        if self._spell_closed or not self.isVisible():
            return
        if show_settings:
            self._show_settings()
        else:
            self._warn_missing_english_dictionary()

    def _warn_missing_english_dictionary(self) -> None:
        preferred = self.settings.spell_english
        status = self.spell_status
        if status is None:
            return
        active = status.english_for(preferred) if status.library else None
        if preferred in (AUTOMATIC_SPELLING, active):
            self._missing_english_notice = None
            return
        notice = (preferred, active)
        if not self.settings.spell_check or notice == self._missing_english_notice:
            return

        self._missing_english_notice = notice
        dictionary = self.t(f"spell_dict_{preferred}")
        if active is None:
            message = self.t("spell_english_notice_none", dictionary=dictionary)
        else:
            message = self.t(
                "spell_english_notice_fallback",
                dictionary=dictionary,
                fallback=self.t(f"spell_dict_{active}"),
            )
        self._show_spelling_warning(message)

    def _show_spelling_warning(self, message: str) -> None:
        warning = QMessageBox(self)
        warning.setOption(QMessageBox.Option.DontUseNativeDialog)
        warning.setIcon(QMessageBox.Icon.Warning)
        warning.setWindowTitle(self.t("tab_spelling"))
        warning.setText(message)
        warning.setStandardButtons(QMessageBox.StandardButton.Ok)

        def center() -> None:
            frame = warning.frameGeometry()
            frame.moveCenter(self.frameGeometry().center())
            bounds = self.screen().availableGeometry()
            warning.move(
                max(bounds.left(), min(frame.left(), bounds.right() - frame.width() + 1)),
                max(bounds.top(), min(frame.top(), bounds.bottom() - frame.height() + 1)),
            )

        # Qt sizes the dialog when it opens.
        QTimer.singleShot(0, warning, center)
        warning.exec()
        warning.deleteLater()

    def _apply_spelling(self) -> None:
        status = self.spell_status
        if (
            self._spell_closed
            or not self.settings.spell_check
            or status is None
            or not status.available
        ):
            self.editor.set_spell_checker(None)
            return
        sources = status.selected(self.settings.spell_english)
        if self._spell is not None and self._spell.sources == sources:
            self.editor.set_spell_checker(self._spell)
            return
        self.editor.set_spell_checker(None)
        if self._spell_loading:
            return
        # Load Hunspell in the background. Windows opens its checker on the UI thread
        # when it checks the first word.
        self._spell_loading = True
        own, vocabulary = own_words_file(), self.editor.vocabulary

        def load() -> None:
            checker = SpellChecker.load(sources, own, vocabulary)
            try:
                self.spelling_loaded.emit(checker)
            except RuntimeError:  # the window closed meanwhile
                checker.close()

        threading.Thread(target=load, name="spelling", daemon=True).start()

    def _spelling_loaded(self, checker: SpellChecker) -> None:
        self._spell_loading = False
        if self._spell_closed:
            checker.close()
            return
        status = self.spell_status
        assert status is not None
        sources = status.selected(self.settings.spell_english)
        if checker.sources != sources:
            checker.close()
        else:
            previous = self._spell
            if previous is not None:
                checker.ignored.update(previous.ignored)
                checker.own.update(previous.own)
                previous.close()
            self._spell = checker
        self._apply_spelling()

    @property
    def store(self) -> SheetStore:
        return self.workspace.store

    @property
    def _active(self) -> Document | None:
        return self.workspace.active

    @property
    def current(self) -> tuple[str, str]:
        return self._active.identity if self._active else ("", "")

    def _title(self) -> str:
        app = self.t("app_name")
        return f"{title(self._active, self.workspace, self.t)} - {app}" if self._active else app

    def _remember_position(self) -> None:
        if self._active:
            self._active.position = self.editor.textCursor().position()
            self._active.scroll = self.editor.verticalScrollBar().value()

    def _session_failed(self, exc: OSError | UnicodeError) -> None:
        self.session_error.setText(str(exc))
        self.session_error.show()
        self.show_message(str(exc), 5000)

    def _save_session(self) -> bool:
        self._session_timer.stop()
        self._remember_position()
        try:
            self.session.save(self.workspace, self.sidebar.expanded, closing=self._closing)
        except OSError as exc:
            self._session_failed(exc)
            return False
        self.session_error.setVisible(self.session.read_error is not None)
        return True

    def _render_tabs(self) -> None:
        self.tabs.render(self.workspace)
        self.setWindowTitle(self._title())
        for item in self._views.keys() - set(self.workspace.documents):
            if self._views[item] is not self.editor.document():
                self._views.pop(item).deleteLater()
        self._session_timer.start()

    def _move_tab(self, start: int, end: int) -> None:
        self.workspace.move_tab(start, end)
        self._session_timer.start()

    def _keep_tab(self, index: int) -> None:
        if index >= 0 and (doc := self.tabs.tabData(index)).preview:
            doc.preview = False
            self.tabs.refresh(index, doc, self.workspace)
            self._session_timer.start()

    def _select_tab(self, index: int) -> None:
        doc = self.tabs.tabData(index)
        if doc and doc is not self._active and not self._activate(doc):
            self.tabs.render(self.workspace)
        self.editor.setFocus()

    def _step_tab(self, step: int) -> None:
        if self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count())

    def _vim_tab(self, forward: bool, count: int | None) -> None:
        if not forward:
            self._step_tab(-(count or 1))
        elif count is None:
            self._step_tab(1)
        elif count <= self.tabs.count():
            self.tabs.setCurrentIndex(count - 1)

    def _read_tab(self, doc: Document) -> str | None:
        if doc.kind == HELP:
            try:
                return read_help(self.settings.language, self.settings.number_style)
            except OSError:
                return ""
        try:
            return self.workspace.read(doc)
        except FileNotFoundError:
            if doc.kind == EXTERNAL and doc in self._views:
                return None
            raise

    def _activate(
        self,
        doc: Document,
        *,
        keep: bool = False,
        history_index: int | None = None,
        closing_current: bool = False,
    ) -> bool:
        if not closing_current and not self.save_current():
            self.sidebar.select(*self.current)
            return False
        try:
            text = self._read_tab(doc)
        except NotRegularFile as exc:
            self.show_message(self.t("not_regular_file", path=exc), 5000)
            return False
        except (OSError, UnicodeDecodeError) as exc:
            if closing_current:
                return False
            if doc.kind == TRASHED:
                message = self.t(
                    "trash_preview_failed", name=self.store.display_name(doc.key), error=exc
                )
                QMessageBox.warning(self, self.t("trash"), message)
            else:
                QMessageBox.warning(self, self.t("app_name"), str(exc))
            self.sidebar.select(*self.current)
            return False
        if keep:
            doc.preview = False
        self._load(doc, text, history_index=history_index)
        return True

    def _load(self, tab: Document, text: str | None, *, history_index: int | None = None) -> None:
        if watched := self.file_watcher.files():
            self.file_watcher.removePaths(watched)
        self._remember_position()
        with QSignalBlocker(self.editor):
            doc = self._views.get(tab)
            if doc is None:
                doc = self._views[tab] = self.editor.new_document(text or "", self)
            elif tab.kind != NOTE and text is not None and text != tab.disk_text:
                self.editor.replace_document_text(doc, text)
            self.workspace.activate(tab, history_index=history_index)
            self.editor.show_document(doc)
            cursor = self.editor.textCursor()
            cursor.setPosition(min(tab.position, doc.characterCount() - 1))
            self.editor.setTextCursor(cursor)
        self.editor.verticalScrollBar().setValue(tab.scroll)
        self._apply_syntax()
        self.editor.recalculate()
        self.find_bar.sheet_changed()
        if self.vim_command_bar:
            self.vim_command_bar.hide()
        self.editor.vim_reset()
        self.editor._cursor_moved()
        if tab.kind in FILES:
            self._mark_synced(text)
            self._watch_sheet_file()
        else:
            self._dirty = False
            self._clear_save_conflict()
            tab.disk_text = text if tab.kind != NOTE else None
            self._set_banner({HELP: "read_only_help", TRASHED: "read_only_trash"}.get(tab.kind))
        if tab.kind in (NOTE, EXTERNAL):
            self.sidebar.clear_current()
        else:
            self.sidebar.select(*tab.identity)
        if tab.kind == SHEET and self.settings.last_sheet != tab.key:
            self.settings.last_sheet = tab.key
            self.settings.save()
        self._render_tabs()

    def _set_banner(self, key: str | None) -> None:
        self.editor.setReadOnly(bool(key))
        self.banner.setText(self.t(key) if key else "")
        self.banner.setVisible(bool(key))

    def new_note(self, directory: str | None = None) -> None:
        if not self.save_current():
            return
        if directory is None:
            directory = self.sidebar.current_directory()
            if self._active and self._active.kind == NOTE and not directory:
                directory = self._active.directory
        self._load(self.workspace.new_note(directory), "")
        self.editor.setFocus()

    def open_paths(self, paths: list[str]) -> None:
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        if modal := QApplication.activeModalWidget():
            modal.raise_()
            modal.activateWindow()
            if paths:
                modal.finished.connect(
                    lambda: QTimer.singleShot(0, self, lambda: self.open_paths(paths))
                )
            return
        for path in paths:
            self.open_path(Path(path))

    def open_path(self, path: Path) -> None:
        try:
            doc = self.workspace.open_path(path)
        except OSError as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
            return
        self._activate(doc, keep=True)
        self.editor.setFocus()

    def open_sheet(self, rel: str, focus: bool = False, *, preview: bool = False) -> None:
        try:
            doc = self.workspace.sheet(rel, preview=preview)
        except OSError as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
            return
        if self._activate(doc, keep=not preview) and focus:
            self.editor.setFocus()

    def _jump_sheet_history(self, forward: bool) -> None:
        for index, rel in self.workspace.history_entries(forward):
            if not self.store.path(rel).is_file():
                continue
            doc = self.workspace.sheet(rel)
            if self._activate(doc, keep=True, history_index=index):
                self.editor.setFocus()
            return

    def open_help(self) -> None:
        self._activate(self.workspace.help_sheet())

    def open_trashed(self, name: str) -> None:
        self._activate(self.workspace.trashed_sheet(name))

    def _text_changed(self) -> None:
        tab = self._active
        if tab is None:
            return
        if tab.kind in FILES:
            if tab.preview:
                if sheet_text(self.editor.document()) == tab.editor_text:
                    return
                self._keep_tab(self.tabs.currentIndex())
            self._dirty = True
            self._save_timer.start()
        elif tab.kind == NOTE:
            tab.note = sheet_text(self.editor.document())
            self.tabs.refresh(self.workspace.documents.index(tab), tab, self.workspace)
            self.setWindowTitle(self._title())
            self._session_timer.start()

    def _save_explicit(self) -> bool:
        tab = self._active
        if not tab or tab.kind != NOTE:
            return self.save_current(feedback=True)
        name = ""
        try:
            if not tab.target:
                directory = self.workspace.note_directory(tab.directory)
                prompt = self.t("save_in", directory=directory or self.store.root.name)
                name, ok = self._ask_text(prompt, self.t("untitled"))
                if not ok or not name.strip():
                    return False
            self.workspace.save_note(tab, name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
            return False
        self._load(tab, tab.disk_text)
        self.editor.setFocus()
        if self._save_session():
            self.show_message(self.t("saved"), 2000)
        return True

    def _ask_save_note(self, tab: Document) -> QMessageBox.ButtonRole:
        buttons = QMessageBox.StandardButton
        question = QMessageBox(self)
        question.setOption(QMessageBox.Option.DontUseNativeDialog)
        question.setIcon(QMessageBox.Icon.Question)
        question.setWindowTitle(self.t("close_tab"))
        question.setTextFormat(Qt.TextFormat.PlainText)
        question.setText(self.t("save_note", name=title(tab, self.workspace, self.t)))
        question.setStandardButtons(buttons.Save | buttons.Cancel)
        question.setDefaultButton(buttons.Save)
        question.addButton(self.t("discard"), QMessageBox.ButtonRole.DestructiveRole)
        for button in question.buttons():
            button.setMinimumWidth(button.sizeHint().width())
        question.exec()
        answer = question.buttonRole(question.clickedButton())
        question.deleteLater()
        return answer

    def _activate_neighbor(self, tab: Document) -> bool:
        if not self.save_current():
            return False
        for neighbor in self.workspace.neighbors(tab):
            if self._activate(neighbor, closing_current=True):
                return True
            if neighbor.kind in FILES and not self.workspace.path(neighbor).is_file():
                self.workspace.remove(neighbor)
        self.open_help()
        return self._active is not tab

    def close_tab(self, index: int) -> None:
        tab = self.tabs.tabData(index)
        if tab is None:
            return
        if tab.kind == NOTE and tab.note:
            answer = self._ask_save_note(tab)
            if answer == QMessageBox.ButtonRole.AcceptRole:
                self.tabs.setCurrentIndex(index)
                if self._active is not tab or not self._save_explicit():
                    return
            elif answer != QMessageBox.ButtonRole.DestructiveRole:
                return
        if len(self.workspace.documents) == 1:
            self._closing = tab
            try:
                self.close()
            finally:
                self._closing = None
            return
        if tab is self._active and not self._activate_neighbor(tab):
            return
        self.workspace.remove(tab)
        self._render_tabs()
        self._save_session()

    def save_current(self, *, feedback: bool = False) -> bool:
        self._save_timer.stop()
        return self._sync_sheet(Action.SAVE, feedback=feedback)

    def _vim_save(self, args: str, *, close: bool) -> None:
        if args:
            self.show_message(self.t("vim_no_arguments"), 5000)
            return
        if self._save_explicit() and close:
            self.close_tab(self.tabs.currentIndex())

    def _vim_quit(self, args: str) -> None:
        if args:
            self.show_message(self.t("vim_no_arguments"), 5000)
        else:
            self.close_tab(self.tabs.currentIndex())

    def _sync_sheet(self, action: Action, *, feedback: bool = False) -> bool:
        sheet = self._active
        if not sheet or sheet.kind not in FILES:
            return True
        text = sheet_text(self.editor.document())
        self._dirty = text != sheet.editor_text
        try:
            disk = self.workspace.read(sheet)
        except (FileNotFoundError, UnicodeDecodeError) as exc:
            if feedback and not self._dirty:
                self.show_message(str(exc), 5000)
            disk = None
        except OSError as exc:
            if self._dirty:
                self._save_failed(exc)
            elif feedback:
                self.show_message(str(exc), 5000)
            return not self._dirty
        self._watch_sheet_file()
        decision = decide(sheet, text, disk, action, self._sheet_conflict)
        if decision == Decision.SYNCED:
            self._mark_synced(disk)
        elif decision == Decision.WRITE:
            if not self._write_sheet(sheet, text, disk):
                return False
        elif decision == Decision.RELOAD:
            self._reload_sheet(sheet.key, disk)
            return True
        elif decision == Decision.CONFLICT:
            self._show_save_conflict(disk)
            return False
        elif decision == Decision.CHANGED_AGAIN:
            self._refresh_save_conflict(disk)
            return False
        else:
            if self._sheet_conflict:
                self._clear_save_conflict()
                self._save_timer.start()
            return False
        if feedback and disk is not None:
            self.show_message(self.t("saved"), 2000)
        return True

    def _save_failed(self, exc: OSError) -> None:
        self._sheet_conflict = Conflict(None, str(exc))
        self._show_save_conflict(None)
        self.show_message(str(exc), 5000)

    def _write_sheet(self, sheet: Document, text: str, expected_text: str) -> bool:
        file_text = sheet.file_text(text, expected_text)
        try:
            self.workspace.write(sheet, text, expected_text)
        except SheetChangedError as exc:
            if exc.disk_text != file_text:
                self._refresh_save_conflict(exc.disk_text)
                return False
        except OSError as exc:
            log.exception("could not save sheet %s", sheet.key)
            self._save_failed(exc)
            return False
        self._mark_synced(file_text)
        self._watch_sheet_file()
        return True

    def _mark_synced(self, disk_text: str | None) -> None:
        """Record the current file and editor text as the saved versions."""
        sheet = self._active
        assert sheet and sheet.kind in FILES
        sheet.disk_text = disk_text
        sheet.editor_text = sheet_text(self.editor.document())
        try:
            protected = disk_text is not None and not writable(self.workspace.path(sheet))
        except OSError:
            protected = True
        self._set_banner("read_only_file" if protected else None)
        self._save_timer.stop()
        self._dirty = False
        self._clear_save_conflict()

    def _watch_sheet_file(self) -> None:
        path = self.workspace.path(self._active)
        watched = self.file_watcher.files()
        stale = [name for name in watched if name != str(path)]
        if stale:
            self.file_watcher.removePaths(stale)
        if str(path) not in watched and path.is_file():
            self.file_watcher.addPath(str(path))

    def _clear_save_conflict(self) -> None:
        self._sheet_conflict = None
        self.conflict_notice.hide()

    def _update_save_conflict_notice(self) -> None:
        conflict = self._sheet_conflict
        readable = conflict is not None and conflict.disk_text is not None
        message = self.t("save_conflict" if readable else "save_copy_only")
        if conflict and conflict.error:
            message = self.t("save_failed", error=conflict.error)
        self.conflict_text.setText(message)
        self.reload_from_disk_button.setVisible(readable)
        self.overwrite_button.setVisible(readable)

    def _show_save_conflict(self, disk_text: str | None, *, refresh: bool = False) -> None:
        previous = self._sheet_conflict
        # Keep the disk version offered for overwrite until the user confirms it.
        if previous is None or refresh or (previous.disk_text is None) != (disk_text is None):
            self._sheet_conflict = Conflict(disk_text)
        self._save_timer.stop()
        self._update_save_conflict_notice()
        self.conflict_notice.show()

    def _refresh_save_conflict(self, disk_text: str | None) -> None:
        self._show_save_conflict(disk_text, refresh=True)
        self.show_message(self.t("save_conflict_changed_again"), 5000)

    def _save_conflict_copy(self) -> None:
        kind, rel = self.current
        if kind not in FILES or not self._dirty:
            return
        name = self.t("recovered_sheet", name=Path(rel).stem)
        text = sheet_text(self.editor.document())
        try:
            self.workspace.save_copy(self._active, name, text)
        except OSError as exc:
            QMessageBox.warning(self, self.t("save_copy"), str(exc))
            return
        self._save_timer.stop()
        self._load(self._active, self._active.disk_text)
        self.editor.setFocus()

    def _file_changed(self, path: str) -> None:
        if self.current[0] in FILES and str(self.workspace.path(self._active)) == path:
            self._sync_sheet(Action.WATCH)

    def _reload_sheet(self, rel: str, text: str) -> None:
        editor = self.editor
        document = editor.document()
        position = editor.textCursor().position()
        scroll = editor.verticalScrollBar().value()
        with QSignalBlocker(editor):
            editor.replace_document_text(document, text)
        editor.recalculate()
        cursor = editor.textCursor()
        cursor.setPosition(min(position, document.characterCount() - 1))
        editor.setTextCursor(cursor)
        editor.verticalScrollBar().setValue(scroll)
        self._mark_synced(text)
        self.show_message(self.t("external_change", name=self.store.display_name(rel)), 4000)

    def _sidebar_changed(self) -> None:
        kind, key = self.current
        if kind == SHEET and not self.store.path(key).exists():
            if not self.save_current():
                return
            self.workspace.remove(self._active)
            self._open_fallback()

    def _open_fallback(self) -> None:
        self.editor.setReadOnly(True)
        sheets = self.store.all_sheets()
        if sheets:
            self.open_sheet(sheets[0])
        if not self._active:
            self.open_help()

    def new_sheet(self, directory: str = "") -> None:
        name, ok = self._ask_text(self.t("new_sheet"), self.t("untitled"))
        if not ok or not name.strip():
            return
        if not self.save_current():
            return
        try:
            rel = self.workspace.create_sheet(directory, name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
            return
        self.open_sheet(rel, focus=True)

    def new_directory(self, parent: str = "") -> None:
        name, ok = self._ask_text(self.t("new_directory"), self.t("directory"))
        if not ok or not name.strip():
            return
        try:
            rel = self.workspace.create_directory(parent, name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
            return
        self.sidebar.expanded.add(rel)
        self.sidebar.search.clear()
        self.sidebar.rebuild(selection=(DIRECTORY, rel))

    def _ask_text(self, title: str, text: str) -> tuple[str, bool]:
        """A one-line prompt with room around it, OK styled as the main button."""
        dlg = QInputDialog(self)
        dlg.setWindowTitle(title)
        dlg.setLabelText(title)
        dlg.setTextValue(text)
        dlg.setOkButtonText(self.t("save"))
        dlg.setCancelButtonText(self.t("cancel"))

        def polish() -> None:  # the buttons and layout exist only once it is shown
            layout = dlg.layout()
            if layout is not None:
                layout.setContentsMargins(20, 18, 20, 16)
                layout.setSpacing(12)
            for button in dlg.findChildren(QPushButton):
                if button.text().replace("&", "") == self.t("save"):
                    button.setObjectName("primary")
                    button.style().unpolish(button)
                    button.style().polish(button)
            dlg.resize(max(dlg.width(), 380), dlg.height())

        QTimer.singleShot(0, dlg, polish)
        ok = dlg.exec() == QInputDialog.DialogCode.Accepted
        return dlg.textValue(), ok

    def rename(self, rel: str) -> None:
        old = self.store.display_name(rel)
        name, ok = self._ask_text(self.t("rename"), old)
        if not ok or not name.strip() or name == old:
            return
        if not self.save_current():
            return
        try:
            new_rel = self.workspace.rename(rel, name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("rename"), str(exc))
            return
        self._relocated(new_rel)

    def move_item(
        self, rel: str, directory: str, index: int | None = None, unpin: bool = False
    ) -> None:
        if rel.rpartition("/")[0] == directory and index is None and not unpin:
            return
        if not self.save_current():
            return
        is_directory = self.store.path(rel).is_dir()
        try:
            new_rel = self.workspace.move_item(rel, directory, index, unpin=unpin)
        except OSError as exc:
            QMessageBox.warning(self, self.t("move_item"), str(exc))
            return
        if directory:
            self.sidebar.expanded.add(directory)
        selection = (DIRECTORY if is_directory else SHEET, new_rel)
        if new_rel != rel:
            self._relocated(new_rel, selection)
        else:
            self.sidebar.rebuild(selection=selection)

    def _relocated(self, new_rel: str, selection: tuple[str, str] | None = None) -> None:
        self._render_tabs()
        kind, key = self.current
        if kind == SHEET and inside(key, new_rel):
            self.sidebar.current = self.current
            self.settings.last_sheet = key
            self.settings.save()
        if kind in FILES:
            self._watch_sheet_file()
        self.sidebar.rebuild(selection=selection)

    def trash(self, rel: str) -> None:
        if not self.save_current():
            return
        target = self.store.path(rel)
        neighbor = self.sidebar.directory_neighbor(rel)
        paused = []
        for watcher in (self.sidebar.watcher, self.file_watcher):
            paths = [
                p
                for p in watcher.directories() + watcher.files()
                if Path(p).resolve().is_relative_to(target)
            ]
            if paths:
                watcher.removePaths(paths)
                paused.append((watcher, paths))
        try:
            try:
                self.workspace.trash(rel)
            finally:
                for watcher, paths in paused:
                    existing = [p for p in paths if Path(p).exists()]
                    if existing:
                        watcher.addPaths(existing)
        except OSError as exc:
            QMessageBox.warning(self, self.t("move_to_trash"), str(exc))
            return
        if self._active:
            self._render_tabs()
        else:
            self._open_fallback()
        self.sidebar.rebuild(selection=neighbor)

    def restore(self, name: str) -> None:
        try:
            rel = self.workspace.restore(name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("restore"), str(exc))
            return
        self._trash_changed(rel)

    def delete_forever(self, name: str) -> None:
        answer = QMessageBox.question(
            self,
            self.t("delete_forever"),
            self.t("confirm_delete", name=self.store.display_name(name)),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.workspace.delete_forever(name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("delete_forever"), str(exc))
            return
        self._trash_changed()

    def empty_trash(self) -> None:
        answer = QMessageBox.question(self, self.t("empty_trash"), self.t("confirm_empty"))
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.workspace.empty_trash()
        except OSError as exc:
            QMessageBox.warning(self, self.t("empty_trash"), str(exc))
            return
        self._trash_changed()

    def _trash_changed(self, restored: str | None = None) -> None:
        if not self._active:
            self.editor.setReadOnly(True)
        self._render_tabs()
        if restored:
            self.open_sheet(restored)
        if not self._active:
            self.open_help()
        self.sidebar.rebuild()

    def show_in_directory(self, rel: str) -> None:
        path = self.store.path(rel) if rel else self.store.root
        directory = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def show_message(self, text: str, ms: int) -> None:
        """Show text in the total's place for ms milliseconds. Unlike QStatusBar's own
        messages, it leaves the vim mode and the rates where they are."""
        self.message_label.setText(text)
        self.total_label.hide()
        self.message_label.show()
        self._message_timer.start(ms)

    def _hide_message(self) -> None:
        self.message_label.hide()
        self._update_calculator_status()

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.show_message(self.t("copied", text=text), 2000)

    def _copy_current_result(self) -> None:
        results = self.editor.results
        if results.hasFocus():
            results.copy_selected()
            return
        text = self.editor.current_result()
        if text:
            self._copy(text)

    def _copy_with_results(self) -> None:
        QGuiApplication.clipboard().setText(self.editor.text_with_results())
        self.show_message(self.t("copied", text="…"), 2000)

    def _copy_total(self) -> None:
        result = self.editor.result
        if result is not None and result.total is not None:
            self._copy(format_value(result.total, self.settings.format_options()))

    def _show_total(self, result: SheetResult) -> None:
        if diagnostic := result.total_diagnostic:
            text = diagnostic.render(self.t(diagnostic.template))
        elif result.total is None:
            self.total_label.setText("")
            return
        else:
            text = format_value(result.total, self.settings.format_options())
        self.total_label.setText(self.t("total", text=text))

    def _update_rates_label(self) -> None:
        r = self.rates
        if r.busy:
            text = self.t("rates_updating")
        else:
            when = self._rates_time(r.table.updated) if r.table.updated else self.t("rates_never")
            source = r.table.source or "-"
            if source == "bundled snapshot":
                source = self.t("rates_bundled")
            if r.error:
                text = self.t("rates_error", error=r.error, when=when)
            else:
                text = self.t("rates_ok", when=when, source=source)
        self.rates_label.setText(text)
        self.rates_label.setToolTip(self.t("rates_tip"))

    def _rates_time(self, stamp: float) -> str:
        dt = datetime.fromtimestamp(stamp)
        time = format_time(dt, self.settings.time_24h)
        if self.settings.language == "uk":
            return f"{dt.day} {MONTHS_UK[dt.month - 1]} {dt.year}, {time}"
        return f"{dt.day} {MONTHS_EN[dt.month - 1][:3]} {dt.year}, {time}"

    def _focus_search(self) -> None:
        self.set_sidebar_visible(True)
        self.sidebar.search.setFocus()
        self.sidebar.search.selectAll()

    def show_shortcuts(self) -> None:
        ShortcutsDialog(
            self.menuBar(),
            self.t,
            self,
            vim=self.editor.vim_on(),
            plain_mode=not self.editor.calculating,
        ).exec()

    def about(self) -> None:
        from .about_dialog import AboutDialog

        AboutDialog(self.t, self.theme, self.windowIcon().pixmap(64, 64), self).exec()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if self._spell_closed:
            self._spell_closed = False
            self._apply_spelling()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self.save_current() or not self._save_session():
            event.ignore()
            return
        qs = open_settings()
        qs.setValue("window/geometry", self.saveGeometry())
        qs.setValue("window/splitter", self.splitter.saveState())
        sidebar = self._sidebar_before_focus if self._focus else not self.sidebar.isHidden()
        qs.setValue("window/sidebar", sidebar)
        qs.setValue("window/focus", self._focus)
        self.settings.save()
        self._spell_closed = True
        checker = self._spell
        if checker is not None:
            self.editor.set_spell_checker(None)
            self._spell = None
            checker.close()
        super().closeEvent(event)
