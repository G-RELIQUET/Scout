"""The sentence of a listing that speaks of something no field settles, and the prices there.

Such a sentence is not an answer: « garage » may be there to say that there is none. Until Claude
has read the text, the user does, and is told where to look.
"""

import re
from collections.abc import Mapping

from scout.core.listing import SaleForm

SAID = "le texte dit :"
"""French. How a reason ends when the sentence of ``mention`` comes after it."""

_LONGEST = 120
"""Characters of a quote: two lines at most."""


def _any(*expressions: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{'|'.join(expressions)})\b", re.I)


_BY_NAME: Mapping[SaleForm, tuple[str, ...]] = {
    SaleForm.LIFE_ANNUITY: (
        "viagers?",
        "viag[èe]res?",
        "rentes? mensuelles?",
        r"(?:bouquets?|rentes?) ?(?::|de|d['’]environ)? ?\d+",  # not « bouquet de services »
        r"(?:cr[ée]di|d[ée]bi)renti\w+",
        "droit d['’]usage et d['’]habitation",  # not « droit d'usage d'une cour »
        "duh",
        "ventes? [àa] terme",
    ),
    SaleForm.BARE_OWNERSHIP: (
        "nue?s?[ -]propri[ée]t[ée]s?",
        r"nus?[ -]propri[ée]taires?",
        r"usufrui\w+",
        r"d[ée]membr\w+",
    ),
    SaleForm.AUCTION: (
        "ench[èe]res?",
        r"adjudica\w+",
        "ventes? (?:notariales? |immo[ -]?)?interactives?",
        "immo[ -]?interacti(?:f|ve)",
        "ventes? (?:judiciaires?|publiques?)",
        "mises? [àa] prix",
        "plus offrant",
        r"36 ?h(?:eures)?[ -]?immo",
        "appels? d['’]offres?",
        "premi[èe]re (?:offre|proposition) possible",
        "prix de premi[èe]re (?:offre|proposition)",
        "prix de pr[ée]sentation minimum",
        "ventes? sur offres?",
    ),
    SaleForm.TENANTED: (
        "(?:actuellement|bien|logement|vendue?s?) (?:lou|occup)[ée]e?s?"
        "(?! par (?:les?|ses|son|la) (?:propri|vendeu))",
        "locataires? en place",
        "(?:bail|baux) en cours",
    ),
    SaleForm.MANAGED_RESIDENCE: (
        "r[ée]sidences? (?:services?|(?:avec |de |[àa] )services|(?:de )?tourisme)",
        r"r[ée]sidences? (?:pour )?(?:s[ée]niors?|[ée]tudiant\w*|personnes [âa]g[ée]es)",
        "r[ée]sidences? (?:g[ée]r[ée]e|(?:para[ -]?)?h[ôo]teli[èe]re|m[ée]dicalis[ée]e)s?",
        # Not « proche d'une maison de retraite », nor « vendu pour départ en maison de retraite ».
        "(?:dans une?|chambres? (?:d['’]|en)) ?(?:ehpad|maison de retraite)",
        "(?:bail|baux) commercia(?:l|ux)",
    ),
}
"""Words that settle a kind of sale by themselves, wherever they are."""

OUTRIGHT: Mapping[SaleForm, re.Pattern[str]] = {
    form: _any(*words) for form, words in _BY_NAME.items()
}
"""Good for a text as it is written, and for one without accents nor capitals."""

_WORDS: Mapping[str, re.Pattern[str]] = {
    "detached": _any(
        "mitoyen(?:ne)?", "mitoyennet[ée]s?", "jumel[ée]e?", r"(?:semi|mi)[ -]indiv\w*"
    ),
    "newness": _any(
        "vefa",
        "programme neuf",
        "(?:appartement|b[âa]timent|construction|logement|maison|r[ée]sidence) neu(?:f|ve)",
        "futur ach[èe]vement",
    ),
    "condition": _any(
        "travaux",
        "bon [ée]tat",
        "refaite?s?",
        "restaur[ée]e?s?",
        r"r[ée]nov\w+",
        r"r[ée]habilit\w+",
        r"rafra[îi]ch\w+",
        "entretenue?s?",
    ),
    **OUTRIGHT,
    SaleForm.TENANTED: _any(
        *_BY_NAME[SaleForm.TENANTED], "lou[ée]e?s?", "locataires?", "loyers?", "bail", "baux"
    ),
    SaleForm.MANAGED_RESIDENCE: _any(
        *_BY_NAME[SaleForm.MANAGED_RESIDENCE], "ehpad", "maison de retraite", "lmnp"
    ),
    "condo_fees": _any(
        "charges (?:annuelles|courantes|mensuelles|trimestrielles|de copropri[ée]t[ée])",
        "budget pr[ée]visionnel",
    ),
    "living_area": _any("surface habitable", "habitables", "loi carrez"),
    "land_area": _any("terrains?", "parcelles?"),
    "rooms": _any(r"\d+ pi[èe]ces", r"[tf]\d"),
    "bedrooms": _any("chambres?"),
    "bathrooms": _any("salles? de (?:bains?|douches?)", "salles? d['’]eau"),
    "single_level": _any(
        "plain[ -]pied", "(?:chambre|suite) (?:au|en) (?:rdc|rez[ -]de[ -]chauss[ée]e)"
    ),
    "garden": _any("jardins?", "jardinet", "potager", "verger", "pelouse", "arbor[ée]e?"),
    "outdoor_spaces": _any("balcons?", "loggias?", "terrasses?"),
    "pool": _any("piscines?", "piscinable"),
    "orientations": _any(
        "(?<!auxquels ce bien est )expos[ée]e?s?",  # the law has every listing speak of risks
        "expositions?",
        "orient[ée]e?s?",
        "orientations?",
        "plein (?:sud|est|ouest)",
    ),
    "views": _any("vue (?:d[ée]gag[ée]e|imprenable|mer|panoramique|sur)", "vis[ -][àa][ -]vis"),
    "parking": _any("box", "carports?", "garages?", "parkings?", "stationnements?"),
    "storage_rooms": _any("caves?", "combles", "greniers?", "sous[ -]sols?"),
    "floor": _any("[ée]tages?", "rez[ -]de[ -]chauss[ée]e", "rdc"),
    "lift": _any("ascenseurs?"),
    "energy_class": _any(
        "dpe", r"(?:classe|[ée]tiquette) [ée]nerg\w+", "performance [ée]nerg[ée]tique"
    ),
    "ghg_class": _any("ges", "effet de serre"),
    "heating": _any(
        "chauffages?",
        "chaudi[èe]res?",
        "g[ée]othermie",
        "po[êe]les?",
        "pompe [àa] chaleur",
    ),
    "year_built": _any(
        r"(?:b[âa]ti|construit|datant|date|[ée]difi[ée])e?s? (?:de|des|du|en|dans)(?: ann[ée]es)?",
        r"ann[ée]es \d+",
        "ann[ée]e de construction",
    ),
}
"""By criterion, and for each kind of sale. Words that nearly always speak of it."""

_END = re.compile(r"[.!?;…](?=\s)|\s[•*–-](?=\s)|\n")


def mention(text: str, *of: str, outright: bool = False) -> str | None:
    """The first sentence of ``text`` that speaks of one of these. None when no word does.

    ``outright``: only the kinds of sale, by the words that settle them. They deserve a look
    even after a reading that found none.
    """
    plain, words = re.sub(r"[^\S\n]", " ", text), OUTRIGHT if outright else _WORDS
    found = [match for key in of if key in words for match in words[key].finditer(plain)]
    return _sentence(plain, min(found, key=re.Match.start)) if found else None


def _sentence(text: str, found: re.Match[str]) -> str:
    """The one that holds these words, cut between two others when it is long."""
    first = max((end.end() for end in _END.finditer(text, 0, found.start())), default=0)
    end = _END.search(text, found.end())
    last = end.start() + (text[end.start()] in ".!?;…") if end else len(text)
    room = max(_LONGEST - (found.end() - found.start()), 0) // 2
    cut_before, cut_after = "", ""
    if last - first > _LONGEST:
        if found.start() - first > room:
            first = text.find(" ", found.start() - room, found.start()) + 1 or found.start()
            cut_before = "… "
        if last - found.end() > room:
            last = max(text.rfind(" ", found.end(), found.end() + room), found.end())
            cut_after = " …"
    return cut_before + " ".join(text[first:last].split()) + cut_after


# --- Prices ---------------------------------------------------------------------------------

_THOUSANDS = (  # « 5 000 », « 300000 », « 1 250 000 ». No home is sold for less
    r"(?:(?:[5-9]|[0-9]{2,3})[ .,'’]?[0-9]{3}|[0-9]{1,3}(?:[ .,'’]?[0-9]{3}){2,3})(?![0-9])"
)
AN_AMOUNT = re.compile(
    rf"""
    (?<![0-9]) {_THOUSANDS} (?: [.,][0-9]{{1,2}} )? [ ]? (?: € | \ufffd | (?: euros? | eur ) \b )
    | (?: € | \b eur(?:os?)? ) [ ]? {_THOUSANDS}
    | [0-9]{{1,4}} [ ]? [km] (?: € | euros? \b )
    | \b prix \b [^0-9]{{0,30}} {_THOUSANDS}
    """,
    re.I | re.X,
)
"""One that a home may cost. For a text on a single line, with ordinary spaces."""
_FOR_A_METRE = re.compile(r" ?(?:/|par|le|du|au) ?m(?:²|2|[èe]tre)", re.I)


def prices_in(text: str) -> set[str]:
    """The figures of each price that a home may have in these lines. More than one: they speak of
    several homes, or of a price that has changed. « 5 200 €/m² » is none."""
    found = set()
    for line in (" ".join(line.split()) for line in text.splitlines()):
        for amount in AN_AMOUNT.finditer(line):
            if not (_FOR_A_METRE.search(amount[0]) or _FOR_A_METRE.match(line, amount.end())):
                found.add(re.sub(r"[.,][0-9]{1,2}(?![0-9])|[^0-9]", "", amount[0]))
    return found
