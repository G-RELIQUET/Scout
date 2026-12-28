"""What a card of an alert says, found without Claude."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from functools import lru_cache
from itertools import islice, pairwise
from typing import Any
from unicodedata import normalize
from urllib.parse import unquote, urlsplit

from scout.core.french import bare
from scout.core.geo import Town, Towns, name_key
from scout.core.listing import (
    Kind,
    Newness,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.mailbox import Card
from scout.core.mentions import OUTRIGHT, mention
from scout.search.mail.base import CardRead
from scout.search.sources import labels
from scout.search.sources.text import facts, number

Said = dict[str, set[Any]]
"""What some words say of a home, by name. Two values under one name: nothing sure.

The names of ``Facts``, and those of what is not sure by itself: ``area``, without a word beside
it; ``plot`` and ``other``, for « terrain » and « garage », that a house may have too; ``perhaps``,
for « propriété », the name of many streets; ``rental``, for « à louer »; ``somewhere``, for the
name of several towns.

Of the amounts: ``from``, the lowest price of several homes; ``limit``, what somebody looks for;
``rent``, by the month; ``down``, the first payment of a life annuity; ``asked``, a price that is
not written; ``older``, ``a metre`` and ``no price``, that say nothing.

Of the line itself: ``agency``, when it names one; ``description``, when it is a sentence, of which
only what it is about is told, and its prices ``in words``.
"""

_LONGEST = 4_000  # letters of a card that rules read. An ordinary one has two hundred
_A_SENTENCE = 45  # letters. « Je la visite » is a button
_LONGEST_TITLE = 200
_SMALL = 5_000  # euros. No home costs less: it is a rent
_A_HOME = 30_000  # euros. What is written in a sentence below that is for works, or a garage
_A_GARAGE = 60_000  # the same: a garage beside the home hardly ever costs more
_LEAST = 7  # m² for each room of a home, as in ``anypage``
_LARGEST = 1_500  # m² of a home. Beyond, a figure was stuck to another one
_A_METRE = (100, 40_000)  # euros. The same
_NO_PRICE = {SaleForm.AUCTION, SaleForm.LIFE_ANNUITY}  # ``strongest`` leaves theirs out


def read_card(card: Card, towns: Towns) -> CardRead | None:
    """All that this card says, or None: Claude is then to read it.

    Rules answer when they are sure of the essential: the kind of the home, its town, its price
    and an area. A card is a few short lines, and what they mean stands beside each figure:
    « 279 500 € », « 5 pièces », « 112 m² », « Nantes 44300 ». One that says two prices, two towns
    or two areas of the same kind says nothing sure: None. Nor does one that may hold several
    homes: a sentence that gives another price is perhaps the next listing.

    - ``title``: the line that names the home, without its price nor its town when they have a
      line of their own.
    - ``facts``: made by ``text.facts``, ``Origin.ADDRESS``. What the card doesn't say is left
      out: a house without a word about its garden has no « no garden ». A rental says
      ``Transaction.RENT``, a garage or an office ``Kind.OTHER``: ``draft_of`` sets them aside,
      and Claude is not asked.
    - ``towns`` tells a town from any other word, and which one a postcode goes with.
    """
    if len(card.text) > _LONGEST or not card.alone:
        return None
    lines = [(line, said(line, towns)) for line in together(card.text.splitlines())]
    for at, (line, words) in enumerate(lines):
        if _ONLY_A_CODE.fullmatch(simplified(line)):  # « 85300 » under « Challans »
            around = " ".join(line for line, _ in lines[max(at - 1, 0) : at + 2])
            words.update(_told_of(_places(around, towns)))
    told: Said = defaultdict(set)
    for _, words in lines:
        for name, values in words.items():
            told[name] |= values
    fields = [
        simplified(_without_agency(line)) for line, words in lines if "description" not in words
    ]
    descriptions = [simplified(line) for line, words in lines if "description" in words]
    text = "\n".join([*fields, *descriptions])
    forms = {form for form, words in OUTRIGHT.items() if words.search(text)}
    path = simplified(unquote(urlsplit(card.url or "").path))
    title, kind = _title(lines), _kind(lines, told, path)
    if any(price >= _A_HOME for price in told["in words"] - told["price"]):
        return None
    if _is_a_rental(told, forms, path):
        found = facts(Origin.ADDRESS, transaction=Transaction.RENT, kind=kind)
        return CardRead(title=title, facts=found)
    is_a_programme = told["from"] and not told["price"] and _PROGRAMME.search(text)
    if kind is Kind.OTHER or is_a_programme:
        return CardRead(title=title, facts=facts(Origin.ADDRESS, kind=Kind.OTHER))
    # « Loué », « bail »: a word that may change the sale and settles nothing is for Claude.
    is_unsure = mention(text, *SaleForm) or _UNSURE.search(text)
    if kind is None or GONE.search(text) or (is_unsure and not forms):
        return None
    sure = _essential(told, kind, bool(forms & _NO_PRICE))
    if sure is None:
        return None
    found = facts(
        Origin.ADDRESS,
        transaction=Transaction.SALE,
        kind=kind,
        sale_forms=frozenset(forms) or None,
        garden_area=_only(told["garden_area"]),
        **sure,
        **_besides(fields, bool(told["agency"])),
    )
    return CardRead(title=title, facts=found)


def description_of(card: Card, towns: Towns) -> str:
    """The sentences of a card, one on each line: the first words of the listing, that rules don't
    read. Claude and the user do. "" when it has none, or when it may hold several homes."""
    if len(card.text) > _LONGEST or not card.alone:
        return ""
    lines = [line for line in card.text.splitlines() if len(line) >= _A_SENTENCE]
    return "\n".join(line for line in lines if "description" in said(line, towns))


def _essential(told: Said, kind: Kind, has_no_price: bool) -> dict[str, Any] | None:
    """Where it is, its price and its size. None as soon as one is missing, or is not sure."""
    told = defaultdict(set, told)
    if has_no_price:
        told["price"] = set()
    if kind is Kind.LAND:
        if told["rooms"] or told["bedrooms"] or told["living_area"]:
            return None
        told["land_area"] = told["land_area"] | told["area"]
    else:
        told["living_area"] = _one_area(told["living_area"] | told["area"])
    names = ("price", "town", "postcode", "insee", "living_area", "land_area", "rooms", "bedrooms")
    if any(len(told[name]) > 1 for name in names):
        return None
    sure = {name: _only(told[name]) for name in names}
    sure["city"], living = sure.pop("town"), sure["living_area"]
    size = sure["land_area"] if kind is Kind.LAND else living
    if not (sure["city"] and size and (sure["price"] or has_no_price)):
        return None
    if living and not _is_likely(kind, living, sure["price"], sure["rooms"]):
        return None
    if kind is Kind.APARTMENT:
        del sure["land_area"]  # that of the whole building
    return sure


def _is_likely(kind: Kind, living: float, price: float | None, rooms: int | None) -> bool:
    """A figure that is stuck to another one gives itself away."""
    return (
        living >= _LEAST * (rooms or 0)
        and (living <= _LARGEST or kind is Kind.BUILDING)
        and (price is None or _A_METRE[0] <= price / living <= _A_METRE[1])
    )


def said(line: str, towns: Towns) -> Said:
    """What this line says of a home. Of a sentence, only what it is about: « Belle maison à
    20 minutes de Nantes, avec une suite de 14 m² » speaks of something else at each figure."""
    named = _without_agency(line)
    flat = simplified(named)
    found, amounts = [*_what(flat)], [*_amounts(flat)]
    if _is_a_sentence(line, flat, any(name == "price" for name, _ in amounts)):
        names = {"limit": "limit", "price": "in words"}
        found += [("description", True)]
        found += [(names[name], amount) for name, amount in amounts if name in names]
    else:
        found += [*amounts, *_areas(flat), *_counts(flat), *_places(named[:_FAR], towns)]
        found += [(name, True) for name, words in _NOTES.items() if words.search(flat)]
    if named != line:
        found.append(("agency", True))
    return _told_of(found)


def _told_of(found: Iterable[tuple[str, Any]]) -> Said:
    told: Said = defaultdict(set)
    for name, value in found:
        told[name].add(value)
    return dict(told)


def simplified(text: str) -> str:
    """Small letters without accents: « m² », « € » and « pieces » are then written in one way."""
    text = normalize("NFKD", text.replace("œ", "oe").replace("Œ", "oe").replace("’", "'"))
    text = _LEADER.sub(" : ", re.sub("[\u0300-\u036f]", "", text).lower())
    text = _CROSSED.sub(" ✗ ", text)
    return _SQUARE_METRE.sub("m²", " ".join(_EMOJI.sub(" | ", text).split()).strip("| "))


def _only(values: set[Any]) -> Any:
    return next(iter(values)) if len(values) == 1 else None


def _one_area(areas: set[float]) -> set[float]:
    """« 87,5 m² » in one line and « 87 m² » in another are the same: the longer is the truer."""
    exact = max(areas, key=lambda area: area % 1 > 0, default=0)
    return {exact} if all(abs(exact - area) < 1 for area in areas) else areas


_FULL_STOP = r"(?<!\bch)(?<!\bp)(?<!\bhab)(?<!\.{3})\."  # not « 3 ch. » nor « 112 m² hab. »
_SENTENCES = re.compile(rf"(?:{_FULL_STOP}|[!?…]) [A-ZÀ-Ý]")
_ENDING = re.compile(rf"(?:{_FULL_STOP}|…)$")
_PROSE = re.compile(
    r"\b(?:ont|avons|avait|avaient|ils?(?! y a)|on|je|notre(?![ -]dame)|comment|combien|pourquoi)\b"
    r"|(?<![-'])\b(?:elles?|quel(?:le)?s?)\b|\bc'est\b|\bs(?:e|'y) (?:vend|negoci)|\?$"
)


_TOTAL = re.compile(r"[0-9]{1,4} ?(?:pieces?|p|m²)\b")  # « 5 pièces, dont 3 chambres. »


def _is_a_sentence(line: str, flat: str, has_a_price: bool) -> bool:
    """The first words of a description, or those of an article, and not a field. A long line with
    a price may be a whole listing: « Maison 5 pièces, 112 m², Nantes (44300) : 279 500 €. »"""
    if _PROSE.search(flat):
        return True
    if len(line) < 45:
        return False
    if _SENTENCES.search(line):
        return True
    if has_a_price or _TOTAL.match(flat):
        return False
    return len(line) > 120 or _ENDING.search(line.rstrip()) is not None


_AGENCY = re.compile(
    r"\b(?:agences?|immobilier|immo|cabinet|notaires?|etude|conseillere?s?|mandataire|negociat[a-z]+"
    r"|notarial[a-z]*|transactions|regie|sarl|sas|orpi|century|laforet|era|hoquet|citya|foncia"
    r"|nexity|iad|safti|plaza|nestenn|square habitat|l'adresse|arthurimmo|cote particuliers"
    r"|capifrance|optimhome|megagence|expertimo|efficity|barnes|sotheby'?s|engel|giboire)\b"
)
_NO_NAME = re.compile(
    r"\b(?:frais|honoraires|commission|sans|hors|abstenir|proche|postale|bancaire|ventes?)\b"
)
_HOME_FIGURE = re.compile(r"[0-9] ?(?:€|m²|(?:euros?|pieces?|p|chambres?|photos?)\b)")


def _without_agency(line: str) -> str:
    """Without « Agence Nantes Sud, Vertou »: neither of these towns is that of the home."""
    if not _AGENCY.search(simplified(line)):
        return line
    kept, is_named = "", False
    for item in _ITEMS_AND_BETWEEN.split(line):
        flat = simplified(item)
        if not _HOME_FIGURE.search(flat):
            is_named |= bool(_AGENCY.search(flat) and not _NO_NAME.search(flat))
            item = " " if is_named else item
        kept += item
    return kept


# ---- What it is ----

_KINDS = {
    Kind.HOUSE: "maison maisonnette villa pavillon longere chalet fermette manoir bastide corps",
    Kind.APARTMENT: "appartement appart appt studio studette duplex triplex souplex loft penthouse",
    Kind.LAND: "terrain parcelle",
    Kind.BUILDING: "immeuble",
    Kind.OTHER: "garage parking box stationnement cave local locaux bureau bureaux boutique"
    " commerce entrepot hangar fonds programme",
}
_KIND = {word: kind for kind, words in _KINDS.items() for word in words.split()}
_PERHAPS = {"ferme", "chateau", "propriete", "demeure", "mas", "moulin", "domaine"}
_BESIDE = re.compile(
    r"\b(?:(?:dans|avec|sur|proche|pres|sans)(?: [a-z']+)?|en|votre|notre|vos|nos|prix) $"
    r"|\b(?:bas|haut|rez|etage|niveau|partie|moitie)[ -]d(?:e|'une)(?: la)?[ -]$"
    r"|\b(?:construire|batir|edifier|construction|projet)(?: une?| d'une?| de)? $"
)
_TURNED_INTO = re.compile(r"\b(?:(?:re)?convert|transform|amenag|rehabilit)[a-z]{1,3} en $")
_AN_AREA_BEFORE = re.compile(r"[0-9] ?m²")
_ANNEXES = {"garage", "parking", "box", "stationnement", "cave"}
_LARGE_FOR_ONE = 30  # m²
_NOT_A_HOME = re.compile(r" de (?:retraite|sante|repos|quartier)\b")
NO_LONGER = re.compile(  # a sentence about a whole listing, and not « Ce bien est vendu loué »
    r"(?:^|[|:,.!] ?)(?:cet(?:te)?|votre|une?|ce|le|la|l') ?(?:annonce|offre|bien|logement|favori"
    r"|maison|appartement|terrain)\b.{0,80}"
    r"\b(?:n'(?:est|existe) plus|a expire|(?:est|ete|etre) (?:expire|supprime|retire|desactive)e?"
    r"|(?:ete|d'etre) vendue?|est vendue?(?! [a-z]))\b",
    re.M,
)
GONE = re.compile(
    r"(?:^|[|·•(–-] ?)(?:(?:deja|bien|annonce|logement) )?(?:vendu|reserve|indisponible)e?s?"
    r"(?! ?[a-z0-9])|\bsous (?:compromis|offre|promesse)\b|\bcompromis (?:signe|en cours)\b"
    r"|\bplus (?:disponible|en ligne|en vente)\b|\bnon disponible\b"
    r"|\b(?:annonce|offre|bien) (?:a )?(?:expire|retire|supprime|desactive)e?\b"
    rf"|\bretiree? (?:de la vente|du marche)\b|{NO_LONGER.pattern}",
    re.M,
)
_UNSURE = re.compile(  # a tenant, or who sells for life. Then what is no ordinary sale of a home
    r"(?<!non )(?<!s')\boccupee?\b|\b(?:location|loue)[ -](?:vente|accession)\b|\ba louer\b"
    r"|\bindivision\b|\bbail reel\b|\bbrs\b|\b(?:maison|villa|projet)s? (?:de|a) constru"
    r"|(?:^|[|·•] ?)(?:echange|recherche)r? (?:une? )?(?:maison|appartement|villa)\b",
    re.M,
)
_RENTAL = re.compile(r"(?:a louer|locations?|colocation|loue)\b")
_PROGRAMME = re.compile(  # several homes, at several prices
    r"\bprogrammes?\b|\b(?:appartements|logements|maisons|villas) neu(?:fs|ves)\b"
)
_WORDS = 8  # those of a line that may say what it is


def _what(flat: str) -> Iterator[tuple[str, Any]]:
    """The words that name a kind of home, or something else that is for sale."""
    if _RENTAL.match(flat):
        yield "rental", True
    kinds, others = [], []
    for at, found in enumerate(islice(re.finditer("[a-z]+", flat), _WORDS)):
        word, before = found[0], _ITEMS.split(flat[: found.start()])[-1]
        is_near = _BESIDE.search(before) and Kind.LAND not in kinds  # not « terrain avec maison »
        is_near = is_near and not _TURNED_INTO.search(before)  # « Commerce transformé en loft »
        if is_near or _NOT_A_HOME.match(flat, found.end()):
            continue
        if word in _PERHAPS and at < 2 and not kinds:  # « Garage fermé » is no farm
            yield "perhaps", True
        kind = _KIND.get(word)
        # « Maison et garage » is a house, and « Balcon, parking » is what a home has. So is what
        # comes after its area: « 64 m² - cave - parking ».
        is_beside = before.endswith(" et ") or ("," in flat[: found.start()] and not kinds)
        is_beside |= kind is Kind.OTHER and bool(_AN_AREA_BEFORE.search(flat, 0, found.start()))
        if kind and not (kind in (Kind.LAND, Kind.OTHER) and is_beside):
            kinds.append(kind)
            others += [word] if kind is Kind.OTHER else []
    homes = set(kinds) - {Kind.LAND, Kind.OTHER}
    if homes and kinds[0] in (Kind.LAND, Kind.OTHER):  # « Local commercial, appartement »
        homes.add(kinds[0])
    for kind in homes:
        yield "kind", kind
    if Kind.LAND in kinds and not homes:
        yield "plot", True
    elif not homes:
        yield from (("other", word) for word in others)


def _kind(lines: list[tuple[str, Said]], told: Said, path: str) -> Kind | None:
    """The one that the words name, else the address of the listing. That of a description, « au
    pied d'un petit immeuble », only when nothing else says it."""
    fields = [words for _, words in lines if "description" not in words]
    if kinds := set().union(*(words.get("kind", ()) for words in fields)) or told["kind"]:
        return _only(kinds)
    named = next((_KIND[word] for word in re.findall("[a-z]+", path) if word in _KIND), None)
    if named not in (None, Kind.OTHER):
        return named
    if told["rooms"] or told["bedrooms"] or told["living_area"]:  # « T3 », « Parking »
        return Kind.HOUSE if told["perhaps"] else None
    # « 64 m² » above « Cave, parking » is a flat. « Garage » above « 15 m² » is one.
    names = ("perhaps", "plot", "other", "area")
    order = [name for words in fields for name in names if name in words]
    if order[:1] == ["other"]:
        # « Cave, parking » above « 64 m² » may be what a flat has: in a doubt, nothing is lost.
        is_large = max(told["area"], default=0) >= _LARGE_FOR_ONE
        return None if is_large and told["other"] <= _ANNEXES else Kind.OTHER
    return Kind.LAND if "plot" in order and order[0] != "perhaps" else None


def _is_a_rental(told: Said, forms: set[SaleForm], path: str) -> bool:
    if told["price"] or told["asked"] or told["plot"] or forms:
        return False
    if any(amount >= _SMALL for name in ("no price", "older", "limit") for amount in told[name]):
        return False  # one of them may be the price
    return bool(told["rental"] or told["rent"] or re.search(r"\b(?:locations?|louer)\b", path))


_NO_LETTER = re.compile(r"^[^\w«\"(]+")  # « 🏠 Maison »


def _title(lines: list[tuple[str, Said]]) -> str:
    """Of a row « Maison | 5 pièces | 279 500 € », only the cells that name the home."""
    for line, told in sorted(lines, key=lambda one: "description" in one[1]):
        if told.keys() & {"kind", "plot", "other", "perhaps", "rooms"}:
            cells = [cell for cell in line.split(" | ") if _names_a_home(simplified(cell))]
            return _NO_LETTER.sub("", " ".join(cells))[:_LONGEST_TITLE].strip(" -–—:,;|·•*")
    return ""


def _names_a_home(flat: str) -> bool:
    return bool([*_what(flat), *_counts(flat), *_areas(flat)])


# ---- Figures ----

_LEADER = re.compile(r"[._]{4,}| \.{2,3} ")  # « Chambres ........ 3 »
_CROSSED = re.compile("[✕✖✗✘❌🚫]\ufe0f?")  # « ❌ Ascenseur »
_EMOJI = re.compile("(?:(?![🔻📉✗])[\u2600-\u2793\ufe0f\U0001f000-\U0001faff])+")
_SQUARE_METRE = re.compile(r"(?<![a-z])m(?: ?2(?![0-9])|etres? carres?\b)")
_FIGURE = r"(?<![0-9a-z.,])(?:[0-9]{1,3}(?:[ .'][0-9]{3}){1,3}|[0-9]{1,9})(?:[.,][0-9]{1,2})?"
_AMOUNT = re.compile(rf"({_FIGURE}) ?(?:€|euros?\b|eur\b)")
_ROLES = [  # what stands just before an amount, or just after it. The first that fits
    (name, re.compile(before), re.compile(after or "(?!)"))
    for name, before, after in (
        (
            "a metre",
            r"(?:/|\b(?:prix|au|du|le|par)) ?m² ?[:=|]? ?$",
            r" ?(?:/|par|le|du|au)? ?m²",
        ),
        ("price", r"\b(?:inclus|compris)[a-z]*[^0-9€]{0,12}$", None),
        ("down", r"\bbouquet[^0-9€]{0,20}$", None),
        (
            "older",
            r"\b(?:ancien(?:nement| prix)|avant|initial[a-z]*|precedent[a-z]*|au lieu d[eu]|etait)"
            r"[^0-9€]{0,12}$|\b(?:passee?|baissee?)(?: [a-z ]{2,7}prix)? (?:de|d')[a-z ]{0,10}$"
            r"|\b(?:remise|reduction|rabais|economi[a-z]+)[^0-9€]{0,20}$"
            r"|(?:^|[ (|])[-–−]$|\([-–−] $|[↓▼↘⬇🔻📉] ?$",
            " ?(?:→|➔|➜|[-=]>)",
        ),
        (
            "no price",
            r"\b(?:honoraires|commission|frais|charges|taxes?|depot|provision|travaux|apport"
            r"|prets?|credit|emprunt[a-z]*|capital|mensualites?|estim[a-z]+|valeur|aides?|primes?"
            r"|depens[a-z]+|cout[a-z]*|investi[a-z]*|(?:moyen|median)(?:ne|e)?|compte[rz]"
            r"|autour des?|prix du marche|net vendeur|gagn[a-z]+|soit"
            r"|vendue?s?(?! (?:avec|en|equipe|libre|loue|meuble|sans))"
            r"|(?:premiere|prix de|offre de) (?:offre|depart|proposition))\b[^0-9€]{0,40}$"
            r"|\bavec ?$|\b(?:sus|options?|supplement|possib[a-z]+)\b[^0-9€]{0,30}$",
            r" ?(?:/|par) ?an\b| ?annuel|(?! ?(?:\+|hors|sans) ?(?:les )?(?:frais|droits) de)"
            r" ?(?:\+[0-9 ,.%]{0,8})?(?:d'|de |hors |sans |net )?"
            r"(?:(?:honoraires|frais(?: d'agence)?+)(?! (?:inclus|compris|(?:a la )?charge))"
            r"|commission|vendeur|apport|economi|remise|reduction)| ?de (?:charges|travaux)\b"
            r"| ?(?:de |d')(?:taxes?|impots?)\b"
            r"| ?(?:taxes?(?: fonciere)?+|impots?)\b(?! ?:? ?[0-9])"
            r"| ?(?:sur [0-9]{1,2} ans|en moyenne)\b",
        ),
        ("from", r"\b(?:a p(?:artir|\.)? ?d[eu]|des|depuis|premiers? prix) ?:? ?$", None),
        (
            "rent",
            r"\bloyer\b[^0-9€]{0,30}$",
            r" ?(?:/|par)? ?(?:mois|mensuel|semaine)",
        ),
        (
            "limit",
            r"(?:\b(?:jusqu'?a|max[a-z]*\.?|budget[^0-9€]{0,20}|(?:moins|plus|dessous) de|sous"
            r"|plafond|inferieur a|depass[a-z]+)|[<≤]) ?:? ?$",
            r" ?(?:(?:au )?maxi?(?:mum)?|mini?(?:mum)?|(?:et|ou|au) (?:moins|plus))\b"
            r"| ?(?:a|et) ?[0-9]{2,3}[ .]?[0-9]{3}(?! (?!eur|max)[a-z])",
        ),
    )
]
_OF_A_HOME = re.compile(r"\b(?:travaux|frais|charges|investi[a-z]*)\b[^0-9€]{0,40}$")
_OF_A_GARAGE = re.compile(  # « + parking 15 000 € », « Garage : 15 000 € »
    r"(?:[+] ?|\b(?:et|avec|dont) |(?:^|[|·•,;(–-] ?)(?=[a-z ]{4,40}[:=]))(?:une? |[1-9] )?"
    r"(?:places? (?:de )?)?(?:parkings?|garages?|box|caves?|stationnements?)(?: [a-z]{1,15}){0,2}"
    r" ?[:=]? ?$"
)
_THEIR_AMOUNT = re.compile(r" ?[:=(]? ?[0-9]")
_ITS_OWN = re.compile(r" ?(?:/|(?:par|du|au|le|de)\b|d')")  # « 2 495 €/m² 279 500 € »
_RANGE = re.compile(  # « de 200 000 à », « 200 000 - »
    r"(?:[0-9]{2,3}[ .][0-9]{3}|[0-9]{6,7}) ?(?:(?:€|euros?)? ?(?:a|et)|[-–/]) ?$"
)
_LIMIT = (  # « 4 pièces + », and not « 4 pièces + garage »
    r"(?:(?:au )?(?:maxi?|mini?)(?:mum)?\b|(?:et|ou|au) (?:plus|moins)\b|et ?[+]"
    r"|[+](?= ?(?:$|[|,;.·•)])))"
)
_NOTES = {
    "asked": re.compile(
        r"\bprix ?(?:de vente ?)?[:|(–-]? ?(?:(?:nous |me )?consulter|(?:sur|a la) demande"
        r"|a (?:consulter|definir)|non (?:communique|precise|renseigne|indique)|nc\b)"
        r"|(?:^|[|·•(–-] ?)(?:nous |me )?consulter(?: pour| ?(?:$|[|·•),;.]))"
    ),
    "limit": re.compile(  # « 100 m² min », « 4 pièces et plus », « Nantes et 20 km »
        rf"[0-9] ?(?:m²|pieces?|chambres?|p) ?{_LIMIT}|[0-9] ?[+] ?(?:pieces?|chambres?)"
        rf"|\b(?:{_LIMIT}|a partir de)[.]? ?:? ?[0-9]{{1,3}} ?(?:m²|p|c)"
        r"|(?:\bet|[+]) ?[0-9]{1,3} ?km\b(?! (?:de|du|des) (?!rayon))|\brayon de [0-9]"
    ),
}
"""What the whole of a line tells: a price that is not written, and what somebody looks for."""


def _amounts(flat: str) -> Iterator[tuple[str, float]]:
    """Each amount of a line, and what it is: « price », « rent », or what is no price at all."""
    end, was = 0, ""
    for found in _AMOUNT.finditer(flat):
        before, after = flat[end : found.start()][-80:], flat[found.end() : found.end() + 40]
        amount = number(found[1]) or 0
        # « Maison avec travaux 189 000 € » is not « Travaux : 30 000 € ».
        words = _OF_A_HOME.search(before) if amount >= _SMALL else None
        is_its_own = words is not None and _names_a_home(before[: words.start()])
        role, over = "", 0
        for name, left, right in _ROLES:
            beside = right.match(after)
            if beside or (left.search(before) and not (name == "no price" and is_its_own)):
                role = name
                # « 1 200 € de taxe foncière - 279 500 € »: these words are not about the next.
                # Those of « 268 750 € + honoraires : 10 750 € » are.
                if beside and (
                    _ITS_OWN.match(after) or not _THEIR_AMOUNT.match(after, beside.end())
                ):
                    over = beside.end()
                break
        if not role and was != "older" and _RANGE.search(flat[: found.start()][-20:]):
            role = "limit"
        if not role and amount < _A_GARAGE and _OF_A_GARAGE.search(before):
            role = "no price"
        if amount < _SMALL:  # « dès 199 € » is for something else
            role = {"": "rent", "price": "rent", "from": "no price"}.get(role, role)
        yield role or "price", amount
        end, was = found.end() + over, role


_BETWEEN = r"[|;•·\[\]()]|,(?![0-9])| [-–—/+*] "
_ITEMS, _ITEMS_AND_BETWEEN = re.compile(_BETWEEN), re.compile(f"({_BETWEEN})")
_AREA = re.compile(  # not « 1 ha 20 », nor « 1 hectare 20 ares »
    rf"(?<!ha )(?<!hectare )(?<!hectares )({_FIGURE}) ?(m²|(?:ha|hectares?|ares?)\b(?! ?[0-9]))"
)
_UNITS = {"m": 1, "h": 10_000, "a": 100}
_PARTS = (
    "sejour|salon|cuisine|pieces? (?:de vie|principale)|suite|garage|terrasse|balcon|loggia|cave"
    "|cellier|sous[- ]sol|grenier|combles|veranda|dependance|annexe|atelier|hangar|grange|cour"
    "|patio|piscine|mezzanine|bureau|(?<![0-9] )chambre|abri|local"
)
_BEFORE = re.compile(
    r".*\b(?:(?P<land_area>terrain|parcelle)|(?P<garden_area>jardin(?:et)?)"
    rf"|(?P<living_area>habitable|hab|carrez)|(?P<terr>terr)|(?P<part>{_PARTS}|totale|utile"
    r"|au sol))s?\b(?P<gap>[^0-9]{0,30})$"
)
_AFTER = re.compile(
    r" ?(?P<of>de |d')?(?:surface |loi )?(?:(?P<land_area>terrain|parcelle)"
    r"|(?P<garden_area>jardin)|(?P<living_area>habitable|hab|carrez)|(?P<terr>terr)"
    rf"|(?P<part>{_PARTS}|(?:au )?totale?|utile|au sol|plancher))s?\b"
)
_NAMES = ("land_area", "garden_area", "living_area", "terr", "part")
_A_PLOT = 100  # m². « Terr. 480 m² » is a plot, « terr. 12 m² » a terrace
_OF = re.compile(r"(?:\b(?:de|d'env[a-z]*)\.?|[:|]) ?$")
_FIRST = re.compile(r"\W*(?:[0-9]{1,2} |surface )?(?:(?:grande?|belle|petite?|double) )?")
_LABEL = re.compile(
    r"(?:surface|superficie)?(?: totale)?(?: (?:du|de la|de))? ?(?:terrain|parcelle|jardin"
    r"|habitable|carrez|utile)? ?:?"
)
_SIZES = re.compile(r"(?<![0-9a-z])([0-9]{2,4})(?: ?(?:a|et|/) ?|[-–])$")


def _areas(flat: str) -> Iterator[tuple[str, float]]:
    """Each area of a line, by what the words beside it call it. « Séjour de 42 m² » is left out:
    it is that of a part."""
    label = ""
    for item in _ITEMS.split(flat):
        found, end = list(_AREA.finditer(item)), 0
        for at, one in enumerate(found):
            before, after = f"{label}{item[end : one.start()]}"[-60:], item[one.end() :]
            is_last = at + 1 == len(found)
            size = number(one[1]) or 0
            name = "land_area" if one[2] != "m²" else _named(before, after, is_last, size)
            if name == "terr":
                name = "land_area" if size >= _A_PLOT else "part"
            if name != "part":
                for size in (one[1], *_SIZES.findall(before)[:1]):  # « de 45 à 78 m² »
                    yield name, (number(size) or 0) * _UNITS[one[2][0]]
            end = one.end()
        label = f"{item.strip()} | " if _LABEL.fullmatch(item.strip()) else ""


def _named(before: str, after: str, is_last: bool, size: float) -> str:
    """« 450 m² de terrain » by what comes after, « terrain 450 m² » by what comes before. Of a
    part of the home, or of nobody knows what: « part »."""
    found = _AFTER.match(after)
    if found and (found["of"] or is_last):
        return next(name for name in _NAMES if found[name])
    if found := _BEFORE.match(before):
        name = next(name for name in _NAMES if found[name])
        begins = _FIRST.fullmatch(before[: found.start("part")]) if found["part"] else True
        if begins or _OF.search(found["gap"]):
            return name
        # « Appartement avec balcon 64 m² » is a flat. « avec balcon 28 m² », « terrasse plein sud
        # 45 m² »: who knows?
        return "part" if size < _MOST_OF_A_PART or found["gap"].strip() else "area"
    is_a_storey = _OF_A_STOREY.search(before) and not _OF_A_FLAT.search(before)
    is_a_bedroom = size < _MOST_OF_A_PART and _OF_A_BEDROOM.search(before)
    is_a_part = is_a_storey or is_a_bedroom or _OF_WHAT.search(before) or _OF_A_PLOT.match(after)
    return "part" if is_a_part else "area"


_MOST_OF_A_PART = 40  # m²
_OF_WHAT = re.compile(
    r"\bsur (?:(?:ses|pres de|plus de|env[a-z]*\.?) )?$"
    r"|\b(?:avec|et|piece|espace|salle|extension)\b[^0-9]{3,40}\b(?:de|d'env[a-z]*)\.? ?$"
    r"|\b(?:avec|et) (?!dernier)[a-z' -]{3,25}$|\b(?:extension|salle a manger)(?: de)? ?$"
)
_OF_A_BEDROOM = re.compile(r"\bchambres? (?:de|d'env[a-z]*)\.? ?$")  # « 3 chambres de 12 m² »
_OF_A_STOREY = re.compile(r"\b(?:etage|rdc|rez-de-chaussee)(?: de| d'env[a-z]*\.?)? ?$")
_OF_A_FLAT = re.compile(  # all of it is there, and « maison à étage » says how it is built
    r"\b(?:appartement|appart|appt|studio|studette|duplex|triplex|[tf][1-9])\b|\ba etage ?$"
    r"|\b(?:dernier|(?:[2-9]|[1-9][0-9])(?: ?(?:eme|nd|e))?) etage ?$"
)
_OF_A_PLOT = re.compile(
    r" ?(?:clos|constructibles?|arbores?|boises?|(?:de |d')(?:terre|prairie|bois|pre)s?\b)"
)


_COUNT = r"(?<![0-9a-z,.])([0-9]{1,2})(?: ?(?:/|-|a|ou|et) ?([0-9]{1,2}))?"
_LABELLED = r"(?:\(s\))? ?(?:[:|] ?){1,2}([0-9]{1,2})(?= ?(?:$|[|;·•/)–—-]|,(?![0-9])|[a-z]+ ?:))"
_COUNTED = (
    (
        "rooms",
        re.compile(
            rf"{_COUNT} ?(?:pieces?|pces?|pcs?|p)\b"
            r"(?!\.? ?(?:de (?:vie|jour|reception|parking|stationnement)|a vivre|d'eau))"
        ),
    ),
    (
        "rooms",  # « T3 », « F4 bis », « type 2 », and not « tram T3 », « livraison T4 2027 » nor
        re.compile(  # « DPE F 3 chambres »
            r"(?<![a-z0-9])(?<!tram )(?<!tramway )(?<!ligne )(?<!proche )(?<!station )(?<!arret )"
            r"(?<!livraison )(?:type |[tf](?: (?![1-9] ?(?:ch|p)))?)([1-9])(?:/([1-9]))?(?: ?bis)?"
            r"(?![0-9a-z])(?! 20[0-9]{2}\b)"
        ),
    ),
    ("rooms", re.compile(rf"\bpieces?{_LABELLED}")),
    (
        "bedrooms",
        re.compile(
            rf"{_COUNT} ?(?:chambres?|chbres?|chb|ch)\b"
            r"(?!\.? ?(?::|possible|d'h"
            r"|(?:(?:au|en|sous(?: les)?) |a l')(?:rdc|rez|premier|1er|etage|sous|comble)))"
        ),
    ),
    ("bedrooms", re.compile(rf"\bchambres?{_LABELLED}")),
)


_NOT_ALL = re.compile(  # nor the rooms of the home: « DPE F 2 balcons »
    r"\b(?:possibilite(?: de)?|jusqu'a|(?:etage|chaussee|rdc) ?:|(?:dpe|ges|classe|energie) ?:?) ?$"
)


def _counts(flat: str) -> Iterator[tuple[str, int]]:
    """« 5 pièces », « T5 », « 3 ch. », « Chambres : 3 ». Both ends of « 4/5 pièces ». Not
    « possibilité 3 chambres », nor « étage : 3 chambres » and « 3 chambres à l'étage »: there
    may be others."""
    for name, words in _COUNTED:
        for found in words.finditer(flat):
            if not _NOT_ALL.search(flat[: found.start()][-30:]):
                for count in filter(None, found.groups()):
                    yield name, int(count)


_NAMES_A_FIGURE = re.compile(
    r"(?:(?:nombre|places?|surface|superficie)(?: totale)? (?:du |de la |de )?|classe |de )?"
    r"(?:pieces?|chambres?|terrain|parcelle|jardin|surface|superficie|sejour|m²|ha|etage"
    r"|salles? (?:de bains?|d'eau)|sdb|dpe|ges|energie|climat|photos?|annee|niveaux?|garages?"
    r"|parkings?|stationnement|€)(?: (?:habitables?|de terrain|totale?|utiles?))?(?: ?\(?m²\)?)?"
    r" ?:?"
)
_ONLY_A_FIGURE = re.compile(
    rf"{_FIGURE} ?(?:m²|ha|er|eme|e)?|[0-9]{{1,2}} ?/ ?[0-9]{{1,2}}|rdc|[a-g]"
)


def together(lines: Sequence[str]) -> list[str]:
    """The same lines, with a figure beside its name where one is above the other."""
    joined = pairs(lines)
    return [
        next_to(line, lines[at + 1]) if at in joined else line
        for at, line in enumerate(lines)
        if at - 1 not in joined
    ]


def is_a_label(text: str) -> bool:
    """« Pièces », « Surface : »: it says nothing without a figure."""
    return len(text) < 40 and _NAMES_A_FIGURE.fullmatch(simplified(text)) is not None


def pairs(lines: Sequence[str]) -> set[int]:
    """The lines that say nothing without the next: « 5 » above « pièces », « Terrain » above
    « 450 m² ». When a figure may go with the name above it as well as with the one below: none.
    Nor in « Pièces », « Chambres », « 5 », « 3 »."""
    found: set[int] = set()
    first, was, is_after_one = 0, "", False
    for at, line in enumerate([*lines, ""]):
        role = "name" if is_a_label(line) else ""
        if not role and len(line) < 40 and _ONLY_A_FIGURE.fullmatch(simplified(line)):
            role = "figure"
        if not role or role == was:  # « 5 », « pièces », « 3 », « chambres » are over
            is_one = (at - first) % 2 == 1
            if not is_one and not (is_after_one and role):
                found.update(range(first, at, 2))
            first, is_after_one = (at, is_one) if role else (at + 1, False)
        was = role
    return found


def next_to(one: str, two: str) -> str:
    """« 5 pièces », and « Terrain | 450 m² » as in a row of a table."""
    is_bare = is_a_label(one) and not one.rstrip().endswith(":")
    return f"{one} | {two}" if is_bare else f"{one} {two}"


# ---- Where it is ----

_CODE = re.compile(
    r"(?<![0-9])[0-9]{5}(?![0-9]| ?(?:€|euros?\b|eur\b|m²|(?:m2|km|vues?|visites?|annonces?)\b))",
    re.I,
)
_ONLY_A_CODE = re.compile(r"(?:code postal ?[:|]? ?)?[0-9]{5}")
_REFERENCE = re.compile(
    r"(?:\br[ée]f[a-zé]*[^|,;]{0,12}"
    r"|(?:\b(?:num[ée]ro|mandat|annonce|dossier|lot|id|cs|bp|rcs)|n°|#)\W{0,3})$",
    re.I,
)
_DEPARTMENT = re.compile(
    r"(?P<name>[^0-9()|]{2,80}?) ?\( ?(?P<code>2[ab]|[0-9]{2,3}) ?\)"
    r"|(?:^|[|(] ?)(?P<first>2[ab]|[0-9]{2}) ?[-–] ?(?P<then>[^0-9()|]{2,60})"
    r"|(?:^|[|,] ?)(?P<before>[^0-9()|,]{2,60}?),? ?[-–]? ?(?P<after>2[ab]|[0-9]{2})$",
    re.I,
)
_AT = re.compile(r"\b[àÀA] (?=([A-ZÀ-Ý][^0-9|()\[\],;:]{1,60}))")
_NOT_THERE = re.compile(  # « Face à Royan », « Accès direct à Nantes »
    r"\b(?:face|rapide(?:ment)?|direct(?:ement)?|acc[èe]s|facile(?:ment)?|proximit[ée]) $", re.I
)
_PIECES = re.compile(
    r"[|;:•·()\[\],]| [-–—/+] |\b(?:m[²2]|pi[èe]ces?|chambres?|[tf][1-9]|maison|appartement|villa"
    r"|studio|terrain) ",
    re.I,
)
_CENTRE = re.compile(r"[ -](?:hyper[ -]?)?centre(?:[ -]ville)?\b", re.I)
_A_PART = re.compile(  # or « Axe Angers - Cholet - Saumur », « Entre Nantes - Angers »
    r"\b(?i:quartier|secteur|r[ée]sidence|proche|gare|m[ée]tro|tram)\W*$|\b(?i:axe)\b"
    r"|\b[Ee]ntre [A-ZÀ-Ý]"
)
_IS_FAR = re.compile(  # what follows a town that the home is not in. « à 4 km » may be its own
    r"(?: ?\(?[0-9]{2,5}\)?)?[ (|:-]*(?:a )?[0-9]{1,3} ?(?:minutes?|min|mn)"
    r"(?: (?:en|a) [a-z]{3,8})?\)?(?: ?[|,;·•]|$)"
)
_NEAR = re.compile(  # what stands before the name of a town that is not that of the home
    r"\b(?:entre [^|,;]{2,40} et|vues? sur"
    r"|(?:proche|secteur|vers|proximite|pres|loin|pas|sud|nord|est|ouest"
    r"|(?:min|mn|minutes?|km)(?: a pied| en [a-z]{3,8})?(?: du centre(?:[ -]ville)?| de la gare)?"
    r"|pays|agglomeration|metropole|region|portes?|autour|alentours|environs"
    r"|peripherie|banlieue|limite|rue|route|avenue|boulevard|place)(?: d(?:es?|u|'))?)"
    r"(?:[ '-]?(?:l(?:a|es?|')|s(?:ain)?te?))*[ '-]*$"  # « du Mans », « de la Baule », « de St- »
)
_ITS_DEPARTMENT = re.compile(  # where its last words, or its only one, are a town too: « Loiré »
    r"\b(?:maine et loire|pas de calais|cotes d armor|seine saint denis|territoire de belfort"
    r"|gironde|correze|doubs|mayenne)$"
)
_FAR = 300  # letters of a line before the town that it names
_MOST_PLACES = 12  # parts of a line that may name one
_KNOWN = 1_000  # inhabitants of a town that is known by its name alone
_FAMOUS = 5_000  # and by the beginning of its name: « La Baule »
_GOES_ON = ("sur", "de", "du", "d", "l", "la", "le", "les", "en", "au", "saint")
_ALSO_WORDS = re.compile(
    "vue|loue|mer|jardin|campagne|montagne|ville|bourg|rue|sens|signes|monnaie|charge"
    "|plaisir|laterrasse|lecellier|vienne|mayenne|indre|correze|doubs|anjou|champagne"
)
"""Towns, and what a listing says of a home, or whole departments."""
_BEGINNINGS = {"l", "la", "le", "les", "saint", "sainte"}  # of a thousand names


def _places(line: str, towns: Towns) -> Iterator[tuple[str, Any]]:
    """The town that this line names. By its code or its department when it gives one, else by a
    name that no other town has."""
    found = [
        (town, code[0])
        for code in islice(_CODE.finditer(line), 4)
        if not _REFERENCE.search(line[: code.start()])
        and (town := _by_its_code(line[: code.start()], line[code.end() :], code[0], towns))
    ]
    for one in () if found else islice(_DEPARTMENT.finditer(line), 4):
        name = one["name"] or one["then"] or one["before"]
        code = (one["code"] or one["first"] or one["after"]).upper()
        if town := _by_its_department(name, code, towns):
            found.append((town, ""))
    found = [(town, code) for town, code in found if not _is_only_near(town, line)]
    pieces = [name for one in _PIECES.split(_CENTRE.sub("", line)) if (name := one.strip(" -–—*"))]
    before = ""
    for at, name in enumerate(() if found else pieces[:_MOST_PLACES]):
        after = " | ".join(pieces[at + 1 :])
        words = [
            there[1].split()[:6]
            for there in _AT.finditer(name)
            if not _NOT_THERE.search(name[: there.start()])
        ]
        runs = [" ".join(one[:size]) for one in words for size in range(len(one), 0, -1)]
        known = (_by_its_name(run, towns) for run in (name, *runs) if run[:1].isupper())
        is_elsewhere = _A_PART.search(before) or _IS_FAR.match(simplified(after))
        if not is_elsewhere and (town := next(filter(None, known), None)):
            found.append((town, ""))
        elif _is_shared(name, towns):
            yield "somewhere", name
        before = f"{before} {name}"
    for town, code in found:
        # « Paris 15e » is in Paris: its code says which part of it.
        whole = towns.get(town.part_of or "") if "Arrondissement" in town.name else None
        yield "town", (whole or town).name
        if code:
            yield "postcode", code
        elif whole or len(towns.named(town.name)) > 1:
            yield "insee", town.insee


def _is_only_near(town: Town, line: str) -> bool:
    """« À 10 min de Nantes (44) », « Proche du Mans », « Proche de St-Nazaire », « Nantes (44) à
    10 min ». Not « 12 rue de Nantes, 44300 Nantes »."""
    name = next((word for word in bare(town.name).split() if word not in _BEGINNINGS), "saint")
    *before, after = simplified(line).split(name)
    return bool(before) and (all(map(_NEAR.search, before)) or _IS_FAR.match(after) is not None)


def _by_its_code(before: str, after: str, code: str, towns: Towns) -> Town | None:
    """« Nantes Doulon 44300 », « 44300 Nantes », « Ancenis (44150) » for Ancenis-Saint-Géréon."""
    around = towns.named("", code)
    wholes = [town for one in around if one.part_of and (town := towns.get(one.part_of))]
    names = {name_key(town.name): town for town in (*around, *wholes)}
    left, right = bare(before[-60:]).split()[-6:], bare(after[:60]).split()[:6]
    runs = {
        name_key(" ".join(words[start:end]))
        for words in (left, right)
        for start in range(len(words))
        for end in range(start + 1, len(words) + 1)
    }
    exact = max(runs & names.keys(), key=len, default="")
    beside = [" ".join(left[start:]) for start in range(len(left))]
    beside += [" ".join(right[:end]) for end in range(len(right), 0, -1)]
    # « Saint-Rémy-de-Salers 15140 », once a town, is now a part of another one than Salers.
    for run in (run for run in beside if len(name_key(run)) > len(exact)):
        if run not in _BEGINNINGS:
            called = {insee for town in towns.named(run) for insee in (town.insee, town.part_of)}
            meant = [town for town in around if town.insee in called]
            if len(meant) == 1:
                return meant[0]
    if exact:
        return names[exact]
    # « Doulon 44300 »: all of this code is in Nantes. Not « Vertou 44300 ».
    if len(around) == 1 and not any(_by_its_name(run, towns) for run in beside):
        return around[0]
    return None


def _by_its_department(name: str, code: str, towns: Towns) -> Town | None:
    """« Centre-ville, Angers (49) »: the longest end of these words that is a town of there. In
    « Angers, Maine-et-Loire (49) », what comes before the name of the department."""
    words = _ITS_DEPARTMENT.sub("", bare(name)).split()[-6:]
    for run in (" ".join(words[start:]) for start in range(len(words))):
        meant = [town for town in towns.named(run) if town.insee.startswith(code)]
        if len(meant) == 1:
            return meant[0]
    return None


@lru_cache(maxsize=1024)
def _by_its_name(name: str, towns: Towns) -> Town | None:
    """« Nantes », and « La Baule » for La Baule-Escoublac. Not « Sainte-Luce »: that is how people
    call a larger one, « Sainte-Luce-sur-Loire »."""
    key, found = name_key(name), towns.named(name) if len(name) <= 60 else ()
    if len(found) != 1 or _ALSO_WORDS.fullmatch(key):
        return None
    town, is_whole = found[0], name_key(found[0].name) == key
    if town.population < (_KNOWN if is_whole else _FAMOUS):
        return None
    if not is_whole and " " not in bare(name):  # « Village », of « Village-Neuf »
        return None
    longer = (one for word in _GOES_ON for one in towns.named(f"{name} {word}"))
    return None if any(one.population > town.population for one in longer) else town


def _is_shared(name: str, towns: Towns) -> bool:
    """« Avrillé »: two towns have this name."""
    key = name_key(name)
    if len(name) > 60 or not name[:1].isupper() or _ALSO_WORDS.fullmatch(key):
        return False
    same = [town for town in towns.named(name) if name_key(town.name) == key]
    return len(same) > 1 and max(town.population for town in same) >= _KNOWN


# ---- What else a card may say ----

_AND = r"(?:^|[|,;·•(+/:] ?| [-–—] ?|\b(?:avec|et) )"
_SOME = "(?:(?:une?|[1-9]|belle?|beau|grande?|petite?|jolie?) )*"
_NO = (  # « Ascenseur : non ». « Ascenseur : NC » and « Jardin : non clos » say nothing sure
    r"(?P<no>(?:\(s\))? ?[:|] ?(?:(?:non|aucune?|0)\b(?! ?[a-z])"
    r"|(?P<unsaid>(?:non|aucune?|0|nc)\b|[-/])))?"
)
_ELSEWHERE = re.compile(
    r"\b(?:proche|proximite|pres|quartier|residence|a [0-9]+ ?(?:k?m|metres|mn|min[a-z]*|pas)"
    r"|a cote|communs?|commune|partagee?s?"
    r"|collecti[a-z]+|public|municipale?|possib[a-z]+|option|sus|separement|non inclus|prevue?"
    r"|a (?:creer|construire|prevoir|venir)|sauf|en (?:cours|projet|location)|votee?|apres travaux"
    r"|visiteurs?|gratuite?s?|faciles?|a la location|velos?|internet|transformee?s?)\b|✗"
)
"""In a line that says what is near the home, what it could have, or what it has not."""
_ANSWERS = re.compile(r"(?:oui \| )*(?:non|aucune?|0|nc)(?: \| (?:oui|non|aucune?|0|nc))*")


def _has(words: str) -> re.Pattern[str]:
    """« balcon », « avec balcon », « 2 balcons », « Balcon | Non », and not « vue sur jardin » nor
    « Les Terrasses »."""
    return re.compile(rf"{_AND}{_SOME}(?:{words})\b{_NO}")


_OUTDOORS = {
    OutdoorSpace.BALCONY: _has("balcons?"),
    OutdoorSpace.TERRACE: _has("(?:toit[ -])?terrasses?"),
    OutdoorSpace.LOGGIA: _has("loggias?"),
}
_STORAGE = {
    StorageRoom.CELLAR: _has("caves?(?! a vin)"),
    StorageRoom.BASEMENT: _has("sous[ -]sols?"),
    StorageRoom.ATTIC: _has("greniers?|combles amenageables"),
}
_GARDEN = _has(r"jardin(?:et)?(?! (?:des|du|d'|botanique))")
_POOL = _has("piscine")
_LIFT = _has("ascenseur|asc")
_NO_LIFT = re.compile(r"\b(?:sans |pas d'|s/ ?)asc(?:enseur)?\b")
_PARKED = re.compile(
    rf"{_AND}(?:(?P<count>[1-9]) |une? |grand |double )?"
    rf"(?:places? (?:de )?(?:parking|stationnement)|garages?|parkings?|box)\b{_NO}"
)
_STOREY = r"([0-9]{1,2})(?: ?(?:er|eme|nd|e))?"
_OUT_OF = r"(?: ?(?:/|sur) ?([0-9]{1,2})\b)"
_FLOOR = re.compile(  # and not « à l'étage : 3 chambres »
    r"\b(rdc|rez[ -]de[ -](?:chaussee|jardin))\b"
    rf"|\betage ?[:|]? ?{_STOREY}\b(?!(?:[.,][0-9]+)? ?(?:m²|ch\b|chambre|piece|p\b|suite|salle))"
    rf"|\b{_STOREY}(?:(?: et dernier)? et(?:age\b|\.)|{_OUT_OF} et(?:ages?\b|\.))"
)
_FLOORS = re.compile(
    rf"\b{_STOREY} etage{_OUT_OF}|\betage ?[:|]? ?{_STOREY}{_OUT_OF}"
    rf"|\b{_STOREY}{_OUT_OF} et(?:ages?\b|\.)"
)
_TOP = re.compile(r"\bdernier etage\b")
_GRADE = r" ?[:|]? ?(a\b(?! [a-z])|[b-g]\b(?!'))"  # not « DPE à venir »
_BOTH = r"\b(?:dpe|energie) ?/ ?(?:ges|climat)"  # « DPE / GES : D / B »
_ENERGY = re.compile(rf"(?:{_BOTH}|\b(?:dpe|energ[a-z]++)){_GRADE}")
_CLIMATE = re.compile(rf"(?:{_BOTH} ?:? ?[a-g] ?/|\b(?<!dpe/)(?<!dpe / )(?:ges|climat)){_GRADE}")
_NEW = re.compile(
    r"\b(?:vefa|programme neuf|(?:appartement|logement|maison|villa)(?: [tf][1-9])? neu(?:f|ve))\b"
    r"|(?:^|[|,·•] ?)neu(?:f|ve)(?: ?[|,·•]|$)"
)
_WALLS = re.compile(
    r"\b(?:maison|villa|pavillon)(?: [a-z]+)? (?:(?:semi[ -])?individuel|mitoyen|jumel)\w*"
    r"|(?:^|[|,·] ?)(?:non )?(?:mitoyen|jumel)\w*"
)
_ONE_LEVEL = re.compile(r"(?:\b(?:maison|villa|pavillon) |(?:^|[|,·•] ?))(?:de )?plain[ -]pied\b")
_BATHS = re.compile(r"(?<![0-9])([1-9]) ?(?:salles? (?:de bains?|d'eau|de douches?)|sdb|sde)\b")
_PHOTOS = re.compile(r"\b([0-9]{1,3}) photos?\b|\bphotos? ?[:|]{1,2} ?([0-9]{1,3})\b")
_BY = r"(?:vendeur ?:? ?|annonce |entre )?(?:vendue? |proposee? )?(?:de |par )?(?:un )?"
_PRIVATE = re.compile(rf"{_BY}particuliers?(?: a particuliers?)?")
_OWNER = re.compile(r"\bpar (?:une?|la|les?|des|sa|son|ses) (?:particulier|proprietaire)s?\b")
_BUSINESS = re.compile(rf"{_BY}pro(?:fessionnel)?\b(?!.*abstenir).*")
_SELLER = {(True, False): Seller.PRIVATE, (False, True): Seller.PROFESSIONAL}


def says_more(line: str) -> bool:
    """« Classe énergie : D », « Ascenseur »: a thing of the home that is not essential."""
    return bool(facts(Origin.ADDRESS, **_besides([simplified(line)], False)))


def _besides(lines: list[str], has_an_agency: bool) -> dict[str, Any]:
    """What these short lines say when nothing else could be meant."""
    text = " · ".join(
        line
        for line, below in pairwise([*lines, ""])
        if not (_ELSEWHERE.search(line) or _ANSWERS.fullmatch(below))  # « Ascenseur » above « Non »
    )
    items = [item.strip(" .") for item in _ITEMS.split(text)]

    def of(words: re.Pattern[str]) -> str | None:
        found = {next(filter(None, one.groups()), None) for one in words.finditer(text)}
        return found.pop() if len(found) == 1 else None

    def has(words: re.Pattern[str]) -> bool | None:
        found = words.search(text)
        return None if found is None or found["unsaid"] else not found["no"]

    parked = [int(one["count"] or 0) or True for one in _PARKED.finditer(text) if not one["no"]]
    walls = _WALLS.search(text)
    tops = {len(set(filter(None, one.groups()))) == 1 for one in _FLOORS.finditer(text)}
    is_private, is_business = (any(map(who.fullmatch, items)) for who in (_PRIVATE, _BUSINESS))
    is_private |= _OWNER.search(text) is not None
    is_business |= has_an_agency
    return {
        "outdoor_spaces": labels.ticked({name: has(words) for name, words in _OUTDOORS.items()}),
        "storage_rooms": labels.ticked({name: has(words) for name, words in _STORAGE.items()}),
        "garden": has(_GARDEN),
        "pool": has(_POOL),
        "lift": False if _NO_LIFT.search(text) else has(_LIFT),
        **labels.parking(*parked),
        "bathrooms": labels.total(*(int(one) for one in _BATHS.findall(text))),
        "floor": labels.floor(of(_FLOOR)),
        "top_floor": bool(_TOP.search(text)) or _only(tops),
        "energy_class": (of(_ENERGY) or "").upper(),
        "ghg_class": (of(_CLIMATE) or "").upper(),
        "newness": Newness.NEW if _NEW.search(text) else None,
        "detached": labels.detached(walls[0]) if walls else None,
        "single_level": bool(_ONE_LEVEL.search(text)) or None,
        "photo_count": of(_PHOTOS),
        "seller": _SELLER.get((is_private, is_business)),
    }
