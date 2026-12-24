"""Structured data that sites put in their pages for search engines."""

import json
import re
from collections.abc import Iterator
from contextlib import suppress
from html.parser import HTMLParser
from time import monotonic
from typing import Any

from bs4 import BeautifulSoup
from bs4.builder import ParserRejectedMarkup

from scout.core.errors import SiteChangedError

_JSON_LD = re.compile(r"\s*application/ld\+json\b", re.I)
_LONGEST_READING = 10  # seconds


def read_html(text: str) -> BeautifulSoup:
    """To be done once per page: it takes a tenth of a second.

    A page that takes a hundred times longer was written for that, or is badly broken:
    ``SiteChangedError``, as for one that makes no sense at all.
    """
    try:
        _Stopwatch().read(text)
        return BeautifulSoup(text, "html.parser")
    except (ParserRejectedMarkup, AssertionError, TimeoutError) as error:
        raise SiteChangedError(
            "Une page de ce site est illisible. Si ce message revient, mettez Scout à jour."
        ) from error


class _Stopwatch(HTMLParser):
    """Goes through a page as ``BeautifulSoup`` will, only to see that it gets to the end.

    Tags that never close (« <a x<a x<a x ») are looked at again from each of them: a few
    hundred kilobytes would keep Scout busy for hours, and nobody can stop a thread.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._end = monotonic() + _LONGEST_READING

    def read(self, text: str) -> None:
        self.feed(text)
        self.close()

    def updatepos(self, start: int, end: int) -> int:
        """Called at every step."""
        if monotonic() > self._end:
            raise TimeoutError("a page without an end")
        return super().updatepos(start, end)


def json_ld(soup: BeautifulSoup) -> list[dict[str, Any]]:
    """Every object of the « application/ld+json » blocks, in the order of the page.

    Lists and « @graph » are opened. What is nested deeper stays where it is. A block
    that isn't valid JSON is skipped, except when only its line breaks are at fault:
    many sites leave them raw inside the texts.
    """
    items: list[dict[str, Any]] = []
    for script in soup.find_all("script", type=_JSON_LD):
        with suppress(ValueError, RecursionError):
            items += _objects(_decoded(script.get_text()))
    return items


def of_type(items: list[dict[str, Any]], *types: str) -> dict[str, Any] | None:
    """The first object of one of these types. « @type » may be a list, in any case."""
    wanted = {name.lower() for name in types}
    for item in items:
        names = item.get("@type")
        for name in names if isinstance(names, list) else [names]:
            if isinstance(name, str) and name.lower() in wanted:
                return item
    return None


def dig(value: Any, *path: str | int) -> Any:
    """``dig(item, "offers", "price")``. None as soon as something is missing or of another kind."""
    for step in path:
        if not isinstance(value, dict if isinstance(step, str) else list):
            return None
        try:
            value = value[step]
        except LookupError:
            return None
    return value


def dig_list(value: Any, *path: str | int) -> list[Any]:
    """The list that is there. Empty when there is none."""
    found = dig(value, *path)
    return found if isinstance(found, list) else []


def embedded_json(soup: BeautifulSoup, selector: str, attribute: str | None = None) -> Any:
    """The JSON held by the first element that matches, in its text or in an attribute.

    None when there is no such element, or when it isn't JSON.
    """
    element = soup.select_one(selector)
    if element is None:
        return None
    text = element.get(attribute) if attribute else element.get_text()
    try:
        return _decoded(text) if isinstance(text, str) else None
    except (ValueError, RecursionError):
        return None


def _decoded(text: str) -> Any:
    """The JSON of this text. Many sites wrap it in a comment, or end it with a « ; »."""
    text = text.strip().removeprefix("<!--").removesuffix("-->").rstrip("/; \t\r\n")
    return json.loads(text, strict=False)  # which allows raw line breaks inside the texts


def _objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict) and "@graph" in value:
        value = value["@graph"]
    if isinstance(value, dict):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _objects(item)
