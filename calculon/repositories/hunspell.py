import codecs
import ctypes
import logging
import os
from collections.abc import Iterable
from functools import cache
from pathlib import Path

log = logging.getLogger(__name__)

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


def dictionary_dirs(platform: str) -> list[Path]:
    dirs = [Path(p) for p in os.environ.get("DICPATH", "").split(os.pathsep) if p]
    home = Path.home()
    if platform == "darwin":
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
def load_library(platform: str) -> ctypes.CDLL | None:
    from ctypes.util import find_library

    names = list(LIBRARIES.get(platform, ()))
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
