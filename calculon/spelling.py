import codecs
import ctypes
import logging
import os
import re
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Protocol

from .repositories.words import WordRepository

log = logging.getLogger(__name__)

ENGLISH_SPELLINGS = ("en-US", "en-GB", "en-CA", "en-AU", "en")
AUTOMATIC_SPELLING = "auto"
DICTIONARY_LOCALES = {
    "en": ENGLISH_SPELLINGS,
    "uk": ("uk-UA", "uk"),
}
LIBRARIES = {
    "linux": ("libhunspell-1.7.so.0", "libhunspell-1.7.so", "libhunspell.so"),
    "darwin": (
        "/opt/homebrew/lib/libhunspell-1.7.0.dylib",
        "/opt/homebrew/lib/libhunspell-1.7.dylib",
        "/usr/local/lib/libhunspell-1.7.0.dylib",
        "/usr/local/lib/libhunspell-1.7.dylib",
        "/opt/local/lib/libhunspell-1.7.0.dylib",
        "/opt/local/lib/libhunspell-1.7.dylib",
    ),
}
APT_PACKAGES = {"library": "libhunspell-1.7-0", "en": "hunspell-en-us", "uk": "hunspell-uk"}
EXTRA_WORDS = frozenset({"Kyiv", "Calculon", "Soulver"})

CYRILLIC = re.compile(r"[Ѐ-ӿ]")
WORD = re.compile(r"[^\W\d_]+(?:['’ʼ\-][^\W\d_]+)*")
GLUED = re.compile(r"[\d_]")
NOT_PROSE = re.compile(r"\S+://\S+|\bwww\.\S+|\S+@\S+\.\S+|(?:~|\.{1,2})?/\S+")


def platform_key() -> str:
    return sys.platform


def dictionary_dirs() -> list[Path]:
    dirs = [Path(p) for p in os.environ.get("DICPATH", "").split(os.pathsep) if p]
    home = Path.home()
    if platform_key() == "darwin":
        dirs += [
            home / "Library" / "Spelling",
            Path("/Library/Spelling"),
            Path("/opt/homebrew/share/hunspell"),
            Path("/usr/local/share/hunspell"),
            Path("/opt/local/share/hunspell"),
        ]
    else:
        dirs += [
            home / ".local" / "share" / "hunspell",
            Path("/usr/share/hunspell"),
            Path("/usr/share/myspell"),
            Path("/usr/share/myspell/dicts"),
            Path("/usr/local/share/hunspell"),
        ]
    return dirs


def hunspell_dictionaries(locales: Iterable[str], dirs: Iterable[Path]) -> dict[str, str]:
    names = {locale: locale.replace("-", "_") for locale in locales}
    found: dict[str, str] = {}
    for directory in dirs:
        for locale, name in names.items():
            if locale in found:
                continue
            base = directory / name
            if base.with_suffix(".aff").is_file() and base.with_suffix(".dic").is_file():
                found[locale] = str(base)
    return found


@cache
def load_library() -> ctypes.CDLL | None:
    from ctypes.util import find_library

    names = list(LIBRARIES.get(platform_key(), ()))
    for short in ("hunspell-1.7", "hunspell"):
        if found := find_library(short):
            names.append(found)
    for name in names:
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        _declare(lib)
        log.info("spell check: using %s", name)
        return lib
    return None


def _declare(lib: ctypes.CDLL) -> None:
    handle, text = ctypes.c_void_p, ctypes.c_char_p
    words = ctypes.POINTER(ctypes.POINTER(ctypes.c_char_p))
    lib.Hunspell_create.argtypes = [text, text]
    lib.Hunspell_create.restype = handle
    lib.Hunspell_destroy.argtypes = [handle]
    lib.Hunspell_destroy.restype = None
    lib.Hunspell_get_dic_encoding.argtypes = [handle]
    lib.Hunspell_get_dic_encoding.restype = text
    lib.Hunspell_spell.argtypes = [handle, text]
    lib.Hunspell_spell.restype = ctypes.c_int
    lib.Hunspell_suggest.argtypes = [handle, words, text]
    lib.Hunspell_suggest.restype = ctypes.c_int
    lib.Hunspell_free_list.argtypes = [handle, words, ctypes.c_int]
    lib.Hunspell_free_list.restype = None


@dataclass
class Status:
    library: bool
    dictionaries: dict[str, str] = field(default_factory=dict)

    @property
    def available(self) -> bool:
        return self.library and bool(self.dictionaries)

    @property
    def missing(self) -> list[str]:
        selected = self.selected()
        return [lang for lang in DICTIONARY_LOCALES if lang not in selected]

    @property
    def english(self) -> tuple[str, ...]:
        return tuple(locale for locale in self.dictionaries if locale in ENGLISH_SPELLINGS)

    def english_for(self, preferred: str) -> str | None:
        english = self.english
        return preferred if preferred in english else next(iter(english), None)

    def selected(self, english: str = AUTOMATIC_SPELLING) -> dict[str, str]:
        ukrainian = next(
            (locale for locale in self.dictionaries if locale in DICTIONARY_LOCALES["uk"]), None
        )
        choices = {"en": self.english_for(english), "uk": ukrainian}
        return {lang: self.dictionaries[locale] for lang, locale in choices.items() if locale}

    def install_command(self) -> str:
        if platform_key() != "linux":
            return ""
        names = [] if self.library else [APT_PACKAGES["library"]]
        names += [APT_PACKAGES[lang] for lang in self.missing]
        return f"sudo apt install {' '.join(names)}" if names else ""


def probe() -> Status:
    locales = [locale for group in DICTIONARY_LOCALES.values() for locale in group]
    if platform_key() == "win32":
        from . import windows_spelling

        try:
            tags = windows_spelling.supported_tags(locales)
        except OSError as exc:
            log.info("spell check: %s", exc)
            return Status(library=False)
        return Status(library=True, dictionaries={tag: tag for tag in tags})
    dictionaries = hunspell_dictionaries(locales, dictionary_dirs())
    return Status(library=load_library() is not None, dictionaries=dictionaries)


class Dictionary(Protocol):
    def check(self, word: str) -> bool: ...

    def suggest(self, word: str) -> list[str]: ...

    def close(self) -> None: ...


def open_dictionary(source: str) -> Dictionary:
    if platform_key() == "win32":
        from . import windows_spelling

        return windows_spelling.WindowsDictionary(source)
    lib = load_library()
    if lib is None:
        raise OSError("no Hunspell library")
    return HunspellDictionary(lib, Path(source))


class HunspellDictionary:
    def __init__(self, lib: ctypes.CDLL, base: Path):
        self._lib = lib
        aff, dic = base.with_suffix(".aff"), base.with_suffix(".dic")
        self._handle = lib.Hunspell_create(os.fsencode(aff), os.fsencode(dic))
        if not self._handle:
            raise OSError(f"Hunspell could not load {base}")
        raw = lib.Hunspell_get_dic_encoding(self._handle) or b"UTF-8"
        try:
            self.encoding = codecs.lookup(raw.decode("ascii", "replace")).name
        except LookupError:
            self.encoding = "utf-8"

    def check(self, word: str) -> bool:
        try:
            raw = word.encode(self.encoding)
        except UnicodeEncodeError:
            return True
        return self._lib.Hunspell_spell(self._handle, raw) != 0

    def suggest(self, word: str) -> list[str]:
        try:
            raw = word.encode(self.encoding)
        except UnicodeEncodeError:
            return []
        out = ctypes.POINTER(ctypes.c_char_p)()
        n = self._lib.Hunspell_suggest(self._handle, ctypes.byref(out), raw)
        try:
            return [out[i].decode(self.encoding, "replace") for i in range(n)]
        finally:
            self._lib.Hunspell_free_list(self._handle, ctypes.byref(out), n)

    def close(self) -> None:
        if self._handle:
            self._lib.Hunspell_destroy(self._handle)
            self._handle = None


def language_of(word: str) -> str:
    return "uk" if CYRILLIC.search(word) else "en"


class SpellChecker:
    MAX_CACHE = 50_000

    def __init__(
        self,
        own_words: Path | None = None,
        extra: Iterable[str] = (),
        *,
        repository: WordRepository | None = None,
    ):
        self.sources: dict[str, str] = {}
        self.dictionaries: dict[str, Dictionary] = {}
        self.repository = repository
        if self.repository is None and own_words is not None:
            self.repository = WordRepository(own_words)
        self.own: set[str] = set(EXTRA_WORDS)
        self.known_lower: set[str] = {w.lower() for w in extra}
        self.ignored: set[str] = set()
        self._cache: dict[str, bool] = {}
        if self.repository is not None:
            self.own.update(self.repository.load())

    @classmethod
    def load(
        cls, sources: dict[str, str], own_words: Path | None = None, extra: Iterable[str] = ()
    ) -> SpellChecker:
        checker = cls(own_words, extra)
        checker.sources = sources
        for lang, source in sources.items():
            try:
                checker.dictionaries[lang] = open_dictionary(source)
            except OSError as exc:
                log.warning("spell check: %s", exc)
        return checker

    @property
    def languages(self) -> list[str]:
        return [lang for lang in DICTIONARY_LOCALES if lang in self.dictionaries]

    def check(self, word: str) -> bool:
        hit = self._cache.get(word)
        if hit is not None:
            return hit
        ok = self._check(word)
        if len(self._cache) >= self.MAX_CACHE:
            self._cache.clear()
        self._cache[word] = ok
        return ok

    def _check(self, word: str) -> bool:
        lower = word.lower()
        if word in self.own or lower in self.own or word in self.ignored:
            return True
        if lower in self.known_lower:
            return True
        dictionary = self.dictionaries.get(language_of(word))
        if dictionary is None:
            return True
        if dictionary.check(word):
            return True
        plain = word.replace("’", "'").replace("ʼ", "'")
        return plain != word and dictionary.check(plain)

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        dictionary = self.dictionaries.get(language_of(word))
        return dictionary.suggest(word)[:limit] if dictionary else []

    def add(self, word: str) -> None:
        self.own.add(word)
        self._cache.pop(word, None)
        if self.repository is None:
            return
        try:
            self.repository.append(word)
        except OSError as exc:
            log.warning("spell check: can't save %r: %s", word, exc)

    def ignore(self, word: str) -> None:
        self.ignored.add(word)
        self._cache.pop(word, None)

    def close(self) -> None:
        for dictionary in self.dictionaries.values():
            dictionary.close()
        self.dictionaries.clear()


def words(text: str) -> Iterator[tuple[int, int, str]]:
    skip = [(m.start(), m.end()) for m in NOT_PROSE.finditer(text)]
    for m in WORD.finditer(text):
        start, end, word = m.start(), m.end(), m.group()
        if len(word) < 2 or word.isupper():
            continue
        if (start and GLUED.match(text, start - 1)) or (end < len(text) and GLUED.match(text, end)):
            continue
        if any(a <= start < b for a, b in skip):
            continue
        yield start, end, word


def misspelled(
    text: str, check: Callable[[str], bool], skip: Iterable[tuple[int, int]] = ()
) -> list[tuple[int, int]]:
    skip = list(skip)
    return [
        (start, end)
        for start, end, word in words(text)
        if not any(a <= start < b for a, b in skip) and not check(word)
    ]
