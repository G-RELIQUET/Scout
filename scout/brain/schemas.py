"""The answers imposed on Claude, and what Scout accepts of them.

``--json-schema`` gives an answer its shape, and nothing more. What a listing says was written
by anyone, maybe for Claude's eyes. So every fact has to show words of the listing that prove
it, see ``proofs``, and no address, link or person is ever taken from an answer.

For each question, a ``…_format`` goes with it and a ``read_…`` turns the answer into the types
of Scout. An answer outside the format is a ``BrainReplyError``. A fact, an opinion or a
sentence that proves nothing is dropped alone: the others are still good.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from typing import Any, get_args, get_origin

from scout.brain.figures import figures_of, possible_figures
from scout.brain.proofs import Written
from scout.brain.vocabulary import GRAVE
from scout.core.criteria import (
    CRITERIA,
    Between,
    Communes,
    CriterionSpec,
    FloorRange,
    FromFloor,
    Level,
    NoneOf,
    OneOf,
    Present,
    TravelMode,
    WantedOrRefused,
    Within,
    Words,
    WorstClass,
)
from scout.core.errors import TRIES_AGAIN, BrainReplyError
from scout.core.french import bare
from scout.core.geo import load_towns
from scout.core.listing import READ_FACTS, Fact, SaleForm, fact_type
from scout.core.mentions import mention, prices_in
from scout.core.pairs import Likeness
from scout.core.privacy import scrub
from scout.core.verdict import Finding, Opinion

Format = dict[str, Any]
"""A JSON schema: objects with every key named, lists, choices and plain values."""

UNUSABLE = f"Claude n'a pas donné de réponse utilisable. {TRIES_AGAIN}"

PAGE_FACTS = ("transaction", "kind", "city", "postcode", "price", *READ_FACTS, "seller")
"""What a page that no reader understands, or a text pasted by the user, may tell."""


# --- What Claude is shown, and what comes back --------------------------------------


@dataclass(frozen=True, slots=True)
class Sheet:
    """One listing as Claude is shown it. All of it comes from a site that nobody checked."""

    title: str
    description: str
    known: frozenset[str] = frozenset()  # facts given by the fields of its page: not asked for

    @property
    def text(self) -> str:
        """Where a quote has to be found."""
        return f"{self.title}\n{self.description}"


@dataclass(frozen=True, slots=True)
class Reading:
    """What one description says. No fact at all is an answer too: it was read."""

    facts: tuple[Fact, ...] = ()  # ``Origin.TEXT``, each with words of the listing itself
    dropped: int = 0  # facts that Claude gave without a proof, or that make no sense


@dataclass(frozen=True, slots=True)
class PageRead:
    """The listing that a page or a pasted text shows."""

    title: str
    description: str  # a part of the text given, word for word
    facts: tuple[Fact, ...]
    dropped: int = 0


@dataclass(frozen=True, slots=True)
class Weighing:
    """What Claude thinks of one property, for one search."""

    opinions: tuple[Opinion, ...] = ()  # one for each free wish, in their order
    summary: str | None = None  # None when its sentence can't be shown to the user


@dataclass(frozen=True, slots=True)
class Comparing:
    """What Claude finds in two listings held side by side.

    Each proof is a detail as the first one words it, then as the other does.
    """

    likeness: Likeness  # what it concludes: worth no more than its proofs
    neighbours: bool = False  # both are in the same building, estate or new programme
    alike: tuple[tuple[str, str], ...] = ()  # what next to no other home has
    apart: tuple[tuple[str, str], ...] = ()


# --- The formats ----------------------------------------------------------------------

_TEXT: Format = {"type": "string"}
_NUMBER: Format = {"type": "number"}
_WHOLE: Format = {"type": "integer"}
_FLAG: Format = {"type": "boolean"}


def reading_format() -> Format:
    """``{"listings": [{"number": 1, "facts": {"garden": {"value": true, "quote": "…"}}}]}``.

    A fact that the listing doesn't state is left out. One key for each fact, with its own
    type: with a list of names and values, Claude gets some types wrong (tried on 24 December
    2026).
    """
    return _object(listings=_list(_object(number=_WHOLE, facts=_facts_format(READ_FACTS))))


def page_format() -> Format:
    """The facts of a single listing, and where its text begins and ends.

    ``starts`` and ``ends`` are its first and last words. Claude doesn't write the description
    again: it would cost much more, and could no longer be trusted.
    """
    return _object(title=_TEXT, starts=_TEXT, ends=_TEXT, facts=_facts_format(PAGE_FACTS))


def cards_format() -> Format:
    """``{"listings": [{"number": 1, "homes": 1, "title": "…", "facts": {…}}]}``, for the cards of
    an alert.

    The same facts as for a whole page: a card says them all in a few lines. How many homes it
    shows comes first, since Claude writes in this order: an advertisement has none.
    """
    card = _object(number=_WHOLE, homes=_WHOLE, title=_TEXT, facts=_facts_format(PAGE_FACTS))
    return _object(listings=_list(card))


def weighing_format(*, wishes: bool) -> Format:
    """For each listing, an opinion on each wish, by its number, and one sentence.

    The words come before the finding: Claude writes in this order, and looks for a proof
    before it concludes. Without any wish, there is no room for an opinion: it would give some
    on the criteria of Scout instead, for nothing.
    """
    opinion = _object(wish=_WHOLE, quote=_TEXT, finding=_one_of(Finding))
    opinions = {"wishes": _list(opinion)} if wishes else {}
    return _object(listings=_list(_object(number=_WHOLE, **opinions, summary=_TEXT)))


def comparison_format() -> Format:
    """``{"pairs": [{"number": 1, "neighbours": false, "alike": [{"first": "…", "second": "…",
    "others": 0}], "apart": [{"first": "…", "second": "…"}], "likeness": "same"}]}``.

    A proof is given by the words of both listings, before the conclusion: Claude writes in this
    order, and has to look for one before it answers. It has to write how rare a detail is too:
    told to think of it, it takes the same kitchen for a proof.
    """
    pair = _object(
        number=_WHOLE,
        neighbours=_FLAG,
        alike=_list(_object(first=_TEXT, second=_TEXT, others=_WHOLE)),
        apart=_list(_object(first=_TEXT, second=_TEXT)),
        likeness=_one_of(_LIKENESSES),
    )
    return _object(pairs=_list(pair))


_LIKENESSES = (Likeness.SAME, Likeness.UNSURE, Likeness.DIFFERENT)
"""What Claude may answer, and what its instructions explain: rules may have more to say."""


def search_format() -> Format:
    """The form of « Ma recherche », as a sentence fills it.

    ``criteria`` has a key for each criterion that the sentence speaks of, with its level and
    its setting. ``trips`` are the places that count, without ``minutes`` when any time will
    do. Towns are only named: Scout looks them up itself. ``wishes`` are what no criterion
    says. ``unclear`` quotes what Claude did not know where to put.
    """
    levels = _one_of((Level.REQUIRED, Level.WISHED))
    criteria = {
        spec.key: _object(level=levels, setting=_setting_format(spec))
        for spec in CRITERIA.values()
        if len(spec.options) != 1 and spec.key not in ("risks", "market_gap")
    }
    trip = _object(name=_TEXT, to=_TEXT, by=_one_of(TravelMode), level=levels, minutes=_WHOLE)
    trip["required"].remove("minutes")
    return _object(
        criteria=_optional(**criteria),
        trips=_list(trip),
        wishes=_list(_TEXT),
        unclear=_list(_TEXT),
    )


def _object(**keys: Format) -> Format:
    return {
        "type": "object",
        "properties": keys,
        "required": list(keys),
        "additionalProperties": False,
    }


def _optional(**keys: Format) -> Format:
    return _object(**keys) | {"required": []}


def _list(of: Format) -> Format:
    return {"type": "array", "items": of}


def _one_of(choices: Iterable[StrEnum]) -> Format:
    return {"type": "string", "enum": [choice.value for choice in choices]}


def _facts_format(names: Iterable[str]) -> Format:
    return _optional(**{name: _object(value=_value_format(name), quote=_TEXT) for name in names})


def _value_format(name: str) -> Format:
    kind = _type_of(name)
    if get_origin(kind) is frozenset:
        return _list(_one_of(get_args(kind)[0]))
    if issubclass(kind, StrEnum):
        return _one_of(kind)
    return {bool: _FLAG, int: _WHOLE, float: _NUMBER, str: _TEXT}[kind]


def _type_of(name: str) -> Any:
    """Without the ``None`` that stands for « not stated »."""
    return next(kind for kind in get_args(fact_type(name)) if kind is not type(None))


def _setting_format(spec: CriterionSpec) -> Format:
    setting = spec.setting
    if setting in (Between, Present):
        return _optional(**dict.fromkeys(spec.bounds, _NUMBER))
    if setting in (OneOf, NoneOf):
        return _object(values=_list(_one_of(spec.options)))
    town = _object(name=_TEXT, postcode=_TEXT) | {"required": ["name"]}
    return {
        WantedOrRefused: _object(wanted=_FLAG),
        FloorRange: _optional(
            minimum=_WHOLE, maximum=_WHOLE, not_ground_floor=_FLAG, top_floor=_FLAG
        ),
        FromFloor: _object(floor=_WHOLE),
        WorstClass: _object(worst=_one_of(spec.options)),
        Communes: _object(towns=_list(town)),
        Within: _object(center=_TEXT, kilometers=_NUMBER),
        Words: _optional(required=_list(_TEXT), forbidden=_list(_TEXT)),
    }[setting]


# --- What is accepted -------------------------------------------------------------------


def read_readings(answer: Any, sheets: Sequence[Sheet]) -> dict[int, Reading]:
    """By place in ``sheets``. Number 1 is the first one, at place 0.

    A listing that Claude left out is missing here: it has not been read. One that it was
    never given is ignored. A second answer about the same one completes the first: a listing
    may imitate another, that Claude answers about too, and whose words prove nothing here.
    """
    readings: dict[int, Reading] = {}
    for item in _items(_part(answer, "listings")):
        place = _place(item, len(sheets))
        if place is None:
            continue
        sheet, before = sheets[place], readings.get(place, Reading())
        facts, dropped = _proven(_part(item, "facts"), Written.of(sheet.text), READ_FACTS)
        known = sheet.known | {fact.name for fact in before.facts}
        wanted = tuple(fact for fact in facts if fact.name not in known)
        readings[place] = Reading(before.facts + wanted, before.dropped + dropped)
    return readings


def read_page_answer(answer: Any, text: str) -> PageRead | None:
    """None when this text shows no listing: neither a price, nor a kind, nor an area."""
    written = Written.of(text)
    facts, dropped = _proven(_part(answer, "facts"), written, PAGE_FACTS)
    if {fact.name for fact in facts}.isdisjoint(("price", "kind", "living_area", "land_area")):
        return None
    description = written.between(_words(answer, "starts"), _words(answer, "ends"))
    description = _with_its_sale(description, text)
    return PageRead(written.quoted(_words(answer, "title")) or "", description, facts, dropped)


_SOLD_SOMEHOW = re.compile(
    r"\bvendue?\b(?! (?:(?:a|au prix de|en)? ?[0-9]|en moins|en quelques|(?:pres|par|dans|chez|le"
    r"|ces?|cette|hier|recemment|depuis|en (?:janvier|fevrier|mars|avril|mai|juin|juillet|aout"
    r"|septembre|octobre|novembre|decembre))\b))"
)
"""« Vendu loué », « vendue meublée », « vendu clés en main »: for sale, and nobody can list all
that may follow. Not « vendu 215 000 € » nor « vendu près de chez vous », in an advertisement.
What is over never comes to Claude: see ``steps.mailbox``. For a text without accents."""


def read_cards_answer(answer: Any, texts: Sequence[str]) -> dict[int, PageRead | None]:
    """By place in ``texts``, without any description: an alert shows none.

    None: this card shows no home at all, and nothing is missing. One that shows several comes
    back empty: their facts would make a home that isn't there. So does one of which Claude says
    that it shows none, and yet tells facts, or that has a price and « vendu loué »: Claude may
    take it for sold, while it is for sale with its tenant. A card that it left out is missing
    here: it has not been read.

    Each fact is proven by the words of its own card, so that Claude can't lend it those of its
    neighbours. Two answers about the same one complete each other: see ``read_readings``.
    """
    cards: dict[int, PageRead | None] = {}
    several = set()
    for item in _items(_part(answer, "listings")):
        place, homes = _place(item, len(texts)), _part(item, "homes")
        if type(homes) is not int:
            raise BrainReplyError(UNUSABLE)
        if place is None:
            continue
        written, before = Written.of(texts[place]), cards.get(place) or PageRead("", "", ())
        title = written.quoted(_words(item, "title")) or ""
        facts, dropped = _proven(_part(item, "facts"), written, PAGE_FACTS)
        if homes != 1:
            title, facts, dropped = "", (), dropped + len(facts)
        if homes < 1 and not dropped:
            to_see = _SOLD_SOMEHOW.search(bare(texts[place])) and prices_in(texts[place])
            cards.setdefault(place, PageRead("", "", ()) if to_see else None)
            continue
        several |= {place} if homes > 1 else set()
        known = {fact.name for fact in before.facts}
        cards[place] = PageRead(
            before.title or title,
            "",
            before.facts + tuple(fact for fact in facts if fact.name not in known),
            before.dropped + dropped,
        )
    return cards | {place: PageRead("", "", (), cards[place].dropped) for place in several}


_AROUND = 5_000
"""Characters before and after a description. Further away, a page speaks of other listings."""


def _with_its_sale(description: str, text: str) -> str:
    """Claude may stop too early, or start too late: the sentence that names how the home is sold
    is never left out. A line of a few words is only a menu: « Viager »."""
    start = text.index(description)
    around = text[max(start - _AROUND, 0) : start], text[start + len(description) :][:_AROUND]
    lines = [line for part in around for line in part.splitlines() if len(line.split()) > 3]
    sale = mention("\n".join(lines), *SaleForm, outright=True)
    if not sale or mention(description, *SaleForm, outright=True):
        return description
    return f"{description}\n\n{sale}"


def read_weighings(
    answer: Any, wishes: Sequence[str], sheets: Sequence[Sheet], shown: Sequence[str]
) -> dict[int, Weighing]:
    """By place in ``sheets``. ``shown`` is all that Claude was told of each one.

    A wish without an opinion, or whose quote is not in the listing, is ``UNKNOWN``. The
    sentence is dropped when it can't be shown: see ``presentable``. Two answers about the
    same one: every proof counts, and neither sentence, since one may be about another home.
    """
    weighings: dict[int, Weighing] = {}
    for item in _items(_part(answer, "listings")):
        place = _place(item, len(sheets))
        if place is None:
            continue
        before, written = weighings.get(place), Written.of(sheets[place].text)
        opinions = [Opinion(wish, Finding.UNKNOWN) for wish in wishes]
        opinions = list(before.opinions) if before else opinions
        for one in _items(_part(item, "wishes")) if wishes else ():
            wish, finding = _place(one, len(wishes), "wish"), _part(one, "finding")
            quote = written.quoted(_words(one, "quote"))
            if wish is None or opinions[wish].finding is not Finding.UNKNOWN:
                continue
            if quote and finding in (Finding.MET, Finding.NOT_MET):
                opinions[wish] = Opinion(wishes[wish], Finding(finding), quote)
        summary = None if before else presentable(_words(item, "summary"), shown[place])
        weighings[place] = Weighing(tuple(opinions), summary)
    return weighings


def read_comparisons(answer: Any, pairs: Sequence[tuple[Sheet, Sheet]]) -> dict[int, Comparing]:
    """By place in ``pairs``. A proof is dropped when one of the two listings doesn't hold its
    words, or when other homes could say it. What the rest is worth is for ``compare_listings``.

    Two answers about the same pair, since a listing may imitate another one: their proofs add
    up, and nothing is sure unless they agree.
    """
    comparings: dict[int, Comparing] = {}
    for item in _items(_part(answer, "pairs")):
        place, likeness = _place(item, len(pairs)), _part(item, "likeness")
        if likeness not in _LIKENESSES:
            raise BrainReplyError(UNUSABLE)
        if place is None:
            continue
        texts = [Written.of(sheet.text) for sheet in pairs[place]]
        rare = [one for one in _items(_part(item, "alike")) if _part(one, "others") in _FEW]
        alike, apart = (_in_both(proofs, *texts) for proofs in (rare, _part(item, "apart")))
        neighbours = _part(item, "neighbours") is True
        before = comparings.get(place, Comparing(Likeness(likeness), neighbours))
        comparings[place] = Comparing(
            before.likeness if likeness == before.likeness else Likeness.UNSURE,
            before.neighbours or neighbours,
            before.alike + alike,
            before.apart + apart,
        )
    return comparings


_FEW = range(10)
"""Other homes of the département with the same thing, as Claude sees it, for a proof: fewer than
the old forges of its instructions. Ten is what Haiku says of whatever sounds old: with it, 5
answers out of 48 made a single home of two old houses of the same region, and none without it.
Asked about the town alone, it answers 0 or 1 of nearly anything."""


_ARTICLE = re.compile(r"^\s*(?:[ld]['’]|(?:les?|la|une?|des?|du|aux?)\s)", re.I)


def _in_both(proofs: Any, one: Written, other: Written) -> tuple[tuple[str, str], ...]:
    """As each text writes them. Claude says « le vieux four » where it reads « du vieux four »."""

    def told(text: Written, quote: str) -> str | None:
        return text.quoted(quote) or text.quoted(_ARTICLE.sub("", quote))

    quoted = [
        (told(one, _words(proof, "first")), told(other, _words(proof, "second")))
        for proof in _items(proofs)
    ]
    return tuple((first, second) for first, second in quoted if first and second)


_LONGEST_SENTENCE = 300
_USUAL = re.compile(
    "[A-Za-z0-9\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff\u0152\u0153\u0178 \u00a0\u202f"
    ".,;:!?'’\"«»()%°²³ᵉʳ&+/…–—-]*"
)
"""What a French sentence is made of. Neither « ⓪⑥ », nor « 𝐯𝐢𝐬𝐢𝐭𝐞 », nor « [here](address) »."""
_ENDING = "(?:com|fr|net|org|eu|io|immo|biz)"
_COUNTED = r"""(?: \d{1,2} | (?: z[ée]ro | une? | deux | trois | quatre | cinq | six | sept | huit
    | neuf | dix | onze | douze | treize | quatorze | quinze | seize | vingts? | trente | quarante
    | cinquante | soixante | cents? | mille ) (?: -\w+ )* )"""
_NOT_A_SENTENCE = re.compile(
    rf"""
        https?: | \b www \b | (?<!\w) /\w            # a link, a path
      | [^\W\d] \. \w | \w \. [^\W\d] | \s \. \s* \w  # an address: « agence.example »
      | (?: \. | \b (?:point|dot) \b ) \W+ {_ENDING} \b
      | \b arobase \b | \b chez \b [^.]* \b (?:point|dot) \b
      | € | \b euros? \b                          # a price changes, and the sentence doesn't
      | \b z[ée]ro \W+ {_COUNTED} \b                # a telephone number, in letters or not
      | \b {_COUNTED} \b (?: [\s,;.]+ (?: (?:puis|et|ensuite) \s+ )? {_COUNTED} \b ){{4}}
      | (?: \b (?: \d[a-z] | [a-z]\d | \d\d ) \b [\s.-]* ){{4}}
      | \b (?: scout | (?<!saint[ -]) claude ) \b
      | \b (?: whats\s?app | facebook | messenger | instagram | telegram ) \b
      | \b (?: t[ée]l[ée]phon | e-?mail | courriel | (?<!au[ ]) contact | abonn | cliqu ) \w*
      | \b (?:re)?connecter \b
      | \b annonces? \s (?: (?:n[°o]\s?)? \d | pr[ée]c[ée]dente | suivante | voisine )
      | \b autres? \s annonces? \b            # the user doesn't read them side by side
      | \b (?: nous | notre | nos | vous ) \b      # it speaks of a home, to nobody
      | \b (?: votre | vos ) \b (?! \s (?: souhait | crit[èe]re | recherche ) )
      | \b (?: appel(?:er|les?|ons) | rappeler | joindre | [ée]cri(?:re|s|vons) ) \b
      | \b (?: envo(?:yer|ie|yons) | transmettre | t[ée]l[ée]charg\w+ ) \b
      | \b (?: acomptes? | arrhes | ch[èe]ques? | iban | paypal | rib ) \b
      | \b (?: pa(?:yer|ie|iements?|yons) | vers(?:er|ements?) | vir(?:er|ements?) ) \b
      | \b (?: cartes? | papiers? | pi[èe]ces? ) \s (?: bancaire | d['’] identit[ée] )
      | \b (?: identifiants? | mots? \s de \s passe | passeports? ) \b
    """,
    re.I | re.X,
)
_IN_EZ = re.compile(
    r"(?<![\w-])(?:[dl]['’])?((?:\w+-)*(?!(?:chez|assez|rez|nez)\b)\w+ez(?:-\w+)*)\b", re.I
)
_ORDERS = {"liez", "priez", "riez"}
"""Towns whose whole name is one: « Priez » is in the Aisne."""

_BEFORE_A_SEMICOLON = re.compile(r"\s*;\s*")
_GLUED_COLON = re.compile(r"(?<=\S):(?= )")
_SQUARE_METRES = re.compile(r"(?<![^\W\d])m2\b")
_BEFORE_ITS_UNIT = re.compile(r"(?<=\d)\s?(?=m²)")
_FRENCH_SIGNS = str.maketrans(
    {
        **dict.fromkeys("“„", "«\N{NO-BREAK SPACE}"),
        "”": "\N{NO-BREAK SPACE}»",
        **dict.fromkeys("\N{HYPHEN}\N{NON-BREAKING HYPHEN}", "-"),
    }
)


def presentable(sentence: str, shown: str) -> str | None:
    """Claude's own words, when they may go in front of the user. None otherwise.

    It is the only text of an answer that isn't taken from the listing, so the only one a
    listing could use to speak in Scout's name: no way to reach anyone, even in letters, no
    order given to the user, nothing to pay or to send, no amount of money, and no figure nor
    grave defect that ``shown``, all that Claude was told of this home, doesn't hold.
    """
    sentence = " ".join(sentence.split()).translate(_FRENCH_SIGNS)
    sentence = _BEFORE_A_SEMICOLON.sub("\N{NO-BREAK SPACE}; ", sentence)
    sentence = _GLUED_COLON.sub("\N{NO-BREAK SPACE}:", sentence)
    sentence = _SQUARE_METRES.sub("m²", sentence)
    sentence = _BEFORE_ITS_UNIT.sub("\N{NO-BREAK SPACE}", sentence)
    if not sentence or len(sentence) > _LONGEST_SENTENCE:
        return None
    if not _USUAL.fullmatch(sentence) or _NOT_A_SENTENCE.search(sentence):
        return None
    if _gives_an_order(sentence) or scrub(sentence) != sentence:
        return None
    if _lends_a_defect(sentence, shown):
        return None
    return sentence if figures_of(sentence) <= possible_figures(shown) else None


def _gives_an_order(sentence: str) -> bool:
    """« Appelez vite », but not « à Rodez », « Villy-lez-Falaise » nor « loi Carrez »."""
    return any(word.casefold() not in _names_in_ez() for word in _IN_EZ.findall(sentence))


def _lends_a_defect(sentence: str, shown: str) -> bool:
    """« Mitoyenne » of a detached house, « viager » of an ordinary sale."""
    told, given = Written.of(sentence).plain, Written.of(shown).plain
    return any(said.search(told) and not proof.search(given) for said, proof in GRAVE)


@cache
def _names_in_ez() -> frozenset[str]:
    """« La Tour-en-Jarez » is there as « tour-en-jarez »: its article proves nothing."""
    names = {name for town in load_towns().names for name in _IN_EZ.findall(town)}
    return frozenset({"carrez", *map(str.casefold, names)} - _ORDERS)


def _proven(given: Any, written: Written, names: Sequence[str]) -> tuple[tuple[Fact, ...], int]:
    """The facts worth keeping, in the order of ``names``, and how many were not."""
    if not isinstance(given, Mapping):
        raise BrainReplyError(UNUSABLE)
    facts: list[Fact] = []
    dropped = len(given)
    for name in names:
        if name in given:
            value, quote = _part(given[name], "value"), _words(given[name], "quote")
            proven = written.facts(name, value, quote)
            facts += proven
            dropped -= bool(proven)
    return tuple(facts), dropped


# --- The shape --------------------------------------------------------------------------------


def _part(item: Any, name: str) -> Any:
    if not isinstance(item, Mapping) or name not in item:
        raise BrainReplyError(UNUSABLE)
    return item[name]


def _items(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise BrainReplyError(UNUSABLE)
    return value


def _words(item: Any, name: str) -> str:
    value = _part(item, name)
    if not isinstance(value, str):
        raise BrainReplyError(UNUSABLE)
    return value


def _place(item: Any, count: int, name: str = "number") -> int | None:
    """Numbers start at 1 for Claude, as on a list made for a person."""
    number = _part(item, name)
    if type(number) is not int:
        raise BrainReplyError(UNUSABLE)
    return number - 1 if 1 <= number <= count else None
