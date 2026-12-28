"""French words for what the pages show: the facts of a listing, its title, its town."""

from collections.abc import Callable, Mapping, Sequence, Set
from enum import StrEnum
from typing import Any

from scout.core.french import bare, euros, number
from scout.core.home import OF_THE_LISTING
from scout.core.listing import LABELS, Fact, Facts, Kind, Listing, Origin, strongest
from scout.core.mentions import SAID
from scout.core.pairs import Judge
from scout.core.portals import BY_KEY
from scout.core.public import Service
from scout.core.state import Texts
from scout.dashboard.schemas import FactLine
from scout.store.homes import Joined

_ORIGINS = {
    Origin.FIELD: "champ de l'annonce",
    Origin.TEXT: "lu dans le texte",
    Origin.WORDS: "lu dans le texte",
    Origin.ADDRESS: "liste du site",
    Origin.PUBLIC: "données publiques",
}
_CONTRACTED = {"Le": "du", "Les": "des"}


ASKED_BY_THE_SITE = {
    Texts.NOT_BY_AI: "Ce site demande que ses textes ne soient pas lus par une IA. Scout ne les"
    " donne donc pas à Claude, et ces annonces n'ont pas de résumé.",
    Texts.EXTRACT: "Ce site demande que ses textes ne soient ni recopiés en entier, ni lus par une"
    " IA. Scout n'en montre donc que le début, avec une photo, et ne les donne pas à Claude.",
}
SERVICES = {
    Service.TRIPS: (
        "Trajets",
        "Le temps pour venir de chaque bien aux adresses qui comptent pour vous.",
        "L'IGN voit ces adresses, sans leur nom. Quand une carte s'affiche, sur une fiche par"
        " exemple, il en voit aussi la zone.",
    ),
    Service.SALES: (
        "Ventes passées",
        "Le prix de chaque bien, comparé aux ventes récentes de sa commune.",
        "Le service de l'État voit les communes, et jamais les biens que vous regardez.",
    ),
    Service.RISKS: (
        "Risques",
        "Inondation, sols argileux et pollution autour de chaque bien.",
        "Géorisques voit où est chaque bien, à cent mètres près, ou seulement sa commune.",
    ),
}
"""In « Sources »: the name of each public service, what it is for, and what it sees."""

UNDER_THE_TEXT = {
    Texts.NOT_BY_AI: "Claude ne l'a pas lue : ce site demande que ses textes ne soient pas lus par"
    " une IA.",
    Texts.EXTRACT: "Scout n'en montre que le début, comme ce site le demande. La suite est sur la"
    " page de l'annonce.",
}
"""In « Sources », then under a description. Nothing for ``Texts.FREE``."""
_EXTRACT = 300  # letters


def extract(text: str) -> str:
    """Its first lines, up to a whole word."""
    if len(text) <= _EXTRACT:
        return text
    begin = text[:_EXTRACT]
    return (begin.rpartition(" ")[0] or begin).rstrip(_MARKS + ".\n") + "…"


def unquoted(reason: str) -> str:
    """The same reason, when its site asks not to show the sentence that comes after it."""
    begin = reason.removesuffix(f", {SAID}")
    if begin == reason:
        return reason
    return f"{begin} sur la page de l'annonce, la suite du texte en parle"


def together(why: Joined | None) -> str | None:
    """Why a listing is shown with another one: « Même terrain de 812 m², même DPE (D). »"""
    if why is None:
        return None
    if why.judge is Judge.USER:
        return "Vous l'avez remise avec ce bien."
    words = ", ".join(why.reasons)
    if why.judge is Judge.CLAUDE:
        return f"D'après Claude : {words}." if words else "D'après Claude, c'est le même bien."
    return f"{words[0].upper()}{words[1:]}." if words else None


def outside(right_kind: Sequence[bool]) -> str:
    """Why no active search looks at a home: one line for each, true when its kind would do."""
    if not right_kind:
        return "Aucune de vos recherches n'est active."
    if not any(right_kind):
        return "Vous ne cherchez pas ce type de bien."
    if not all(right_kind):
        return "Aucune de vos recherches ne vise ce type de bien à cet endroit."
    zone = "votre zone" if len(right_kind) == 1 else "les zones de vos recherches"
    return f"Cette commune n'est pas dans {zone}."


def _yes_or_no(value: bool) -> str:
    return "oui" if value else "non"


def _area(value: float) -> str:
    return f"{number(value)}\u202fm²"


def _floor(value: int) -> str:
    return str(value) if value else "rez-de-chaussée"


def _choice(value: StrEnum) -> str:
    return LABELS[value]


def _choices(values: frozenset[StrEnum]) -> str:
    """« sud, ouest », always in the same order. Empty means « stated: none »."""
    ranked = sorted(values, key=lambda value: list(type(value)).index(value))
    return ", ".join(map(_choice, ranked)) or "non"


FACTS: Mapping[str, tuple[str, Callable[[Any], str]]] = {
    "price": ("Prix", euros),
    "condo_fees": ("Charges de copropriété", lambda value: f"{euros(value)} par an"),
    "living_area": ("Surface habitable", _area),
    "land_area": ("Surface du terrain", _area),
    "rooms": ("Pièces", number),
    "bedrooms": ("Chambres", number),
    "bathrooms": ("Salles de bain ou d'eau", number),
    "single_level": ("Plain-pied, ou chambre au rez-de-chaussée", _yes_or_no),
    "floor": ("Étage", _floor),
    "top_floor": ("Dernier étage", _yes_or_no),
    "lift": ("Ascenseur", _yes_or_no),
    "energy_class": ("DPE", _choice),
    "ghg_class": ("GES", _choice),
    "heating": ("Chauffage", _choices),
    "garden": ("Jardin", _yes_or_no),
    "garden_area": ("Surface du jardin", _area),
    "outdoor_spaces": ("Balcon, terrasse, loggia", _choices),
    "pool": ("Piscine", _yes_or_no),
    "orientations": ("Exposition", _choices),
    "views": ("Vue", _choices),
    "parking": ("Garage, parking, box", _yes_or_no),
    "parking_spaces": ("Places de stationnement", number),
    "storage_rooms": ("Cave, sous-sol, grenier", _choices),
    "kind": ("Type de bien", _choice),
    "detached": ("Maison individuelle", _yes_or_no),
    "sale_forms": ("Type de vente", lambda forms: _choices(forms) if forms else "classique"),
    "condition": ("État", _choice),
    "year_built": ("Année de construction", str),
    "newness": ("Ancien ou neuf", _choice),
    "seller": ("Vendeur", _choice),
    "photo_count": ("Photos", number),
}
"""The name of each fact and how to write it, in the order that a buyer looks at them.

Left out on purpose: the town and its postcode, for the page starts with them, the transaction,
for Scout only follows sales, and ``insee``, ``latitude`` and ``longitude``. These only help Scout
to place the property, often in the middle of its town, and would pass for its address. So is
``sale_unsure``: it is a doubt, that the criterion on the kind of sale tells.
"""


def facts(
    listings: Sequence[Listing], names: Mapping[int, str], may_quote: Callable[[str], bool]
) -> list[FactLine]:
    """One line for each fact that these listings of a home state. They are ``in_order``.

    When two origins give it, the most trusted one. When two listings do, the first one, that
    speaks for the home, and beside it what those still online say instead. ``names``, by
    listing, tells one from the other. ``may_quote``: whether these words may be shown.
    """
    known, lines = [(one, strongest(one.facts)) for one in listings], []
    for name, (label, write) in FACTS.items():
        stated = [(one, said[name]) for one, said in known if name in said]
        if not stated:
            continue
        (first, fact), *others = stated
        text = write(fact.value)
        instead = [
            (names[one.id], write(other.value))
            for one, other in others
            if one.withdrawn_at is None and name not in OF_THE_LISTING
        ]
        lines.append(
            FactLine(
                name=name,
                label=label,
                text=text,
                origin=_origin(fact, first, None if first is listings[0] else names[first.id]),
                quote=fact.quote if fact.quote and may_quote(fact.quote) else None,
                others=[f"{site} : {words}" for site, words in instead if words != text],
            )
        )
    return lines


def _origin(fact: Fact, one: Listing, name: str | None) -> str:
    """``name``: that of the listing which states it, unless it is the one that speaks for the
    home."""
    usual = _ORIGINS[fact.origin]
    if fact.origin is Origin.ADDRESS and one.source in BY_KEY:  # the only list that Scout sees
        usual = "alerte du site"
    if name is None:
        return usual
    where = f"annonce sur {name}"
    if one.withdrawn_at is not None:
        where += ", plus en ligne"
    return where if fact.origin is Origin.FIELD else f"{usual}, {where}"


def title(listing: Listing) -> str:
    """What the site calls it, else « Maison ».

    Without the town, the areas and the rooms at its end, when they are those that the page writes
    just below: « Maison à vendre 5 pièces 120 m² Nantes (44000) » gives « Maison ».
    """
    words = listing.title.split()
    if bare(" ".join(words[:2])) == "a vendre":
        words = words[2:]
    plain = [bare(word) for word in words]
    first = next((rank for rank, word in enumerate(plain) if word), len(plain))
    words, plain = words[first:], plain[first:]  # « À vendre : maison » starts at « maison »
    below = _below(listing.known)
    end = kept = len(words)
    while end := _before(plain, end, below):
        alone = end == 1 and plain[0] in _NAMES
        if alone or words[end] in _JOINTS or words[end - 1][-1] in _MARKS:
            kept = end
    if kept < len(words):
        name = " ".join(words[:kept]).rstrip(_MARKS)
        return name.capitalize() if bare(name) in _NAMES else name[0].upper() + name[1:]
    kind = listing.known.kind
    return listing.title.strip(_MARKS) or (
        "Bien" if kind in (None, Kind.OTHER) else LABELS[kind].capitalize()
    )


_NAMES = frozenset(("maison", "villa", "appartement", "studio", "terrain", "immeuble"))
_MARKS = " ,;:-–|"
_JOINTS = frozenset(("à", *_MARKS))  # « Maison de ville à Nantes », never « près de Nantes »
_LONGEST = 8  # words: « Saint Remy en Bouzemont Saint Genest et Isson »


def _before(plain: Sequence[str], end: int, below: Set[str]) -> int:
    """Where the words that end there and that the page writes below start. 0: there are none.

    Never a pattern that repeats itself: a title made for it would hold the page for ever.
    """
    for start in range(max(1, end - _LONGEST), end):
        if " ".join(filter(None, plain[start:end])) in below:
            return start
    return 0


def _below(known: Facts) -> Set[str]:
    """What the page writes under the title, in the words of ``bare``. A mark alone says nothing."""
    said = {"", "a", "a vendre", bare(known.city or ""), bare(known.postcode or "")}
    for area in filter(None, (known.living_area, known.land_area)):
        for figure in (bare(number(area)), f"{area:.0f}"):
            said |= {f"{figure} m2", f"{figure}m2"}
    if known.rooms:
        said |= {f"{known.rooms} {word}" for word in ("piece", "pieces")}
        said |= {f"{letter}{known.rooms}" for letter in "tf"}
    if known.bedrooms:
        said |= {f"{known.bedrooms} {word}" for word in ("chambre", "chambres")}
    return said


def of(place: str) -> str:
    """« de Nantes », « d'Angers », « du Mans », « des Sables-d'Olonne »."""
    article, _, rest = place.partition(" ")
    if article in _CONTRACTED:
        return f"{_CONTRACTED[article]} {rest}"
    return f"d'{place}" if bare(place)[:1] in tuple("aeiouy") else f"de {place}"
