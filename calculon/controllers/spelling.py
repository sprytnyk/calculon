import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..settings import own_words_file
from ..spelling import SpellChecker, Status

if TYPE_CHECKING:
    from ..ui.editor import SheetEdit


class SpellingController:
    def __init__(
        self,
        editor: SheetEdit,
        notify: Callable[[SpellChecker], None],
        loader: Callable = SpellChecker.load,
    ):
        self.editor = editor
        self.notify = notify
        self.loader = loader
        self.checker: SpellChecker | None = None
        self.loading = False
        self.closed = False

    def apply(self, status: Status | None, enabled: bool, preferred: str) -> None:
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
        self.loading = True
        own, vocabulary = own_words_file(), self.editor.vocabulary

        def load() -> None:
            checker = self.loader(sources, own, vocabulary)
            try:
                self.notify(checker)
            except RuntimeError:
                checker.close()

        threading.Thread(target=load, name="spelling", daemon=True).start()

    def loaded(self, checker: SpellChecker, status: Status | None, preferred: str) -> None:
        self.loading = False
        if self.closed:
            checker.close()
            return
        assert status is not None
        sources = status.selected(preferred)
        if checker.sources != sources:
            checker.close()
        else:
            previous = self.checker
            if previous is not None:
                checker.ignored.update(previous.ignored)
                checker.own.update(previous.own)
                previous.close()
            self.checker = checker

    def close(self) -> None:
        self.closed = True
        if self.checker is not None:
            self.editor.set_spell_checker(None)
            self.checker.close()
            self.checker = None
