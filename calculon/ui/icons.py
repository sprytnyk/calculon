"""App icons: Phosphor Icons (MIT), duotone style, tinted to the theme.

The SVGs in assets/icons are named after what they do here; SOURCES maps them back.
"""

from functools import cache, lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu

from ..paths import ARROWS, ICONS

# our name -> Phosphor name, for updating the set later
SOURCES = {
    "sheet": "file-text",
    "save": "floppy-disk",
    "new_note": "note-pencil",
    "new_sheet": "file-plus",
    "directory": "folder-simple",
    "new_directory": "folder-simple-plus",
    "open_directory": "folder-open",
    "settings": "gear-six",
    "quit": "sign-out",
    "undo": "arrow-u-up-left",
    "redo": "arrow-u-up-right",
    "cut": "scissors",
    "copy": "copy",
    "paste": "clipboard",
    "select_all": "selection-all",
    "comment": "chat-text",
    "copy_result": "clipboard-text",
    "copy_with_results": "copy-simple",
    "insert_total": "sigma",
    "insert_reference": "link-simple",
    "search": "magnifying-glass",
    "zoom_in": "magnifying-glass-plus",
    "zoom_out": "magnifying-glass-minus",
    "zoom_reset": "text-aa",
    "theme": "circle-half",
    "theme_dark": "moon",
    "theme_light": "sun",
    "theme_system": "monitor",
    "colours": "palette",
    "language": "globe",
    "sidebar": "sidebar-simple",
    "focus": "frame-corners",
    "line_numbers": "list-numbers",
    "help": "question",
    "refresh": "arrows-clockwise",
    "about": "info",
    "pin": "push-pin",
    "unpin": "push-pin-slash",
    "rename": "pencil-simple",
    "trash": "trash",
    "empty_trash": "broom",
    "delete_forever": "x-circle",
    "restore": "arrow-counter-clockwise",
    "shortcuts": "keyboard",
    "numbers": "calculator",
    "rates": "currency-circle-dollar",
    "caret_down": "caret-down (bold)",
    "caret_up": "caret-up (bold)",
    "close": "x (bold)",
    "spell_add": "book-open-text",
    "spell_ignore": "eye-slash",
    "vim": "terminal-window",
    "delete_back": "backspace",
    "delete_forward": "eraser",
    "accept": "key-return",
    "dismiss": "x-square",
    "move": "arrows-out-cardinal",
    "count": "hash",
    "type": "cursor-text",
    "operator": "pencil-simple-line",
    "line": "text-align-left",
    "edit_selection": "selection-foreground",
    "scroll": "mouse-scroll",
}
NAMES = frozenset(SOURCES)

# Each icon gets a colour by what it does; the theme supplies the actual shades.
GROUPS = {
    "sheet": "blue", "new_sheet": "blue", "help": "blue", "about": "blue", "save": "blue",
    "directory": "amber", "new_directory": "amber", "open_directory": "amber",
    "cut": "violet", "copy": "violet", "paste": "violet", "select_all": "violet",
    "insert_total": "blue", "insert_reference": "blue",
    "copy_result": "green", "copy_with_results": "green", "refresh": "green", "rates": "green",
    "numbers": "amber",
    "language": "green",
    "undo": "teal", "redo": "teal", "restore": "teal",
    "search": "cyan", "zoom_in": "cyan", "zoom_out": "cyan", "zoom_reset": "cyan",
    "pin": "rose", "unpin": "rose",
    "trash": "red", "empty_trash": "red", "delete_forever": "red", "quit": "red",
    "new_note": "yellow", "rename": "yellow", "theme_light": "yellow",
    "spell_add": "green",
    "theme": "indigo", "colours": "violet", "theme_dark": "indigo", "shortcuts": "indigo",
    "vim": "teal", "focus": "teal",
    "move": "cyan", "count": "cyan", "scroll": "cyan",
    "type": "yellow", "operator": "yellow", "line": "yellow",
    "edit_selection": "violet",
    "delete_back": "red", "delete_forward": "red",
    "accept": "green", "dismiss": "rose",
}  # fmt: skip
ICON_SIZE = 20  # menus and the sidebar
FILL_OPACITY = "0.3"  # the soft second tone of the duotone icons

_palette: dict[str, str] = {"neutral": "#a3a7b1"}


def set_palette(palette: dict[str, str]) -> None:
    """Called when the theme changes; icons made afterwards use these colours."""
    _palette.clear()
    _palette.update(palette)


def show_in_menu(menu: QMenu) -> None:
    """Show the icons of a right-click menu on macOS too, where Qt hides menu icons by
    default. The menu bar at the top of the screen still has none, as in other Mac apps."""
    for action in menu.actions():
        action.setIconVisibleInMenu(True)


def color_for(name: str) -> str:
    return _palette.get(GROUPS.get(name, "neutral"), _palette.get("neutral", "#a3a7b1"))


def svg(name: str, color: str) -> bytes:
    text = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    text = text.replace('opacity="0.2"', f'opacity="{FILL_OPACITY}"')
    return text.replace("currentColor", color).encode()


def icon(name: str) -> QIcon:
    return _icon(name, color_for(name))


@cache
def _icon(name: str, color: str) -> QIcon:
    return QIcon(_IconEngine(name, color))


class _IconEngine(QIconEngine):
    def __init__(self, name: str, color: str):
        super().__init__()
        self.name = name
        self.color = color

    def clone(self):
        return _IconEngine(self.name, self.color)

    def paint(self, painter, rect, mode, state):
        scale = painter.device().devicePixelRatioF()
        icon = self._render(rect.size() * scale)
        icon.paint(painter, rect, Qt.AlignmentFlag.AlignCenter, mode, state)

    def pixmap(self, size, mode, state):
        return self._render(size).pixmap(size, 1.0, mode, state)

    def scaledPixmap(self, size, mode, state, scale):
        return self._render(size * scale).pixmap(size, scale, mode, state)

    def _render(self, size: QSize) -> QIcon:
        return _raster(self.name, self.color, min(size.width(), size.height()))


@lru_cache(maxsize=256)
def _raster(name: str, color: str, side: int) -> QIcon:
    px = QPixmap(side, side)
    px.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg(name, color)))
    with QPainter(px) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(px.rect()))
    return QIcon(px)


ARROW_NAMES = ("caret_down", "caret_up")


def arrow_file(name: str, color: str) -> Path:
    """A tinted arrow for dropdowns and number fields. Stylesheets can only show an image
    file, so scripts/make_arrows.py makes one per theme colour ahead of time."""
    return ARROWS / f"{name}-{color.lstrip('#')}.svg"
