import json
import shutil
from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from calculon.engine import Config, FormatOptions, RateTable, evaluate_sheet, format_value
from calculon.engine.format import MONTHS_EN, MONTHS_UK
from calculon.paths import FALLBACK_RATES
from calculon.translations import tr
from calculon.ui.icons import GROUPS
from calculon.ui.theme import GLACIER_DARK, GLACIER_LIGHT, Theme

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
NOW = datetime(2026, 11, 14, 10, 0)

SPELLING_SHEET = (
    "# Ремонт кухні\n"
    "Плитка: 650 грн × 12\n"
    "Шпаклівкаа: 4 × 380 грн\n"
    "Робота 15,000 грн\n"
    "Кухонні меблі 48,000 грн − 10%"
)
SHEETS = {
    "en": {
        "hero": (
            "# Weekend in Lviv\n"
            "Train: 2 × 850 UAH in EUR\n"
            "Hotel: 2 nights × 1,900 UAH in EUR\n"
            "Coffee and cake: 4 × 180 UAH in EUR\n"
            "Museum 2 × 250 UAH in EUR"
        ),
        "basics": (
            "# Moving budget\n"
            "rent = $1,450\n"
            "deposit = rent × 2\n"
            "Movers: $380 for the truck + $45 tip\n"
            "Sofa $1,200 - 15%"
        ),
        "money": (
            "# Shopping in London\n"
            "Jacket: £89 in USD\n"
            "Coffee £4.50 × 6 in EUR\n"
            "20% off $80\n"
            "Run: 10 km in miles\n"
            "Oven 180 °C in °F\n"
            "1.5 TB at 25 MB/s in hours"
        ),
        "dates": (
            "# Portugal trip\n@from 2026-11-14\nLisbon: 3 days\nPorto: 2 days\n@to 2026-11-18"
        ),
        "spelling": SPELLING_SHEET,
    },
    "uk": {
        "hero": (
            "# Вихідні у Львові\n"
            "Потяг: 2 × 850 грн у EUR\n"
            "Готель: 2 × 1,900 грн у EUR\n"
            "Кава з тістечком: 4 × 180 грн у EUR\n"
            "Музей 2 × 250 грн у EUR"
        ),
        "basics": (
            "# Переїзд\n"
            "оренда = 1,450 $\n"
            "застава = оренда × 2\n"
            "Вантажники: 380 $ за машину + 45 $ на чай\n"
            "Диван 1,200 $ − 15%"
        ),
        "money": (
            "# Покупки в Лондоні\n"
            "Куртка: 89 £ у USD\n"
            "Кава 4.50 £ × 6 у EUR\n"
            "20% знижки від 80 $\n"
            "Пробіжка: 10 км у милях\n"
            "Духовка 180 °C у °F\n"
            "1.5 ТБ при 25 МБ/с у годинах"
        ),
        "dates": (
            "# Поїздка до Португалії\n@від 2026-11-14\nЛісабон: 3 дні\nПорту: 2 дні\n@до 2026-11-18"
        ),
        "spelling": SPELLING_SHEET,
    },
}
MISSPELLED = "Шпаклівкаа"
SUGGESTIONS = ["Шпаклівка", "Шпаклівкам", "Шпаклівках", "Шпаклівка а", "Шпаківка"]
SIDEBAR = [("trips", ["hero"]), ("home", ["spelling"])]
DIRECTORIES = {"en": {"trips": "Trips", "home": "Home"}, "uk": {"trips": "Подорожі", "home": "Дім"}}
MENU = [
    [("undo", "Ctrl+Z", "undo"), ("redo", "Ctrl+Shift+Z", "redo")],
    [
        ("cut", "Ctrl+X", "cut"),
        ("copy", "Ctrl+C", "copy"),
        ("paste", "Ctrl+V", "paste"),
        ("select_all", "Ctrl+A", "select_all"),
    ],
    [
        ("toggle_comment", "Ctrl+/", "comment"),
        ("copy_result", "Ctrl+Shift+C", "copy_result"),
        ("insert_reference", "Ctrl+L", "insert_reference"),
    ],
]
PAGE_ICONS = [
    "sheet",
    "directory",
    "help",
    "trash",
    "spell_add",
    "spell_ignore",
    "colours",
    "rates",
    "open_directory",
    "language",
    "numbers",
    "shortcuts",
    "pin",
    "sidebar",
]
COPIES = {
    "assets/icon.png": "icon.png",
    "assets/fonts/FiraCode-Regular.ttf": "fonts/FiraCode-Regular.ttf",
    "assets/fonts/FiraCode-Bold.ttf": "fonts/FiraCode-Bold.ttf",
    "assets/fonts/OFL.txt": "fonts/OFL.txt",
    "assets/icons/LICENSE.txt": "icons/LICENSE.txt",
}


def rates() -> RateTable:
    return RateTable.parse(FALLBACK_RATES.read_bytes(), "bundled snapshot")


def rates_date(table: RateTable, lang: str) -> str:
    day = datetime.fromtimestamp(table.updated, UTC)
    if lang == "uk":
        return f"{day.day} {MONTHS_UK[day.month - 1]} {day.year}"
    return f"{day.day} {MONTHS_EN[day.month - 1]} {day.year}"


def sheet(text: str, lang: str, table: RateTable) -> dict[str, Any]:
    opts = FormatOptions(lang=lang)
    config = Config(now=lambda: NOW)
    result = evaluate_sheet(text, table, config, opts)
    lines: list[dict[str, Any]] = []
    for src, line in zip(text.splitlines(), result.lines, strict=True):
        if line.error:
            raise ValueError(f"{lang}: {src!r} gives an error: {line.error}")
        lines.append(
            {
                "text": src,
                "spans": [[a, b, cls] for a, b, cls in line.spans],
                "answer": line.short or line.text,
                "total": line.is_total,
            }
        )
    rows = text.splitlines()
    for n, line in enumerate(lines):
        part = evaluate_sheet("\n".join(rows[: n + 1]), table, config, opts)
        line["status"] = status_total(part.total, lang, opts)
    name = rows[0].lstrip("# ")
    return {"name": name, "lines": lines, "total": status_total(result.total, lang, opts)}


def status_total(total: Any, lang: str, opts: FormatOptions) -> str:
    return tr(lang, "total", text=format_value(total, opts)) if total is not None else ""


def page_data(lang: str, table: RateTable) -> dict[str, Any]:
    sheets = {key: sheet(text, lang, table) for key, text in SHEETS[lang].items()}
    spelling = sheets["spelling"]
    for n, line in enumerate(spelling["lines"]):
        if (start := line["text"].find(MISSPELLED)) >= 0:
            spelling["misspelled"] = {"line": n, "start": start, "end": start + len(MISSPELLED)}
    spelling["suggestions"] = SUGGESTIONS

    def t(key: str, **kw) -> str:
        return tr(lang, key, **kw)

    return {
        "rates_date": rates_date(table, lang),
        "ui": {
            "menus": [t(f"menu_{k}").replace("&", "") for k in ("file", "edit", "view", "help")],
            "sheets": t("sheets"),
            "help": t("help"),
            "trash": t("trash"),
            "toggle_sidebar": f"{t('shortcuts_sidebar')} (Ctrl+\\)",
            "menu": [[[t(key), keys, icon] for key, keys, icon in group] for group in MENU],
            "spell_add": t("spell_add"),
            "spell_ignore": t("spell_ignore"),
        },
        "icon_groups": {name: GROUPS.get(name, "neutral") for name in icon_names()},
        "sidebar": [
            [DIRECTORIES[lang][directory] if directory else None, keys]
            for directory, keys in SIDEBAR
        ],
        "sheets": sheets,
    }


def icon_names() -> list[str]:
    return sorted({icon for group in MENU for _key, _keys, icon in group} | set(PAGE_ICONS))


def theme_css() -> str:
    def colours(theme: Theme) -> dict[str, str]:
        return {
            **{
                f.name.replace("_", "-"): getattr(theme, f.name)
                for f in fields(theme)
                if f.name not in ("name", "icons")
            },
            **{f"icon-{name}": value for name, value in theme.icons.items()},
        }

    dark = colours(GLACIER_DARK)
    lines = [
        ":root {",
        "  color-scheme: light dark;",
        "  --light-palette: initial;",
        "  --dark-palette: ;",
    ]
    for name, light_colour in colours(GLACIER_LIGHT).items():
        dark_colour = dark[name]
        value = light_colour
        if light_colour != dark_colour:
            value = f"var(--light-palette, {light_colour}) var(--dark-palette, {dark_colour})"
        lines.append(f"  --{name}: {value};")
    lines += [
        "}",
        ':root[data-theme="light"] {',
        "  color-scheme: light;",
        "}",
        ':root[data-theme="dark"] {',
        "  color-scheme: dark;",
        "  --light-palette: ;",
        "  --dark-palette: initial;",
        "}",
        "@media (prefers-color-scheme: dark) {",
        "  :root:not([data-theme]) {",
        "    --light-palette: ;",
        "    --dark-palette: initial;",
        "  }",
        "}",
        "",
    ]
    return "\n".join(lines)


def build() -> dict[Path, str]:
    table = rates()
    data = {lang: page_data(lang, table) for lang in SHEETS}
    js = f"window.CALCULON = {json.dumps(data, ensure_ascii=False, indent=1)};\n"
    return {DOCS / "assets" / "sheets.js": js, DOCS / "assets" / "theme.css": theme_css()}


def main() -> None:
    for path, text in build().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path.relative_to(ROOT))
    copies = COPIES | {f"assets/icons/{n}.svg": f"icons/{n}.svg" for n in icon_names()}
    for src, dst in copies.items():
        target = DOCS / "assets" / dst
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix == ".svg":
            target.write_text((ROOT / src).read_text(encoding="utf-8").rstrip("\n") + "\n")
        else:
            shutil.copyfile(ROOT / src, target)
    print(f"docs/assets: {len(copies)} copied files")


if __name__ == "__main__":
    main()
