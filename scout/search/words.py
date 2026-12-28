"""What a listing says in so many words, found without Claude.

Only what a fixed expression settles: « maison semi-individuelle ». The rest of a description
has to be understood, and that is Claude's work. Claude is trusted more: when both answer,
its answer wins, except on the kinds of sale. Those add up: see ``strongest``.
"""

import re
from dataclasses import replace
from functools import cache
from itertools import pairwise

from scout.core.french import bare
from scout.core.listing import Fact, Kind, ListingDraft, Origin, SaleForm
from scout.core.mentions import AN_AMOUNT, OUTRIGHT
from scout.search.sources.text import number

_SPACE = r"[ \u00a0\u202f]++"
_HOUSE = r"""
    \b (?<!aucune[ ]) (?<!pas[ ]de[ ]) (?<!sans[ ]) (?<!proche[ ])
    (?<!deuxi[èe]me[ ]) (?<!seconde[ ]) (?<!autre[ ])
    (?: maison | villa | pavillon | habitation | construction | demeure | b[âa]tisse
      | long[èe]re | fermette )
"""
# What may come in between and still speak of the house. A closed list: « maison T4 chauffage
# individuel » or « maison nullement mitoyenne » must not be read the wrong way round.
_STILL_THE_HOUSE = rf"""
    (?: ,? {_SPACE}
        (?: de {_SPACE} (?: ville | village | bourg | ma[îi]tre | famille | caract[èe]re )
          | (?: de {_SPACE} )? plain[ -]pied
          | (?: de {_SPACE} | des {_SPACE} ann[ée]es {_SPACE} )? \d{{1,4}}
            (?: (?:{_SPACE})? (?: m² | m2 | pi[èe]ces? ) )?
          | [tf] \d{{1,2}}
          | d['’] (?: architecte | habitation | [ée]poque )
          | en {_SPACE} (?: briques? | pierres? | bois )
          | [àa] {_SPACE} r[ée]nover
          | familiale? | r[ée]cente? | neu(?:ve|f) | ancien(?:ne)? | traditionnel(?:le)?
          | contemporaine? | moderne | bourgeoise? | spacieu(?:se|x) | lumineu(?:se|x)
          | r[ée]nov[ée]e? | typique | flamande?
          | enti[èe]rement | totalement | compl[èe]tement | parfaitement | int[ée]gralement
          | est
        ) \b
    ){{0,4}}? ,? {_SPACE}
"""
_HOME = rf"""
    (?: maison | villa | pavillon | appartement | studio | duplex | triplex | loft | immeuble
      | logement | propri[ée]t[ée] | demeure | long[èe]re | (?: corps {_SPACE} de {_SPACE} )? ferme
      | fermette | b[âa]tisse | terrain | parcelle )
"""
_DETACHED = re.compile(
    rf"""
    (?P<shares_a_wall>
        \b (?: semi | mi ) [ \u00a0-]{{0,3}} (?: individuel(?:le)? | mitoyen(?:ne)? ) \b
      | {_HOUSE} {_STILL_THE_HOUSE} (?: (?:double[ -])? mitoyen(?:ne)? | jumel[ée]e? ) \b
      | \b mitoyenne {_SPACE} (?: d['’]un (?:{_SPACE}seul)? | des {_SPACE} (?:deux|2) )
        {_SPACE} c[ôo]t[ée]s? \b
      | \b (?: une | 1 | deux | 2 | double ) (?:{_SPACE}seule)? {_SPACE} mitoyennet[ée]s? \b
    )
    | {_HOUSE} {_STILL_THE_HOUSE} (?: individuel(?:le)? | non[ -]mitoyen(?:ne)? ) \b
    | \b (?: libre{_SPACE}de(?:{_SPACE}toute)? | sans(?:{_SPACE}aucune)? | aucune )
      {_SPACE} mitoyennet[ée] \b
    """,
    re.I | re.X,
)


_AREA = re.compile(
    rf"""
    (?<![\d.,]) (?<!\d[ \u00a0\u202f]) (?P<size> \d{{1,4}} (?: [.,] \d{{1,2}} )?+ )
    (?:{_SPACE})? m [²2] (?!\d)
    (?: {_SPACE} habitables? \b \)?
      | (?:{_SPACE})? \(? (?: (?: en | de ) {_SPACE} )? (?: loi {_SPACE} )? carrez \b \)?
      | (?P<wider> (?: {_SPACE} de {_SPACE} surface )?
          {_SPACE} (?: au {_SPACE} sol | utiles? | total (?:e|es)? ) \b \)? )
      | (?P<bare>) )
    """,
    re.I | re.X,
)
_IN_ONE_BREATH = re.compile(
    rf"""
    [ \u00a0\u202f,/–-]{{0,3}} (?P<part_of_it> \( )? [ ]?
    (?: (?: (?P<of_which> dont ) | soit | et | pour ) {_SPACE} )?
    (?: (?: environ | pr[èe]s {_SPACE} de | plus {_SPACE} de ) {_SPACE} )?
    """,
    re.I | re.X,
)
_NOT_THERE_YET = re.compile(rf"{_SPACE}(?:suppl[ée]|possible|potentiel|am[ée]nageable)", re.I)


_FIRST_BID = re.compile(
    rf"""
    \b (?: (?: premi[èe]re | 1[èe]?re ) {_SPACE} (?: offre | proposition ) {_SPACE} possible
      | prix {_SPACE} de {_SPACE} premi[èe]re {_SPACE} (?: offre | proposition )
      | prix {_SPACE} de {_SPACE} pr[ée]sentation {_SPACE} minimum
      | mise {_SPACE} [àa] {_SPACE} prix ) \b
    """,
    re.I | re.X,
)
_FOR_BIDS = re.compile(
    rf"""
    (?<!\bde\s) \b
    (?: elle | il
      | (?: ce | cet | cette | la | le ) {_SPACE} (?: \w{{1,15}}+ {_SPACE} ){{0,2}}?
        (?: bien | ensemble | {_HOME} )
        (?: {_SPACE} (?! c[ôo]t[ée] | voisin ) [^\s.,:;!?()]{{1,20}}+ ){{0,5}}? )
    {_SPACE}
    (?P<how> (?: est | sera ) {_SPACE} (?: propos[ée]e? | vendue? | mise? ) {_SPACE}
        (?: (?: en | [àa] {_SPACE} la | par ) {_SPACE} vente {_SPACE} )?
        (?: interactive | aux {_SPACE} ench[èe]res ) ) \b
    """,
    re.I | re.X,
)
"""This very home: its furniture, or the house next door, may be sold that way too."""
_STARTING_PRICE = re.compile(rf"\bprix{_SPACE}de{_SPACE}d[ée]part\b", re.I)
"""Of an auction. Alone, it may also be the price without the fees of the agency."""
_WHAT_AN_AGENCY_DOES = re.compile(r"\b(?:ventes|sp[ée]cialis\w{1,9})\b", re.I)
"""« Nos ventes aux enchères », « spécialiste de la vente interactive »."""


_ON_REQUEST = re.compile(
    r"\bprix\b[^\n\d]{0,12}\b(?:demande|consulter|communiqué|précisé|renseigné|nc)\b"
    r"|\b(?:nous|me)[^\S\n]{1,3}consulter\b",
    re.I,
)
_A_SIZE = re.compile(
    r"""
    [0-9] [ ]? (?: m [ ]? (?: ² | 2(?![0-9]) | \ufffd ) | m(?:[èe]tres?)? [ ] carr | hectares? \b
      | ha \b | ares? \b )
    | \b (?: [0-9]{1,2} | une | deux | trois | quatre | cinq | six | sept | huit | neuf | dix )
      [ ] (?: (?: belles? | grandes? | petites? | vraies? ) [ ] )?
      (?: pi.ces? \b (?! [ ] (?: jointe | justificativ | d.identit ) ) | chambres? \b )
    | \b [tf] [ ]? [1-9] \b (?! [ ] 20[0-9]{2} ) | \b studio \b  # « T4 2026 » is a quarter
    """,
    re.I | re.X,
)
_OF_A_SALE = re.compile(
    r"""
    \b (?: vendre | vends | vendue?s? | (?<! g[ée]n[ée]rales[ ]de[ ] ) ventes? | acqu[ée]reurs?
      | dpe | (?: classe | [ée]tiquette | performance | consommation ) s? [ ] [ée]nerg\w{1,9}
      | g[ée]orisques | fai | frais [ ] d.agence
      | honoraires? [ ] (?: d.agence | inclus | compris | charge | [àa] [ ] la [ ] charge ) ) \b
    """,
    re.I | re.X,
)
"""Not « agence », « honoraires » nor « mandat » alone: a bank and a doctor write them too."""


def price_on_request(text: str) -> bool:
    """« Prix sur demande », « nous consulter »: why an offer gives none."""
    return _ON_REQUEST.search(text) is not None


def may_be_an_offer(text: str, *, expected: bool = False) -> bool:
    """Whether these words may be those of a home for sale: a price, or the reason why there is
    none, a size, and a word that hardly any other page than that of a sale holds.

    A slip may send the page of a mailbox or of a bank: it lacks one of the three, and nobody
    reads it. ``expected``: when it is no slip, for a text pasted by hand or the address of a
    listing, a price and « maison » are enough.
    """
    line = " ".join(text.split())
    has_price = (
        AN_AMOUNT.search(line)
        or price_on_request(line)
        or any(said.search(line) for said in OUTRIGHT.values())
    )
    if not has_price:
        return False
    if expected:
        return bool(_A_SIZE.search(line) or _A_HOME.search(line))
    return bool(_A_SIZE.search(line) and _OF_A_SALE.search(line))


def with_words(draft: ListingDraft, kind: Kind | None) -> ListingDraft:
    """The same draft, with what its title and description settle, and the words that prove it.

    - ``detached``, for a house: « maison individuelle » shares no wall, « semi-individuelle »
      and « mitoyenne d'un côté » do. When a listing says both, nothing is added. ``kind`` is
      what Scout knows of the property, by this draft or before it.
    - ``living_area``: « 187 m² au sol (121 m² habitables) ». Some agents fill in the first
      figure as the area to live in: the second one takes its place.
    - ``sale_forms``: « le prix affiché correspond à un prix de première offre ». One home in
      two hundred is sold to whoever bids the most, and most networks have no field for it.
    """
    forms = draft.known.sale_forms or frozenset()
    if SaleForm.AUCTION not in forms and (quote := first_bid(draft.title, draft.description)):
        auction = Fact("sale_forms", {SaleForm.AUCTION}, Origin.WORDS, quote)
        draft = replace(draft, facts=(*draft.facts, auction))
    if living := _living_area(draft):
        others = (one for one in draft.facts if one.name != living.name)
        draft = replace(draft, facts=(*others, living))
    if kind is not Kind.HOUSE:
        return draft
    texts = (draft.title, draft.description)
    found = [match for text in texts for match in _DETACHED.finditer(text)]
    answers = {match["shares_a_wall"] is None for match in found}
    if len(answers) != 1:
        return draft
    quote = " ".join(found[0][0].split())
    return replace(
        draft, facts=(*draft.facts, Fact("detached", answers.pop(), Origin.WORDS, quote))
    )


def first_bid(title: str, description: str) -> str | None:
    """The words that say that this very home goes to whoever bids the most.

    Not « spécialiste des ventes interactives », which speaks of the agency.
    """
    bids = OUTRIGHT[SaleForm.AUCTION]
    if said := bids.search(title) or _FIRST_BID.search(description):
        quote = said[0]
    elif said := _FOR_BIDS.search(description):
        quote = said["how"]
    elif _STARTING_PRICE.search(description):
        of_this_home = (
            one[0]
            for one in bids.finditer(description)
            if not _WHAT_AN_AGENCY_DOES.search(_sentence_until(one))
        )
        quote = next(of_this_home, "")
    else:
        return None
    return " ".join(quote.split()) or None


def _sentence_until(found: re.Match[str]) -> str:
    """The words found, and those of the same sentence before them."""
    before = found.string[max(0, found.start() - 100) : found.start()]
    return re.split(r"[.!?\n]", before)[-1] + found[0]


def _living_area(draft: ListingDraft) -> Fact | None:
    """What is left to live in, when the site gives another area of the same home instead."""
    stated = draft.known.living_area
    found = {}
    for text in (draft.title, draft.description) if stated else ():
        for one, two in pairwise(_AREA.finditer(text)):
            link = _IN_ONE_BREATH.fullmatch(text, one.end(), two.start())
            wide, living = (two, one) if two["wider"] else (one, two)
            told_apart = wide["wider"] or (link and (link["part_of_it"] or link["of_which"]))
            is_living = living["wider"] is None and living["bare"] is None
            if not (link and told_apart and is_living) or _NOT_THERE_YET.match(text, two.end()):
                continue
            whole, part = number(wide["size"]), number(living["size"])
            if part < whole and abs(whole - stated) <= max(1, whole / 50):
                found[part] = " ".join(text[one.start() : two.end()].split())
    if not found or max(found) - min(found) >= 1:  # « 139 m² » and « 139,12 m² » agree
        return None
    area, quote = next(iter(found.items()))
    return Fact("living_area", area, Origin.WORDS, quote)


_MARKS = re.compile(r"[!*_=#~|]+")
"""« _ VENDU _ », « *** Sous compromis *** », « !!!! TROP TARD !!!! »: what agents put around it."""
_STAMPED = re.compile(
    rf"""
    [\W_]*+ (?P<word> vendue? ) (?: {_SPACE} | (?P<dash> [^\S\n]*+ [-–—:] \W*+ ) )
    (?P<behind> (?: [^\n.,:;!?()*_–—-] | (?<=\w) - (?=\w) ){{2,80}}+ )
    """,
    re.I | re.X,
)
_A_HOME = re.compile(rf"\b {_HOME} \b", re.I | re.X)
_HOW_IT_IS_SOLD = re.compile(
    rf"""
    ^ \d
    | \b (?:
        (?: lou | meubl | [ée]quip | am[ée]nag | occup | lib[ée]r | r[ée]nov | restaur | livr )
        [ée]e?s?
      | r[ée]nover | restaurer | [ée]tat | tel(?:le)? {_SPACE} quel(?:le)? | bruts? | neu(?:f|ve)
      | nue? | vides? | libres? | (?<!non\s) (?<!plus\s) disponibles?
      | bail | loyers? | locat(?: aires? | ifs? | ives? | ions? ) | viager | plans? | vefa
      | cl(?: [ée] | ef )s? | avec | sans | inclus(?:es?)? | compris(?:es?)? | sus | murs
      | prix | frais | net | hors | investi\w{{1,12}}+ | rendement | rentabilit[ée]
      | lots? | bloc | terme | ench[èe]res | offrant | cause | directement
      | propri[ée]taires? | particuliers?
    ) \b
    """,
    re.I | re.X,
)
"""« VENDU LOUÉ », « VENDU - TEL QUEL », « VENDU CLÉS EN MAIN »: a home that is for sale."""
_NO_NAME = {
    *("a", "l", "la", "le", "avec", "chez", "notre", "par", "vente", "ventes", "votre"),
    *("agence", "agences", "cabinet", "groupe", "immo", "immobilier", "immobiliere"),
}
"""What comes before or after the name of an agency, or stands for it."""


def says_sold(draft: ListingDraft, site: str) -> bool:
    """Whether its text announces that the home is sold, or about to be.

    Some agencies leave it on line, and only say so there: no field of the page does. An
    announcement is what comes first, in the title or in the text, or stands between two marks.
    « VENDU » set before anything else needs little more: see ``_is_stamped``.
    « Vendue louée », « vendue meublée », « vendu : 3 lots sur 5 » and « bien vendu par notre
    agence » are still for sale. ``site`` is the name of the network or of the agency, for
    « vendu avec Orpi » and « vendu - agence Orpi ».
    """
    texts = draft.title, draft.description
    pieces = (piece for text in texts for piece in _MARKS.split(text))
    town = draft.known.city or ""
    return any(_is_stamped(text, town, site) for text in texts) or any(
        map(_sold(site).match, pieces)
    )


def _is_stamped(text: str, town: str, site: str) -> bool:
    """« VENDU - Au calme, maison 5 pièces », « VENDU EXEMPLE IMMO », « VENDUE Angers maison »:
    one word that the agency has set before all that it had written.

    In capitals and before a dash, unless what follows says how the home is sold. Without a dash,
    only before the whole name of the agency or that of the town: « VENDU BEL EXTÉRIEUR » is for
    sale, and nobody can list all that may be written there. In small letters, only before a dash
    and one of these two names, or the home itself.
    """
    if not (found := _STAMPED.match(text)):
        return False
    in_capitals, after_it, dash = found["word"].isupper(), found["behind"], found["dash"]
    first_words = _A_HOME.split(after_it, maxsplit=1)[0].split()[:5]
    if _HOW_IT_IS_SOLD.search(" ".join(first_words)):
        return False
    if dash and (in_capitals or _A_HOME.search(after_it)):
        return True
    if not dash and not in_capitals:
        return False
    behind = bare(after_it).split()
    if behind[:1] in (["vendu"], ["vendue"]):
        return True
    where, name = bare(town).split(), [word for word in bare(site).split() if word not in _NO_NAME]
    after_a = behind[1:] if behind[:1] == ["a"] else behind
    by = [word for word in behind if word not in _NO_NAME]
    return any(who and said[: len(who)] == who for who, said in ((where, after_a), (name, by)))


@cache
def _sold(site: str) -> re.Pattern[str]:
    network = rf"(?:agence{_SPACE})? (?: {re.escape(site)} | {re.escape(bare(site))} )"
    agency = rf"(?: [nv]otre{_SPACE}(?:agence|[ée]quipe) | nos{_SPACE}soins | {network} ) \b"
    ends_there = r"[^\S\n]*+ (?: \. | \n\n | $ )"
    return re.compile(
        rf"""
        \W*+ (?: (?: trop{_SPACE}tard | d[ée]j[àa] ) \W*+ )?
        (?: (?<=[àa][ ]) vendue? \b \W*+ (?!\d)
          | vendue? {_SPACE} par {_SPACE} {agency}
          | sous {_SPACE} (?: compromis | offre ) \b
          | (?: compromis | promesse (?:{_SPACE}de{_SPACE}vente)? | offre ) {_SPACE}
            (?: sign[ée]e? | accept[ée]e ) \b
          | (?: (?:(?:ce{_SPACE})?bien|maison|appartement|studio|immeuble|terrain) {_SPACE} )?
            (?: vendue? (?: {_SPACE} (?: avec | [-–—:] ) {_SPACE} {agency} | {ends_there} )
              | a {_SPACE} [ée]t[ée] {_SPACE} vendue?
                (?: {_SPACE} (?: avec | par ) {_SPACE} {agency} | {ends_there} ) )
        )
        """,
        re.I | re.X,
    )
