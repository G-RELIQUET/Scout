"""What a ``robots.txt`` file asks of Scout, as RFC 9309 says to read it."""

import math
import re
from typing import NamedTuple, Self
from urllib.parse import quote

_READ_AT_MOST = 500 * 1024
_NAME = re.compile(r"[a-z_*-]*")
_AFTER_HOST = re.compile(r"(?:[^/?#]*://[^/?#]*)?([^#]*)")
_ESCAPE = re.compile(r"%([0-9a-fA-F]{2})?")
_NEVER_ESCAPED = re.compile(r"[\w.~-]", re.ASCII)
_END = "\n"  # stands for the end of an address, where it can't be


class _Rule(NamedTuple):
    length: int
    allows: bool
    pieces: tuple[str, ...]  # what the address must hold, in this order

    def matches(self, target: str) -> bool:
        """Each piece is taken where it first appears, which leaves the most to the others."""
        first, *others = self.pieces
        if not target.startswith(first):
            return False
        place = len(first)
        for piece in others:
            place = target.find(piece, place)
            if place < 0:
                return False
            place += len(piece)
        return True


class Robots:
    """The rules that apply to one robot."""

    delay: float | None  # ``Crawl-delay``, in seconds. Not in the RFC, obeyed all the same

    def __init__(self) -> None:
        self.delay = None
        self._rules: list[_Rule] = []

    @classmethod
    def read(cls, text: str, robot: str) -> Self:
        """Never fails: a line that means nothing is skipped.

        - The groups that name ``robot``, whatever the case, else those of ``*``.
          Several groups for the same name add up. No group at all: all is allowed.
        - « Disallow : /x » is written with a space by some sites, and still counts.
        - A byte order mark, Windows line endings and comments are no problem. Only the
          first 500 kB are read.
        """
        text = text.removeprefix("\ufeff").replace("\r", "\n")
        if len(text) > _READ_AT_MOST:  # a line cut in two would say something else
            text = text[:_READ_AT_MOST].rpartition("\n")[0]
        robot = robot.lower()
        groups: dict[str, Self] = {}  # only the two that matter
        names: set[str] = set()  # of the group being read
        naming = False
        for line in text.split("\n"):
            key, _, value = line.partition("#")[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if not naming:
                    names = set()
                naming = True
                name = _NAME.match(value.lower())[0]  # « ScoutImmo/1.0 » names ScoutImmo
                if name in (robot, "*"):
                    names.add(name)
                    groups.setdefault(name, cls())
            elif key in ("allow", "disallow"):
                naming = False  # nothing else ends the list of names, says the RFC
                for name in names:
                    groups[name]._add_rule(key == "allow", value)
            elif key == "crawl-delay":
                for name in names:
                    groups[name]._add_delay(value)
        return groups.get(robot) or groups.get("*") or cls()

    def allows(self, url: str) -> bool:
        """The longest rule that matches wins, and « Allow » wins a tie.

        ``*`` stands for anything and ``$`` for the end. Rules apply to the path with
        its query. « %7E » and « ~ » are the same letter. Quick, whatever the rule: no
        pattern may take more than a moment.
        """
        path = _AFTER_HOST.match(url)[1]
        target = _spell("/" + path.removeprefix("/")) + _END
        matching = [(rule.length, rule.allows) for rule in self._rules if rule.matches(target)]
        return max(matching, default=(0, True))[1]

    def _add_rule(self, allows: bool, pattern: str) -> None:
        if pattern:  # « Disallow: » alone closes nothing
            pieces = [_spell(piece) for piece in re.split(r"\*+", pattern.removesuffix("$"))]
            if pattern.endswith("$"):
                pieces[-1] += _END
            self._rules.append(_Rule(len("*".join(pieces)), allows, tuple(pieces)))

    def _add_delay(self, value: str) -> None:
        try:
            delay = float(value)
        except ValueError:
            return
        if 0 <= delay < math.inf:  # « nan » is a number for Python
            self.delay = max(delay, self.delay or 0)


def _spell(path: str) -> str:
    """The same address, always written the same way: « %7e » is « ~ », « é » is « %C3%A9 »."""

    def one(escape: re.Match[str]) -> str:
        if escape[1] is None:  # a « % » that announces nothing
            return "%25"
        letter = chr(int(escape[1], 16))
        return letter if _NEVER_ESCAPED.match(letter) else escape[0].upper()

    return _ESCAPE.sub(one, quote(path, safe="%/?:@!&'()+,;=", errors="replace"))
