from pathlib import Path

from calculon.paths import ARROWS
from calculon.ui.icons import ARROW_NAMES, arrow_file, svg
from calculon.ui.theme import PALETTES


def build() -> dict[Path, bytes]:
    colors = sorted({theme.muted for pair in PALETTES.values() for theme in pair})
    return {
        arrow_file(name, color): svg(name, color).rstrip(b"\n") + b"\n"
        for name in ARROW_NAMES
        for color in colors
    }


def main() -> None:
    files = build()
    ARROWS.mkdir(exist_ok=True)
    for old in ARROWS.glob("*.svg"):
        if old not in files:
            old.unlink()
            print(f"removed {old.name}")
    for path, data in files.items():
        path.write_bytes(data)
        print(f"wrote {path.name}")


if __name__ == "__main__":
    main()
