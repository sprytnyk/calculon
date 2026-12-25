from ..engine import ukrainian as UK
from ..engine import units as U
from ..engine.classification import AGGREGATES, FUNCTIONS, KEYWORDS, ROUNDERS
from ..engine.currency import KNOWN_CODES
from ..engine.months import MONTHS

KIND_ORDER = ("variable", "function", "currency", "unit", "keyword")


class CompletionService:
    def __init__(self):
        keywords = {word for word in KEYWORDS if len(word) > 2} | set(AGGREGATES)
        kinds = dict.fromkeys(keywords, "keyword")
        kinds |= dict.fromkeys(UK.WORDS, "keyword")
        kinds |= dict.fromkeys(MONTHS, "keyword")
        kinds |= dict.fromkeys(U.all_words(), "unit")
        kinds |= dict.fromkeys(KNOWN_CODES, "currency")
        kinds |= dict.fromkeys(set(FUNCTIONS) | ROUNDERS | set(UK.FUNCTIONS), "function")
        self.vocabulary = kinds

    def suggestions(self, prefix: str, variables: list[str]) -> list[tuple[str, str]]:
        low = prefix.lower()
        kinds = self.vocabulary | dict.fromkeys(variables, "variable")
        words = sorted(
            (w for w in kinds if w.lower().startswith(low) and w.lower() != low),
            key=lambda w: (KIND_ORDER.index(kinds[w]), len(w), w.lower()),
        )
        return [(word, kinds[word]) for word in words[:200]]
