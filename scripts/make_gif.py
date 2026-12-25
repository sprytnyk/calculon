import os
import shutil
import subprocess
import sys
import tempfile
from array import array
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPixmap,
    QRadialGradient,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGraphicsScene,
)

from calculon import rates
from calculon.settings import open_settings
from calculon.storage import SheetStore
from calculon.ui.main_window import MainWindow
from calculon.ui.theme import GLACIER_DARK, GLACIER_LIGHT, Theme
from calculon.workspace import WELCOME

DOCS = Path(__file__).resolve().parent.parent / "docs"
SCALE = 2
SIZE = (1178, 719)
PREVIEW = (2400, 1260)
MARGIN = 48 * SCALE
RADIUS = 10 * SCALE
SMALL = 540
SQUARE = SMALL * SCALE + 2 * MARGIN
BAYER = [
    [(n + 0.5) / 16 for n in row]
    for row in ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
]

LVIV = {
    "en": (
        "# Weekend in Lviv\n"
        "train = 2 × 850 UAH in EUR\n"
        "hotel = 2 nights × 1,900 UAH in EUR\n"
        "coffee = 4 × 180 UAH in EUR\n"
        "museum = 2 × 250 UAH in EUR\n"
        "\n"
        "# Units and time\n"
        "5 km in miles\n"
        "3 hours 20 min in minutes\n"
        "time in Tokyo\n"
        "days until 25 December\n"
        "sqrt(2) + 2^10\n"
    ),
    "uk": (
        "# Вихідні у Львові\n"
        "потяг = 2 × 850 грн у EUR\n"
        "готель = 2 ночі × 1 900 грн у EUR\n"
        "кава = 4 × 180 грн у EUR\n"
        "музей = 2 × 250 грн у EUR\n"
        "\n"
        "# Одиниці й час\n"
        "5 км у милях\n"
        "3 години 20 хв у хвилинах\n"
        "час у Токіо\n"
        "днів до 25 грудня\n"
        "sqrt(2) + 2^10\n"
    ),
}
LVIV_SHEET = {"en": "Trips/Lviv.txt", "uk": "Подорожі/Львів.txt"}

SHORT = (
    "# Weekend in Lviv\n"
    "train = 2 × 850 UAH in EUR\n"
    "hotel = 2 × 1,900 UAH in EUR\n"
    "coffee = 4 × 180 UAH in EUR\n"
    "museum = 2 × 250 UAH in EUR\n"
    "\n"
    "# Units and time\n"
    "5 km in miles\n"
    "3 hours in minutes\n"
    "days until 25 December\n"
    "sqrt(2) + 2^10\n"
)

OTHER_SHEETS = {
    "en": {
        "Budget.txt": "# Budget\nrent = $1,450\nfood = $600\nrent + food\n",
        "Trips/Kyiv weekend.txt": (
            "# Kyiv weekend\ntrain = 2 × 850 UAH\nhotel = 2 nights × 1,900 UAH\n"
        ),
        "Groceries.txt": "# Groceries\nmilk 2 × $1.20\nbread $3.50\n",
        "Shopping.txt": "# Shopping\n$80 - 15%\n180 is 10% off what\n20% of 1,250\n",
        "Split the bill.txt": "# Split the bill\n€84 / 3 // each\n",
        "Welcome.txt": WELCOME,
    },
    "uk": {
        "Бюджет.txt": "# Бюджет\nоренда = 1 450 $\nїжа = 600 $\nоренда + їжа\n",
        "Подорожі/Вихідні в Києві.txt": (
            "# Вихідні в Києві\nпотяг = 2 × 850 грн\nготель = 2 ночі × 1 900 грн\n"
        ),
        "Продукти.txt": "# Продукти\nмолоко 2 × 1,20 $\nхліб 3,50 $\n",
        "Покупки.txt": "# Покупки\n80 $ − 15%\n180 це 10% знижки від чого\n20% від 1 250\n",
        "Поділити рахунок.txt": "# Поділити рахунок\n84 € / 3 // кожному\n",
    },
}


@dataclass(frozen=True)
class Shot:
    file: str
    lang: str
    sheet: str
    text: str
    size: tuple[int, int] = SIZE
    focus: bool = False
    results_width: int = 260
    picture: tuple[int, int] = PREVIEW


SHOTS = [
    Shot("screenshot.png", "en", LVIV_SHEET["en"], LVIV["en"]),
    Shot("screenshot-uk.png", "uk", LVIV_SHEET["uk"], LVIV["uk"]),
    Shot(
        "screenshot-small.png",
        "en",
        "Short.txt",
        SHORT,
        size=(SMALL, SMALL),
        focus=True,
        results_width=135,
        picture=(SQUARE, SQUARE),
    ),
]


def isolate(home: Path) -> None:
    os.environ.update(
        HOME=str(home),
        APPDATA=str(home / "AppData" / "Roaming"),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local" / "share"),
        XDG_CACHE_HOME=str(home / ".cache"),
        QT_SCALE_FACTOR=str(SCALE),
    )


def open_window(
    directory: Path, lang: str, sheet: str, text: str, theme: Theme, *, focus: bool = False
) -> MainWindow:
    store = SheetStore(directory)
    sheets = {**OTHER_SHEETS[lang], sheet: text}
    for rel, body in sheets.items():
        store.write(rel, body)
    budget = next(iter(sheets))
    store.pin(budget)
    qs = open_settings()
    for key, value in {
        "sheets_dir": str(directory),
        "language": lang,
        "number_style": "space_comma" if lang == "uk" else "comma_dot",
        "colours": "glacier",
        "theme": theme.name,
        "last_sheet": sheet,
        "sidebar/expanded": [str(Path(sheet).parent)],
        "window/focus": focus,
    }.items():
        qs.setValue(key, value)
    qs.sync()
    window = MainWindow()
    if not focus:
        window.open_sheet(budget)
        window.open_sheet(sheet)
    return window


def settle() -> None:
    for _ in range(3):
        QApplication.processEvents()


def record(directory: Path, theme: Theme) -> list[tuple[Path, float]]:
    window = open_window(directory / "sheets", "en", LVIV_SHEET["en"], "", theme)
    window.resize(*SIZE)
    window.show()
    window.editor.setFocus()
    frames: list[tuple[Path, float]] = []

    def snap(seconds: float) -> None:
        settle()
        path = directory / f"{len(frames):04d}.png"
        window.grab().save(str(path))
        frames.append((path, seconds))

    try:
        snap(0.8)
        cursor = window.editor.textCursor()
        for line in LVIV["en"].splitlines(keepends=True):
            words = line.rstrip("\n").split(" ")
            for i, word in enumerate(words):
                cursor.insertText(word if i == len(words) - 1 else word + " ")
                window.editor.setTextCursor(cursor)
                snap(0.09)
            if line.endswith("\n"):
                snap(0.35)
                cursor.insertText("\n")
                window.editor.setTextCursor(cursor)

        window.editor.moveCursor(QTextCursor.MoveOperation.Start)
        snap(3.0)
        window.set_colours("ember")
        snap(3.5)
    finally:
        window.close()
    return frames


def screenshot(directory: Path, shot: Shot, theme: Theme) -> QImage:
    window = open_window(directory, shot.lang, shot.sheet, shot.text, theme, focus=shot.focus)
    window.resize(*shot.size)
    window.show()
    window.editor.set_results_width(shot.results_width)
    window.editor.setFocus()
    window.editor.moveCursor(QTextCursor.MoveOperation.Start)
    try:
        settle()
        image = window.grab().toImage()
        image.setDevicePixelRatio(1)
        return image
    finally:
        window.close()


def backdrop(size: tuple[int, int], theme: Theme) -> QImage:
    width, height = size
    image = QImage(width, height, QImage.Format.Format_RGBA64)
    image.fill(QColor(theme.bg))
    painter = QPainter(image)
    glows = [((0, 0), theme.variable), ((1, 0), theme.accent), ((1, 1), theme.result)]
    opacity = 0.45 if theme.is_dark else 0.25
    for (x, y), colour in glows:
        glow = QRadialGradient(QPointF(x * width, y * height), 0.8 * width)
        for i in range(11):
            s = i / 10
            tint = QColor(colour)
            tint.setAlphaF(opacity * (1 - s * s * (3 - 2 * s)))
            glow.setColorAt(s, tint)
        painter.fillRect(image.rect(), glow)
    painter.end()
    return _dither_to_rgb888(image)


def _dither_to_rgb888(image: QImage) -> QImage:
    width, height = image.width(), image.height()
    rgba = array("H", image.constBits().tobytes())
    rgb = bytearray(width * height * 3)
    for y in range(height):
        steps = BAYER[y % 4]
        for x in range(width):
            pixel = y * width + x
            source = pixel * 4
            target = pixel * 3
            step = steps[x % 4]
            for channel in range(3):
                rgb[target + channel] = min(255, int(rgba[source + channel] / 257 + step))
    return QImage(bytes(rgb), width, height, width * 3, QImage.Format.Format_RGB888).copy()


def framed(window: QImage, size: tuple[int, int], theme: Theme) -> QImage:
    room = (size[0] - 2 * MARGIN, size[1] - 2 * MARGIN)
    scale = min(room[0] / window.width(), room[1] / window.height(), 1)
    shown = window.scaled(
        round(window.width() * scale),
        round(window.height() * scale),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    rounded = QImage(shown.size(), QImage.Format.Format_ARGB32_Premultiplied)
    rounded.fill(Qt.GlobalColor.transparent)
    painter = QPainter(rounded)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(rounded.rect()), RADIUS, RADIUS)
    painter.setClipPath(path)
    painter.drawImage(0, 0, shown)
    painter.setClipping(False)
    painter.setPen(QColor(255, 255, 255, 36) if theme.is_dark else QColor(theme.border))
    painter.drawRoundedRect(QRectF(rounded.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
    painter.end()

    scene = QGraphicsScene(0, 0, *size)
    scene.addPixmap(QPixmap.fromImage(backdrop(size, theme)))
    item = scene.addPixmap(QPixmap.fromImage(rounded))
    item.setPos(QPointF((size[0] - shown.width()) / 2, (size[1] - shown.height()) / 2))
    shadow = QGraphicsDropShadowEffect()
    shadow.setBlurRadius(48 * SCALE)
    shadow.setOffset(0, 14 * SCALE)
    shadow.setColor(QColor(0, 0, 0, 140 if theme.is_dark else 75))
    item.setGraphicsEffect(shadow)
    out = QImage(*size, QImage.Format.Format_RGB32)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    scene.render(painter, QRectF(out.rect()), scene.sceneRect())
    painter.end()
    return out


def write_gif(frames: list[tuple[Path, float]], gif: Path) -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg isn't installed")
    lines = [f"file '{path}'\nduration {seconds}" for path, seconds in frames]
    lines.append(f"file '{frames[-1][0]}'")
    playlist = frames[0][0].parent / "frames.txt"
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    palette = (
        "split[a][b];[a]palettegen=max_colors=128:stats_mode=full[p];"
        "[b][p]paletteuse=dither=none:diff_mode=rectangle"
    )
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0"]
        + ["-i", str(playlist), "-vf", palette, "-loop", "0", str(gif)],
        check=True,
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        isolate(directory / "home")
        QCoreApplication.setOrganizationName("calculon-gif")
        QCoreApplication.setApplicationName("Calculon")
        app = QApplication(sys.argv)
        app.setDesktopFileName("calculon")
        rates.RatesService.refresh = lambda self: None
        for theme in (GLACIER_DARK, GLACIER_LIGHT):
            suffix = "" if theme.is_dark else "-light"
            captures = directory / theme.name
            gif = DOCS / f"demo{suffix}.gif"
            write_gif(record(captures / "gif", theme), gif)
            print(gif)
            for shot in SHOTS:
                stem = Path(shot.file).stem
                image = framed(screenshot(captures / stem, shot, theme), shot.picture, theme)
                path = DOCS / f"{stem}{suffix}.png"
                if not image.save(str(path)):
                    raise OSError(f"Could not save {path}")
                print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
