from dataclasses import asdict, dataclass

from .engine import Config, FormatOptions
from .engine.currency import KNOWN_CODES
from .engine.numbers import DEFAULT_NUMBER_STYLE, NUMBER_STYLES
from .repositories.settings import SettingsRepository
from .repositories.settings import default_sheets_dir as default_sheets_dir
from .repositories.settings import open_settings as open_settings
from .repositories.settings import own_words_file as own_words_file
from .spelling import AUTOMATIC_SPELLING, ENGLISH_SPELLINGS
from .translations import LANGUAGES

DEFAULT_RATES_URL = "https://open.er-api.com/v6/latest/USD"
FALLBACK_RATES_URL = "https://api.frankfurter.dev/v1/latest?base=USD"
TIME_FORMATS = ("24h", "12h")
COLOUR_SCHEMES = ("glacier", "ember")


def read_bool(value: object) -> bool:
    return value in (True, "true", "1", 1)


def _read_preference(value: object, default: bool | int | str) -> bool | int | str:
    try:
        if isinstance(default, bool):
            return read_bool(value)
        if isinstance(default, int):
            return int(value)
        return str(value)
    except TypeError, ValueError:
        return default


@dataclass
class Settings:
    sheets_dir: str = ""
    theme: str = "dark"
    colours: str = "glacier"
    language: str = "en"
    number_style: str = DEFAULT_NUMBER_STYLE
    time_format: str = "24h"
    dollar: str = "USD"
    max_decimals: int = 3
    money_decimals: int = 2
    rates_url: str = ""
    font_size: int = 14
    ligatures: bool = True
    line_numbers: bool = True
    plain_mode: bool = False
    always_on_top: bool = False
    spell_check: bool = False
    spell_english: str = AUTOMATIC_SPELLING
    vim_mode: bool = False
    results_width: int = 260
    last_sheet: str = ""

    @classmethod
    def load(cls, repository: SettingsRepository | None = None) -> Settings:
        store = repository if repository is not None else SettingsRepository()
        settings = cls()
        defaults = asdict(settings)
        values = store.read(defaults)
        choices = {
            "theme": ("dark", "light", "system"),
            "colours": COLOUR_SCHEMES,
            "language": LANGUAGES,
            "spell_english": (AUTOMATIC_SPELLING, *ENGLISH_SPELLINGS),
            "number_style": NUMBER_STYLES,
            "time_format": TIME_FORMATS,
            "dollar": KNOWN_CODES,
        }
        for name, default in defaults.items():
            value = _read_preference(values.get(name, default), default)
            if name not in choices or value in choices[name]:
                setattr(settings, name, value)
        settings.max_decimals = max(0, min(settings.max_decimals, 20))
        settings.money_decimals = max(0, min(settings.money_decimals, 10))
        settings.font_size = max(8, min(settings.font_size, 40))
        return settings

    def save(self, repository: SettingsRepository | None = None) -> None:
        store = repository if repository is not None else SettingsRepository()
        store.write(asdict(self))

    @property
    def time_24h(self) -> bool:
        return self.time_format == "24h"

    def engine_config(self) -> Config:
        return Config(
            number_style=self.number_style,
            dollar=self.dollar,
        )

    def format_options(self) -> FormatOptions:
        return FormatOptions(
            number_style=self.number_style,
            max_decimals=self.max_decimals,
            money_decimals=self.money_decimals,
            time_24h=self.time_24h,
            lang=self.language,
        )

    def rates_sources(self) -> list[str]:
        if url := self.rates_url.strip():
            return [url]
        return [DEFAULT_RATES_URL, FALLBACK_RATES_URL]


@dataclass(frozen=True)
class WindowState:
    geometry: object
    splitter: object
    sidebar: bool
    focus: bool

    @classmethod
    def load(cls, repository: SettingsRepository) -> WindowState:
        values = repository.read(
            {
                "window/geometry": None,
                "window/splitter": None,
                "window/sidebar": True,
                "window/focus": False,
            }
        )
        return cls(
            values["window/geometry"],
            values["window/splitter"],
            read_bool(values["window/sidebar"]),
            read_bool(values["window/focus"]),
        )

    def save(self, repository: SettingsRepository) -> None:
        repository.write(
            {
                "window/geometry": self.geometry,
                "window/splitter": self.splitter,
                "window/sidebar": self.sidebar,
                "window/focus": self.focus,
            }
        )


def expanded_directories(repository: SettingsRepository) -> set[str]:
    saved = repository.read({"sidebar/expanded": []})["sidebar/expanded"] or []
    values = saved if isinstance(saved, list) else [saved]
    return {str(value) for value in values} - {""}
