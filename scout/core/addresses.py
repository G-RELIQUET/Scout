"""Addresses of web pages and of photos, as strangers write them."""

import re
from urllib.parse import urlsplit, urlunsplit

# Its end in plain letters: a browser takes « ⓪① » for 01, and « ｌｏｃａｌ » for « local ».
_PUBLIC_NAME = re.compile(r"(?:[\w-]{1,63}\.)+([a-z]{2,63}|xn--[a-z0-9-]{1,59})")
# How the names end that a box or a company gives at home: « nas.local », « localhost ».
_AT_HOME = re.compile(r"arpa|corp|home|internal|intranet|lan|local\w*|private")

_TRACKER = re.compile(
    r"(?:utm|at|mtm)_\w{1,40}|pk_(?:campaign|cid|content|cpn|keyword|kwd|medium|source|vid)"
    r"|[a-z]{0,3}clid|msclkid|igshid|[gw]braid|xtor|mc_[ce]id|_g[al]"
    r"|tel(?:ephone)?|phone|mobile|portable",
    re.I,
)
"""What advertisers add to an address to know who follows it, and the phone number of whoever
does: no page depends on them."""
_AN_EMAIL = re.compile(r"@|%(?:25)*40")  # « moi=marie%40exemple.fr », once or twice in code


def is_on_a_site(address: str) -> bool:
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


def page_address(text: str) -> str | None:
    """The address of a page, without what only tells who follows it. None: of no public site.

    What comes after « # » goes too, unless the site tells its pages apart that way:
    « https://agence.example/#/annonce/12 ».
    """
    text = text.strip()
    try:
        scheme, site, path, query, place = urlsplit(text)
    except ValueError:  # « http://[ »
        return None
    if scheme not in ("http", "https") or not is_on_a_site(f"https://{site}"):
        return None
    where, _, asked_there = place.partition("?")
    if not place.startswith(("/", "!")):
        where = ""
    elif useful := _useful(asked_there):
        where = f"{where}?{useful}"
    return urlunsplit((scheme, site.lower(), path or "/", _useful(query), where))


def _useful(asked: str) -> str:
    """« ref=A12&page=2 », without what tells who follows the link."""
    return "&".join(
        one
        for one in asked.split("&")
        if not _TRACKER.fullmatch(one.partition("=")[0]) and not _AN_EMAIL.search(one)
    )
