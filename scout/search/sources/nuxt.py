"""What sites made with Nuxt hand to their own scripts: the whole listing, fuller than the screen.

Two forms, by the age of the site: a numbered list (« __NUXT_DATA__ »), or a small
program (« window.__NUXT__=(function(a,b){…}(1,2)) ») that Scout reads and never runs.
"""

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from bs4 import BeautifulSoup

from scout.search.sources.structured import embedded_json

_WRAPPERS = {"Reactive", "ShallowReactive", "Ref", "ShallowRef"}

_PROGRAM = re.compile(r"window\.__NUXT__\s*=\s*\(function\(([\w$,\s]*)\)\s*\{")
_TOKEN = re.compile(
    r'\s*(?:(?P<text>"(?:[^"\\]|\\.)*")'
    r"|(?P<number>-?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)"
    r"|(?P<name>[A-Za-z_$][\w$]*)"
    r"|(?P<sign>[{}\[\]():,;=.]))",
    re.S,
)
_CONSTANTS = {"true": True, "false": False, "null": None, "undefined": None}
_LONGEST_ARRAY = 10_000  # « Array(3) » makes an empty one of that length
_MOST_ENDS = 50  # places where the arguments may start: « }( » is found in texts too


def nuxt_data(soup: BeautifulSoup) -> Any:
    """What « __NUXT_DATA__ » holds, put back together. None when it can't be read."""
    try:
        return unflatten(embedded_json(soup, "script#__NUXT_DATA__"))
    except RecursionError:
        return None


def unflatten(values: Any) -> Any:
    """A list whose items name each other by their rank. The first one is the whole.

    What leads nowhere, or back to itself, is None, and so is a kind of value that
    Scout has no use for (dates, sets).
    """
    built: dict[int, Any] = {}

    def at(rank: Any) -> Any:
        if type(rank) is not int or not isinstance(values, list) or not 0 <= rank < len(values):
            return None
        if rank not in built:
            built[rank] = None  # for a loop
            built[rank] = build(values[rank])
        return built[rank]

    def build(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: at(rank) for key, rank in value.items()}
        if not isinstance(value, list):
            return value
        if value and isinstance(value[0], str):
            return at(value[1]) if value[0] in _WRAPPERS and len(value) > 1 else None
        return [at(rank) for rank in value]

    return at(0)


class NuxtScript:
    """« window.__NUXT__=(function(a,b){a.city="Nantes";return {home:a,rooms:b}}({},4)) »

    A program that only builds data: what comes back often is passed once, at the end,
    and a short name stands for it everywhere else. Read as data, never run: whatever
    is neither a value nor one of these names is a ``ValueError``.
    """

    def __init__(self, page: str) -> None:
        start = _PROGRAM.search(page)
        if start is None:
            raise ValueError("no such script")
        end = page.find("</script", start.end())
        script = page[start.end() : end if end >= 0 else len(page)]
        names = [name.strip() for name in start[1].split(",") if name.strip()]
        self._names, body_end = _arguments(script, names)
        self.body = script[:body_end]
        """What the program does with its names. In a list of thousands of homes, look for
        the piece about each and give it to ``value``: ``state`` would take ten seconds."""

    def value(self, written: str) -> Any:
        """One value, as it is written in ``body``: « {price:aB,rooms:4} »."""
        return self._read(written, _Reader.value)

    def state(self) -> Any:
        """Everything that the program returns."""
        return self._read(self.body, _Reader.program)

    def _read(self, written: str, how: Callable[["_Reader"], Any]) -> Any:
        try:
            reader = _Reader(written, self._names)
            found = how(reader)
            reader.expect_end()
        except RecursionError:
            raise ValueError("too many levels") from None
        return found


def _arguments(script: str, names: list[str]) -> tuple[dict[str, Any], int]:
    """What each name stands for, and where the body of the program ends."""
    end = len(script)
    for _ in range(_MOST_ENDS):
        end = script.rfind("}(", 0, end)
        if end < 0:
            break
        try:
            reader = _Reader(script[end + 1 :], {})
            values = reader.arguments()
            reader.expect(")")  # of « (function », which opens the program
        except (ValueError, RecursionError):
            continue
        if len(values) == len(names):
            return dict(zip(names, values, strict=True)), end
    raise ValueError("no arguments that match the names")


class _Reader:
    """Takes the tokens of a script one by one. Anything unexpected is a ``ValueError``."""

    def __init__(self, written: str, names: dict[str, Any]) -> None:
        self._tokens = _tokens(written)
        self._names = names
        self._next = next(self._tokens, None)

    def _take(self) -> tuple[str, str]:
        token = self._next
        if token is None:
            raise ValueError("cut short")
        self._next = next(self._tokens, None)
        return token

    def _skip(self, sign: str) -> bool:
        if self._next != ("sign", sign):
            return False
        self._take()
        return True

    def expect(self, sign: str) -> None:
        if not self._skip(sign):
            raise ValueError(f"no « {sign} » where one is due")

    def expect_end(self) -> None:
        self._skip(";")
        if self._next is not None:
            raise ValueError("something is left")

    def program(self) -> Any:
        """« a.city="Nantes";a.photos[0]=b;return {home:a} »"""
        while True:
            kind, word = self._take()
            if kind != "name":
                raise ValueError("not a program that builds data")
            if word == "return":
                return self.value()
            self._fill_in(self._names.get(word))
            self.expect(";")

    def _fill_in(self, held: Any) -> None:
        step = self._step()
        while not self._skip("="):
            held, step = _inside(held, step), self._step()
        found = self.value()
        named = isinstance(held, dict) and isinstance(step, str)
        ranked = isinstance(held, list) and type(step) is int and 0 <= step < len(held)
        if not named and not ranked:
            raise ValueError("nothing there to be filled in")
        held[step] = found

    def _step(self) -> Any:
        """« .city » or « [0] »"""
        if self._skip("."):
            return self._take()[1]
        self.expect("[")
        step = self.value()
        self.expect("]")
        return step

    def value(self) -> Any:
        kind, word = self._take()
        if kind == "text":
            return json.loads(word, strict=False)
        if kind == "number":
            return int(word) if word.lstrip("-").isdigit() else float(word)
        if kind == "name":
            return self._named(word)
        if word == "{":
            return dict(self._items("}", self._pair))
        if word == "[":
            return list(self._items("]", self.value))
        raise ValueError(f"« {word} » is not a value")

    def _named(self, word: str) -> Any:
        if word in self._names:
            return self._names[word]
        if word in _CONSTANTS:
            return _CONSTANTS[word]
        if word == "void":  # « void 0 »
            self.value()
            return None
        if word == "new":  # « new Date(1766600000000) »
            self._take()
            return next(iter(self.arguments()), None)
        if word == "Array":
            length = next(iter(self.arguments()), 0)
            if type(length) is int and 0 <= length <= _LONGEST_ARRAY:
                return [None] * length
        raise ValueError(f"unknown name: {word[:20]}")

    def arguments(self) -> list[Any]:
        self.expect("(")
        return list(self._items(")", self.value))

    def _pair(self) -> tuple[str, Any]:
        kind, word = self._take()
        if kind == "sign":
            raise ValueError("a key is missing")
        self.expect(":")
        return (json.loads(word, strict=False) if kind == "text" else word), self.value()

    def _items(self, end: str, read: Callable[[], Any]) -> Iterator[Any]:
        while not self._skip(end):
            yield read()
            if self._next != ("sign", end):
                self.expect(",")


def _tokens(written: str) -> Iterator[tuple[str, str]]:
    at = 0
    while found := _TOKEN.match(written, at):
        at = found.end()
        yield found.lastgroup, found[found.lastgroup]
    if rest := written[at:].strip():
        raise ValueError(f"not a value: {rest[:20]!r}")


def _inside(held: Any, step: Any) -> Any:
    try:
        return held[step] if isinstance(held, dict | list) else None
    except (LookupError, TypeError):
        return None
