import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenu

from ..translations import LANGUAGES
from . import icons
from . import theme as themes
from .editor import EDIT_MENU

if TYPE_CHECKING:
    from .main_window import MainWindow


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


def build_menus(window: MainWindow) -> None:
    def add(
        menu: QMenu,
        key: str,
        slot,
        shortcut=None,
        *,
        checkable: bool = False,
        editor_only: bool = False,
    ) -> QAction:
        act = QAction(window.t(key), menu)
        name = ICONS.get(key, key)
        if name in icons.NAMES:
            act.setProperty("icon_name", name)
            if not checkable:
                act.setIcon(icons.icon(name))
        if shortcut is not None:
            if isinstance(shortcut, list):
                act.setShortcuts(shortcut)
            else:
                act.setShortcut(QKeySequence(shortcut))
        act.setCheckable(checkable)
        act.triggered.connect(window.editor.dismiss_cursor_hint)
        act.triggered.connect(slot)
        menu.addAction(act)
        shortcut_owner = window.editor if editor_only else window
        if editor_only:
            act.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut_owner.addAction(act)
        window._actions[key] = act
        return act

    bar = window.menuBar()
    menus = [act.menu() for act in bar.actions()]
    bar.clear()
    for act in window._actions.values():
        window.removeAction(act)
        window.editor.removeAction(act)
    window._actions.clear()
    for menu in menus:
        if menu is not None:
            menu.deleteLater()

    _file_menu(window, add)
    _edit_menu(window, add)
    _view_menu(window, add)
    window.editor.menu_actions = {key: window._actions[key] for group in EDIT_MENU for key in group}
    _help_menu(window, add)
    for menu in bar.findChildren(QMenu):
        menu.installEventFilter(window)
    window._update_calculator_actions()


def _file_menu(window: MainWindow, add) -> None:
    menu = window.menuBar().addMenu(window.t("menu_file"))
    standard_key = QKeySequence.StandardKey
    mac = sys.platform == "darwin"
    add(menu, "new_note", lambda: window.new_note(), standard_key.New)
    add(menu, "new_sheet", lambda: window.new_sheet())
    add(menu, "new_directory", lambda: window.new_directory(), "Ctrl+Shift+N")
    close_key = "Ctrl+Shift+W" if window.settings.vim_mode and not mac else "Ctrl+W"
    add(menu, "close_tab", lambda: window.close_tab(window.tabs.currentIndex()), close_key)
    tab_ctrl = "Meta" if mac else "Ctrl"
    add(menu, "next_tab", lambda: window._step_tab(1), f"{tab_ctrl}+Tab")
    add(menu, "previous_tab", lambda: window._step_tab(-1), f"{tab_ctrl}+Shift+Tab")
    add(menu, "open_directory", lambda: window.show_in_directory(""))
    add(menu, "save", window._save_explicit, standard_key.Save)
    menu.addSeparator()
    add(menu, "settings", window.open_settings, "Ctrl+,")
    menu.addSeparator()
    quit_action = add(menu, "quit", window.close, standard_key.Quit)
    quit_action.setMenuRole(QAction.MenuRole.QuitRole)


def _edit_menu(window: MainWindow, add) -> None:
    menu = window.menuBar().addMenu(window.t("menu_edit"))
    standard_key = QKeySequence.StandardKey
    editor = window.editor
    add(menu, "undo", editor.undo, standard_key.Undo, editor_only=True)
    add(menu, "redo", editor.redo, standard_key.Redo, editor_only=True)
    menu.addSeparator()
    add(menu, "cut", editor.cut, standard_key.Cut, editor_only=True)
    add(menu, "copy", editor.copy, standard_key.Copy, editor_only=True)
    add(menu, "paste", editor.paste, standard_key.Paste, editor_only=True)
    add(menu, "select_all", editor.selectAll, standard_key.SelectAll, editor_only=True)
    menu.addSeparator()
    add(menu, "toggle_comment", window._toggle_comment, "Ctrl+/", editor_only=True)
    add(menu, "copy_result", window._copy_current_result, "Ctrl+Shift+C")
    add(menu, "copy_with_results", window._copy_with_results, "Ctrl+Alt+C")
    menu.addSeparator()
    add(menu, "insert_total", editor.insert_total, "Ctrl+T", editor_only=True)
    add(menu, "insert_reference", editor.insert_line_reference, "Ctrl+L", editor_only=True)
    menu.addSeparator()
    find_bar = window.find_bar
    add(menu, "find_in_sheet", lambda: find_bar.open(), standard_key.Find)
    for key, slot, label in (
        ("find_next", find_bar.step, "Enter"),
        ("find_previous", lambda: find_bar.step(backward=True), "Shift+Enter"),
    ):
        act = add(menu, key, slot)
        act.setProperty("shortcut_label", label)
        act.setText(f"{act.text()}\t{label}")
    add(menu, "find", window._focus_search, "Ctrl+P")


def _view_menu(window: MainWindow, add) -> None:
    menu = window.menuBar().addMenu(window.t("menu_view"))
    standard_key = QKeySequence.StandardKey
    act = add(menu, "always_on_top", window._toggle_always_on_top, checkable=True)
    act.setChecked(window.settings.always_on_top)
    act.setIcon(icons.icon("pin" if window.settings.always_on_top else "unpin"))
    menu.addSeparator()
    sub = menu.addMenu(icons.icon("theme"), window.t("theme"))
    group = QActionGroup(sub)
    for key in ("dark", "light", "system"):
        act = add(sub, f"theme_{key}", lambda _=False, k=key: window.set_theme(k), checkable=True)
        act.setChecked(window.settings.theme == key)
        group.addAction(act)
    sub = menu.addMenu(icons.icon("colours"), window.t("colours"))
    group = QActionGroup(sub)
    for key in themes.PALETTES:
        act = add(
            sub, f"colours_{key}", lambda _=False, k=key: window.set_colours(k), checkable=True
        )
        act.setChecked(window.settings.colours == key)
        group.addAction(act)
    sub = menu.addMenu(icons.icon("language"), window.t("language"))
    group = QActionGroup(sub)
    for key, name in LANGUAGES.items():
        act = QAction(name, sub, checkable=True)
        act.setChecked(window.settings.language == key)
        act.triggered.connect(lambda _=False, k=key: window.set_language(k))
        group.addAction(act)
        sub.addAction(act)
    menu.addSeparator()
    add(
        menu,
        "zoom_in",
        lambda: window.zoom(1),
        [QKeySequence(standard_key.ZoomIn), QKeySequence("Ctrl+=")],
    )
    add(menu, "zoom_out", lambda: window.zoom(-1), standard_key.ZoomOut)
    add(menu, "zoom_reset", lambda: window.zoom(0), "Ctrl+0")
    menu.addSeparator()
    act = add(menu, "toggle_sidebar", window.set_sidebar_visible, "Ctrl+\\", checkable=True)
    act.setChecked(not window.sidebar.isHidden())
    window.sidebar_button.setIcon(icons.icon("sidebar"))
    keys = act.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
    window.sidebar_button.setToolTip(f"{window.t('shortcuts_sidebar')} ({keys})")
    act = add(menu, "focus_mode", window.set_focus_mode, "Ctrl+Shift+F", checkable=True)
    act.setChecked(window._focus)
    act = add(menu, "plain_mode", window.set_plain_mode, "Ctrl+Shift+P", checkable=True)
    act.setChecked(window.settings.plain_mode)
    act = add(
        menu, "toggle_line_numbers", window._toggle_line_numbers, "Ctrl+Shift+L", checkable=True
    )
    act.setChecked(window.settings.line_numbers)
    add(
        menu,
        "toggle_spelling",
        window._toggle_spelling,
        "Ctrl+Alt+S" if sys.platform == "darwin" else "F7",
        checkable=True,
    )
    window._update_spelling_action()


def _help_menu(window: MainWindow, add) -> None:
    menu = window.menuBar().addMenu(window.t("menu_help"))
    mac = sys.platform == "darwin"
    add(menu, "help_sheet", window.open_help, "Ctrl+Shift+H" if mac else "F1")
    add(menu, "shortcuts", window.show_shortcuts, "Ctrl+Shift+K" if mac else "Shift+F1")
    add(menu, "refresh_rates", window.rates.refresh, "Ctrl+R" if mac else "F5")
    menu.addSeparator()
    about = add(menu, "about", window.about)
    about.setMenuRole(QAction.MenuRole.AboutRole)
