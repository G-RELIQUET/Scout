"""From what sites write to values Scout can compare."""

import math
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from html import unescape
from itertools import islice
from typing import Any
from unicodedata import category, normalize
from urllib.parse import urlsplit

from scout.core.listing import FACT_NAMES, Fact, Kind, Origin, fact_type

_SPACE = re.compile(r"[^\S\n]")  # of any width. A line break parts two numbers
_SQUARE_METRES = re.compile(r"m2(?![0-9])", re.I)  # its figure is not a number
_NUMBER = re.compile(
    r"(?P<minus>(?<!\w)-)?"
    r"(?P<whole>[1-9][0-9]{0,2}(?P<gap>[ .'])[0-9]{3}(?:(?P=gap)[0-9]{3})*(?![0-9])|[0-9]+)"
    r"(?:[.,](?P<rest>[0-9]+))?"
)

_HIDDEN = re.compile(r"<(script|style)\b.*?(?:</\1\s*>|\Z)|<!--.*?(?:-->|\Z)", re.I | re.S)
_LINE_BREAK = re.compile(r"</?br\b[^<>]*>", re.I)
_BLOCK = re.compile(
    r"</?(?:address|article|aside|blockquote|d[dlt]|details|div|fig(?:caption|ure)|footer|form"
    r"|h[1-6r]|header|li|main|nav|[ou]l|p|pre|section|summary|t(?:able|body|foot|head|r))\b[^<>]*>",
    re.I,
)
_CELL = re.compile(r"</?t[dh]\b[^<>]*>", re.I)
_TAG = re.compile(r"<(?:/|\?|!\[?)?[a-z][^<>]*>", re.I)  # « <![if » and « <?xml » come from Word
# After its name there is nothing, or « href=… ».
_SURE_TAG = re.compile(r"<(?:[/?!].*|[^\s<>/]+(?:\s*/?|\s.*[\w-]=\S.*))>", re.S)
_ENTITY = re.compile(r"&#?\w{1,32};")
_INVISIBLE = {"Cc", "Cf", "Co", "Cs"}  # controls, zero widths, private uses, halves of emoji
_ACCENT_APART = re.compile(r"[a-z][\u0300-\u036f]", re.I)

_PUBLIC_NAME = re.compile(r"(?:[\w-]{1,63}\.)+([^\W\d_]{2,63}|xn--[a-z0-9-]{1,59})", re.I)
# How the names end that a box or a company gives at home: « nas.local », « localhost ».
_AT_HOME = re.compile(r"arpa|corp|home|internal|intranet|lan|local\w*|private", re.I)

_FRENCH_DATE = re.compile(r"(\d\d)/(\d\d)/(\d{4})")
_OLDEST = datetime(1990, 1, 1, tzinfo=UTC)  # programs write « no date » as 1970, or as the year 1
_PARIS_AHEAD = timedelta(hours=2)  # its days begin that long before those of UTC, at most

_NUMBERS = {n for n in FACT_NAMES if fact_type(n) in (int | None, float | None)}
_POSSIBLE = {  # the lowest and the highest value that may be true. For the others, 0 or more
    "price": (1_000, 100_000_000),
    "condo_fees": (12, math.inf),
    "living_area": (5, 10_000),
    "land_area": (10, math.inf),
    "garden_area": (1, math.inf),
    "rooms": (1, 100),
    "floor": (-5, math.inf),
    "year_built": (1_000, 2_100),
}
_FRANCE = (  # south, north, west, east
    (41.3, 51.2, -5.2, 9.6),
    (15.8, 16.6, -61.9, -60.9),  # Guadeloupe
    (14.3, 15.0, -61.3, -60.7),  # Martinique
    (2.1, 5.8, -54.7, -51.6),  # Guyane
    (-21.5, -20.8, 55.1, 55.9),  # La Réunion
    (-13.1, -12.6, 45.0, 45.4),  # Mayotte
)


def number(text: Any) -> float | None:
    """« 1 250 000,50 € » is 1250000.5, « 92.5 m² » is 92.5. A number comes back as it is.

    Every space that people and sites use, « . » or « ' » between thousands. None when there is
    no number, or when there are several: « 3 à 5 ».

    « 1.250 » can be read both ways: before exactly three figures, a point parts thousands,
    as people write prices. A comma never does.
    """
    if isinstance(text, int | float):
        return text if not isinstance(text, bool) and abs(text) < math.inf else None
    if not isinstance(text, str):
        return None
    text = _SQUARE_METRES.sub("", _SPACE.sub(" ", text).replace("’", "'").replace("−", "-"))
    found = list(islice(_NUMBER.finditer(text), 2))
    if len(found) != 1:
        return None
    minus, whole, gap, rest = found[0].group("minus", "whole", "gap", "rest")
    value = float(f"{minus or ''}{whole.replace(gap or ' ', '')}.{rest or 0}")
    return value if abs(value) < math.inf else None


def plain(html: str | None) -> str:
    """The text of a piece of HTML, one line per paragraph, as a person would copy it.

    Also for a text without tags. Entities are read, twice when the site wrote them
    twice (« &amp;eacute; »), and what they put between brackets stays when it is no tag:
    « &lt;Maison de 120 m²&gt; ». Runs of spaces and of empty lines are reduced, invisible
    characters removed, and half an emoji too: SQLite would refuse it.
    """
    text = html if isinstance(html, str) else ""
    for remove in ("", _unless_it_speaks):
        text = _ENTITY.sub(lambda entity: unescape(entity[0]), _without_tags(text, remove))
    text = "".join(c for c in text if c.isspace() or category(c) not in _INVISIBLE)
    # Written apart from its letter, an accent makes another word of the same one.
    text = _ACCENT_APART.sub(lambda letter: normalize("NFC", letter[0]), text)
    lines = "\n".join(" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", lines).strip()


def moment(text: Any) -> datetime | None:
    """A date as sites write it: « 2026-04-21 », « 2026-09-16T00:00:00+00:00 », « 23/12/2026 ».

    Without a time or a zone: midnight UTC. None for the rest, and for a date in the future.
    """
    if not isinstance(text, str):
        return None
    try:
        found = datetime.fromisoformat(_FRENCH_DATE.sub(r"\3-\2-\1", text.strip()))
    except ValueError:
        return None
    now = datetime.now(UTC)
    if found.tzinfo is None:
        found, now = found.replace(tzinfo=UTC), now + _PARIS_AHEAD
    return found.astimezone(UTC) if _OLDEST <= found <= now else None


def web_addresses(values: Iterable[Any], limit: int = 40) -> tuple[str, ...]:
    """The ``https`` addresses among these values, each one once, for ``ListingDraft.photos``.

    Only those of a site: the browser of the user opens a photo by itself, and a page must not
    make it knock on the doors of their own network (« https://192.168.1.1/reboot »).
    """
    if isinstance(values, str) or not isinstance(values, Iterable):
        values = (values,)  # a site with a single photo gives it without a list, or None without
    texts = (value.strip() for value in values if isinstance(value, str))
    return tuple(islice(dict.fromkeys(filter(_is_on_a_site, texts)), limit))


def _is_on_a_site(address: str) -> bool:
    """« https://photos.agence.example/1.jpg », by its public name and nothing else."""
    if not address.startswith("https://"):
        return False
    try:
        there = urlsplit(address)
        if there.port not in (None, 443) or "@" in there.netloc:
            return False
    except ValueError:
        return False
    name = _PUBLIC_NAME.fullmatch((there.hostname or "").removesuffix("."))
    return name is not None and not _AT_HOME.fullmatch(name[1])


def facts(origin: Origin, **found: Any) -> tuple[Fact, ...]:
    """Facts from values as they were found, by name of ``Facts``. Not for what is read in a
    text: see ``Origin``.

    ``facts(Origin.FIELD, price="399 000 €", rooms="5", living_area=None)`` gives the
    price and the rooms. Numbers may be written as texts, and cents are rounded. Left
    out, because they say nothing or are a mistake of the site:

    - None, an empty text, a value of the wrong type;
    - 0 for ``price``, ``living_area``, ``land_area``, ``garden_area``, ``rooms``,
      ``condo_fees`` and ``year_built``. Everywhere else 0 has a meaning: no bedroom, the
      ground floor. Yet no bedroom among several rooms is a field that nobody filled in;
    - what can't be true: a negative number (except ``floor``, down to -5), a price
      under 1 000 € or over 100 million, an area under 5 m² or over 10 000 m² for
      ``living_area``, land under 10 m² and fees under 12 € a year, for some programs want a
      figure there and get a 1, more than 100 rooms, a year outside 1000 to 2100, a postcode
      that isn't five digits, an energy class outside A to G, coordinates at 0, 0, one
      without the other, or outside France and its overseas departments;
    - the floor of a house: « 1 » says that it has an upstairs, not where it is.

    A name that isn't a fact is a mistake of the reader: ``ValueError``.
    """
    if origin in (Origin.TEXT, Origin.WORDS):
        raise ValueError("a fact read in a text needs its quote")
    if unknown := found.keys() - FACT_NAMES:
        raise ValueError(f"unknown facts: {sorted(unknown)}")
    kept: dict[str, Fact] = {}
    for name, value in found.items():
        try:
            fact = Fact(name, _as_value(name, value), origin)
        except (ValueError, OverflowError):
            continue
        if _may_be_true(name, fact.value):
            kept[name] = fact
    several = "rooms" in kept and kept["rooms"].value > 1
    if several and "bedrooms" in kept and kept["bedrooms"].value == 0:
        del kept["bedrooms"]
    if not _in_france(kept.get("latitude"), kept.get("longitude")):
        kept.pop("latitude", None)
        kept.pop("longitude", None)
    if "kind" in kept and kept["kind"].value is Kind.HOUSE:
        kept.pop("floor", None)
        kept.pop("top_floor", None)
    return tuple(kept.values())


def _without_tags(html: str, remove: str | Callable[[re.Match[str]], str]) -> str:
    html = _HIDDEN.sub("", html)
    if _LINE_BREAK.search(html) or _BLOCK.search(html):
        # The line breaks of the code mean nothing then: those of the page are its tags.
        html = re.sub(r"[ \t\r\n\f]+", " ", html)
        html = _BLOCK.sub("\f", _LINE_BREAK.sub("\n", html))
        html = re.sub(r"\n?[ \f]*\f[ \f]*", "\n", html)
    return _TAG.sub(remove, _CELL.sub(" ", html))


def _unless_it_speaks(tag: re.Match[str]) -> str:
    return "" if _SURE_TAG.fullmatch(tag[0]) else tag[0]


def _as_value(name: str, found: Any) -> Any:
    """What a text means for this fact. Anything else is left for ``Fact`` to judge."""
    if isinstance(found, str):
        if name in ("latitude", "longitude"):  # « 47.218 » is not 47 thousand
            return float(found.replace(",", "."))
        if name in _NUMBERS:
            found = number(found)
        elif name in ("energy_class", "ghg_class"):
            return found.strip().upper()
        else:
            return found.strip() or None
    if name in ("price", "condo_fees") and isinstance(found, float):
        return round(found)
    return found


def _may_be_true(name: str, value: Any) -> bool:
    if name == "postcode":
        return re.fullmatch(r"[0-9]{5}", value) is not None
    if name in ("latitude", "longitude") or not isinstance(value, int | float):
        return True
    lowest, highest = _POSSIBLE.get(name, (0, math.inf))
    return lowest <= value <= highest


def _in_france(latitude: Fact | None, longitude: Fact | None) -> bool:
    if latitude is None or longitude is None:
        return False
    return any(
        south <= latitude.value <= north and west <= longitude.value <= east
        for south, north, west, east in _FRANCE
    )
