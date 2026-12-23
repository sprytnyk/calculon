from bisect import bisect_right
from functools import cache

from pygments.lexers import get_lexer_by_name
from pygments.token import Comment, Keyword, Name, Number, Operator, String

from .syntax import Highlights

STYLES = {
    Comment: "comment",
    Keyword: "keyword",
    Number: "number",
    String: "string",
    Operator: "operator",
    Name.Builtin: "keyword",
    Name.Function: "function",
    Name.Class: "type",
    Name.Decorator: "tag",
    Name.Tag: "tag",
    Name.Attribute: "variable",
    Name.Variable: "variable",
    Name.Constant: "number",
    Name: "variable",
}


@cache
def _style(token) -> str | None:
    while token:
        if token in STYLES:
            return STYLES[token]
        token = token.parent
    return None


def highlight(alias: str, text: str) -> Highlights:
    lexer = get_lexer_by_name(alias)
    starts = [0]
    starts.extend(i + 1 for i, char in enumerate(text) if char == "\n")
    lines: Highlights = [[] for _ in starts]
    for start, token, value in lexer.get_tokens_unprocessed(text + "\n"):
        style = _style(token)
        if not style:
            continue
        row = bisect_right(starts, start) - 1
        for part in value.split("\n"):
            if part and row < len(lines):
                column = start - starts[row]
                lines[row].append((column, column + len(part), style))
            start += len(part) + 1
            row += 1
    return lines
