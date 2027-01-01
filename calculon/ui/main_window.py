import contextlib
import logging
from collections.abc import Callable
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

from ..application import check_for_update
from ..application import open_workspace as create_workspace
from ..controllers.rates import RatesController
from ..controllers.spelling import SpellingController
from ..controllers.workspace import WorkspaceController
from ..documents import EXTERNAL, FILES, HELP, NOTE, SHEET, TRASHED, Document, display_name, inside
from ..engine import SheetResult, format_value
from ..engine.format import MONTHS_EN, MONTHS_UK, format_time
from ..paths import FONTS
from ..repositories.files import NotRegularFile
from ..repositories.settings import SettingsRepository, own_words_file
from ..repositories.sheets import SheetStore
from ..services.completion import KIND_ORDER
from ..services.file_sync import Action, Decision
from ..services.rates import RateFetcher
from ..services.settings import Settings, WindowState, expanded_directories
from ..services.spelling import SpellChecker, Status, probe
from ..services.workspace import Workspace
from ..translations import tr
from . import icons
from . import theme as themes
from .conflict import ConflictNotice
from .directory_dialog import directory_error
from .editor import SheetEdit, sheet_text
from .find_bar import FindBar
from .menus import build_menus
from .panes import PaneKeys
from .sidebar import Sidebar
from .tabs import Tabs, title

log = logging.getLogger(__name__)
SAVE_DELAY_MS = 500


class ClickLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event: QMouseEvent) -> None:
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
    spelling_loaded = Signal(object)

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        window_settings: SettingsRepository | None = None,
        fetch_rates: RateFetcher | None = None,
        open_workspace: Callable[[str], tuple[WorkspaceController, list[str]]] = create_workspace,
    ) -> None:
        super().__init__()
        if window_settings is None:
            window_settings = SettingsRepository()
            window_settings.store.setParent(self)
        self.window_settings = window_settings
        self.settings = settings or Settings.load(self.window_settings)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.settings.always_on_top)
        self.theme = themes.resolve(self.settings.theme, self.settings.colours)
        themes.apply(QApplication.instance(), self.theme)
        self.font_family = load_fonts()
        self._open_workspace = open_workspace
        self.controller, sheets = open_workspace(self.settings.sheets_dir)
        self._views: dict[Document, QTextDocument] = {}
        self._closing: Document | None = None
        self._qt_translator: QTranslator | None = None
        self._focus = False
        self._sidebar_before_focus = True

        self.rates = RatesController(self.settings.rates_sources(), self, fetch=fetch_rates)
        self.rates.changed.connect(self._engine_changed)
        self.rates.status_changed.connect(self._update_rates_label)

        self.sidebar = Sidebar(
            self.controller.sidebar,
            self.t,
            expanded=expanded_directories(self.window_settings),
            populate=False,
        )
        self.editor = SheetEdit(self.theme, plain_mode=self.settings.plain_mode)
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
        self.conflict_notice = ConflictNotice()
        self.conflict_notice.reload.clicked.connect(lambda: self._sync_sheet(Action.RELOAD))
        self.conflict_notice.save_copy.clicked.connect(self._save_conflict_copy)
        self.conflict_notice.overwrite.clicked.connect(lambda: self._sync_sheet(Action.OVERWRITE))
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
        self.vim_mode_label = QLabel()
        self.vim_mode_label.setObjectName("vimMode")
        self.vim_mode_label.hide()
        self.vim_command_bar = None
        self.vim_pending_label = QLabel()
        self.vim_pending_label.setObjectName("vimPending")
        self.vim_pending_label.hide()
        status = QGridLayout()
        status.setContentsMargins(0, 0, 0, 0)
        status.setHorizontalSpacing(0)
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
        for column, layout in ((0, left), (2, right)):
            side = QWidget()
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
            side.setLayout(layout)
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
        self.editor.vim_indent.connect(self._indent_selection)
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

        self._open_settings_after_probe = False
        self.spelling = SpellingController(self.editor, self.spelling_loaded.emit, own_words_file)
        self.spelling_probed.connect(self._spelling_probed)
        self.spelling_loaded.connect(self._spelling_loaded)

        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        QApplication.instance().focusChanged.connect(self._update_editor_actions)
        self.apply_settings()
        self._restore_window()
        self._open_initial(sheets)
        self.editor.setFocus()
        if self.settings.spell_check:
            self.editor.viewport().installEventFilter(self)
        QTimer.singleShot(0, self.rates, self.rates.refresh_if_stale)

    def t(self, key: str, **kw) -> str:
        return tr(self.settings.language, key, **kw)

    def _restore_window(self) -> None:
        state = WindowState.load(self.window_settings)
        if state.geometry is not None:
            self.restoreGeometry(state.geometry)
        else:
            self.resize(1000, 680)
        if state.splitter is not None:
            self.splitter.restoreState(state.splitter)
        self.set_sidebar_visible(state.sidebar)
        self.set_focus_mode(state.focus)

    def _open_initial(self, sheets: list[str], *, switching: bool = False) -> None:
        session = self.controller.session
        active = self.controller.restore_session(sheets)
        if session.read_error:
            self._session_failed(session.read_error)
        if session.expanded is not None:
            self.sidebar.rebuild()
        if active and self._activate(active):
            return
        last = "" if switching else self.settings.last_sheet
        try:
            initial = self.workspace.initial_sheet(sheets, last)
        except (OSError, UnicodeDecodeError) as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
        else:
            if initial is not None:
                self._load(*initial)
                return
        self.open_help()

    CALCULATOR_ACTIONS = (
        "toggle_comment",
        "copy_result",
        "copy_with_results",
        "insert_total",
        "insert_reference",
        "refresh_rates",
    )

    def _update_calculator_actions(self) -> None:
        visible = not self.settings.plain_mode
        for key in self.CALCULATOR_ACTIONS:
            action = self._actions[key]
            action.setVisible(visible)
            action.setEnabled(visible)
        self._update_editor_actions()

    def _update_editor_actions(self) -> None:
        focus = self.focusWidget()
        if not isinstance(focus, (QMenu, QMenuBar)):
            self._editor_focused = focus is self.editor
        for action in self.editor.actions():
            action.setEnabled(self._editor_focused and action.isVisible())

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowActivate:
            self._update_editor_actions()
        return super().event(event)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.vim_command_bar:
            if event.type() == QEvent.Type.Show:
                self.vim_mode_label.hide()
            elif event.type() == QEvent.Type.Hide:
                self.vim_mode_label.setVisible(bool(self.vim_mode_label.text()))
        if event.type() == QEvent.Type.Paint and obj is self.editor.viewport():
            obj.removeEventFilter(self)
            QTimer.singleShot(0, self, self._start_spelling_probe)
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
            return None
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
        self.conflict_notice.render(self.controller.conflict, self.t)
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
        build_menus(self)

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
        self.editor.set_engine(self.rates.service.table, s.engine_config(), s.format_options())

    def open_settings(self) -> None:
        if self.spelling.probing:
            self._open_settings_after_probe = True
            return
        self._set_spelling_status(probe())
        self._show_settings()

    def _show_settings(self) -> None:
        from .settings_dialog import SettingsDialog

        self._warn_missing_english_dictionary()
        dlg = SettingsDialog(self.settings, self.t, self, spell_status=self.spelling.status)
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
                controller, sheets = self._open_workspace(new.sheets_dir)
            except OSError as exc:
                QMessageBox.warning(
                    self,
                    self.t("settings_title"),
                    directory_error(self.settings.language, new.sheets_dir, exc),
                )
                new.sheets_dir = self.settings.sheets_dir
                directory_changed = False
            else:
                if not self._save_session():
                    return
                self.controller = controller
                self.editor.setReadOnly(True)
                self.session_error.hide()
                self.sidebar.set_controller(controller.sidebar)
        self.settings = new
        self.settings.save(self.window_settings)
        self.rates.set_sources(new.rates_sources())
        self.apply_settings()
        if directory_changed:
            self._open_initial(sheets, switching=True)
        elif help_changed and self.current[0] == HELP:
            self.open_help()
        self._warn_missing_english_dictionary()

    def set_theme(self, key: str) -> None:
        self.settings.theme = key
        self.settings.save(self.window_settings)
        self.apply_settings()

    def set_colours(self, key: str) -> None:
        self.settings.colours = key
        self.settings.save(self.window_settings)
        self.apply_settings()

    def _system_theme_changed(self) -> None:
        if self.settings.theme == "system":
            self.apply_settings()

    def set_language(self, key: str) -> None:
        self.settings.language = key
        self.settings.save(self.window_settings)
        self.apply_settings()
        if self.current[0] == HELP:
            self.open_help()

    def zoom(self, step: int) -> None:
        size = 14 if step == 0 else self.settings.font_size + step
        size = max(8, min(size, 40))
        if size == self.settings.font_size:
            return
        self.settings.font_size = size
        self.settings.save(self.window_settings)
        self.apply_settings()

    def _results_resized(self, width: int) -> None:
        self.settings.results_width = width
        self.settings.save(self.window_settings)

    def set_sidebar_visible(self, visible: bool) -> None:
        self.sidebar.setVisible(visible)
        self._actions["toggle_sidebar"].setChecked(visible)

    def set_focus_mode(self, on: bool) -> None:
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
        self.settings.plain_mode = on
        self.settings.save(self.window_settings)
        self.editor.set_plain_mode(on)
        self._actions["plain_mode"].setChecked(on)
        self._update_calculator_actions()
        self._update_calculator_status()

    def _update_calculator_status(self) -> None:
        plain = self.settings.plain_mode
        self.total_label.setVisible(not plain and self.message_label.isHidden())
        self.rates_label.setVisible(not plain and not self._focus)

    def _toggle_always_on_top(self) -> None:
        self.settings.always_on_top = not self.settings.always_on_top
        self.settings.save(self.window_settings)
        visible = self.isVisible()
        active = self.isActiveWindow()
        geometry = self.normalGeometry()
        state = self.windowState()
        focus = self.focusWidget()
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
        self.settings.save(self.window_settings)
        self.editor.set_line_numbers(self.settings.line_numbers)

    def _toggle_spelling(self) -> None:
        if (
            not self.settings.spell_check
            and self.spelling.status is None
            and not self.spelling.probing
        ):
            self._set_spelling_status(probe())
        if self.spelling.status is not None and not self.spelling.status.available:
            return
        self.settings.spell_check = not self.settings.spell_check
        self.settings.save(self.window_settings)
        self._update_spelling_action()
        self._apply_spelling()
        self._warn_missing_english_dictionary()

    def _update_spelling_action(self) -> None:
        action = self._actions["toggle_spelling"]
        enabled = self.spelling.status is None or self.spelling.status.available
        action.setEnabled(enabled)
        action.setChecked(enabled and self.settings.spell_check)

    def _set_spelling_status(self, status: Status) -> None:
        self.spelling.discovered(status)
        self._update_spelling_action()
        self._apply_spelling()

    def _start_spelling_probe(self) -> None:
        if self.settings.spell_check:
            self.spelling.discover(probe, self.spelling_probed.emit)

    def _spelling_probed(self, status: Status) -> None:
        show_settings = self._open_settings_after_probe
        self._open_settings_after_probe = False
        self._set_spelling_status(status)
        if self.spelling.closed or not self.isVisible():
            return
        if show_settings:
            self._show_settings()
        else:
            self._warn_missing_english_dictionary()

    def _warn_missing_english_dictionary(self) -> None:
        notice = self.spelling.missing_english(
            self.settings.spell_check, self.settings.spell_english
        )
        if notice is None:
            return
        preferred, active = notice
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

        QTimer.singleShot(0, warning, center)
        warning.exec()
        warning.deleteLater()

    def _apply_spelling(self) -> None:
        self.spelling.apply(self.settings.spell_check, self.settings.spell_english)

    def _spelling_loaded(self, checker: SpellChecker | None) -> None:
        self.spelling.loaded(checker, self.settings.spell_english)
        if checker is not None and not self.spelling.closed:
            self._apply_spelling()

    @property
    def workspace(self) -> Workspace:
        return self.controller.workspace

    @property
    def store(self) -> SheetStore:
        return self.workspace.store

    @property
    def current(self) -> tuple[str, str]:
        return self.controller.current

    def _title(self) -> str:
        app = self.t("app_name")
        active = self.workspace.active
        return f"{title(active, self.workspace, self.t)} - {app}" if active else app

    def _remember_position(self) -> None:
        self.controller.remember_position(
            self.editor.textCursor().position(), self.editor.verticalScrollBar().value()
        )

    def _session_failed(self, exc: OSError | UnicodeError) -> None:
        self.session_error.setText(str(exc))
        self.session_error.show()
        self.show_message(str(exc), 5000)

    def _save_session(self) -> bool:
        self._session_timer.stop()
        self._remember_position()
        try:
            self.controller.save_session(self._closing)
        except OSError as exc:
            self._session_failed(exc)
            return False
        self.session_error.setVisible(self.controller.session.read_error is not None)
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
        if index >= 0 and self.controller.keep(doc := self.tabs.tabData(index)):
            self.tabs.refresh(index, doc, self.workspace)
            self._session_timer.start()

    def _select_tab(self, index: int) -> None:
        doc = self.tabs.tabData(index)
        if doc and doc is not self.workspace.active and not self._activate(doc):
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
            text = self.controller.read_tab(doc, self.settings, already_open=doc in self._views)
        except NotRegularFile as exc:
            self.show_message(self.t("not_regular_file", path=exc), 5000)
            return False
        except (OSError, UnicodeDecodeError) as exc:
            if closing_current:
                return False
            if doc.kind == TRASHED:
                message = self.t("trash_preview_failed", name=display_name(doc.key), error=exc)
                QMessageBox.warning(self, self.t("trash"), message)
            else:
                QMessageBox.warning(self, self.t("app_name"), str(exc))
            self.sidebar.select(*self.current)
            return False
        if keep:
            self.controller.keep(doc)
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
            self.controller.activate(tab, text, history_index)
            self.editor.show_document(doc)
            cursor = self.editor.textCursor()
            cursor.setPosition(min(tab.position, doc.characterCount() - 1))
            self.editor.setTextCursor(cursor)
        self.editor.verticalScrollBar().setValue(tab.scroll)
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
            self.conflict_notice.hide()
            self._set_banner({HELP: "read_only_help", TRASHED: "read_only_trash"}.get(tab.kind))
        if tab.kind in (NOTE, EXTERNAL):
            self.sidebar.clear_current()
        else:
            self.sidebar.select(*tab.identity)
        if tab.kind == SHEET and self.settings.last_sheet != tab.key:
            self.settings.last_sheet = tab.key
            self.settings.save(self.window_settings)
        self._render_tabs()

    def _set_banner(self, key: str | None) -> None:
        self.editor.setReadOnly(bool(key))
        self.banner.setText(self.t(key) if key else "")
        self.banner.setVisible(bool(key))

    def new_note(self, directory: str | None = None) -> None:
        if not self.save_current():
            return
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
            doc = self.workspace.sheet(rel)
            if self._activate(doc, keep=True, history_index=index):
                self.editor.setFocus()
            return

    def open_help(self) -> None:
        self._activate(self.workspace.help_sheet())

    def open_trashed(self, name: str) -> None:
        self._activate(self.workspace.trashed_sheet(name))

    def _text_changed(self) -> None:
        tab = self.workspace.active
        if not tab:
            return
        preview = tab.preview
        if not self.controller.edit(lambda: sheet_text(self.editor.document())):
            return
        if tab.kind == NOTE or preview:
            self.tabs.refresh(self.workspace.documents.index(tab), tab, self.workspace)
            self._session_timer.start()
        if tab.kind == NOTE:
            self.setWindowTitle(self._title())
        else:
            self._save_timer.start()

    def _save_explicit(self) -> bool:
        tab = self.workspace.active
        if not tab or tab.kind != NOTE:
            return self.save_current(feedback=True)
        name = ""
        try:
            if not tab.target:
                directory = self.workspace.creation.destination(tab.directory)
                prompt = self.t("save_in", directory=directory or self.workspace.root.name)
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

    def close_tab(self, index: int) -> None:
        tab = self.tabs.tabData(index)
        if tab is None:
            return
        if tab.kind == NOTE and tab.note:
            answer = self._ask_save_note(tab)
            if answer == QMessageBox.ButtonRole.AcceptRole:
                self.tabs.setCurrentIndex(index)
                if self.workspace.active is not tab or not self._save_explicit():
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
        if tab is self.workspace.active and not self.save_current():
            return
        self.controller.close_tab(tab, lambda doc: self._activate(doc, closing_current=True))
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
        sheet = self.workspace.active
        if not sheet or sheet.kind not in FILES:
            return True
        controller = self.controller
        had_conflict = controller.conflict is not None
        try:
            result = controller.sync(
                sheet_text(self.editor.document()), action, self._watch_sheet_file
            )
        except OSError as exc:
            if controller.dirty:
                self._show_save_conflict()
            if controller.dirty or feedback:
                self.show_message(str(exc), 5000)
            return not controller.dirty

        decision, disk = result.decision, result.disk
        if feedback and not controller.dirty and result.read_error:
            self.show_message(str(result.read_error), 5000)
        if controller.conflict:
            self._show_save_conflict()
            if decision == Decision.CHANGED_AGAIN:
                self.show_message(self.t("save_conflict_changed_again"), 5000)
            return False
        if decision == Decision.WAIT:
            if had_conflict:
                self.conflict_notice.hide()
                self._save_timer.start()
            return False
        if decision == Decision.RELOAD:
            self._reload_sheet(sheet.key, disk)
            return True
        self._mark_synced(disk)
        if decision == Decision.WRITE:
            self._watch_sheet_file()
        if feedback and disk is not None:
            self.show_message(self.t("saved"), 2000)
        return True

    def _mark_synced(self, disk_text: str | None) -> None:
        protected = self.controller.mark_synced(sheet_text(self.editor.document()), disk_text)
        self._set_banner("read_only_file" if protected else None)
        self._save_timer.stop()
        self.conflict_notice.hide()

    def _watch_sheet_file(self) -> None:
        path = self.controller.active_file
        watched = self.file_watcher.files()
        current = str(path)
        stale = [name for name in watched if name != current]
        if stale:
            self.file_watcher.removePaths(stale)
        if current not in watched and path.is_file():
            self.file_watcher.addPath(current)

    def _show_save_conflict(self) -> None:
        self._save_timer.stop()
        self.conflict_notice.render(self.controller.conflict, self.t)
        self.conflict_notice.show()

    def _save_conflict_copy(self) -> None:
        kind, rel = self.current
        if kind not in FILES or not self.controller.dirty:
            return
        name = self.t("recovered_sheet", name=Path(rel).stem)
        text = sheet_text(self.editor.document())
        try:
            self.workspace.save_copy(self.workspace.active, name, text)
        except OSError as exc:
            QMessageBox.warning(self, self.t("save_copy"), str(exc))
            return
        self._save_timer.stop()
        active = self.workspace.active
        self._load(active, active.disk_text)
        self.editor.setFocus()

    def _file_changed(self, path: str) -> None:
        if (active := self.controller.active_file) and str(active) == path:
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
        self.show_message(self.t("external_change", name=display_name(rel)), 4000)

    def _sidebar_changed(self) -> None:
        if self.controller.remove_missing_sheet(self.save_current):
            self._open_fallback()

    def _open_fallback(self) -> None:
        self.editor.setReadOnly(True)
        if sheet := self.controller.fallback_sheet():
            self.open_sheet(sheet)
        if not self.workspace.active:
            self.open_help()

    def new_sheet(self, directory: str | None = None) -> None:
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

    def new_directory(self, parent: str | None = None) -> None:
        name, ok = self._ask_text(self.t("new_directory"), self.t("directory"))
        if not ok or not name.strip():
            return
        try:
            rel = self.workspace.create_directory(parent, name)
        except OSError as exc:
            QMessageBox.warning(self, self.t("app_name"), str(exc))
            return
        self.sidebar.reveal_directory(rel)

    def _ask_text(self, title: str, text: str) -> tuple[str, bool]:
        from PySide6.QtWidgets import QInputDialog

        dlg = QInputDialog(self)
        dlg.setWindowTitle(title)
        dlg.setLabelText(title)
        dlg.setTextValue(text)
        dlg.setOkButtonText(self.t("save"))
        dlg.setCancelButtonText(self.t("cancel"))

        def polish() -> None:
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
        old = display_name(rel)
        name, ok = self._ask_text(self.t("rename"), old)
        if not ok or not name.strip() or name == old:
            return
        if not self.save_current():
            return
        try:
            with self._pause_watches(rel):
                new_rel = self.controller.rename(rel, name)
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
        try:
            with self._pause_watches(rel):
                selection = self.controller.move_item(rel, directory, index, unpin=unpin)
        except OSError as exc:
            QMessageBox.warning(self, self.t("move_item"), str(exc))
            return
        _, new_rel = selection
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
            self.settings.save(self.window_settings)
        if kind in FILES:
            self._watch_sheet_file()
        self.sidebar.rebuild(selection=selection)

    @contextlib.contextmanager
    def _pause_watches(self, rel: str):
        target = self.store.path(rel)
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
            yield
        finally:
            for watcher, paths in paused:
                existing = [p for p in paths if Path(p).exists()]
                if existing:
                    watcher.addPaths(existing)

    def trash(self, rel: str) -> None:
        if not self.save_current():
            return
        neighbor = self.sidebar.directory_neighbor(rel)
        try:
            with self._pause_watches(rel):
                self.controller.trash(rel)
        except OSError as exc:
            QMessageBox.warning(self, self.t("move_to_trash"), str(exc))
            return
        if self.workspace.active:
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
            self.t("confirm_delete", name=display_name(name)),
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
        if not self.workspace.active:
            self.editor.setReadOnly(True)
        self._render_tabs()
        if restored:
            self.open_sheet(restored)
        if not self.workspace.active:
            self.open_help()
        self.sidebar.rebuild()

    def show_in_directory(self, rel: str) -> None:
        path = self.store.path(rel) if rel else self.store.root
        directory = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def show_message(self, text: str, ms: int) -> None:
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
        r = self.rates.service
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

    def _indent_selection(self, right: bool) -> None:
        if self.current[0] in (*FILES, NOTE):
            self.editor.indent_selection(right)

    def _toggle_comment(self) -> None:
        if self.current[0] in (*FILES, NOTE):
            self.editor.toggle_comment()

    def _focus_search(self) -> None:
        self.set_sidebar_visible(True)
        self.sidebar.search.setFocus()
        self.sidebar.search.selectAll()

    def show_shortcuts(self) -> None:
        from .shortcuts_dialog import ShortcutsDialog

        ShortcutsDialog(
            self.menuBar(),
            self.t,
            self,
            vim=self.editor.vim_on(),
            plain_mode=self.settings.plain_mode,
        ).exec()

    def about(self) -> None:
        from .about_dialog import AboutDialog

        icon = self.windowIcon().pixmap(64, 64)
        AboutDialog(self.t, self.theme, icon, self, check=check_for_update).exec()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.spelling.reopen(self.settings.spell_check, self.settings.spell_english)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.save_current() or not self._save_session():
            event.ignore()
            return
        sidebar = self._sidebar_before_focus if self._focus else not self.sidebar.isHidden()
        state = WindowState(self.saveGeometry(), self.splitter.saveState(), sidebar, self._focus)
        state.save(self.window_settings)
        self.settings.save(self.window_settings)
        self.spelling.close()
        super().closeEvent(event)
