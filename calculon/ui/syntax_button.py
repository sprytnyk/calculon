from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMenu, QToolButton

from ..syntax import CALCULON, PLAIN, Syntax, SyntaxRegistry


class SyntaxButton(QToolButton):
    selected = Signal(str)

    def __init__(self, registry: SyntaxRegistry, translate: Callable[[str], str]):
        super().__init__()
        self.setObjectName("syntaxButton")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._translate = translate
        self._registry = registry
        self._choice = ""
        menu = QMenu(self)
        menu.aboutToShow.connect(self._populate)
        menu.triggered.connect(lambda action: self.selected.emit(action.data()))
        self.setMenu(menu)

    def _name(self, syntax: Syntax) -> str:
        return self._translate("plain_text") if syntax == PLAIN else syntax.name

    def update_selection(self, syntax: Syntax, choice: str) -> None:
        self._choice = choice
        self.setText(self._name(syntax))
        self.setToolTip(self._translate("syntax_highlighting"))
        self.setAccessibleName(f"{self.toolTip()} ({self.text()})")

    def _populate(self) -> None:
        menu = self.menu()
        menu.clear()

        def add(syntax: Syntax | None) -> None:
            key = syntax.key if syntax else ""
            label = self._name(syntax) if syntax else self._translate("syntax_auto")
            action = menu.addAction(label)
            action.setData(key)
            action.setCheckable(True)
            action.setChecked(key == self._choice)

        add(None)
        add(CALCULON)
        add(PLAIN)
        menu.addSeparator()
        for syntax in self._registry.languages:
            add(syntax)
