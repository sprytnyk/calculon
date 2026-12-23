"""Dark and light themes."""

from dataclasses import dataclass, field

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyleFactory,
)

from . import icons


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str
    sidebar: str
    surface: str
    border: str
    text: str
    muted: str
    accent: str  # links, focus borders and primary buttons
    selection: str
    current_line: str
    result: str
    result_hover: str
    number: str
    unit: str
    variable: str
    keyword: str
    operator: str
    comment: str
    heading: str
    label: str
    tag: str
    misspelled: str  # the wavy line under a misspelled word
    invalid_number: str  # the wavy line under invalid numeric input
    error: str  # text of error messages
    fill_top: str  # main buttons: a gradient from fill_top down to fill; text on_fill
    # must read at 4.5:1 on both ends, and on a hovered button's lighter fill
    fill: str
    on_fill: str  # text on main buttons
    icons: dict[str, str] = field(default_factory=dict, compare=False)  # menu and sidebar

    @property
    def is_dark(self) -> bool:
        return self.name == "dark"

    @property
    def edge(self) -> str:
        """Top border of buttons and cards: a little lighter in dark mode, as if lit from above."""
        if not self.is_dark:
            return self.border
        return QColor(self.border).lighter(135).name()

    def accent_alpha(self, alpha: int) -> str:
        """The accent, see-through, for stylesheets: soft fills and outlines."""
        c = QColor(self.accent)
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


# Ember: warm greys with orange highlights
# icon colours: bright shades on dark, deeper ones on light
ICONS_DARK = {
    "neutral": "#a3a7b1", "blue": "#6cb6ff", "amber": "#f2b35e", "violet": "#b794f6",
    "green": "#68d391", "teal": "#4fd1c5", "cyan": "#63c5ea", "rose": "#ff7b93",
    "red": "#ff6b6b", "yellow": "#f6d365", "indigo": "#8c9eff",
}  # fmt: skip
ICONS_LIGHT = {
    "neutral": "#64748b", "blue": "#2563eb", "amber": "#d97706", "violet": "#7c3aed",
    "green": "#16a34a", "teal": "#0d9488", "cyan": "#0891b2", "rose": "#e11d48",
    "red": "#dc2626", "yellow": "#ca8a04", "indigo": "#4f46e5",
}  # fmt: skip


DARK = Theme(
    name="dark",
    bg="#1a1b20",
    sidebar="#212228",
    surface="#2a2b33",
    border="#30323a",
    text="#e3e4e8",
    muted="#7d808c",
    accent="#f0a35e",
    selection="#45382e",
    current_line="#202128",
    result="#8fd6a4",
    result_hover="#c4f0d0",
    number="#f2c46d",
    unit="#79c3e6",
    variable="#c49cf2",
    keyword="#93a5c6",
    operator="#a3a7b1",
    comment="#727687",
    heading="#ffffff",
    label="#cfd1d8",
    tag="#5fd4c4",
    misspelled="#f6d365",
    invalid_number="#ff6b6b",
    error="#ff6b6b",
    fill_top="#f5b67d",
    fill="#ec9550",
    on_fill="#1a1b20",
    icons=ICONS_DARK,
)

LIGHT = Theme(
    name="light",
    bg="#fbfbf9",
    sidebar="#f1f1ee",
    surface="#ffffff",
    border="#dddcd7",
    text="#24262b",
    muted="#8a8d95",
    accent="#c2410c",
    selection="#f6dcc3",
    current_line="#f4f4f1",
    result="#15803d",
    result_hover="#0b5a29",
    number="#a85b06",
    unit="#0369a1",
    variable="#7c3aed",
    keyword="#4b5a70",
    operator="#6b7280",
    comment="#878c95",
    heading="#111827",
    label="#374151",
    tag="#0f766e",
    misspelled="#926600",
    invalid_number="#dc2626",
    error="#dc2626",
    fill_top="#c74510",
    fill="#9a3412",
    on_fill="#ffffff",
    icons=ICONS_LIGHT,
)


# Glacier, the default: Tailwind's slate greys and accents, like the sprytnyk/ip page
GLACIER_ICONS_DARK = {
    "neutral": "#94a3b8", "blue": "#60a5fa", "amber": "#fbbf24", "violet": "#a78bfa",
    "green": "#34d399", "teal": "#2dd4bf", "cyan": "#22d3ee", "rose": "#fb7185",
    "red": "#f87171", "yellow": "#facc15", "indigo": "#818cf8",
}  # fmt: skip
GLACIER_ICONS_LIGHT = {
    "neutral": "#64748b", "blue": "#2563eb", "amber": "#d97706", "violet": "#7c3aed",
    "green": "#059669", "teal": "#0d9488", "cyan": "#0891b2", "rose": "#e11d48",
    "red": "#dc2626", "yellow": "#ca8a04", "indigo": "#4f46e5",
}  # fmt: skip

GLACIER_DARK = Theme(
    name="dark",
    bg="#0f172a",
    sidebar="#1e293b",
    surface="#283548",
    border="#2a3548",
    text="#e2e8f0",
    muted="#94a3b8",
    accent="#60a5fa",
    selection="#1c3767",
    current_line="#162032",
    result="#7dd3ae",
    result_hover="#bbf0d6",
    number="#fbbf24",
    unit="#93c5fd",
    variable="#a78bfa",
    keyword="#a5b4cf",
    operator="#7d8ba3",
    comment="#64748b",
    heading="#ffffff",
    label="#cbd5e1",
    tag="#22d3ee",
    misspelled="#f5d76e",
    invalid_number="#fb7185",
    error="#fb7185",
    fill_top="#2b6cf0",
    fill="#1d4ed8",
    on_fill="#ffffff",
    icons=GLACIER_ICONS_DARK,
)

GLACIER_LIGHT = Theme(
    name="light",
    bg="#f8fafc",
    sidebar="#f1f5f9",
    surface="#ffffff",
    border="#e2e8f0",
    text="#1e293b",
    muted="#64748b",
    accent="#2563eb",
    selection="#dbeafe",
    current_line="#f1f5f9",
    result="#047857",
    result_hover="#064e3b",
    number="#b45309",
    unit="#1d4ed8",
    variable="#7c3aed",
    keyword="#475569",
    operator="#64748b",
    comment="#7b8ca3",
    heading="#0f172a",
    label="#334155",
    tag="#0e7490",
    misspelled="#856000",
    invalid_number="#e11d48",
    error="#e11d48",
    fill_top="#2b6cf0",
    fill="#1d4ed8",
    on_fill="#ffffff",
    icons=GLACIER_ICONS_LIGHT,
)

# the themes in Settings → Appearance and the View menu, each as (dark, light)
PALETTES = {"glacier": (GLACIER_DARK, GLACIER_LIGHT), "ember": (DARK, LIGHT)}

UI_FONT_SCALE = 1.15  # menus, sidebar and dialogs a bit larger than the system default
_base_font: list[QFont] = []
_style: list[QStyle] = []


class _Style(QProxyStyle):
    """Fusion with larger icons in menus and lists, and plain dialog buttons."""

    def pixelMetric(self, metric, option=None, widget=None) -> int:  # noqa: N802
        if metric == QStyle.PixelMetric.PM_SmallIconSize:
            return icons.ICON_SIZE
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(self, element, option, painter, widget=None) -> None:  # noqa: N802
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect and isinstance(widget, QPushButton):
            return  # the themed border already shows keyboard focus
        primitive = QStyle.PrimitiveElement
        if (
            element in (primitive.PE_IndicatorArrowLeft, primitive.PE_IndicatorArrowRight)
            and widget is not None
            and widget.objectName() in ("ScrollLeftButton", "ScrollRightButton")
        ):
            painter.save()
            painter.translate(option.rect.toRectF().center())
            painter.rotate(-90 if element == primitive.PE_IndicatorArrowLeft else 90)
            if not widget.isEnabled():
                painter.setOpacity(0.35)
            icons.icon("caret_up").paint(painter, QRect(-8, -8, 16, 16))
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)

    def styleHint(self, hint, option=None, widget=None, data=None) -> int:  # noqa: N802
        # no stock icons (red cross, green tick) on OK, Cancel, Yes, No, Close
        if hint == QStyle.StyleHint.SH_DialogButtonBox_ButtonsHaveIcons:
            return 0
        return super().styleHint(hint, option, widget, data)


def system_is_dark() -> bool:
    hints = QGuiApplication.styleHints()
    return hints.colorScheme() == Qt.ColorScheme.Dark


def resolve(setting: str, colours: str) -> Theme:
    dark, light = PALETTES[colours]
    if setting == "light":
        return light
    if setting == "system":
        return dark if system_is_dark() else light
    return dark


def apply(app: QApplication, theme: Theme) -> None:
    icons.set_palette(theme.icons)
    if not _style:
        _style.append(_Style(QStyleFactory.create("Fusion")))
        app.setStyle(_style[0])
    if not _base_font:
        _base_font.append(QFont(app.font()))
        font = QFont(_base_font[0])
        font.setPointSizeF(max(10.5, font.pointSizeF() * UI_FONT_SCALE))
        app.setFont(font)
    p = QPalette()
    p.setColor(QPalette.ColorRole.Window, QColor(theme.sidebar))
    p.setColor(QPalette.ColorRole.WindowText, QColor(theme.text))
    p.setColor(QPalette.ColorRole.Base, QColor(theme.bg))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(theme.surface))
    p.setColor(QPalette.ColorRole.Text, QColor(theme.text))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme.muted))
    p.setColor(QPalette.ColorRole.Button, QColor(theme.surface))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(theme.text))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(theme.surface))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(theme.text))
    p.setColor(QPalette.ColorRole.Highlight, QColor(theme.selection))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(theme.text))
    p.setColor(QPalette.ColorRole.Link, QColor(theme.accent))
    p.setColor(QPalette.ColorRole.BrightText, QColor(theme.accent))
    p.setColor(QPalette.ColorRole.Mid, QColor(theme.border))
    p.setColor(QPalette.ColorRole.Midlight, QColor(theme.border))
    p.setColor(QPalette.ColorRole.Dark, QColor(theme.border))
    p.setColor(QPalette.ColorRole.Light, QColor(theme.surface))
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.WindowText,
    ):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(theme.muted))
    if app.palette() != p:
        app.setPalette(p)
    css = f"""
        QMainWindow::separator {{ background: {theme.border}; width: 1px; }}
        QSplitter::handle {{ background: {theme.border}; }}
        QTabBar#sheets::tab {{ background: {theme.sidebar}; color: {theme.muted};
            padding: 6px 6px 8px 12px; border-top: 2px solid transparent;
            border-right: 1px solid {theme.border}; min-width: 136px; max-width: 260px; }}
        QTabBar#sheets::tab:hover {{ background: {theme.surface}; color: {theme.text}; }}
        QTabBar#sheets::tab:selected {{ background: {theme.bg}; color: {theme.text};
            border-top: 2px solid {theme.accent}; }}
        QTabBar#sheets::scroller {{ width: 60px; }}
        QTabBar#sheets QToolButton {{ border: none; background: {theme.sidebar}; }}
        QTabBar#sheets QToolButton#ScrollLeftButton {{ border-left: 1px solid {theme.border}; }}
        QTabBar#sheets QToolButton:enabled:hover {{ background: {theme.surface}; }}
        QTabBar#sheets QToolButton:pressed {{ background: {theme.selection}; }}
        QTabBar#sheets QToolButton#tabClose {{ margin-right: 8px; border-radius: 4px;
            background: transparent; }}
        QTabBar#sheets QToolButton#tabClose:hover {{ background: {theme.border}; }}
        QStatusBar {{ background: {theme.sidebar}; color: {theme.muted};
                      border-top: 1px solid {theme.border}; }}
        QStatusBar QLabel {{ color: {theme.muted}; padding: 0 6px; }}
        QStatusBar QLabel#total {{ color: {theme.result}; font-weight: 600; }}
        QStatusBar QLabel#vimMode {{ color: {theme.text}; font-weight: 600; }}
        QStatusBar QWidget#vimCommandBar QLabel {{ color: {theme.text}; padding: 0; }}
        QStatusBar QWidget#vimCommandBar QLineEdit {{ background: transparent; border: none;
                                                     color: {theme.text}; padding: 0; }}
        QTreeWidget {{ background: {theme.sidebar}; border: none; outline: 0;
                       show-decoration-selected: 0; }}
        QTreeWidget::item {{ padding: 4px 2px; }}
        QTreeWidget#sheetTree::item:selected, QTreeWidget#sheetTree::item:hover {{
            background: transparent; color: {theme.text}; }}
        QTreeWidget:!focus::item:selected {{ color: {theme.text}; }}
        QLineEdit#search {{ background: {theme.bg}; border: 1px solid {theme.border};
                            border-radius: 8px; padding: 4px 8px; }}
        QLineEdit#search:focus {{ border-color: {theme.accent}; }}
        QPlainTextEdit {{ border: none; selection-background-color: {theme.selection}; }}
        QToolButton#sidebarButton, QToolButton#syntaxButton {{
                                     border: none; padding: 4px 6px; border-radius: 6px;
                                     color: {theme.muted}; }}
        QToolButton#sidebarButton:hover, QToolButton#syntaxButton:hover {{
                                     background: {theme.surface}; color: {theme.text}; }}
        QToolButton#syntaxButton::menu-indicator {{ image: none; }}
        QWidget#conflictNotice {{ background: {theme.surface}; }}
        QLabel#banner {{ background: {theme.surface}; color: {theme.muted}; padding: 6px 12px;
                         border-bottom: 1px solid {theme.border}; }}
        QWidget#findBar {{ background: {theme.sidebar}; border-top: 1px solid {theme.border}; }}
        QLabel#findCount {{ color: {theme.muted}; padding: 0 6px; }}
        QToolButton#findButton {{ border: none; padding: 4px; border-radius: 6px; }}
        QToolButton#findButton:hover {{ background: {theme.surface}; }}
        QListView#completer {{ background: {theme.surface}; border: 1px solid {theme.border};
                               border-top-color: {theme.edge}; padding: 4px 0; outline: 0; }}
        QMenu {{ background: {theme.surface}; border: 1px solid {theme.border};
                 border-top-color: {theme.edge}; padding: 5px; }}
        QMenu::item {{ padding: 6px 28px 6px 8px; border-radius: 6px; }}
        QMenu::item:selected {{ background: {theme.selection}; }}
        QMenu::icon {{ padding-left: 6px; }}
        QMenu::indicator {{ width: 8px; height: 8px; margin-left: 8px; }}
        QMenu::indicator:checked {{ background: {theme.accent}; border-radius: 4px; }}
        QMenu::separator {{ height: 1px; background: {theme.border}; margin: 4px 8px; }}
        QMenuBar {{ background: {theme.sidebar}; border: none; padding: 2px 4px; }}
        QMenuBar::item {{ background: transparent; color: {theme.text}; padding: 4px 10px;
                          margin: 1px 1px; border: none; border-radius: 7px; }}
        QMenuBar::item:selected {{ background: {theme.surface}; }}
        QMenuBar::item:pressed {{ background: {theme.selection}; }}
        QToolTip {{ background: {theme.surface}; color: {theme.text};
                    border: 1px solid {theme.border}; padding: 3px 8px; }}
        QStatusBar QLabel#statusMessage {{
            background: {theme.surface}; color: {theme.text};
            border: 1px solid {theme.border}; border-top-color: {theme.edge};
            border-radius: 8px; padding: 3px 8px; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 1px; }}
        QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 1px 2px; }}
        QScrollBar::handle {{ background: {theme.edge}; border-radius: 4px; }}
        QScrollBar::handle:hover, QScrollBar::handle:pressed {{ background: {theme.muted}; }}
        QScrollBar::handle:vertical {{ min-height: 28px; }}
        QScrollBar::handle:horizontal {{ min-width: 28px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none;
                                                      background: none; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
        QScrollBar#sheetScroll:vertical {{ width: 12px; margin: 0; }}
        QScrollBar#sheetScroll::handle {{ background: transparent; min-height: 32px; }}
        """ + controls_stylesheet(theme)
    if app.styleSheet() != css:
        app.setStyleSheet(css)


def controls_stylesheet(t: Theme) -> str:
    """Text fields, dropdowns, number fields and buttons everywhere in the app."""
    down = icons.arrow_file("caret_down", t.muted).as_posix()
    up = icons.arrow_file("caret_up", t.muted).as_posix()
    return f"""
    QLineEdit, QComboBox, QAbstractSpinBox {{
        background: {t.bg}; color: {t.text}; border: 1px solid {t.border};
        border-radius: 8px; padding: 5px 10px; min-height: 22px;
        selection-background-color: {t.selection}; selection-color: {t.text}; }}
    QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover {{ border-color: {t.muted}; }}
    QLineEdit:focus, QComboBox:focus, QComboBox:on, QAbstractSpinBox:focus {{
        border-color: {t.accent}; }}
    QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {{ color: {t.muted}; }}
    QComboBox QLineEdit, QAbstractSpinBox QLineEdit {{
        border: none; background: transparent; padding: 0; min-height: 0; }}
    QComboBox {{ combobox-popup: 0; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right;
        width: 28px; border: none; background: transparent; }}
    QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
    QComboBox::down-arrow:on {{ image: url("{up}"); }}
    QComboBox QAbstractItemView {{
        background: {t.surface}; color: {t.text}; border: 1px solid {t.border};
        border-top-color: {t.edge}; padding: 4px; outline: 0; }}
    QComboBox QAbstractItemView::item {{ padding: 6px 10px; min-height: 22px;
        border-radius: 6px; }}
    QComboBox QAbstractItemView::item:selected,
    QComboBox QAbstractItemView::item:hover {{ background: {t.selection}; color: {t.text}; }}
    QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
        subcontrol-origin: border; width: 24px; border: none; background: transparent; }}
    QAbstractSpinBox::up-button {{ subcontrol-position: top right;
        border-top-right-radius: 8px; }}
    QAbstractSpinBox::down-button {{ subcontrol-position: bottom right;
        border-bottom-right-radius: 8px; }}
    QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{
        background: {t.surface}; }}
    QAbstractSpinBox::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; }}
    QAbstractSpinBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
    QPushButton {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border};
        border-top-color: {t.edge}; border-radius: 9px; padding: 7px 18px; min-width: 64px; }}
    QPushButton:hover {{ border-color: {t.muted}; }}
    QPushButton:pressed {{ background: {t.selection}; }}
    QPushButton:focus {{ border-color: {t.accent}; }}
    QPushButton#primary {{
        background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                                    stop: 0 {t.fill_top}, stop: 1 {t.fill});
        border: 1px solid {t.fill}; border-top-color: {t.fill_top};
        color: {t.on_fill}; font-weight: 600; }}
    QPushButton#primary:hover {{
        background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                                    stop: 0 {t.fill_top}, stop: 1 {lighter(t.fill)});
        border-color: {lighter(t.fill)}; border-top-color: {t.fill_top}; }}
    QPushButton#primary:pressed {{ background: {t.fill}; border-color: {t.fill}; }}
    """


def lighter(colour: str, amount: float = 0.1) -> str:
    """The colour mixed with a little white, for hover. QColor.lighter() makes blue harsher."""
    c = QColor(colour)
    mix = [round(v + (255 - v) * amount) for v in (c.red(), c.green(), c.blue())]
    return QColor(*mix).name()
