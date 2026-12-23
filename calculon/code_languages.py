from functools import partial

from .syntax import Highlights, Syntax, SyntaxRegistry


def _highlight(alias: str, text: str) -> Highlights:
    from .pygments_backend import highlight

    return highlight(alias, text)


def language(alias: str, name: str, extensions: str, comment: str = "") -> Syntax:
    return Syntax(alias, name, comment, tuple(extensions.split()), partial(_highlight, alias))


def default_registry() -> SyntaxRegistry:
    return SyntaxRegistry(
        [
            language("bash", "Bash", ".sh .bash", "#"),
            language("c", "C", ".c .h", "//"),
            language("cpp", "C++", ".C .cc .cpp .cxx .hh .hpp .hxx", "//"),
            language("go", "Go", ".go", "//"),
            language("javascript", "JavaScript", ".js .cjs .mjs", "//"),
            language("json", "JSON", ".json"),
            language("python", "Python", ".py .pyw .pyi", "#"),
            language("rust", "Rust", ".rs", "//"),
            language("toml", "TOML", ".toml", "#"),
            language("typescript", "TypeScript", ".ts .cts .mts", "//"),
            language("yaml", "YAML", ".yaml .yml", "#"),
        ]
    )
