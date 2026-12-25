from dataclasses import dataclass, field
from functools import cache
from string import Template

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyleFactory,
)

from ..paths import ASSETS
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
    accent: str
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
    misspelled: str
    invalid_number: str
    error: str
    fill_top: str
    fill: str
    on_fill: str
    icons: dict[str, str] = field(default_factory=dict, compare=False)

    @property
    def is_dark(self) -> bool:
        return self.name == "dark"

    @property
    def edge(self) -> str:
        if not self.is_dark:
            return self.border
        return QColor(self.border).lighter(135).name()

    def accent_alpha(self, alpha: int) -> str:
        c = QColor(self.accent)
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


ICONS_DARK = {
    "neutral": "#a3a7b1",
    "blue": "#6cb6ff",
    "amber": "#f2b35e",
    "violet": "#b794f6",
    "green": "#68d391",
    "teal": "#4fd1c5",
    "cyan": "#63c5ea",
    "rose": "#ff7b93",
    "red": "#ff6b6b",
    "yellow": "#f6d365",
    "indigo": "#8c9eff",
}
ICONS_LIGHT = {
    "neutral": "#64748b",
    "blue": "#2563eb",
    "amber": "#d97706",
    "violet": "#7c3aed",
    "green": "#16a34a",
    "teal": "#0d9488",
    "cyan": "#0891b2",
    "rose": "#e11d48",
    "red": "#dc2626",
    "yellow": "#ca8a04",
    "indigo": "#4f46e5",
}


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


GLACIER_ICONS_DARK = {
    "neutral": "#94a3b8",
    "blue": "#60a5fa",
    "amber": "#fbbf24",
    "violet": "#a78bfa",
    "green": "#34d399",
    "teal": "#2dd4bf",
    "cyan": "#22d3ee",
    "rose": "#fb7185",
    "red": "#f87171",
    "yellow": "#facc15",
    "indigo": "#818cf8",
}
GLACIER_ICONS_LIGHT = {
    "neutral": "#64748b",
    "blue": "#2563eb",
    "amber": "#d97706",
    "violet": "#7c3aed",
    "green": "#059669",
    "teal": "#0d9488",
    "cyan": "#0891b2",
    "rose": "#e11d48",
    "red": "#dc2626",
    "yellow": "#ca8a04",
    "indigo": "#4f46e5",
}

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

PALETTES = {"glacier": (GLACIER_DARK, GLACIER_LIGHT), "ember": (DARK, LIGHT)}

UI_FONT_SCALE = 1.15
_base_font: list[QFont] = []
_style: list[QStyle] = []


class _Style(QProxyStyle):
    def pixelMetric(self, metric, option=None, widget=None) -> int:
        if metric == QStyle.PixelMetric.PM_SmallIconSize:
            return icons.ICON_SIZE
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(self, element, option, painter, widget=None) -> None:
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect and isinstance(widget, QPushButton):
            return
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

    def styleHint(self, hint, option=None, widget=None, data=None) -> int:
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
    css = render_style("window", theme) + controls_stylesheet(theme)
    if app.styleSheet() != css:
        app.setStyleSheet(css)


@cache
def _template(name: str) -> Template:
    return Template((ASSETS / "styles" / f"{name}.qss").read_text(encoding="utf-8"))


def render_style(name: str, theme: Theme, **values: str) -> str:
    return _template(name).substitute(vars(theme), edge=theme.edge, **values)


def controls_stylesheet(t: Theme) -> str:
    down = icons.arrow_file("caret_down", t.muted).as_posix()
    up = icons.arrow_file("caret_up", t.muted).as_posix()
    return render_style("controls", t, up=up, down=down, hover=lighter(t.fill))


def lighter(colour: str, amount: float = 0.1) -> str:
    c = QColor(colour)
    mix = [round(v + (255 - v) * amount) for v in (c.red(), c.green(), c.blue())]
    return QColor(*mix).name()
