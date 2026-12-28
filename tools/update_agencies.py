"""Rebuild scout/search/local/agencies.csv, the list of local agencies, from OpenStreetMap.

Now and then, as agencies open and close: ``python tools/update_agencies.py``. One question for
the whole country, asked by whoever looks after the list and never by the Scout of a user. An
answer already downloaded will do: ``python tools/update_agencies.py france.json``.

© OpenStreetMap contributors, Open Database License: the list is under the same one.
"""

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).parents[1]))

from scout.core.french import bare
from scout.core.geo import Towns, load_towns
from scout.core.listing import Origin
from scout.search.fetch import AGENT
from scout.search.local.directory import FILE
from scout.search.sources import SOURCES
from scout.search.sources.text import facts

API = "https://overpass.private.coffee/api/interpreter"
QUESTION = """[out:json][timeout:170];
area["ISO3166-1"="FR"][admin_level=2]->.fr;
nwr["office"="estate_agent"](area.fr);
out tags center;"""

MANY = 4
"""Départements. A domain found in that many is a network: a person reads its conditions first."""

# Left aside whatever their size, by a word of their address or of their name: « century 21 »
# is also « century21 », and « * » stands for any letters. Those of ``SOURCES`` come on top.
ASIDE = {
    "réseau ou enseigne": """
        123webimmo, 3g immo*, 4 immobilier, 4 pourcent immobilier, abithea, arthur loyd,
        arthurimmo*, avis immobilier, barnes, bl agents, blot immobilier betton, blot immobilier fr,
        bourse de l immobilier, bourse immobilier, bsk*, capifrance, cbre, century 21*, cif, cimm,
        citya, coldwell*, cote particuliers, courtiers de france, dr house*, efficity, elyse avenue,
        emile garcin, engel volkers, engelvoelkers, era, espaces atypiques, expertimo*, foncia*,
        giboire, groupe mercure, guy hoquet*, human immobilier, iad, iad france, immo de france*,
        immoliaison, immothep, imogroup*, john taylor, keller williams*, keymex*, kw*, l adresse,
        la fourmi immo, laforet, lamy*, ld2i, le tuc, leggett*, liberkeys, maxihome, mdi*,
        megagence, msimond, nestenn*, nexity, noovimo, optimhome, oralia, orpi*, patrice besse,
        proprietes privees, quadral, re max*, rezoximo, safti*, sergic, sextant*, sixieme avenue,
        solvimo, sotheby*, square habitat*, stephane plaza*, swixim*, tagerim, the door man*,
        transaxia, we invest, weelodge,
        *courtage, *diag*, *financement, acecredit, activ expertise*, agence marcom, allianz,
        artus interim, batt associes, cafpi, costes viager, defim, dekra, deskeo, empruntis, ewigo,
        ex im, gites de france, goelia, immopret, in extenso, interhome, les belles annees,
        maison et services, meilleurtaux, mitwit*, multiburo, saint algue, twenty campus""",
    "portail ou annuaire": """
        a vendre a louer, bien ici, data gouv, etreproprio, *figaro*, fnaim fr, green acres,
        immo interactif, immonot, leboncoin, lesiteimmo, logic immo, maisonsetappartements,
        meilleurs agents*, meilleuresagencesenligne, ouestfrance immo, pagesimmoweb, pagesjaunes,
        pap fr, paruvendu, repimmo com, residences immobilier, seloger, superimmo""",
    "réseau social ou hébergeur": """
        blogspot, business site, crypto extranet, dylentab, e monsite, enligne immo, facebook,
        google, immo facile, instagram, jimdo*, linkedin, linktr, moncompte immo, octissimo,
        over blog, pagesperso orange, site solocal, thetranet, unblog, wixsite, wordpress com""",
    "notaire": "notair*",
    "bailleur social": """
        *accession, 1001 vies habitat, 2terhabitat, action logement*, advivo,
        aiguillon construction, alceane, alliade*, aquitanis, ardeche habitat, bailleur, batigere,
        bourg habitat, cdc habitat, chelles habitat, cilgere, cisn, clesence, coop habitat*,
        dynacite, erigere, erilia, espacil, evolea, gironde habitat, grand delta*, grenoble habitat,
        groupe 3f, habitat metropole, habitat 08, habitat 25, habitat 44, habitat 6259, habitat 70,
        habitat de la vienne, habitat hdf, habitat toulouse, hamaris, hlm, imoja, in li, keredes,
        ligeris, lmhabitat, logeal*, logeo*, logiouest, logirep, logissia, meduane habitat, mesolia,
        mon logement 27, moselis, nantaise d habitations, neolia, neotoa, noalis, office public*,
        omhgrandnancy, ophea, pantin habitat, pas de calais habitat, plurial novil*,
        plurialhomeexpert, polylogis, procivis*, promocil, promologis, quevilly habitat, sacvl,
        sarthe habitat, scalis, sdh fr, semcoda, semsamar, sigh*, siguy, soclova, soliha,
        tarn habitat, tours habitat, tours metropole habitat, troyes habitat, vallee sud habitat,
        valloire habitat, vilogia, vosgelis""",
    "constructeur ou promoteur": """
        construct*, *promoti*, promoteur*, *batisseur*, *batir, pavillons, maison individuelle,
        maisons individuelles, maison familiale*, agence delourmel, babeau seguin, bouygues*,
        cogedim, creactuel, edouard denis*, groupe launay, icade*, igc, kaufman*, lamotte fr,
        marignan*, mikit, natilia, pichet fr, pierreval, priams, promogim, realites com, sedelka,
        sogeprom, spirit net, stradim, terravia, verrecchia, villas la provencale""",
    # Seen in December 2026, and to be corrected in OpenStreetMap: a network, a blog, nothing.
    "adresse qui ne mène plus à l'agence": """
        agence etincelles, lancieux agencedelaplage, nkdesign immo""",
}
_BUILDERS = re.compile(r"maisons (?!de |du |en |bourgogne)")  # never « Maisons du Marais »

# The home page, in French or in English. Any other path is that of a page.
_ROOT = re.compile(r"/?(?:fr|en)?/?(?:(?:index|accueil|home|default)(?:\.\w{2,5})?)?/?", re.I)
_HOST = re.compile(r"(?:[a-z0-9-]{1,63}\.){1,5}[a-z]{2,24}")
# What an office adds to its name: its town, or who works there.
_PARTS = re.compile(r" [-–—:|/] |;")
_ANYONE = re.compile(
    r"\b(?:agences?|cabinet|conseil|gestion|groupe|immo|immobiliers?|immobiliere|regie|syndic"
    r"|transactions?|[adl]|aux?|des?|du|en|et|la|les?|sur)\b"
)


class Office(NamedTuple):
    site: str
    host: str  # as it is written: with « www. » or without
    is_root: bool  # its address leads to the home page
    names: tuple[str, ...]
    place: tuple[float, float]


def main() -> None:
    answer = _read(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    if "remark" in answer:  # « Query timed out »: with a part of the country, and no error
        sys.exit(f"Réponse incomplète, à redemander plus tard : {answer['remark']}")
    said = datetime.fromisoformat(answer["osm3s"]["timestamp_osm_base"])
    reasons: Counter[str] = Counter()
    offices = list(_offices(answer["elements"], reasons))
    rows = sorted(_rows(offices, reasons))
    with FILE.open("w", encoding="utf-8", newline="") as file:
        file.write("# Agences immobilières de France.")
        file.write(f" © les contributeurs d'OpenStreetMap, {said:%d/%m/%Y}.\n")
        file.write("# Licence ODbL : https://opendatacommons.org/licenses/odbl/.")
        file.write(" Refait par tools/update_agencies.py.\n")
        writer = csv.writer(file, delimiter=";", lineterminator="\n")
        writer.writerow(["site", "nom", "accueil", "latitude", "longitude"])
        writer.writerows(rows)
    print(f"{len(answer['elements'])} bureaux dans la réponse. Laissés de côté :")
    for reason, count in reasons.most_common():
        print(f"  {count:6} {reason}")
    print(f"{len({row[0] for row in rows})} sites, {len(rows)} lignes dans {FILE}")


def _read(file: Path | None) -> dict:
    if file:
        return json.loads(file.read_text(encoding="utf-8"))
    body = urlencode({"data": QUESTION}).encode()
    with urlopen(Request(API, body, {"User-Agent": AGENT}), timeout=300) as answer:
        return json.load(answer)


def _offices(elements: list[dict], reasons: Counter[str]) -> Iterator[Office]:
    for element in elements:
        tags, spot = element.get("tags", {}), element.get("center", element)
        written = next((tags[k] for k in ("website", "contact:website", "url") if tags.get(k)), "")
        if not written:
            reasons["sans site"] += 1
            continue
        host, path = _address(written)
        if not _HOST.fullmatch(host):
            reasons["adresse illisible"] += 1
            continue
        place = round(spot["lat"], 3), round(spot["lon"], 3)
        if not facts(Origin.FIELD, latitude=place[0], longitude=place[1]):
            reasons["hors de France et des départements d'outre-mer"] += 1
            continue
        names = tuple(tags.get(key, "") for key in ("name", "brand", "network", "operator"))
        is_root = _ROOT.fullmatch(path) is not None
        yield Office(host.removeprefix("www."), host, is_root, names, place)


def _address(written: str) -> tuple[str, str]:
    """The host and the path of the first address, without what makes it unique to a visit."""
    first = written.split(";")[0].strip()
    try:
        url = urlsplit(first if "//" in first else f"https://{first}")
        return (url.hostname or "").rstrip("."), url.path
    except ValueError:
        return "", ""


def _rows(offices: list[Office], reasons: Counter[str]) -> Iterator[list[object]]:
    towns = load_towns()
    by_domain: dict[str, list[Office]] = defaultdict(list)
    for office in _corrected(offices):
        by_domain[domain(office.site)].append(office)
    for name, held in by_domain.items():
        if why := _why(name, held, towns):
            reasons[why] += len(held)
            continue
        sites, by_site = {office.site for office in held}, defaultdict(list)
        for office in held:  # « nantes.agence.fr » goes with « agence.fr », when it is there too
            by_site[name if name in sites else office.site].append(office)
        for site, same in by_site.items():
            home = f"https://{_most([office.host for office in same if office.site == site])}/"
            label = _most([_label(name, *office.names[:2]) for office in same]) or site
            yield from ([site, label, home, *place] for place in {office.place for office in same})


def _corrected(offices: list[Office]) -> Iterator[Office]:
    """The same, without the slips of the pen: « cabinet-dupnot.fr » is « cabinet-dupont.fr » when
    both are said to be « Cabinet Dupont », and only one of them holds the whole name."""
    by_name: dict[frozenset[str], list[Office]] = defaultdict(list)
    for office in offices:
        by_name[frozenset(_ANYONE.sub(" ", bare(office.names[0])).split())].append(office)
    for words, held in by_name.items():
        whole = [one for one in held if words and all(word in _letters(one) for word in words)]
        for office in held:
            others = whole if office not in whole else []
            right = next((one for one in others if _apart(office, one) < 3), office)
            yield office._replace(site=right.site, host=right.host)


def _letters(office: Office) -> str:
    return bare(domain(office.site).rpartition(".")[0]).replace(" ", "")


def _apart(one: Office, other: Office) -> int:
    """How many letters their addresses differ by."""
    steps = SequenceMatcher(None, _letters(one), _letters(other), autojunk=False).get_opcodes()
    return sum(max(b - a, d - c) for step, a, b, c, d in steps if step != "equal")


def _why(name: str, held: list[Office], towns: Towns) -> str | None:
    """Why the site at this domain is left aside. None: it stays."""
    if why := aside(name, [text for office in held for text in (office.site, *office.names)]):
        return why
    around = {towns.nearest(*office.place) for office in held} - {None}
    count = len({town.insee[: 3 if town.insee.startswith("97") else 2] for town in around})
    if count >= MANY:
        return f"dans {count} départements, conditions à lire d'abord : {name}"
    is_its_own = any(o.is_root or any(_bears(name, said) for said in o.names[:2]) for o in held)
    return None if is_its_own else "page d'un autre site"


def aside(name: str, texts: list[str]) -> str | None:
    """Why a person has to look at this domain first, or why it is no agency. None: it is one."""
    if name in _READ:
        return "réseau déjà lu par Scout"
    words = {bare(text) for text in texts}
    for reason, pattern in _ASIDE.items():
        if any(pattern.search(text) for text in words):
            return reason
    return "constructeur ou promoteur" if any(map(_BUILDERS.match, words)) else None


def domain(host: str) -> str:
    """The part that someone bought: « agence.fr » for « nantes.agence.fr »."""
    parts = host.split(".")
    is_long = len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in {"asso", "co", "com", "gouv"}
    return ".".join(parts[-3 if is_long else -2 :])


def _label(name: str, *written: str) -> str:
    """« Dupont Immobilier », out of « Dupont Immobilier – Marie Martin » on agence-dupont.fr."""
    said = " ".join(next(filter(None, written), "").split())
    parts = [part.strip() for part in _PARTS.split(said)]
    return next((part for part in parts if _bears(name, part)), said)


def _bears(name: str, agency: str) -> bool:
    """Whether a domain has the name of this agency: « agence-dupont.fr », « Dupont Immobilier »."""
    letters = bare(name.rpartition(".")[0])
    joined, whole = letters.replace(" ", ""), bare(agency).replace(" ", "")
    words = _ANYONE.sub(" ", bare(agency)).split()
    if any(word in letters.split() or (len(word) > 3 and word in joined) for word in words):
        return True
    return bool(words) and len(whole) > 2 and (joined in whole or whole in joined)


def _most(texts: list[str]) -> str:
    """The most frequent one, then the shortest."""
    counted = Counter(filter(None, texts))
    return min(counted, key=lambda text: (-counted[text], len(text), text), default="")


def _any_of(words: str) -> re.Pattern[str]:
    parts = [" ".join(word.split()) for word in words.split(",")]
    wanted = "|".join(part.replace(" ", " ?").replace("*", r"\w*") for part in parts)
    return re.compile(rf"\b(?:{wanted})\b")


_ASIDE = {reason: _any_of(words) for reason, words in ASIDE.items()}
_READ = {domain(urlsplit(source.info.home).netloc.removeprefix("www.")) for source in SOURCES}


if __name__ == "__main__":
    main()
