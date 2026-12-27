"""The words that prove a fact, gathered from real listings.

They are looked for in a *plain* text, without accents nor capitals: see ``proofs.Written``. A
word that is missing here costs a fact, and the page says that it is still to check. One that
says too little may discard a good home: « services » alone names no managed residence.

All of them are French: most of what a listing says in another language is still to check.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from scout.core.listing import (
    Heating,
    Kind,
    Newness,
    Orientation,
    OutdoorSpace,
    SaleForm,
    StorageRoom,
    Transaction,
)
from scout.core.mentions import OUTRIGHT


def any_of(*words: str) -> re.Pattern[str]:
    """Whole words, even right after a figure: « 2SDB »."""
    return re.compile(rf"(?<![^\W\d])(?:{'|'.join(words)})\b")


# --- What a home has, or not ------------------------------------------------------------------

_BATHROOMS = "salles? (?:de )?(?:d')?(?:bains?|douches?|eau)|douches?|sd[bde]"
_PARKING = r"box|carports?|garages?|parkings?|places?|stationne\w+"

THINGS: Mapping[str, re.Pattern[str]] = {
    "garden": any_of(
        r"(?<!rez de )(?<!rez-de-)jardin\w*(?! d'hiver)",
        "espaces? verts?",
        "exterieurs?",
        "parc",
        "pelouse",
        "potager",
        "terrain",
        "verger",
    ),
    "pool": any_of("bassin", "piscines?(?! municipale)"),
    "lift": any_of("asc", "ascenseurs?"),
    "parking_spaces": any_of(_PARKING),
    "storage_rooms": any_of(
        "caves?", "celliers?", "combles?", "greniers?", "rangements?", "sous[ -]?sols?"
    ),
    "outdoor_spaces": any_of("balcons?", "exterieurs?", "loggias?", "terrasses?"),
    "heating": any_of(r"chauff\w+", "chaudieres?", "radiateurs?"),
    "condo_fees": any_of("(?:charges?|frais|syndic)(?: de (?:la )?copropriete)?", "copropriete"),
    "bedrooms": any_of("chambres?"),
    "bathrooms": any_of(_BATHROOMS),
}
"""The names of what a listing may say that there is none of."""

COUNTED: Mapping[str, re.Pattern[str]] = {
    "rooms": any_of(
        r"[tf] ?\d{1,2}",
        r"(?:appartement|bien|logement|maison)s? (?:de )?type \d{1,2}",  # a socket has one too
        "p(?:ieces?|ces?)?",  # « 5 p », « 3P », « 8 pces »
        "studio",
        "chambres?",
        "salon",
        "sejour",
    ),
    "bedrooms": any_of(
        "ch(?:bres?)?", "chambres?", "couchages?", "espaces? (?:nuit|parental)", "suites?"
    ),
    "bathrooms": any_of(_BATHROOMS),
    "parking_spaces": any_of(_PARKING, "emplacements?", "vehicules?", "voitures?"),
}
"""What a count is about. « T4 » says nothing of the bedrooms."""

STUDIO = any_of("studio", "[tf] ?1(?: ?bis)?", "(?:1|une) piece(?! (?:a|de)| d')")
"""No bedroom at all."""


# --- One value among a few --------------------------------------------------------------------

_SHARES_A_WALL = (
    r"(?:semi|mi)[ -]?(?:individuel|mitoyen)\w*",
    r"mitoyen\w*",
    r"jumele\w*",
    "(?<!garage )(?:accole|adosse)e?s?",
    "en bande",
    "twin",
)

CHOICES: Mapping[str, Mapping[Any, re.Pattern[str]]] = {
    # « 400 m² arborés » say that there is a garden.
    "garden": {True: any_of(THINGS["garden"].pattern, r"arbor\w+", "fruitiers?", "parcelles?")},
    "pool": {True: THINGS["pool"]},
    "lift": {True: THINGS["lift"]},
    "detached": {
        True: any_of(
            # A « bien individuel » is outside a condominium, that is all.
            "(?<!mi[ -])(?<!bien )(?<!chauffage )individuel(?:le)?s?",
            r"(?:construction|maison|pavillon|villa) (?:\w+ )?independante?",
            "(?:4|quatre) (?:cotes|facades|faces)",
        ),
        False: any_of(*_SHARES_A_WALL, "(?<!bains )(?<!d'eau )(?<!garage )attenante? (?:a|au)"),
    },
    "single_level": {
        True: any_of(
            "pl(?:ai|ei)n[ -]?pieds?",
            "rdc",
            "rez[ -]de[ -](?:chaussee|jardin)",
            "un (?:seul )?niveau",
        ),
        False: any_of(
            "etages?",
            "niveaux",
            r"(?:demi|dernier|premier|second|\w{1,9}ieme)[ -]niveau",
            "au (?:1er|2 ?eme|2nd|deuxieme|premier|second)",
            r"combles|escaliers?|mansarde\w*|mezzanine|palier",
            "(?:du|tri)plex",
            r"r ?\+ ?\d",
            "sous (?:les )?toits?",
        ),
    },
    "top_floor": {
        True: any_of("attique", "dernier", "sous (?:les )?toits"),
        False: any_of("rdc", "rez[ -]de[ -](?:chaussee|jardin)"),
    },
    "newness": {
        Newness.NEW: any_of(
            r"(?:appartement|batiment|bien|construction|immeuble|logement|maison|pavillon"
            r"|programme|residence|villa|[tf] ?\d)s? neu(?:f|ve)s?",
            "vefa",
            "sur plans?",
            "jamais habitee?",
            "futur achevement",
            "en cours de construction",
            "livraison",
        ),
        Newness.EXISTING: any_of("ancien(?:ne)?s?", "epoque", "siecle"),
    },
    "transaction": {
        Transaction.RENT: any_of(
            "a louer",
            "charges comprises",
            "(?:co)?locations?",
            "loyers?",
            "par mois",
            "/ ?mois",
            "cc",
        ),
        Transaction.SALE: any_of("a vendre", "achat", "prix", "vend", "vente", "vendue?s?"),
    },
    "kind": {
        Kind.HOUSE: any_of(
            "bastide|batisse|chalet|chateau|chaumiere|demeure",
            "(?<!box )(?<!garage )(?<!parking )ferme|fermette",
            "hotel particulier|longere",
            r"maison\w*|manoir|mas|pavillon|propriete|villa",
        ),
        Kind.APARTMENT: any_of(r"appart(?:ement)?s?|app?ts?|duplex|loft|studio|triplex|[tf] ?\d"),
        Kind.LAND: any_of("parcelles?|terrains?"),
        # « Dans un petit immeuble », « au pied de l'immeuble »: a flat is in one.
        Kind.BUILDING: any_of("(?<!un )(?<!petit )(?<!l')(?<!cet )immeubles?"),
    },
}
"""A flag that has a single word is there, or said not to be."""

BELIEVED: Mapping[str, frozenset[Any]] = {
    "newness": frozenset({Newness.EXISTING}),  # « maison de 1930 »
    "transaction": frozenset({Transaction.SALE}),  # « 215 000 € »
    "kind": frozenset({Kind.OTHER}),  # « local commercial », « boutique »…
}
"""Values that other words may prove, as long as they name none of the above."""

A_BEDROOM = any_of("chambre", "suite")
"""One is enough on the ground floor. Several are often spread over the levels named next."""


# --- Its condition ----------------------------------------------------------------------------

_WORK_ON = (
    "(?:amenager|finir|moderniser|rafraichir|rebatir|refaire|rehabiliter|remettre|renover"
    "|reprendre|restaurer|retaper|revoir|terminer|transformer)"
)

_STILL_DUE = (
    r"(?:decorations?|embellissements?|peintures?|travaux) (?:\w+ ){0,5}?"
    "a (?:effectuer|faire|prevoir|realiser)"
)

WORKS = any_of(
    "travaux",
    _STILL_DUE,
    "finitions?|modernisation|rafraichissements?|renovations?",
    rf"a (?:\w+ment )?{_WORK_ON}",
    "(?:mise|remise|remettre) (?:au gout|en etat)",
    r"reconfort\w+",
    "dans son jus",
)
"""Something to do. « Rénovation » may be over, though: see the two others."""
TO_DO = any_of(
    rf"a (?:\w+ment )?{_WORK_ON}",
    _STILL_DUE,
    r"(?:necessit\w+|prevoir) (?!aucun|pas|plus)(?:\w+ ){0,3}?"
    "(?:rafraichissement|renovation|travaux)",
)
DONE = any_of(
    "(?:modernise|rafraichi|rehabilite|renove|restaure)e?s?",
    "refaite?s?",
    r"travaux (?:\w+ ){0,3}?(?:acheves|effectues|faits|realises|recents|termines)",
    "etat (?:general )?(?:excellent|impeccable|irreprochable|neuf|parfait)",
    "(?:bon|excellent|parfait) etat",
    "entretenue?s?",
)


# --- Several values at once -------------------------------------------------------------------

_WARMS = r"(?:chaudieres?|chauff\w{0,6}|convecteurs?|energie|planchers?|radiateurs?|systeme)"
_ALONG = r"[^.,;]{0,60}?"
_BESIDE = "(?: ?[/&,-] ?| et | ou | )"

LISTS: Mapping[str, Mapping[Any, re.Pattern[str]]] = {
    "heating": {
        Heating.GAS: any_of(r"\w{0,3}gaz(?! a effet)"),  # « ccgaz », not that of a greenhouse
        Heating.HEAT_PUMP: any_of(
            "pompes? a chaleur",
            "pac",
            r"(?:aero|geo)thermi\w+",
            r"clim\w* reversibles?",
            "air ?[/-]? ?(?:air|eau)",
        ),
        # Shutters and gates are electric too, and a terrace is made of wood.
        Heating.ELECTRIC: any_of(
            rf"{_WARMS}{_ALONG}electri\w+",
            r"tout electri\w+",
            r"electri\w+ (?:collectif|individuel)",
            "convecteurs?",
        ),
        Heating.WOOD: any_of(
            rf"{_WARMS}{_ALONG} bois",
            "feux? de bois",
            "cheminees?|granules?|inserts?|pellets?|poeles?",
        ),
        Heating.COLLECTIVE: any_of(
            rf"{_WARMS}{_ALONG}collecti\w+", "chauffage urbain", "reseau de chaleur"
        ),
        Heating.OTHER: any_of(
            "butane|charbon|fioul|fuel|mazout|petrole|propane", "solaires?", "photovoltaique"
        ),
    },
    "orientations": {
        Orientation.NORTH: any_of("nord"),
        # « Est » is a verb too: it needs another direction beside it, or what faces it.
        Orientation.EAST: any_of(
            rf"(?:nord|ouest|sud){_BESIDE}est",
            rf"est{_BESIDE}(?:nord|ouest|sud)",
            r"(?:expos\w*|orient\w*|plein|cote|facade|a l'|vers l')(?: [:\w]+){0,2}? ?est",
            "levant",
        ),
        Orientation.SOUTH: any_of("midi", "sud"),
        Orientation.WEST: any_of("couchant", "ouest"),
    },
    "outdoor_spaces": {
        OutdoorSpace.BALCONY: any_of("balcon(?:net)?s?"),
        OutdoorSpace.TERRACE: any_of("terrasses?", "patio", "roof[ -]?top", "solarium"),
        OutdoorSpace.LOGGIA: any_of("loggias?"),
    },
    "storage_rooms": {
        StorageRoom.CELLAR: any_of("caves?", "caveau", "celliers?"),
        StorageRoom.BASEMENT: any_of("sous[ -]?sols?"),
        StorageRoom.ATTIC: any_of("combles?", "greniers?", "soupentes?", "sous (?:les )?toits?"),
    },
}
"""« Views » is not here: no home is discarded for the wrong one."""


# --- The kind of sale -------------------------------------------------------------------------

SALES: Mapping[SaleForm, re.Pattern[str]] = {
    **OUTRIGHT,
    # Good enough once Claude says so. Neither « peut être loué » nor « a été loué ».
    SaleForm.TENANTED: any_of(
        OUTRIGHT[SaleForm.TENANTED].pattern,
        "(?<!etre )(?<!ete )(?<!etait )(?<!anciennement )(?<!precedemment )louee?s?",
        r"locataires? (?:\w+ ){0,2}?(?:actuels?|depuis|presents?)",
        "loyers? (?:actuels?|encaisses?|en cours|percus?)",
        r"(?:bail|baux) (?:de \w+ ans|depuis|jusqu|signes?)",
    ),
    SaleForm.MANAGED_RESIDENCE: any_of(
        OUTRIGHT[SaleForm.MANAGED_RESIDENCE].pattern,
        "ehpad",
        "maison de retraite",
        "residences? de vacances",
    ),
}
"""What the proof of each of these sales can't do without. One proves nothing of another."""

ABOUT_SALES: Mapping[SaleForm, re.Pattern[str]] = {
    SaleForm.LIFE_ANNUITY: any_of(r"viag\w+", "bouquets?", "rentes?"),
    SaleForm.BARE_OWNERSHIP: any_of(r"nue?s?[ -]propri\w+", r"usufrui\w+", r"demembr\w+"),
    SaleForm.AUCTION: any_of("encheres?", r"adjudica\w+", r"interacti\w+"),
    SaleForm.TENANTED: any_of(
        "louee?s?", r"locati\w+", "locataires?", "bail", "baux", "loyers?", r"occup\w+"
    ),
    SaleForm.MANAGED_RESIDENCE: any_of("residences?", "bail commercial", r"gestion\w*"),
}
"""Wider, for what a listing says that it is not: « libre de tout locataire »."""

GRAVE: Sequence[tuple[re.Pattern[str], re.Pattern[str]]] = (
    (any_of(*_SHARES_A_WALL), CHOICES["detached"][False]),
    *((words, any_of(words.pattern, ABOUT_SALES[form].pattern)) for form, words in SALES.items()),
)
"""What Claude is told never to leave out of its sentence, and the words that allow it to say so.
It sometimes lends a home what its neighbours in the question have."""


# --- Around a word ----------------------------------------------------------------------------


def _just_before(*words: str) -> re.Pattern[str]:
    """One of these words, then nothing that changes what they are about."""
    link = (
        "aucune?|de|des|du|d'|en|la|le|les|l'|tout\\w*|une?|a|au|par|y|encore|meme|actuellement"
        "|(?:autre|grand|grande|moindre|petit|petite|reel|reelle|veritable|vrai|vraie)s?"
        "|(?:emplacement|espace|place|regime|statut|systeme)s?"
        "|(?:desservi|dote|equipe|ete|mis|pourvu|soumis|vendu)e?s?|vente"
        "|ajouter|amenager|avoir|construire|creer|faire|installer|realiser"
        "|construction|creation|installation"
    )
    link = rf"(?:[ -]|(?<='))(?:{link})(?:(?<=')|(?!\w))"
    return re.compile(rf"\b(?:{'|'.join(words)})(?:{link})*(?:[ -]|(?<='))$")


_STEPS = r"(?:deux|quelques|\d) pas"

REFUSED = _just_before(
    r"(?<!deux )(?<!quelques )(?<!\d )pas",
    "absence|aucune?s?|denuee?s?|depourvue?s?|hors|jamais|ni|non|sans",
    "n'(?:est|etait) plus",
    "libres?(?= d)",
    r"speciali\w+(?: dans)?",
)
"""« Aucune place de », « non desservi par un », « libre de tout ». In « aucun vis-à-vis, grand
jardin », the refusal is about something else."""
NONE_AFTER = re.compile(
    r" ?[:=] ?(?:0|aucune?|neant|s'abstenir"
    r"|non(?! (?:atten|boxe|clos|communiqu|connu|couver|ferme|precis|renseign)))\b"
    r"| ?- ?(?:0|aucune?|neant|non)(?= ?(?:$|[,.;|/)]))"
    r"| (?:0|non)(?= ?(?:$|[,.;|/]))"
    r"| ?\(non\)| s'abstenir\b"
)
"""« Ascenseur : non », « garage : 0 »."""
YES_AFTER = re.compile(r" ?(?:[:=-] ?|\()oui\b")

NOT_YET = _just_before(
    "options?|possibilites?|possibles?|potentiel|projets?",
    rf"min|minutes?|mn|pres|proches?|proximite|voisine?|{_STEPS}",
)
"""« Possibilité de piscine », « à deux pas d'un parc »: a plan, or what others have."""
STILL_TO_COME = re.compile(
    r" ?\(?(?:a (?:construire|creer|prevoir)|en (?:option|supplement|sus)|envisageables?"
    r"|non (?:compris|inclus)\w*|possibles?(?! (?:\d|une?\b))|realisables?)\b"
)
"""« Garage à créer ». In « 3 chambres possible 4ème », the three of them are there."""


# --- Around a figure --------------------------------------------------------------------------

AREA_OF = re.compile(
    r"\b(?:(?P<living_area>appartement|carrez|construction|demeure|habitables?|habitation|immeuble"
    r"|logement|longere|maison|pavillon|studio|villa)"
    r"|(?P<land_area>foncier|parcelles?|terrains?)"
    r"|(?P<garden_area>espaces? verts?|exterieurs?|jardin\w*|parc|pelouse|potager|verger)"
    r"|(?P<part>atelier|balcon|buanderie|bureau|cave|cellier|chambre|combles|cour|cuisine"
    r"|dependances?|entree|garage|grange|grenier|hall|hangar|loggia|mezzanine|patio"
    r"|piece (?:a vivre|de vie|d'eau|principale)|piscine|salle|salon|sejour|sous[ -]?sol|suite"
    r"|terrasse|veranda))\b"
)
"""Whose area it is. In « 3 chambres 90 m² », the rooms say nothing of the figure."""

YEAR_OF = re.compile(
    r"\b(?:(?P<home>bati\w*|construction|construi\w+|dat(?:ant|ee?s?)|edifi\w+|epoque"
    r"|erige\w*|immeuble|longere|maison|pavillon|residence|villa)"
    r"|(?P<work>(?:achete|agrandi|change|effectue|installe|isole|loue|modernise|pose|rafraichi"
    r"|raval|realise|refai|rehabilit|remplace|renov|restaur)\w*)(?P<of> de(?:s annees)?(?= ?$))?"
    r"|(?P<part>bail|ballon|charges|chaudiere|chauffage|cuisine|diagnostic|dpe|electricite"
    r"|extension|facade|fenetres?|isolation|loyers?|menuiseries?|pac|piscine|poele|pompe"
    r"|portail|salle|taxe|toit|toiture|travaux|veranda))\b"
)
"""What a year is about: a house « rénovée de 1930 » is of 1930, not one « rénovée en 2019 »."""
