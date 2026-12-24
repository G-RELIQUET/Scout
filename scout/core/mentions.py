"""The sentence of a listing that speaks of something no field settles.

It is not an answer: « garage » may be there to say that there is none. Until Claude reads
the texts (milestone 4), the user does, and is told where to look.
"""

import re
from collections.abc import Mapping

from scout.core.listing import SaleForm

_LONGEST = 120
"""Characters of a quote: two lines at most."""


def _any(*expressions: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{'|'.join(expressions)})\b", re.I)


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
    SaleForm.LIFE_ANNUITY: _any("viagers?", "viag[èe]re"),
    SaleForm.BARE_OWNERSHIP: _any("nue[ -]propri[ée]t[ée]", "usufruit"),
    SaleForm.AUCTION: _any("ench[èe]res?", "adjudication", "vente (?:notariale )?interactive"),
    SaleForm.TENANTED: _any(
        "lou[ée]e?s?",
        "locataires?",
        "loyers?",
        "bail",
        "(?:actuellement|bien|logement|vendue?s?) occup[ée]e?s?",
    ),
    SaleForm.MANAGED_RESIDENCE: _any(
        r"r[ée]sidence (?:avec |de |pour )?(?:services?|s[ée]niors?|tourisme|[ée]tudiant\w*)",
        "r[ée]sidence (?:g[ée]r[ée]e|h[ôo]teli[èe]re)",
        "bail commercial",
        "ehpad",
        "lmnp",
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


def mention(text: str, *of: str) -> str | None:
    """The first sentence of ``text`` that speaks of one of these. None when no word does."""
    plain = re.sub(r"[^\S\n]", " ", text)
    found = [match for key in of if key in _WORDS for match in _WORDS[key].finditer(plain)]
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
