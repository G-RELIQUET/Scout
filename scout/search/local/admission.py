"""Whether the site of an agency may be read, and by which reader.

The rules of docs/sources.md, applied without anyone to read the conditions: a clause that a
person would have to weigh closes the site, and so does a notice that can't be found.
"""

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import islice
from urllib.parse import unquote, urljoin, urlsplit

from scout.core.agency import Look, Standing
from scout.core.errors import (
    PageClosedError,
    PageGoneError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
)
from scout.core.french import bare
from scout.core.privacy import scrub
from scout.core.state import SourceInfo
from scout.search.local.base import Reader, named_links
from scout.search.sources.base import Fetch, Page
from scout.search.sources.structured import one_line, read_html
from scout.search.sources.text import plain

_MOST_ANNOUNCED = 5  # pages of conditions. Of 184 real home pages, none names more than two
_USUAL = ("mentions-legales", "/mentions-legales", "/mentions_legales/", "/mentions-legales.html")
_MOST_GUESSED = 3  # of these
_LONGEST_NAME = 12  # words of a link. Beyond, it is the summary of an article
_FEWEST_WORDS = 20  # to be a text. The shortest real one has 27, a page that waits for a script 6
_LONGEST_NOTICE = 150_000  # characters, three times the longest seen. Beyond, it is a trap
_LONGEST_CLAUSE = 400  # characters

_HEADING = re.compile(  # in the code of a page
    r"<h[1-6]\b[^<>]*>(?:(?!</?h[1-6]\b|<a\b).){0,300}?"
    r"\bmentions?\s{1,9}l(?:é|e|&eacute;|&#233;)gales?\b",
    re.I | re.S,
)
_BROKEN = re.compile(r"\n+(?=[a-zà-öø-ÿ])")  # a line that ends in the middle of a sentence
_END = re.compile(  # of a sentence. Neither « articles L. 341-1 » nor « art. L. 341-1 »
    r"(?<=[;:])\s+|(?<=[.!?])(?<!\b[A-Z]\.)(?<!\bart\.)\s+(?=[^a-zà-öø-ÿ0-9\s])|\n+"
    r"|(?<=[a-zà-öø-ÿ][.!?])(?=[A-ZÀ-ÖØ-Þ])"
)

# The rest is looked for in what ``bare`` makes of a text.
_NOTICE = re.compile(
    r"\b(?:mentions? ?|informations? |infos? |notices? )legales?\b|\blegal notice\b"
    r"|^(?:mentions?|legals?)(?: (?:html?|php|aspx?))?$"
)
_TERMS = re.compile(
    r"\bc ?g ?[uv]\b|^conditions generales\b"
    r"|\b(?:conditions|termes) (?:generale?s? )?(?:d (?:utilisation|usage|acces)|et conditions)\b"
)
_MARKS = tuple(  # what the law wants on such a page, and what most of them add
    re.compile(mark)
    for mark in (
        r"\bheberge",
        r"\br ?c ?s\b|\bregistre du commerce\b|\bsire[nt]\b",
        r"\bcapital\b",
        r"\bpublication\b",
        r"\bedit(?:e|eur|rice)\b|\bproprietaire du site\b",
        r"\bpropriete intellectuelle\b|\bdroits? d auteur\b|\breproduction",
    )
)
_TAKING = r"(?:(?:re)?copier|collecter|lire|parcourir|recuperer|relever|telecharger)\b"
_SIGNS = {  # what a sentence is about
    sign: re.compile("|".join(patterns))
    for sign, patterns in {
        "robots": (
            r"\b(?<!pas un )(?<!vous un )robots?\b",  # « Je ne suis pas un robot » is a form
            r"\b(?:web)?(?:scrap(?:e[ds]?|p?ing|p?ers?)|crawl[a-z]*)\b",
            r"\b(?:bots|spiders?|moissonn[a-z]*|aspirateurs?|tdm|(?:text|data) ?mining)\b",
            r"\b(?:fouilles?|exploration) de (?:textes?|donnees)\b|\bl ?122 5 3\b",
            r"\b(?:moteurs?|outils?|logiciels?) de balayage\b",
        ),
        "extraction": (
            r"\b(?:extraction|extraire|etre extraite?s?|(?:qui|quiconque) extrait|pillage)\b",
            r"\bextraite?s? (?:du|de ce|de notre) site\b",
            r"\baspir(?:ation|e(?:es?|s|r)?(?! a\b))\b",  # but « aspirer à une vie meilleure »
        ),
        "content": (r"\b(?:donnees|contenus?|site|bases?|pages|annonces|informations)\b",),
        "machines": (
            r"\bautomat(?:is|ique|es?\b)|\bsystematiques?\b|(?:er|ir|re) systematiquement\b",
            r"\b(?:en masse|massi(?:fs?|ves?|vement)|autrement qu(?:e par| avec))\b",
            r"\b(?:agregateurs?|comparateurs?|index(?:er|ation)|referenc(?:er|ement))\b",
            r"\b(?:intelligences? artificielles?|ia|modeles? de langage)\b",
            r"\b(?:acces|consultations?|facons?|manieres?|requetes?|telechargements?|visites?)"
            r" (?:[a-z]+ ){0,2}repetee?s?\b",
            r"\baucun (?:logiciel|programme|outil|script)\b",
            r"\b(?:par|avec|aide|moyen) (?:(?:d|de|des|un|une|tout|toute|tous|quelque) ){1,3}"
            r"(?:logiciels?|programmes?|scripts?|applications?)\b",
            r"\b(?:logiciels?|programmes?|scripts?|outils?) (?:[a-z]+ ){0,6}" + _TAKING,
            r"\b(?:dispositifs?|moyens?|procedes?) (?:[a-z]+ ){0,3}"
            r"(?:visant|permettant|destinee?s?|servant) (?:a|de) " + _TAKING,
            r"\bacce(?:s|der) (?:[a-z]+ ){0,6}(?:autres? (?:moyens?|outils?)"
            r"|(?:moyens?|outils?) (?:[a-z]+ )?autres?) qu",
            r"\b(?:entrain(?:er|ement)|apprentissage) (?:[a-z]+ ){0,4}(?:algorithmes?|modeles?)\b",
            r"\b(?:cre(?:er|ation)|constitu(?:er|tion)) (?:[a-z]+ ){1,3}(?:bases?|fichiers?)"
            r" (?:[a-z]+ ){0,3}a partir\b",
            r"\b(?:collect(?:es?|er)|recolt(?:es?|er)|recuper(?:er|ation)|capt(?:er|ation))"
            r" (?:[a-z]+ ){0,6}(?:annonces?|biens|contenus?|site|pages?|photos?|textes?)\b",
            r"\b(?:annonces|biens|contenus?|pages|photos|textes) (?:[a-z]+ ){0,4}"
            r"(?:collect|recolt|recuper)ee?s?\b",
            r"\brecuperation (?:de|des) donnees\b",
            r"\binterdi[a-z]* (?:[a-z]+ ){0,8}(?:collecter|recuperer|relever)\b",
        ),
        "database": (
            r"\b(?:bases?|banques?) (?:de|d|des) (?:donnees?|annonces?|biens)\b",
            r"\bl ?34[123] \d",  # its articles in the law
        ),
        "its law": (r"\bloi (?:[a-z0-9]+ ){0,5}juillet 1998\b|\b98 536\b|\bsui generis\b",),
        "mere look": (  # but « la simple consultation du site vaut acceptation »
            r"\b(?:fins|seule fin|but) (?:(?:de|d une|la|seules?|simples?|pures?|strictes?"
            r"|uniques?|exclusives?) ){1,4}consultation\b",
            r"\b(?:droit|usage|titre|autorisee?s?|limitee?s?|reservee?s?|destinee?s?)"
            r" (?:(?:a|de|la|d une|une) ){0,3}(?:simple|seule|pure|stricte) consultation\b",
            r"\b(?:limite(?:e?s?|nt)|restreinte?s?|reservee?s?) (?:a|pour) (?:la |une |leur )?"
            r"consult(?:ation|er)\b",
            r"\b(?:pour|pour leur|qu une|pour la(?! simple)) (?:simple|seule|pure|stricte)"
            r" (?:[a-z]+ (?:et|ou) )?consultation\b",
            r"\bseule?s? (?:la|une?|droit|est|sont) (?:[a-z]+ ){0,2}consult(?:ation|er)\b",
            r"\b(?:autres? (?:[a-z]+ )?qu(?:e| une)|hormis|hors|sauf)"
            r" (?:(?:la|sa|pour la|celui de|ceux de) )?(?:simple |seule |pure )?"
            r"consult(?:ation|er)\b",
            r"\b(?:qu(?:e d)? un|simple|seul) (?:droit|acces) (?:de|en|a la) consultation\b",
            r"\b(?:que pour|que d|qu a|uniquement|exclusivement|seulement) (?:(?:a|pour|en|la|une"
            r"|titre de|des fins de|autorisee?s?|destinee?s?|reservee?s?) ){0,4}"
            r"consult(?:ation|er)\b",
            r"\bconsultation (?:personnelle |privee )?(?:uniquement|exclusivement|seulement)\b",
            r"\bconsult(?:ation|er|es?) (?:[a-z]+ ){0,6}"
            r"(?:a l exclusion|est l(?:e|a) seule?|toute? autre (?:usage|utilisation))\b",
            r"\b(?:qu a etre|etre que) consulte|\blecture seule\b",
        ),
        "owned": (
            r"\bproteg|\bprotection (?:juridique|legale|prevue)\b|\bpropriete\b|\bmarques?\b",
            r"\b(?:auteurs?|producteurs?)\b|\bappart(?:ien|enan)|\breservee?s? a(?:ux)?\b",
            r"\bdroits? (?:exclusi|(?:[a-z]+ ){0,3}reserve)|\btous (?:les |ses )?droits\b",
            r"\bproprietaire (?:exclusi[a-z]* )?d(?:e|u|es)\b",
            r"\btitulaire (?:[a-z]+ ){0,4}droits?\b",
            r"\bil en (?:est|va) (?:[a-z]+ ){0,2}(?:ainsi|de meme)\b",
        ),
        "forbids": (
            r"\binterdi|\bprohib|\bproscri|\bdefendu|\bbanni|\billicite|\bcontrefa|\bbloqu",
            r"\bs oppose(?:nt)?\b|\babst(?:ien|en)|\bpas le droit\b|\brefuse(?:nt|e?s?)\b",
            r"\bexclu(?:e?s?)\b|\ba l exclusion\b|\bn utiliser[a-z]* aucun",
            r"\bn (?:autoris|accept|toler)[a-z]* (?:pas|aucun)",
            r"\bn(?:e sont| est| etes) (?:pas )?(?:autoris|permis|toler|admis)",
            r"\bsans (?:[a-z]+ ){0,5}(?:autorisation|accord|consentement|permission)\b",
            r"\b(?:soumise?s? a|subordonnee?s? a|demander|obtenir|doi(?:t|vent)|requier(?:t|ent)"
            r"|necessit(?:e|ent)) (?:[a-z]+ ){0,8}(?:autorise|autorisation|accord|licence)",
            r"\bdelits?\b|\binfractions?\b|\bpoursuites\b|\bsanction|\bpuni",
        ),
        "restrains": (r"\bne (?:pas|peu|pouv|pourr|doi|dev)",),
        "answers for nothing": (
            r"\bne? (?:[a-z]+ ){0,5}(?:engag|garanti|responsable|contractuel)|\bdeclin",
        ),
        "visitors": (  # what protects a form, counts visits, or keeps names
            r"captcha|spam|\bformulaires?\b|\bhumains?\b|\bmalveillants?\b|\bestimation",
            r"\bcontre les robots\b|\bcookies?\b|\btraceurs?\b|\bsecuri|\bmots? de passe\b",
            r"\bcnil\b|\brgpd\b|\binformatique et libertes\b|\b6 janvier 1978\b|\bvie privee\b",
            r"\b(?:donnees|informations|caractere) (?:[a-z]+ )?"
            r"(?:personnel|nominati|recueilli|collecte|saisi)|\bcoordonnees\b|\bvous concern",
            r"\bdonnees (?:[a-z]+ ){0,3}(?:anonymis|conserv|effac|supprim)ees\b",
            r"\bvos (?:donnees|informations|droits|choix|demandes|messages)\b",
            r"\bvotre (?:accord|consentement)\b|\bmonetaire\b",
            r"\bdecisions? (?:[a-z]+ ){0,6}automatis|\bsystemes? de traitement automatis",
            r"\bautomatis[a-z]* de traitement\b",
        ),
    }.items()
}
_NAMED = ("robots", "extraction", "machines", "database", "its law", "mere look")


async def look_at(info: SourceInfo, fetch: Fetch, readers: Sequence[Reader]) -> Look:
    """Open the home page of a site, then its legal notice, then what a reader asks for.

    1. The home page. Refused by the site or closed by its ``robots.txt``: ``REFUSED``. No
       answer, no such page, or an address that leads to another site: ``SILENT``.
    2. The legal notice, by its link on the home page, else at the usual addresses, and the
       terms of use that the home page announces. A clause against robots, against the
       extraction of its content or of its database, or that only allows a mere consultation:
       ``CONDITIONS``, with the sentence. No notice at all, or one of these pages that can't
       be read: ``CONDITIONS`` too, without one. Nothing else of the site is opened after that.
    3. The first reader that knows the site, then the last one, which knows them all. The first
       that finds homes for sale wins: ``READ``. None does: ``UNREADABLE``.

    A refusal at any moment ends the visit. Every other fault of the site as a whole
    (``SiteUnreachableError``, ``DailyLimitError``) after the home page comes out: the
    visit is to be done again, and nothing is known yet.
    """
    try:
        home = await fetch.results(info.home)
    except (SiteRefusedError, PageClosedError):
        return Look(standing=Standing.REFUSED)
    except (SiteUnreachableError, PageGoneError, SiteChangedError):
        return Look(standing=Standing.SILENT)
    try:
        notice, clause = await _conditions(home, fetch)
        if notice is None or clause is not None:
            return Look(standing=Standing.CONDITIONS, notice=notice, clause=clause)
        for reader in await asyncio.to_thread(_in_turn, readers, home):
            clues = await reader.look(info, home, fetch)
            if clues is not None:
                return Look(standing=Standing.READ, reader=reader.key, clues=clues, notice=notice)
    except SiteRefusedError:
        return Look(standing=Standing.REFUSED)
    except SiteChangedError:  # a home page that makes no sense
        return Look(standing=Standing.UNREADABLE)
    return Look(standing=Standing.UNREADABLE, notice=notice)


def _in_turn(readers: Sequence[Reader], home: Page) -> list[Reader]:
    known = (reader for reader in readers[:-1] if reader.knows(home))
    return [*islice(known, 1), *readers[-1:]]


async def _conditions(home: Page, fetch: Fetch) -> tuple[str | None, str | None]:
    """The address of the legal notice, and the sentence that closes the site.

    The notice is where the home page says, else in the home page itself, else at the usual
    addresses. All the pages that the home page announces are read, the terms of use too: one
    that can't be leaves the conditions unknown, as a missing notice does. A dead link
    announces nothing.
    """
    announced = await asyncio.to_thread(_legal_links, home)
    if len(announced) > _MOST_ANNOUNCED:
        return None, None
    notice = None
    if not any(announced.values()):
        said = await asyncio.to_thread(_own_notice, home)
        if said.clause is not None:
            return home.url, said.clause
        notice = home.url if said.is_notice else None
    asked = {url.rstrip("/") for url in announced}
    usual = dict.fromkeys(urljoin(home.url, path) for path in _USUAL)
    guessed = [url for url in usual if url.rstrip("/") not in asked][:_MOST_GUESSED]
    is_all_read = True
    for url in (*announced, *guessed):
        if url in guessed and (notice is not None or not is_all_read):
            break
        try:
            page = await fetch.results(url)
            is_named = announced.get(url, False)
            said = await asyncio.to_thread(_read, page.text, home.text, is_named=is_named)
        except PageGoneError:
            continue
        except (PageClosedError, SiteChangedError):
            said = _Said()
        if said.clause is not None:
            return page.url, said.clause
        if said.is_notice:
            notice = notice or page.url
        if url in announced and not said.is_clear:
            is_all_read = False
    return (notice, None) if is_all_read else (None, None)


def _legal_links(home: Page) -> dict[str, bool]:
    """The addresses of the legal notice (True), then of the terms of use (False), the plainest
    link first.

    Known by the words of the link, or by its address when it only says « En savoir plus ».
    """
    mentions, terms = {}, []
    links = named_links(home) + named_links(home, "button", "data-link")
    for url, words in sorted(links, key=lambda link: len(link[1])):
        if url.rstrip("/") == home.url.rstrip("/") or words.count(" ") >= _LONGEST_NAME:
            continue
        path = urlsplit(url).path.rstrip("/")
        names = bare(words), bare(unquote(path.rpartition("/")[2]))
        if any(map(_NOTICE.search, names)):
            mentions[url] = True
        elif any(map(_TERMS.search, names)):
            terms.append(url)
    return mentions | {url: url in mentions for url in terms}


@dataclass(frozen=True, slots=True)
class _Said:
    """What came of reading a legal page."""

    is_clear: bool = False  # it has a text of its own, in French, that was read to its end
    is_notice: bool = False  # and says who is behind the site, as the law wants
    clause: str | None = None  # the sentence that closes the site


def _own_notice(home: Page) -> _Said:
    """What the home page says itself, under a heading « Mentions légales » that is no link."""
    heading = _HEADING.search(home.text)
    if heading is None:
        return _Said()
    before = home.text[: heading.start()].lower()
    if before.rfind("<a ") > before.rfind("</a"):
        return _Said()
    return _read(home.text[heading.end() :])


def _read(code: str, home: str = "", *, is_named: bool = False) -> _Said:
    """Read one page. ``is_named``: the home page calls it its legal notice.

    A script or a PDF leaves nothing to read, and nobody here reads the clauses of a page in
    English. And many sites answer any address with a page of their own, signed at the bottom
    like a notice: what the home page says too doesn't count.
    """
    if code.startswith("%PDF"):
        return _Said()
    whole, everywhere = plain(code), set(plain(home).splitlines())
    text = whole[:_LONGEST_NOTICE]
    own = bare("\n".join(line for line in text.splitlines() if line not in everywhere))
    marks = sum(mark.search(own) is not None for mark in _MARKS)
    is_french = own.count(" the ") <= sum(map(own.count, (" le ", " la ", " les ")))
    if len(text) < len(whole) or not is_french:
        return _Said(clause=_clause(text))
    is_clear = len(own.split()) >= _FEWEST_WORDS
    # One mark is enough on a page that calls itself « Mentions légales » too.
    is_notice = marks > 1 or (marks == 1 and is_clear and is_named and _is_titled(code))
    return _Said(is_clear or is_notice, is_notice, _clause(text))


def _is_titled(code: str) -> bool:
    titles = read_html(code).find_all(["title", "h1"], limit=10)
    return any(_NOTICE.search(bare(one_line(title))) for title in titles)


def _clause(text: str) -> str | None:
    """What closes the site: the plainest sentence, or the two that go together. None: nothing."""
    sentences = [part for part in _END.split(_BROKEN.sub(" ", text)) if part]
    signs = [_signs(sentence) for sentence in sentences]
    closing, opening = [], None  # « Il est interdit de : », read with each line of its list
    for number, sentence in enumerate(sentences):
        following = number + 1 if number + 1 < len(sentences) else None
        ways = [(number,)]
        if opening is not None:
            ways.append((opening, number))
        # « … et une base de données. Toute reproduction est interdite. »
        if following and "database" in signs[number] and "forbids" in signs[following]:
            ways.append((number, following))
        for way in ways:
            together = set().union(*(signs[each] for each in way))
            if (doubt := _doubt(together)) is not None:
                closing.append((doubt, "forbids" not in together, len(way), way))
        if sentence.endswith(":"):
            opening = number
        elif sentence.endswith(";") or (following and sentences[following][0] in "-–•"):
            opening = number if opening is None else opening
        elif sentence.endswith((".", "!", "?")):
            opening = None
    if not closing:
        return None
    way = min(closing)[-1]
    return _shorten(scrub(" ".join(sentences[each].strip(" -–•") for each in way)).rstrip(" ;"))


def _signs(sentence: str) -> set[str]:
    words = _words(sentence)
    found = {sign for sign, pattern in _SIGNS.items() if pattern.search(words)}
    if "restrains" in found and "answers for nothing" not in found:
        found.add("forbids")
    return found


def _words(text: str) -> str:
    return bare(text).replace("visualis", "consult")  # says the same as « consultation »


def _doubt(signs: set[str]) -> int | None:
    """0 when what is said is about robots or extraction, 1 when it may close the site too."""
    forbids, is_harmless = "forbids" in signs, "visitors" in signs
    takes = "extraction" in signs and (forbids or "content" in signs)
    if (takes or "robots" in signs) and (forbids or not is_harmless):
        return 0
    if "its law" in signs:
        return 1
    if not is_harmless and (
        ("machines" in signs and forbids)
        or ("database" in signs and (forbids or "owned" in signs))
        or "mere look" in signs
    ):
        return 1
    return None


def _shorten(quote: str) -> str:
    """What stands around the words that matter, cut between two words."""
    if len(quote) <= _LONGEST_CLAUSE:
        return quote
    size = _LONGEST_CLAUSE - 4  # for « … » at both ends
    start = 0
    for each in range(0, len(quote), size // 2):
        words = _words(quote[each : each + size])
        if any(_SIGNS[sign].search(words) for sign in _NAMED):
            start = each
            break
    piece = quote[start : start + size]
    if start:
        piece = f"… {piece.partition(' ')[2]}"
    if start + size < len(quote):
        piece = f"{piece.rpartition(' ')[0]} …"
    return piece
