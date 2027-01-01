import contextlib
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from ..services.spelling import AUTOMATIC_SPELLING, SpellChecker, Status

log = logging.getLogger(__name__)


class SpellEditor(Protocol):
    @property
    def vocabulary(self) -> list[str]: ...

    def set_spell_checker(self, checker: SpellChecker | None) -> None: ...


class SpellingController:
    def __init__(
        self,
        editor: SpellEditor,
        notify: Callable[[SpellChecker | None], None],
        own_words: Callable[[], Path],
        loader: Callable = SpellChecker.load,
    ):
        self.editor = editor
        self.notify = notify
        self.loader = loader
        self.own_words = own_words
        self.checker: SpellChecker | None = None
        self.loading = False
        self.closed = False
        self.status: Status | None = None
        self.probing = False
        self._last_warning: tuple[str, str | None] | None = None

    def discover(self, probe: Callable[[], Status], notify: Callable[[Status], None]) -> None:
        if self.probing or self.status is not None:
            return
        self.probing = True

        def run() -> None:
            try:
                status = probe()
            except Exception:
                log.exception("couldn't check which spelling dictionaries are available")
                status = Status(library=False)
            with contextlib.suppress(RuntimeError):
                notify(status)

        threading.Thread(target=run, name="spelling-discovery", daemon=True).start()

    def discovered(self, status: Status) -> None:
        self.probing = False
        self.status = status

    def missing_english(self, enabled: bool, preferred: str) -> tuple[str, str | None] | None:
        status = self.status
        if status is None:
            return None
        active = status.english_for(preferred) if status.library else None
        if preferred in (AUTOMATIC_SPELLING, active):
            self._last_warning = None
            return None
        notice = (preferred, active)
        if not enabled or notice == self._last_warning:
            return None
        self._last_warning = notice
        return notice

    def apply(self, enabled: bool, preferred: str) -> None:
        status = self.status
        if self.closed or not enabled or status is None or not status.available:
            self.editor.set_spell_checker(None)
            return
        sources = status.selected(preferred)
        if self.checker is not None and self.checker.sources == sources:
            self.editor.set_spell_checker(self.checker)
            return
        self.editor.set_spell_checker(None)
        if self.loading:
            return
        own, vocabulary = self.own_words(), self.editor.vocabulary
        self.loading = True

        def load() -> None:
            try:
                checker = self.loader(sources, own, vocabulary)
            except Exception:
                log.exception("couldn't load spelling dictionaries")
                checker = None
            try:
                self.notify(checker)
            except RuntimeError:
                if checker is not None:
                    checker.close()

        threading.Thread(target=load, name="spelling", daemon=True).start()

    def loaded(self, checker: SpellChecker | None, preferred: str) -> None:
        status = self.status
        self.loading = False
        if checker is None:
            return
        if self.closed:
            checker.close()
            return
        assert status is not None
        sources = status.selected(preferred)
        if checker.sources != sources:
            checker.close()
            return
        previous = self.checker
        if previous is not None:
            checker.ignored.update(previous.ignored)
            checker.own.update(previous.own)
            previous.close()
        self.checker = checker

    def reopen(self, enabled: bool, preferred: str) -> None:
        if self.closed:
            self.closed = False
            self.apply(enabled, preferred)

    def close(self) -> None:
        self.closed = True
        if self.checker is not None:
            self.editor.set_spell_checker(None)
            self.checker.close()
            self.checker = None
