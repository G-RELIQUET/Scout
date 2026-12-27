"""An alert, cut into the listings that it shows."""

import math
import re
from base64 import urlsafe_b64decode
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from functools import lru_cache
from html import unescape
from itertools import accumulate, groupby, islice, pairwise, takewhile
from typing import NamedTuple
from urllib.parse import parse_qsl, unquote, urlsplit

from bs4 import NavigableString, Tag

from scout.core.addresses import page_address
from scout.core.errors import SiteChangedError
from scout.core.geo import load_towns, name_key
from scout.core.listing import SaleForm
from scout.core.mailbox import Card
from scout.core.mentions import mention, prices_in
from scout.core.portals import ALERTING, Portal, is_under
from scout.core.privacy import drawn
from scout.search.mail.base import Message
from scout.search.mail.rules import (
    GONE,
    NO_LONGER,
    Said,
    is_a_label,
    next_to,
    pairs,
    said,
    says_more,
    simplified,
    together,
)
from scout.search.sources.structured import read_html
from scout.search.sources.text import web_addresses

MOST = 60
"""Listings in one alert. The rest is not looked at: no big site sends so many at once."""

_LONGEST = 500_000  # letters of a message. Sixty listings take a third of it
_TAGS = 40_000  # the same: beyond, a message was made to be slow
_LINES = 2_000  # with the photos
_TOO_LONG = "Cette alerte est trop longue pour être lue."
_LINE = 1_000  # letters of a line that say something of a home
_CARD = 30  # lines and photos that say something of the same home
_LINKS = 1_000  # those of a message, looked at for the listings that were missed


def cards_of(message: Message, portal: Portal) -> tuple[Card, ...]:
    """Each listing that this message shows, in its order, once.

    Where one ends and the next begins is told by the shape of the message: a card is the largest
    part of it that holds a single price. Nothing here depends on the names that one site gives
    to its boxes.

    - ``text``: what a reader sees, one line for each line on the screen. Not what is hidden,
      nor a price that is struck out. Not what surrounds the listings either: greetings, menus,
      the address of the site and the way to stop the alert.
    - ``url``: the address of the listing when a link says it, be it written inside a link that
      counts the clicks. Else the link itself, as long as it leads to ``portal`` or under it.
      None for any other. No link is ever followed.
    - ``photos``: ``https`` addresses of sites (``web_addresses``), never the invisible picture
      that tells the sender that the message was opened, nor a logo.
    - An alert whose listings can't be told apart: a single card, with all its text, that says
      so (``alone``). Claude will say how many it holds.
    - What a card says is that of its listing, with the line above that says that it is gone:
      « Cette annonce n'est plus disponible ». Not a sentence that the site writes in each.
    - No listing in it, as in a welcome or a confirmation: ().
    - A message made to be slow is given up after a few seconds at most. This one, or one too
      broken to be read, raises whatever error comes: () would say that nothing was missed.
    """
    for bits in _ways_to_read(message):
        if cards := _cards(bits, portal):
            return cards
    return ()


_LINK = re.compile(
    r"""\bhref\s{0,9}=\s{0,9}["']?([^"'\s>]{1,4000})|(https?://[^\s<>"']{1,4000})""", re.I
)
_AFTER_IT = ".,;:!?)]"  # signs that follow an address in a text, and are no part of it


def lost_in(message: Message, portal: Portal, cards: Sequence[Card]) -> int:
    """How many listings this message leads to, that none of its cards is about.

    No shape is foreseen for good, and a home that is left out must not be so in silence. Only
    for the sites whose addresses are described: any number would pass for a listing elsewhere.
    """
    if portal not in ALERTING:
        return 0
    written = _LINK.finditer(f"{message.html}\n{message.text}")
    found = dict.fromkeys((one[1] or one[2]).rstrip(_AFTER_IT) for one in written)
    named = (_named(unescape(link), portal) for link in islice(found, _LINKS))
    known = {portal.number(card.url) for card in cards if card.url}
    return len({one[0] for one in named if one} - known)


class _Turn(NamedTuple):
    """Where a line comes under another link."""

    at: int  # among its words
    depth: float  # as that of a ``_Bit``
    link: str


class _Bit(NamedTuple):
    """A line of the screen, or a photo."""

    depth: float  # of the closest part of the message that also holds the bit before
    text: str = ""
    photo: str = ""
    links: tuple[str, ...] = ()
    told: Said | None = None  # what the line says of a home


def _ways_to_read(message: Message) -> Iterator[list[_Bit]]:
    """The message as it is on the screen, then with what only Outlook hides, then its text. What
    kept the first from being read is said last, when the text shows no listing either."""
    error = None
    try:
        yield _on_the_screen(message.html)
        if "mso-hide" in message.html:
            yield _on_the_screen(message.html, all_of_it=True)
    except SiteChangedError as this:
        error = this
    yield _written(message.text)
    if error is not None:
        raise error


def _line(depth: float, text: str, links: Sequence[str]) -> _Bit:
    return _Bit(depth, text, "", tuple(links), said(text[:_LINE], load_towns()))


# ---- What is on the screen ----

_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)  # with what only Outlook reads
_CUT_SHORT = re.compile(r"<[^<>]*\Z")
_NO_TAG = re.compile(  # « < 300 000 € », and tags that never close: they would be read for hours
    r"""<(?![a-z/!?](?:[^<>]*+>|(?:[^<>"']++|"[^"]*+"|'[^']*+')*+>))""", re.I
)
_NEVER_SEEN = {"title", "select", "textarea"}  # nor a style: its strings are of another type
_BOX = (
    "address article aside blockquote center dd div dt figcaption figure footer form h1 h2 h3 h4 h5"
    " h6 header li main nav p pre section table td th tr"
)
_BOXES = set(_BOX.split())
_TAG = re.compile(r"<(/?)([a-z][^\s<>/]*+)[^<>]*+>", re.I)
_EMPTY = {"img", "br", "hr", "meta", "link", "input", "wbr", "col", "area", "base", "source"}
_ENDS = {name: {"p"} for name in _BOXES} | {  # what a tag puts an end to when it begins
    "tr": {"tr", "td", "th", "p"},
    "td": {"td", "th", "p"},
    "th": {"td", "th", "p"},
    "li": {"li", "p"},
}
_NAMES = re.compile(r"(?:^|,|/)\s*\w*[.#]([\w-]+)\s*(?=,|$)")  # « td.mobile, #top »
_NAMES_OF_A_TAG = 20  # at most. Each may stand for a thousand letters
_STRUCK = {"s", "strike", "del"}
_ICON = "\x1f"  # around the words that stand for one
_APART = {"a", "span", "font"}  # « <span>5</span><span>pièces</span> »
_ROOM = re.compile("padding|margin")
_ZERO = re.compile(r"0(?:\.0+)?[a-z%]*")
_SIZE = re.compile(r"(?:[a-z]+ )*(?P<size>[0-9.]+[a-z]*)", re.I)
_TINY = re.compile(r"0[a-z]*|0?\.[0-9]+p[xt]|1p[xt]", re.I)
_BEHIND = re.compile(r"url\(['\" ]*(https?://[^'\")\s]+)", re.I)
_SMALL = 50  # pixels: an icon, a logo, or the picture that tells that the message was opened
_THUMBNAIL = 60  # pixels wide: « 64 × 48 » is a small photo, by its shape
_FLAT = 4  # times wider than it is high: a banner
_NOT_A_PHOTO = re.compile(  # by the end of its address, or by the words that stand for it
    r"logo|icone?s?\b|\bico[_-]|picto|pixel|spacer|separat|badge|avatar|banner|banni|bandeau|bouton"
    r"|button|social|facebook|twitter|instagram|linkedin|youtube|header|entete|footer|placeholder"
    r"|\bopen\b|\bmap|\b(?:hero|carte|plan[ _-]du)(?![a-z])"
    r"|(?<![a-z])(?:no|pas|sans|aucune?|without)(?![a-z]).{0,12}(?:photo|image|visuel)"
    r"|app[ _-]?store|google[ _-]?play|\.(?:svg|gif)\b|\bbeacon|\btrack|estimation|\bpub\b|publicit"
    r"|promo|sponsor"
)
_SPACE = re.compile(r"pixel|spacer|separat|blank|transparent|\blig?ne\b|\.gif\b")
_LOGOS = re.compile(  # and the maps, by the folder that they are in
    r"/(?:[\w-]{0,20}(?:logo|icon|picto|sprite)s?|cartes?|maps?|staticmap)\b", re.I
)


def _on_the_screen(html: str, all_of_it: bool = False) -> list[_Bit]:
    html = _COMMENT.sub("", html)
    if len(html) > _LONGEST or html.count("<") > _TAGS:
        raise SiteChangedError(_TOO_LONG)
    html = _NO_TAG.sub("&lt;", _CUT_SHORT.sub("", html))
    if "<" not in html:
        return []
    soup = read_html(_closed(html))
    screen = _Screen(_styles(" ".join(style.get_text() for style in soup("style"))), all_of_it)
    screen.read(soup, 0)
    screen.end_line()
    return screen.bits


def _closed(html: str) -> str:
    """With the end of each cell, row, item and paragraph. Old messages leave it out, and each
    would then hold all those that follow."""
    kept, opened, end = [], [], 0
    for tag in _TAG.finditer(html):
        name = tag[2].lower()
        if tag[1]:
            if name in opened[-20:]:
                while opened.pop() != name:
                    pass
            continue
        while opened and opened[-1] in _ENDS.get(name, ()):
            kept += [html[end : tag.start()], f"</{opened.pop()}>"]
            end = tag.start()
        if name not in _EMPTY:
            opened.append(name)
    return "".join([*kept, html[end:]])


def _styles(css: str) -> dict[str, str]:
    """What the names of a message stand for: « .mobile { display: none } ». Not what is only for
    small screens, inside « @media »."""
    styles: dict[str, str] = defaultdict(str)
    opened: list[str] = []
    pieces = re.split(r"([{}])", css[:50_000])
    for words, brace in zip(pieces[::2], pieces[1::2], strict=False):
        if brace == "{":
            opened.append(words)
        elif opened and (names := opened.pop()) and not opened:
            for name in _NAMES.findall(names):
                styles[name] = f"{styles[name]};{words}"[:1_000]
    return styles


class _Screen:
    """Goes through a message as the eye does, and keeps its lines and its photos in order."""

    def __init__(self, styles: dict[str, str], all_of_it: bool) -> None:
        self.bits: list[_Bit] = []
        self._styles = styles
        self._all_of_it = all_of_it
        self._words: list[str] = []  # of the line under way
        self._is_empty = True  # as long as nothing is written on it
        self._is_after_a_photo = False  # on the same line
        self._turns: list[_Turn] = []  # the links around them
        self._gap = 0.0  # ``depth`` of that line
        self._low = 0.0  # the least depth since the last word
        self._apart = False
        self._logos = 0  # and the like: pictures left out, that take some room
        self._cells: list[list[_Bit]] = []  # of the row under way
        self._rows: list[list[list[_Bit]]] = []  # of the table under way

    def read(
        self, tag: Tag, depth: int, link: str = "", tiny: bool = False, typed: bool = False
    ) -> None:
        """One call for each tag inside another, and no more: Python allows a thousand.
        ``typed``: its words are shown as they were typed, line after line."""
        name, style = tag.name, self._style(tag)
        if name in _NEVER_SEEN or self._is_hidden(tag, style):
            return
        if _is_struck(tag, style):  # an old price takes some room: its line is no empty one
            self._begin_line()
            self._logos += 1
            return
        if name in ("img", "br", "hr"):
            self._read_alone(tag, depth - 1, link, style)
            return
        self._low = min(self._low, depth - 1)
        is_block = name in _BOXES or style.get("display") == "block"
        is_framed = any(_ROOM.match(point) and re.search("[1-9]", style[point]) for point in style)
        self._part(is_block, is_framed, name)
        if name == "a":
            link = str(tag.get("href", "")).strip()
        if size := _SIZE.match(style.get("font-size") or style.get("font", "")):
            tiny = _TINY.fullmatch(size["size"]) is not None
        typed = typed or name == "pre" or style.get("white-space", "").startswith("pre")
        if behind := _behind(tag, style):
            self._picture(behind, depth, link, tag, style)
        first, logos, around = len(self.bits), self._logos, (self._cells, self._rows)
        if name == "table":
            self._rows = []
        elif name == "tr":
            self._cells = []
        for child in tag.children:
            if isinstance(child, Tag):
                self.read(child, depth + 1, link, tiny, typed)
            elif type(child) is NavigableString and not tiny:
                for at, words in enumerate(child.split("\n") if typed else [child]):
                    if at:
                        self._break(depth)
                    self._write(words, depth, link)
        self._part(is_block, is_framed, name)
        if name == "a" and link and self._is_empty and len(self.bits) == first:
            self._keep(_Bit(self._low, links=(link,)))  # it is laid over a whole card
            self._low = depth
        if is_block and len(self.bits) == first and self._logos == logos:
            self._blank(depth - 1)
        self._low = min(self._low, depth - 1)
        self._lay_out(name, first, *around)

    def end_line(self) -> None:
        text = _with_icons("".join(self._words))
        if any(sign.isalnum() or sign == "€" for sign in text):
            links = dict.fromkeys(turn.link for turn in self._turns)
            for line in self._one_by_one(text) or [(self._gap, text, tuple(links))]:
                self._keep(_line(*line))
        elif not self._is_empty:  # « · », or a logo
            self._low = min(self._low, self._gap)
        self._words, self._turns, self._is_empty = [], [], True
        self._is_after_a_photo = False

    def _one_by_one(self, text: str) -> list[tuple[float, str, tuple[str, ...]]]:
        """The lines that this one is made of when it shows homes one after the other, each with
        its price and its own link: some short messages have no line at all. Else, none."""
        if len(self._turns) < 2:
            return []
        edges = [0, *(turn.at for turn in self._turns[1:]), len(self._words)]
        pieces = [_with_icons("".join(self._words[one:other])) for one, other in pairwise(edges)]
        if sum(bool(prices_in(piece)) for piece in pieces) < 2:
            return []
        gaps = [self._gap, *(turn.depth for turn in self._turns[1:])]
        return [
            (gap, piece, (turn.link,))
            for gap, piece, turn in zip(gaps, pieces, self._turns, strict=True)
        ]

    def _keep(self, bit: _Bit) -> None:
        if len(self.bits) > _LINES:
            raise SiteChangedError(_TOO_LONG)
        self.bits.append(bit)

    def _begin_line(self) -> None:
        if self._is_empty:
            self._gap, self._is_empty = self._low, False

    def _part(self, is_block: bool, is_framed: bool, name: str) -> None:
        """What a tag parts when it opens, and when it closes."""
        if is_block:
            self.end_line()
        elif is_framed:  # « Balcon », « Cave »: each in a small frame
            self._words.append(_ICON * 2)
        elif name in _APART:
            self._apart = True

    def _read_alone(self, tag: Tag, depth: int, link: str, style: dict[str, str]) -> None:
        if tag.name == "img":
            self._picture(str(tag.get("src", "")), depth, link, tag, style)
            return
        if tag.name == "hr":
            self.end_line()
            self._blank(depth, 0.8)
        else:
            self._break(depth)

    def _break(self, depth: float) -> None:
        """Where a line ends. The second time in a row, it is an empty one."""
        is_blank = self._is_empty and not self._is_after_a_photo
        self.end_line()
        if is_blank:
            self._blank(depth)

    def _write(self, text: str, depth: int, link: str) -> None:
        if text.strip():
            if link and not (self._turns and self._turns[-1].link == link):
                self._turns.append(_Turn(len(self._words), self._low, link))
            self._begin_line()
            if self._apart and self._words and self._words[-1][-1:].isalnum() and text[0].isalnum():
                self._words.append(" ")
            self._low = depth
        self._words.append(text)
        self._apart = False

    def _blank(self, depth: float, by: float = 0.2) -> None:
        """An empty line parts what it stands between a little more than their boxes do."""
        if self._low > depth - 1:
            self._low = max(min(self._low, depth) - by, depth - 0.8)

    def _picture(
        self, address: str, depth: int, link: str, tag: Tag, style: dict[str, str]
    ) -> None:
        wide, high = (_side(tag, style, side) for side in ("width", "height"))
        is_small = any(side is not None and side <= _SMALL for side in (wide, high))
        if wide and high and _THUMBNAIL <= wide <= 1.8 * high:
            is_small = False
        is_flat = bool(wide and high and wide >= _FLAT * high)
        words = str(tag.get("alt", ""))
        is_none = _NOT_A_PHOTO.search(f"{_file(address)} {words}".lower())
        if is_small or is_flat or is_none or _LOGOS.search(address) or not address:
            self._words.append(f"{_ICON}{words}{_ICON}")
            is_thin = any(side is not None and side < 3 for side in (wide, high))
            if address and not is_thin and not _SPACE.search(_file(address)):
                self._begin_line()
                self._logos += 1
            return
        self.end_line()
        self._keep(_Bit(self._low, photo=address, links=(link,) if link else ()))
        self._low, self._is_after_a_photo = depth, True

    def _lay_out(
        self, name: str, first: int, cells: list[list[_Bit]], rows: list[list[list[_Bit]]]
    ) -> None:
        """What is known of a cell, a row or a table once it is over."""
        shown = self.bits[first:]
        if name in ("td", "th"):
            self._cells.append(shown)
        elif name == "tr":
            self._rows.append(self._cells)
            self._cells = cells
        elif name == "table":
            grid, self._rows = self._rows, rows
            if sum(len(cell) for row in grid for cell in row) == len(shown):
                self.bits[first:] = _in_reading_order(_squared(grid))

    def _style(self, tag: Tag) -> dict[str, str]:
        """The last word on each point: that of the tag itself comes after that of its names."""
        names = (*tag.get_attribute_list("class")[:_NAMES_OF_A_TAG], tag.get("id"))
        written = [*(self._styles.get(name, "") for name in names), str(tag.get("style", ""))]
        points = (one.partition(":") for one in ";".join(written)[:4_000].split(";", 200))
        return {
            name.strip().lower(): (value if "(" in value else value.lower())
            .replace("!important", "")
            .strip()
            for name, _, value in points
        }

    def _is_hidden(self, tag: Tag, style: dict[str, str]) -> bool:
        flat = ["opacity", "max-height", *(["height"] if style.get("overflow") == "hidden" else ())]
        return (
            tag.has_attr("hidden")
            or style.get("display") == "none"
            or style.get("visibility") == "hidden"
            or any(_ZERO.fullmatch(style.get(one, "")) for one in flat)
            # A button has two shapes, one of them for Outlook alone. Both say the same.
            or (style.get("mso-hide") == "all" and not self._all_of_it and tag.name not in _APART)
        )


def _is_struck(tag: Tag, style: dict[str, str]) -> bool:
    lines = f"{style.get('text-decoration')} {style.get('text-decoration-line')}"
    return tag.name in _STRUCK or "line-through" in lines


def _side(tag: Tag, style: dict[str, str], side: str) -> int | None:
    for written in (style.get(side, ""), str(tag.get(side, ""))):
        if found := re.fullmatch(r"([0-9]{1,5})(?:\.[0-9]+)?(?:px)?", written):  # not « 100% »
            return int(found[1])
    return None


def _behind(tag: Tag, style: dict[str, str]) -> str:
    """The picture that a cell has for its background."""
    if address := tag.get("background"):
        return str(address)
    found = _BEHIND.search(style.get("background-image") or style.get("background") or "")
    return found[1] if found else ""


def _with_icons(words: str) -> str:
    """A line where a door stands for « pièces » and a bed for « chambres »: « pièces | 5 |
    chambres | 3 ». Any other icon only parts what it stands between."""
    said = [
        (text, bool(at % 2))
        for at, one in enumerate(words.split(_ICON))
        if (text := " ".join(drawn(one).split()))
    ]
    joined = pairs([text for text, _ in said])
    return " | ".join(
        next_to(text, said[at + 1][0]) if at in joined else text
        for at, (text, is_icon) in enumerate(said)
        if at in joined or not (is_icon or at - 1 in joined)
    )


def _file(address: str) -> str:
    """« 1.jpg »: the end of an address, without what is asked of it."""
    return address.split("?")[0].rstrip("/").rpartition("/")[2]


def _squared(rows: list[list[list[_Bit]]]) -> list[list[list[_Bit]]]:
    """Without the cells that only part the others. An empty one stays when its column says
    something in the rows around: one of three homes side by side may have no price."""
    squared: list[list[list[_Bit]]] = []
    for _, alike in groupby(rows, len):
        run = list(alike)
        used = [any(column) for column in zip(*run, strict=True)]
        if any(used):
            squared += [
                [cell for cell, is_used in zip(row, used, strict=True) if is_used] for row in run
            ]
    return squared


def _in_reading_order(rows: list[list[list[_Bit]]]) -> list[_Bit]:
    """A table, one listing after the other. Some have a row for the photos of three homes, then
    one for their titles, then one for their prices: those are read by columns."""
    bits: list[_Bit] = []
    for _, alike in groupby(rows, len):
        run = list(alike)
        full = [row for row in run if any(row)]
        if tiers := _tiers(full, run):
            bits += [bit for tier in tiers for bit in _by_columns(tier)]
        else:
            bits += [bit for row in _with_their_names(full) for bit in _in_a_row(row)]
    return bits


def _tiers(
    full: list[list[list[_Bit]]], rows: list[list[list[_Bit]]]
) -> list[list[list[list[_Bit]]]]:
    """The rows that show the same homes, a line of each at a time: « Maison | Studio », then
    « 279 500 € | Vendu ». Those of the next homes say the same things in the same order, once the
    empty rows are left out, or with them. When nothing comes again, they are all together. None
    when each row is a home."""
    if not any(map(_is_of_several, full)) or any(map(_is_a_home, full)):
        return []
    for kept in (full, rows):
        said, count = [_roles_of(row) for row in kept], len(kept)
        for height in range(1, count):
            if count % height == 0 and sum(map(_likeness, said, said[height:])) > 0:
                tiers = [kept[top : top + height] for top in range(0, count, height)]
                return [tier for tier in tiers if any(map(any, tier))]
    return [full]


def _is_of_several(row: list[list[_Bit]]) -> bool:
    """« Maison | Studio », « 279 500 € | 82 000 € », « Nantes 44300 | Angers 49000 »."""
    cells = [
        {name: said for bit in cell for name, said in (bit.told or {}).items()} for cell in row
    ]
    kinds, prices = (sum(bool(one.keys() & names) for one in cells) for names in ({"kind"}, _MONEY))
    towns = {frozenset(one["town"]) for one in cells if "town" in one}
    return max(kinds, prices, len(towns)) > 1


def _is_a_home(row: list[list[_Bit]]) -> bool:
    """« Maison | 299 000 € | 279 500 € »: its price is not in the cell that says what it is."""
    cells = [{"home", "price"} & _roles_of([cell]) for cell in row]
    return {"home"} in cells and {"price"} in cells


def _roles_of(row: list[list[_Bit]]) -> set[str]:
    told = {name for cell in row for bit in cell for name in bit.told or ()}
    return {role for role, names in _ROLES.items() if names & told}


def _likeness(one: set[str], two: set[str]) -> float:
    """Of two rows, by their roles. « Vendu » has none: it may stand for a price."""
    if one and two:
        return 1 if one & two else -math.inf
    return 0 if one == two else -1


def _with_their_names(rows: list[list[list[_Bit]]]) -> list[list[list[_Bit]]]:
    """« 5 | 3 » above « pièces | chambres » is one row, « Étage » above « 4e » too."""
    kept: list[list[list[_Bit]]] = []
    for row in rows:
        above = kept[-1] if kept else []
        are_short = len(above) == len(row) > 1 and all(
            len(cell) == 1 and cell[0].text for cell in (*above, *row)
        )
        labels = {
            sum(is_a_label(cell[0].text) for cell in one) for one in (above, row) if are_short
        }
        if labels == {0, len(row)}:
            kept[-1] = [[_joined(one[0], two[0])] for one, two in zip(above, row, strict=True)]
        else:
            kept.append(row)
    return kept


def _joined(one: _Bit, two: _Bit) -> _Bit:
    return _line(one.depth, next_to(one.text, two.text), one.links + two.links)


def _is_priced(cell: list[_Bit]) -> bool:
    return any(bit.told and bit.told.keys() & _MONEY for bit in cell)


def _by_columns(rows: list[list[list[_Bit]]]) -> Iterator[_Bit]:
    """Deeper from one row to the next than from one column to the next."""
    above, *others = (next(cell[0].depth for cell in row if cell) for row in rows if any(row))
    # Nothing yet between the table and what is above it.
    depth, between = min(others, default=above), 0.0
    for column in zip(*rows, strict=True):
        for at, (first, *rest) in enumerate(filter(None, column)):
            between = 0.6 if at else between
            yield from (first._replace(depth=depth + between if between else above), *rest)
            between = 0.3


def _in_a_row(row: list[list[_Bit]]) -> list[_Bit]:
    """« Terrain | 450 m² »: cells of one line each are one line."""
    bits = [bit for cell in row for bit in cell]
    is_a_line = len(bits) == sum(map(bool, row)) and all(bit.text for bit in bits)
    if len(bits) == 1 or not is_a_line or sum(map(_is_priced, row)) > 1:
        return bits
    links = dict.fromkeys(link for bit in bits for link in bit.links)
    return [_line(bits[0].depth, " | ".join(together([bit.text for bit in bits])), tuple(links))]


# ---- What is written ----

_ADDRESS = re.compile(  # with what is around it in « Voir l'annonce (https://…) »
    r"[(\[<]? ?(https?://[^\s<>|\"'\\]{1,4000}) ?[)\]>]?", re.I
)
_NUMBERED = re.compile(r"\[[0-9]{1,3}\]")
_AT_THE_END = re.compile(r"^[ \t]*\[([0-9]{1,3})\]:?[ \t]*(https?://\S+)[ \t]*$", re.I | re.M)
_EDGES = " \t-–—|:·•*<>=_~"


def _written(text: str) -> list[_Bit]:
    """The lines of a message, without their addresses: those are links. « Voir l'annonce [3] »
    has its own at the end: « [3] https://… »."""
    if len(text) > _LONGEST or len(text.splitlines()) > 2 * _LINES:
        raise SiteChangedError(_TOO_LONG)
    text = drawn(text)
    named = {f"[{number}]": f" {address} " for number, address in _AT_THE_END.findall(text)}
    text = _AT_THE_END.sub("", text)
    # « [1] » a hundred thousand times, for an address of a thousand letters: twenty billion.
    if len(text) + sum(len(named.get(one, "")) for one in _NUMBERED.findall(text)) > _LONGEST:
        raise SiteChangedError(_TOO_LONG)
    text = _NUMBERED.sub(lambda one: named.get(one[0], one[0]), text)
    bits: list[_Bit] = []
    depth = 2.0
    for line in _whole_lines(text):
        links = tuple(found.rstrip(_AFTER_IT) for found in _ADDRESS.findall(line))
        words = " ".join(_ADDRESS.sub(" ", line).split()).strip(_EDGES)
        if words or links:
            bits.append(_line(depth, words, links))
            depth = 2.0
        else:
            is_a_rule = len(line.strip()) > 2
            depth = max(depth - (0.8 if is_a_rule else 0.2), 1.2)
    return bits


_OPEN = re.compile(r"(?:,|\b(?:de|et|à|avec|sur|du|des|les?|la|une?|en|pour|par|dont|environ))$")


def _whole_lines(text: str) -> list[str]:
    """With one line for a sentence that was cut at each seventieth letter or so."""
    lines: list[str] = []
    for line in text.splitlines():
        above = lines[-1].rstrip() if lines else ""
        if 60 <= len(above) < _LINE and "://" not in f"{above}{line}":
            goes_on = line[:1].islower() and above[-1] not in ".:;!?"
            if goes_on or _OPEN.search(above):
                lines[-1] = f"{above} {line}"
                continue
        lines.append(line)
    return lines


# ---- One listing after the other ----

_MONEY = {"price", "from", "asked", "down", "rent"}
_AREA = {"area", "living_area", "land_area"}
_KIND = {"kind", "plot", "other", "perhaps"}
_SIZE_OF_IT = _AREA | {"rooms", "bedrooms"}
_HOME = _KIND | _SIZE_OF_IT | {"description"}
_PLACE = {"town", "postcode", "insee"}
_ROLES = {
    "photo": {"photo"},
    "home": _HOME,
    "price": _MONEY,
    "town": {"town"},
    "number": {"number", "link"},
}
# « T2 dès 214 000 €, T3 dès 289 000 € » is one listing: it may say « from » twice.
_NEVER_TWO = _MONEY - {"from"} | _PLACE | {"in words", "number"}
_SELDOM_TWO = {"kind", "rooms", "bedrooms", "link"} | _AREA
_TELLING = _HOME | _MONEY | _PLACE
_ESSENTIAL = {"price", "rooms"} | _AREA
_ABOUT_THE_SEARCH = re.compile(  # as it is written: « un secteur recherché » is not a search
    r"\b(?:votre|vos|mon|mes|ma|cette|ces|une?|l['’]|d['’]) ?(?:\w{1,20} )?(?:recherches?|alertes?"
    r"|crit[eè]res?)\b|\bvous (?:re)?cherchez\b(?!.*(?:\?|[.!…]$))|^.{0,30}\bpar exemple\b",
    re.I,
)
_AROUND = re.compile(
    r"^(?:bonjour|bonsoir|hello|salut|chere?|merci|cordialement|a (?:tres )?bientot|l'equipe"
    r"|bienvenue)\b|^besoin d.{1,60}\?"
    r"|^[«\"“].{0,60}\b(?:notre|nous|on|je|mon|ma|mes|j'ai)\b"  # what a client says
    r"|\ben moyenne\b|\bprix (?:moyens?|medians?|du m² (?:a|au|en|dans))\b"
    r"|\b(?:votre|vos|notre|nos|mon|mes|ce|cette|ces) (?:[a-z]+ )?(?:selections?|comptes?|profil"
    r"|preferences"
    r"|favoris|inscription|demande)\b"
    r"|\b(?:nouveaux|nouvelles|autres|dernier[es]{1,2}|[0-9]{1,3}|tous les|toutes les|nos|vos)"
    r" (?:nouve[a-z]{2,5} )?(?:annonces?|biens?|offres?|resultats?|nouveautes?|fiches?"
    r"|(?<![0-9] )logements)\b"
    r"|desabonn|desinscri|\bne (?:plus|pas) (?:recevoir|suivre|repondre)|vous recevez"
    r"|\bce message|\bcet e-?mail"
    r"|\b(?:gerer|modifier|supprimer|desactiver|suspendre|arreter)\b"
    r"|©|copyright|tous droits|mentions legales|conditions generales|confidentialite"
    r"|donnees personnelles|cookies|^(?:suivez|retrouvez|contactez)[ -]nous|facebook|instagram"
    r"|twitter|linkedin|youtube|pinterest|tiktok|\bapplication\b|app store|google play|newsletter"
    r"|\b(?:credits?|prets?(?! a )|taux|taeg|courtiers?|emprunt[a-z]*|financ[a-z]+|mensualites?"
    r"|assurances?|estim(?:er|ez|ation)|demenag[a-z]*|simul[a-z]+|devis|conseils?"
    r"|(?:lou|vend|confi|compar|calcul|telecharg|parrain)ez)\b"
    r"|\b(?:sas|sarl|rcs|siret|siege social|cedex)\b"
)
_MOST_PAIRS = 1_000  # of things to compare. No home says so many of the same kind
_ARTICLE_LINES = 6  # at most, with its picture
_ARTICLE = re.compile(  # and not « lire la suite » of a listing
    r"\blire (?:l'|l[ae]s? |notre |nos )(?!annonces?|suite|fiche|descripti|details?)"
    r"|\bminutes? de lecture\b"
)
_YOURS = re.compile(
    r"\b(?:votre|vos|mon|mes) (?:[a-z]+ )?(?:projets?|maison|appartement|logement|biens?)\b"
)
_OTHERS = re.compile(  # « Votre favori est vendu, en voici d'autres »: not the one that is gone
    r"\b(?:autres?|similaires?|voici|decouvrez|ces|ce(?:ux|lles)[ -]ci)\b"
)
_STREET = re.compile(
    r"\b[0-9]{1,4}(?: ?(?:bis|ter))?,? (?:rue|avenue|av|boulevard|bd|place|quai|allee|chemin"
    r"|impasse|cours|square|route|passage|esplanade|faubourg)\b"
)


class _Part(NamedTuple):
    """A bit that says something of a home."""

    at: int  # where it stands among all the bits
    told: Said
    role: str
    gap: float  # the least depth since the part before. No listing goes over an infinite one
    is_button: bool = False  # « Voir l'annonce »


class _Seen(NamedTuple):
    """A message that has been read, and what in it is not about a listing."""

    bits: list[_Bit]
    around: list[bool]
    parts: list[_Part]  # the last one is no part, but the end


def _cards(bits: list[_Bit], portal: Portal) -> tuple[Card, ...]:
    seen = _seen(bits, portal)
    runs = _trimmed(seen, _ended_alike(seen, _runs(seen.parts, _is_priced_home)))
    runs = [_without_articles(seen, *run) for run in runs]
    for first, last in _between(runs, len(seen.parts) - 1):
        runs += [
            (first + one, first + other)
            for one, other in _runs(seen.parts[first : last + 1], _is_unpriced_home)
        ]
    # « Vente appartement Nantes » at the bottom is a search that the site proposes, and not a home
    # that was left out: an area is one. Without any listing for sure, any home counts.
    runs, names = sorted(runs), _AREA
    if not runs:
        runs, names = _runs(seen.parts, _is_perhaps_a_home), _AREA | _KIND
    if not runs:
        return ()
    if they_mix := _lost(seen.parts, runs, names) > len(runs):  # they can't be told apart
        runs = [(0, len(seen.parts) - 2)]
    spans = _spread(seen, runs)
    if not they_mix:
        spans = [_until_its_button(seen, *span) for span in spans]
    cards: dict[str, Card] = {}
    for card in _made(seen, spans, portal):
        name = portal.number(card.url or "") or simplified(card.text)
        cards.setdefault(name, replace(card, alone=card.alone and not they_mix))
    shown = Counter(photo for card in cards.values() for photo in card.photos)
    return tuple(
        replace(card, photos=tuple(photo for photo in card.photos if shown[photo] < 2))
        for card in islice(cards.values(), MOST)
    )


def _seen(bits: list[_Bit], portal: Portal) -> _Seen:
    bits = _side_by_side(bits)
    walls = [_is_a_search(bit) for bit in bits]
    around = _around(bits, walls)
    written = Counter(bit.text for bit in bits)
    followed = Counter(link for bit in bits for link in set(bit.links))
    parts: list[_Part] = []
    gap = -math.inf
    for at, bit in enumerate(bits):
        gap = -math.inf if walls[at] else min(gap, bit.depth)
        told = _of_its_listing(bit, at, portal)
        # In a message without a tag, a button is an address alone on its line.
        is_alike = not bit.text or written[bit.text] > 1
        is_button = is_alike and not told.keys() & (_TELLING | {"photo"})
        links = {link for link in bit.links if is_button or followed[link] > 1}
        if links and "number" not in told:
            told["link"] = links
        role = next((role for role, names in _ROLES.items() if names & told.keys()), "")
        if role and not around[at]:
            parts.append(_Part(at, told, role, gap, is_button))
            gap = math.inf
    return _Seen(bits, around, [*parts, _Part(len(bits), {}, "", -math.inf)])


def _is_a_search(bit: _Bit) -> bool:
    """What the user looks for. No listing goes over it."""
    return "limit" in (bit.told or {}) or bool(_ABOUT_THE_SEARCH.search(bit.text[:_LINE]))


def _around(bits: list[_Bit], walls: list[bool]) -> list[bool]:
    """Which ones are not about a listing."""
    around = [
        wall or (not (bit.told or {}).keys() & _ESSENTIAL and _is_around(bit))
        for bit, wall in zip(bits, walls, strict=True)
    ]
    for at, bit in enumerate(bits):
        if _ARTICLE.search(simplified(bit.text[:_LINE])):
            first = _box_of(bits, at)
            around[first : at + 1] = [True] * (at + 1 - first)
    telling = [
        at for at, bit in enumerate(bits) if around[at] or (bit.told or {}).keys() & _TELLING
    ]
    for before, after in pairwise(telling):
        if around[before] and around[after]:  # « Dès 490 € », in the middle of an advert
            led = {*bits[before].links, *bits[after].links}
            for at in range(before + 1, after):
                around[at] = led.issuperset(bits[at].links)
    # A picture is with the line that it leads to the same page as, else with the closest.
    lines = [bit for bit, out in zip(bits, around, strict=True) if bit.text and not out]
    links = {link for bit in lines for link in bit.links}
    return [
        around[at]
        if bit.text
        else links.isdisjoint(bit.links) and _is_with(bits, around, telling, at)
        for at, bit in enumerate(bits)
    ]


def _box_of(bits: list[_Bit], last: int) -> int:
    """Where the smallest box that ends there begins. A larger one would hold listings too."""
    low = bits[last].depth
    is_the_end = last + 1 == len(bits) or bits[last + 1].depth < low
    edges = (
        at for at in range(last - 1, max(last - _ARTICLE_LINES, -1), -1) if bits[at].depth < low
    )
    return next(edges, last) if is_the_end else last


def _is_around(bit: _Bit) -> bool:
    line = bit.text[:_LINE]
    if _is_telling(line):
        return False
    flat = simplified(line)
    is_a_field = "description" not in (bit.told or {})
    return bool(_AROUND.search(flat) or (is_a_field and _YOURS.search(flat)))


def _is_telling(line: str) -> bool:
    """« Un viager pour votre projet », « Ce bien est vendu, voici nos autres annonces »: it changes
    what the listing is, and is never left out. Not « L'annonce peut ne plus être en ligne »."""
    flat = simplified(line)
    is_gone = GONE.match(flat) or NO_LONGER.search(flat)
    return bool(is_gone or mention(line, *SaleForm, outright=True))


def _side_by_side(bits: list[_Bit]) -> list[_Bit]:
    """With « 5 » and « pièces » in one line when one is above the other."""
    joined = pairs([bit.text for bit in bits])
    return [
        _joined(bit, bits[at + 1]) if at in joined else bit
        for at, bit in enumerate(bits)
        if at - 1 not in joined
    ]


def _is_with(bits: list[_Bit], around: list[bool], telling: list[int], at: int) -> bool:
    """Whether the line that is the closest to this one is not about a listing: an advert.
    « Partenaire » does not tell, but what is even closer to it does."""
    before = next((one for one in range(at - 1, -1, -1) if bits[one].text), None)
    after = next((one for one in range(at + 1, len(bits)) if bits[one].text), None)
    if before is None or after is None:
        return any(around[one] for one in (before, after) if one is not None)
    left = min(bit.depth for bit in bits[before + 1 : at + 1])
    right = min(bit.depth for bit in bits[at + 1 : after + 1])
    if right < left:
        return around[before]
    told = next(iter(telling[bisect_left(telling, after) :]), after)
    return around[told] and all(bit.depth > right for bit in bits[after + 1 : told + 1])


def _of_its_listing(bit: _Bit, at: int, portal: Portal) -> Said:
    """What tells its listing from the next."""
    told = dict(bit.told or {})
    if "description" in told:  # its words say nothing against those of the title
        names = ("description", "in words") if told.keys() & _KIND else ()
        told = {name: told[name] for name in names if name in told}
    if named := told.get("town") or told.get("somewhere"):
        told["town"] = {name_key(one) for one in named}
    if _STREET.search(simplified(bit.text[:_LINE])):  # the address of the site, at the bottom
        told = {name: values for name, values in told.items() if name not in _PLACE}
    if numbers := {named[0] for link in bit.links if (named := _named(link, portal))}:
        told["number"] = numbers
    if "asked" in told:
        told["asked"] = {at}  # two of them are two listings
    if bit.photo:
        told["photo"] = {at}
    return told


def _is_priced_home(told: Said) -> bool:
    """An advert has a price too, beside a word or a picture. It leads to no listing."""
    names = told.keys()
    if names & _MONEY == {"from"}:  # not « T2 dès 214 000 € », one of those of a new building
        return bool(names & _KIND or ("town" in names and names & _SIZE_OF_IT))
    signs = (_KIND | {"description"}, _SIZE_OF_IT, {"town"}, {"photo"}, {"link"})
    is_a_home = "number" in names or sum(bool(names & sign) for sign in signs) > 1
    return bool(names & _MONEY) and is_a_home


def _is_perhaps_a_home(told: Said) -> bool:
    """When nothing else is one: sentences, or a grid that was copied as a text."""
    return "in words" in told or ("price" in told and bool(told.keys() & (_KIND | _SIZE_OF_IT)))


def _is_unpriced_home(told: Said) -> bool:
    if "number" in told:
        return bool(told.keys() & _HOME)
    is_a_home = told.keys() & _SIZE_OF_IT and told.keys() & {"kind", "town"}
    return bool("photo" in told and is_a_home)


def _runs(parts: list[_Part], fits: Callable[[Said], bool]) -> list[tuple[int, int]]:
    """The parts of each listing, from the first to the last: what leaves out the least, then what
    contradicts itself the least, then the fewest listings, then those that have a photo, then
    those that begin alike and end with a button."""
    # A description proves nothing: « Avant d'acheter une maison ancienne… » is an article.
    worth_of = [0, *accumulate(part.told.keys() != {"description"} for part in parts)]
    ending: dict[int, list[tuple[int, int, bool]]] = defaultdict(list)
    for first, last, twice, has_photo in _candidates(parts, fits):
        ending[last].append((first, twice, has_photo))
    best: tuple[int, list[int | None]] = (0, [None] * len(parts))
    for role in dict.fromkeys(part.role for part in parts[:-1]):
        worths, begins = [0], [None]
        for last in range(len(parts) - 1):
            worth, begin = worths[last], None
            for first, twice, has_photo in ending[last]:
                held = worth_of[last + 1] - worth_of[first]
                alike = (parts[first].role == role) + parts[last].is_button
                value = _in_order(held, -twice, -1, has_photo, alike)
                if worths[first] + value > worth:
                    worth, begin = worths[first] + value, first
            worths.append(worth)
            begins.append(begin)
        if worths[-1] > best[0]:
            best = (worths[-1], begins)
    runs, end = [], len(parts) - 1
    while end:
        begin = best[1][end]
        if begin is not None:
            runs.append((begin, end - 1))
        end = end - 1 if begin is None else begin
    return runs[::-1]


def _in_order(*merits: int) -> int:
    """One number, where the first merit outweighs all the others."""
    value = 0
    for merit in merits:
        value = value * 10_000 + merit
    return value


def _candidates(
    parts: list[_Part], fits: Callable[[Said], bool]
) -> Iterator[tuple[int, int, int, bool]]:
    """Each run of parts that may be a listing, how many times it says two things of the same
    kind, and whether it has a photo. What is inside is never further apart than what is around."""
    prices = [part.told.keys() - {"number", "link"} == {"price"} for part in parts]
    are_old_and_new = [  # no further from each other than from the rest
        prices[at] and prices[at - 1] and part.gap >= min(parts[at - 1].gap, parts[at + 1].gap)
        for at, part in enumerate(parts[:-1])
    ]
    tied = _tied(parts)
    for first in range(len(parts) - 1):
        is_a_text = "description" in parts[first].told and not fits(parts[first].told)
        if is_a_text and parts[first].gap >= parts[first + 1].gap:
            continue  # it is that of the title above
        told: Said = defaultdict(set)
        twice: set[str] = set()
        inner = math.inf
        for last in range(first, min(first + _CARD, len(parts) - 1)):
            part, after = parts[last], parts[last + 1]
            if last > first:
                inner = min(inner, part.gap)
            if inner == -math.inf or inner < parts[first].gap:
                break
            again = {
                name for name in told.keys() & part.told.keys() if not _agree(told, part.told, name)
            }
            if are_old_and_new[last]:
                again.discard("price")
            twice |= again & _SELDOM_TWO
            if "town" in again and not {"postcode"} <= told.keys() & part.told.keys():
                again.discard("town")  # « 49 - ANGERS » above « Trélazé 49800 »
                twice.add("town")
            if (again & _NEVER_TWO and not tied[last]) or len(twice) > 1:
                break
            for name, values in part.told.items():
                told[name] |= values
            if inner >= after.gap and fits(told):
                yield first, last, len(twice), "photo" in told


def _tied(parts: list[_Part]) -> list[bool]:
    """Which parts are of the same listing as the one before, whatever they say: they stand between
    two links to it."""
    tied = [False] * len(parts)
    was = 0
    for at, part in enumerate(parts):
        if number := part.told.get("number"):
            if number == parts[was].told.get("number"):
                tied[was + 1 : at + 1] = [True] * (at - was)
            was = at
    return tied


def _agree(one: Said, other: Said, name: str) -> bool:
    """« 87,5 m² » and « 87 m² » do, « Sainte-Luce » and « Sainte-Luce-sur-Loire » too."""
    here, there = one[name], other[name]
    if not here.isdisjoint(there):
        return True
    if len(here) * len(there) > _MOST_PAIRS:
        return False
    if name == "town":
        return any(
            this.startswith(that) or that.startswith(this) for this in here for that in there
        )
    return "area" in name and any(abs(this - that) < 1 for this in here for that in there)


def _ended_alike(seen: _Seen, runs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The last listing ends with the words that end all the others, whatever follows: « Voir
    l'annonce », or none when it is an address alone on its line."""
    if len(runs) < 2:
        return runs
    parts = seen.parts
    lines = [[seen.bits[part.at].text for part in parts[first : last + 1]] for first, last in runs]
    closing = lines[0][-1]
    is_usual = all(closing not in one[:-1] and one[-1] == closing for one in lines[:-1])
    if not is_usual or closing not in lines[-1][:-1]:
        return runs
    after = runs[-1][0] + lines[-1].index(closing) + 1
    parts[after] = parts[after]._replace(gap=-math.inf)
    return _runs(parts, _is_priced_home)


def _between(runs: list[tuple[int, int]], end: int) -> list[tuple[int, int]]:
    """What no run holds: from its first part to the one after its last."""
    edges = [0, *(edge for first, last in runs for edge in (first, last + 1)), end]
    return list(zip(edges[::2], edges[1::2], strict=True))


def _lost(parts: list[_Part], runs: list[tuple[int, int]], names: set[str]) -> int:
    """How many lines that say one of these are in no listing."""
    held = {at for first, last in runs for at in range(first, last + 1)}
    return sum(bool(part.told.keys() & names) and at not in held for at, part in enumerate(parts))


def _apart(bits: list[_Bit], spans: Sequence[tuple[int, int]]) -> float:
    """How close two listings are at the most: what is closer than that is in one of them."""
    return max(
        min(bit.depth for bit in bits[last + 1 : first + 1])
        for (_, last), (first, _) in pairwise(spans)
    )


def _trimmed(seen: _Seen, runs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Listings are built alike. When most have a box of their own, what another holds outside of
    its box is a heading, or the picture of an advert. Not when it leads to the same listing."""
    parts = seen.parts
    spans = [(parts[first].at, parts[last].at) for first, last in runs]
    if len(runs) < 2:
        return runs
    apart, tied = _apart(seen.bits, spans), _tied(parts)
    cuts = [
        [at for at in range(first + 1, last + 1) if parts[at].gap <= apart] for first, last in runs
    ]
    if sum(map(bool, cuts)) * 2 > len(runs):
        return runs
    kept = []
    for (first, last), inside in zip(runs, cuts, strict=True):
        edges = [first, *(at for at in inside if not tied[at]), last + 1]
        boxes = [(one, other - 1) for one, other in pairwise(edges)]
        box = max(boxes, key=lambda box: len(_told(parts, *box).keys() & _TELLING))
        kept.append(box if _is_priced_home(_told(parts, *box)) else (first, last))
    return kept


def _without_articles(seen: _Seen, first: int, last: int) -> tuple[int, int]:
    """Not the boxes that follow the listing with a picture and words that say nothing of the home,
    or only the name of its town again: « Vivre à Nantes ». Its only link is never in one."""
    parts, bits = seen.parts, seen.bits
    low = min((part.gap for part in parts[first + 1 : last + 1]), default=0)
    while cuts := [at for at in range(first + 1, last + 1) if parts[at].gap <= low]:
        begin = parts[cuts[-1]].at
        box = bits[begin : parts[last + 1].at]
        words = [bit for bit in takewhile(lambda bit: bit.depth > low, box[1:]) if bit.text]
        listing, said = _told(parts, first, cuts[-1] - 1), _told(parts, cuts[-1], last)
        is_new = any(said.get(name, set()) - listing.get(name, set()) for name in _PLACE)
        is_new |= bool(said.keys() & _HOME - {"description"})
        is_new |= any(bit.links for bit in box) and not any(
            bit.links for bit in bits[parts[first].at : begin]
        )
        if is_new or not (box[0].photo and words and "photo" in listing):
            break
        last = cuts[-1] - 1
    return first, last


def _told(parts: list[_Part], first: int, last: int) -> Said:
    """All that these say."""
    told: Said = defaultdict(set)
    for part in parts[first : last + 1]:
        for name, values in part.told.items():
            told[name] |= values
    return dict(told)


def _spread(seen: _Seen, runs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The bits of each listing, with the lines that say nothing of a home by themselves, « Proche
    école »: those of its box, then as many as there are after each of the others."""
    bits, end = seen.bits, len(seen.bits)
    spans = [(seen.parts[first].at, seen.parts[last].at) for first, last in runs]
    apart = _apart(bits, spans) if len(spans) > 1 else -math.inf
    cuts = [  # where a listing may begin, after the last part of each
        [at for at in range(last + 1, first + 1) if at == end or bits[at].depth <= apart]
        for (_, last), (first, _) in pairwise([*spans, (end, end)])
    ]
    firsts = [spans[0][0], *(inside[-1] for inside in cuts[:-1])]
    lasts = [*(inside[0] - 1 for inside in cuts[:-1]), spans[-1][1]]
    # The first begins, and the last one ends, where lines stop being as close as in the others.
    held = zip(firsts, lasts, strict=True)
    inner = [bit.depth for first, last in held for bit in bits[first + 1 : last + 1]]
    outer = [bit.depth for bit in (bits[firsts[0]], *bits[lasts[-1] + 1 : lasts[-1] + 2])]
    close = min(inner, default=max(outer))
    is_held = [bit.depth >= close and bit.depth > apart for bit in bits]
    is_apart = [*seen.around, True]  # with what says something of a home, but not of these
    for at, part in enumerate(seen.parts):
        is_a_text = part.told.keys() == {"description"}  # that of the listing above
        if at < runs[0][0] or not is_a_text:
            is_apart[part.at] = True
    while is_held[firsts[0]] and not is_apart[firsts[0] - 1]:
        firsts[0] -= 1
    # After its button, the last one has no more lines than the others.
    is_over = len(runs) > 1 and seen.parts[runs[-1][1]].is_button
    most = max(one - stop for one, (_, stop) in zip(lasts, spans, strict=True))
    while not is_apart[lasts[-1] + 1] and is_held[lasts[-1] + 1]:
        if is_over and lasts[-1] - spans[-1][1] == most:
            break
        lasts[-1] += 1
    boxes = [_boxes(seen, last + 1, inside) for last, inside in zip(lasts, cuts, strict=True)]
    usual = min(map(len, boxes))
    if usual:
        lasts = [inside[usual - 1][1] - 1 for inside in boxes]
    return list(zip(firsts, lasts, strict=True))


def _until_its_button(seen: _Seen, first: int, last: int) -> tuple[int, int]:
    """Without the adverts that come after the last link to the listing: from the first box that
    leads somewhere else, when nothing more is said of the home. « Je prends mon pass à 39 € »."""
    bits = seen.bits
    followed = Counter(link for bit in bits[first : last + 1] for link in {*bit.links})
    its_own = [
        at for at in range(first, last + 1) if any(followed[link] > 1 for link in bits[at].links)
    ]
    if not its_own:
        return first, last
    after = range(its_own[-1] + 1, last + 1)
    said = max(filter(lambda at: _is_about_a_home(bits[at]), after), default=first)
    begins = [at for at in after if bits[at].depth <= bits[after[0]].depth]
    for one, other in pairwise([*begins, last + 1]):
        if one > said and any(bit.text and bit.links for bit in bits[one:other]):
            return first, one - 1
    return first, last


def _is_about_a_home(bit: _Bit) -> bool:
    told, line = (bit.told or {}).keys(), bit.text[:_LINE]
    is_told = bool(told & (_HOME | _PLACE | {"price"}) - {"description"})
    return is_told or _is_telling(line) or ("description" not in told and says_more(line))


def _boxes(seen: _Seen, start: int, cuts: list[int]) -> list[tuple[int, int]]:
    """Those that follow a listing, until the next or until one that is not about a home."""
    if start not in cuts:
        return []
    return list(takewhile(lambda box: not any(seen.around[slice(*box)]), pairwise(cuts)))


def _made(seen: _Seen, spans: list[tuple[int, int]], portal: Portal) -> list[Card]:
    held, end = [], 0
    for first, last in spans:
        inside = enumerate(seen.bits[first : last + 1], first)
        bits = [bit for at, bit in inside if not seen.around[at]]
        held.append([*_said_above(seen.bits[end:first]), *bits])
        end = last + 1
    links = [[link for bit in bits for link in bit.links] for bits in held]
    if not links[0] and len(held) > 1 and all(links[1:]) and not any(b.photo for b in held[0]):
        held = held[1:]  # what the user looks for, at the top: a listing leads somewhere
    named = [found for led in links for link in led if (found := _named(link, portal))]
    hosts = {_host(address) for _, address in named}
    held = [bits for bits in held if not _leads_elsewhere(bits, hosts, portal)]
    sentences = Counter(
        text for bits in held for text in {bit.text for bit in bits if _is_a_sentence(bit)}
    )
    usual = {text for text, many in sentences.items() if many > max(2, len(held) / 2)}
    return [
        Card(
            text="\n".join(bit.text for bit in bits if bit.text and bit.text not in usual),
            url=_url(_likely(bits), portal),
            photos=web_addresses(bit.photo for bit in bits),
            alone=not any(map(_is_of_several_homes, bits)),
        )
        for bits in held
    ]


def _likely(bits: list[_Bit]) -> list[str]:
    """The links of a card, the most likely to be that of its listing first: the one that it
    follows several times, then those of its facts, of its photo and of its sentences."""

    def rank(bit: _Bit) -> int:
        if bit.photo:
            return 1
        return 0 if (told := bit.told) and "description" not in told else 2 if told else 3

    links = [link for bit in sorted(bits, key=rank) for link in bit.links]
    many = Counter(link for bit in bits for link in {*bit.links})
    return sorted(links, key=lambda link: many[link] < 2)


def _is_of_several_homes(bit: _Bit) -> bool:
    """« Maison 112 m² 279 500 € Nantes, studio 25 m² 105 000 € Rezé », on one line. Not the two
    prices of a single one."""
    told = bit.told or {}
    many = {name for name, values in told.items() if len(values) > 1}
    return "price" in many and bool(many & (_SIZE_OF_IT | _PLACE | {"kind"}))


def _said_above(bits: list[_Bit]) -> list[_Bit]:
    """« Cette annonce n'est plus disponible », above the box of a listing: it changes all that
    its box says. ``bits``: what stands between this one and the listing before."""
    above = next((bit for bit in reversed(bits) if bit.text), None)
    flat = simplified(above.text[:_LINE]) if above else ""
    is_gone = NO_LONGER.search(flat) and not _OTHERS.search(flat)
    return [above._replace(links=())] if above and is_gone else []


def _is_a_sentence(bit: _Bit) -> bool:
    return "description" in (bit.told or {}) and not _is_telling(bit.text[:_LINE])


# ---- Links ----

_INSIDE = re.compile(r"(?:https?://|\bwww\.)[^\s<>|\"']{1,4000}", re.I)
_CODED = re.compile(r"[\w+/-]{20,}={0,2}", re.ASCII)


@lru_cache(maxsize=1024)
def _named(link: str, portal: Portal) -> tuple[str, str] | None:
    """What this site calls the listing that a link leads to, and its address. The innermost one:
    those that count the clicks have numbers of their own."""
    for address in (*reversed([*_leads_to(link)]), link):
        if number := portal.number(address):
            return number, address
    return None


def _leads_elsewhere(bits: list[_Bit], hosts: set[str], portal: Portal) -> bool:
    """To pages of the site that are no listings, when it says where its listings are."""
    links = {link for bit in bits for link in bit.links}
    return bool(links) and all(
        _named(link, portal) is None
        and any(_host(address) in hosts for address in (*_leads_to(link), link))
        for link in links
    )


def _host(address: str) -> str:
    return "" if page_address(address) is None else urlsplit(address).hostname or ""


def _url(links: list[str], portal: Portal) -> str | None:
    named = [found for link in links if (found := _named(link, portal))]
    if named:
        most = Counter(number for number, _ in named).most_common(1)[0][0]
        return page_address(next(address for number, address in named if number == most))
    for link in links:
        target, *others = [*_leads_to(link)] or [link]
        stays = all(is_under(_host(one), portal.host) for one in others)
        if stays and _is_a_page_of(portal, link) and _is_a_page_of(portal, target):
            return link
    return None


def _is_a_page_of(portal: Portal, address: str) -> bool:
    """Not its home page."""
    if not is_under(_host(address), portal.host):
        return False
    there = urlsplit(address)
    return bool(there.path.strip("/") or there.query)


def _leads_to(link: str, rounds: int = 2) -> Iterator[str]:
    """The addresses that are written in this one, as they are, coded, or in base64."""
    try:
        parts = urlsplit(link[:4_000])
    except ValueError:  # « http://[ »
        return
    values = [value for _, value in parse_qsl(parts.query)]
    pieces = [piece for piece in parts.path.split("/") if len(piece) > 10]
    for text in (*values, *pieces, f"{parts.path}?{parts.query}"):
        for _ in range(3):
            text = unquote(text)
        for one in (text, *map(_decoded, _CODED.findall(text.replace(" ", "+"))[:8])):
            if found := _INSIDE.search(one.replace("\\", "")):  # « https:\/\/www.example »
                address = found[0] if "://" in found[0][:8] else f"https://{found[0]}"
                yield address
                if rounds:
                    yield from _leads_to(address, rounds - 1)


def _decoded(text: str) -> str:
    """What base64 hides."""
    text = text.replace("+", "-").replace("/", "_").rstrip("=")
    try:
        return urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode(errors="replace")
    except ValueError:  # it was a word, or a number
        return ""
