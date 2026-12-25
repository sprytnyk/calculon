from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WordRepository:
    path: Path

    def load(self) -> set[str]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return set()
        return {word.strip() for word in text.splitlines() if word.strip()}

    def append(self, word: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(word + "\n")
