import json
import re
from dataclasses import dataclass
from typing import Literal

from . import __repo__

LATEST_URL = f"https://api.github.com/repos/{__repo__}/releases/latest"
MAX_BYTES = 1_000_000


@dataclass(frozen=True)
class Newer:
    version: str

    @property
    def url(self) -> str:
        return f"https://github.com/{__repo__}/releases/tag/v{self.version}"


type Result = Newer | Literal["up_to_date", "failed"]


def version_key(text: str) -> tuple[int, int, int] | None:
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", text)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def read_latest(body: bytes, current: str) -> Result:
    try:
        tag = json.loads(body)["tag_name"]
    except ValueError, KeyError, TypeError:
        return "failed"
    latest = version_key(tag) if isinstance(tag, str) else None
    now = version_key(current)
    if latest is None or now is None:
        return "failed"
    if latest <= now:
        return "up_to_date"
    return Newer(".".join(map(str, latest)))
