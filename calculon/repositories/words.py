from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WordRepository:
    path: Path

    def load(self) -> set[str]:
        try:
            lines = self.path.read_bytes().splitlines()
        except OSError:
            return set()
        words = set()
        for line in lines:
            try:
                word = line.decode("utf-8").strip()
            except UnicodeDecodeError:
                continue
            if word:
                words.add(word)
        return words

    def append(self, word: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(word + "\n")
