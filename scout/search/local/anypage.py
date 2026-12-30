"""The page of any listing, read without knowing which software made it.

The home is what is left of a page without its menus and its forms, before the title that
announces other homes, and outside every small element that also leads to another listing.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from functools import lru_cache
from itertools import chain, dropwhile, groupby, islice, takewhile
from typing import Any, NamedTuple
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from scout.core.errors import NoHomeError, SiteChangedError, SoldError
from scout.core.french import bare
from scout.core.geo import load_towns, name_key
from scout.core.listing import (
    Channel,
    Condition,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.mentions import OUTRIGHT
from scout.search.sources import labels
from scout.search.sources.base import CHANGED, GONE, Page
from scout.search.sources.structured import dig, dig_list, json_ld, read_html
from scout.search.sources.text import facts, moment, number, plain, web_addresses

_NO_HOME = "Cette page n'est pas celle d'un logement à vendre."

_KINDS = {
    Kind.HOUSE: "maison villa pavillon longere chalet",
    Kind.APARTMENT: "appartement studio duplex loft",
    Kind.LAND: "terrain",
    Kind.BUILDING: "immeuble",
    Kind.OTHER: "local locaux bureau bureaux commerce fonds bail garage parking cave programme",
}
_KIND = {word: kind for kind, words in _KINDS.items() for word in words.split()}
_PERHAPS = {"ferme", "chateau", "propriete", "demeure"}
"""Houses, and the names of streets and districts: only as the first words of a title, and when
nothing else says what it is."""

_LABELS = {
    "living_area": "surface habitable, habitable, hab, surface habitable carrez, surf hab"
    ", surface hab, superficie habitable, surface totale habitable",
    "carrez": "loi carrez, surface carrez, surf carrez",
    "area": "surface, surface totale, superficie"  # not « surf totale »: that of the annexes
    ", surface du bien, surface du logement, surface de la maison, surface de l'appartement"
    ", surface interieure, superficie interieure",
    "land_area": "surface terrain, terrain, 1 terrain, 1 parcelle, surface de la parcelle"
    ", surface totale du terrain, superficie du terrain, superficie totale du terrain"
    ", taille du terrain, parcelle, surface parcelle, superficie de la parcelle, contenance"
    ", surface cadastrale, superficie cadastrale, contenance cadastrale",
    "garden_area": "1 jardin, jardin, surface du jardin, superficie du jardin",
    "rooms": "piece, total pieces, piece principale",
    "bedrooms": "chambre, chambre e, chambre a coucher",
    "bath": "salle de bain, salle de bain/toilettes",
    "shower": "salle d'eau, salle de douche, salle de douche/toilettes",
    "both": "sdb/sde, salle de bain/eau, salle de bain/d'eau, salle d'eau/de bain",
    "fees": "charges, charges de copropriete, montant des charges, montant annuel des charges"
    ", montant des charges de copropriete, charge courante, charge previsionnelle, charges alur"
    ", quote-part charges, quote-part de charges de copropriete",
    "kind": "type de bien, type de logement, type d'habitation, nature du bien",
    "type": "type",  # of the home, or of its car park, its plot, its heating
    "sale": "type de vente, type de transaction, nature de la vente, nature de la transaction",
    "energy_class": "dpe, energie, energie dpe, performance energetique, energetique"
    ", etiquette energie, etiquette dpe, etiquette energetique, bilan energetique"
    ", consommation energetique",
    "ghg_class": "ges, climat, climat ges, emission de gaz a effet de serre"
    ", d'emission de gaz a effet de serre, emission ges, etiquette ges, etiquette climat"
    ", bilan carbone",
    "postcode": "code postal",
    "year_built": "annee de construction, construction, annee d'achevement, date construction"
    ", construit",
    "condition": "etat, etat general, etat interieur, etat du bien, etat du logement"
    ", etat de la maison, etat de l'appartement",
    "floor": "etage, numero etage, numero d'etage, n d'etage, etage du bien, etage de votre bien"
    ", etage du logement, etage de l'appartement, situe a l'etage",
    "lift": "ascenseur, ascenceur, avec ascenseur, presence d'un ascenseur",
    "heating": "chauffage, type de chauffage, mode de chauffage, energie de chauffage"
    ", source de chauffage, systeme de chauffage",
    # Not that of the living room: « triple exposition », says the text of a home on whose page
    # it faces north. It would be sorted out for someone who looks for the south.
    "orientations": "exposition, orientation, exposition principale, orientation principale",
    "pool": "piscine",
    "cellar": "cave",
    "attic": "grenier",
    "balcony": "balcon",
    "terrace": "terrasse",
    "parking": "parking, place de parking, stationnement, place de stationnement",
    "garage": "garage, box, boxes",
    # Not « commodités », often those of the district.
    "others": "autre, equipement, prestation, exterieur, espace exterieur, annexe",
}
_FILLER = re.compile("nombre|nb|s|de|du|en|m2|annuelles?|mensuelles?|classe|note|diagnostic|indice")
_AREAS = {"living_area", "carrez", "area", "land_area", "garden_area"}
_ROOMS = {"rooms", "bedrooms", "bath", "shower", "both"}
_COUNTS = _ROOMS | {"parking", "garage"}
_TICKED = {"lift", "pool", "cellar", "attic", "balcony", "terrace", "parking", "garage"}
_CLASSES = ("energy_class", "ghg_class")
_BESIDE = {*_CLASSES, "orientations"}  # their value may follow them without a sign
_CONDITIONS = {
    "neuf": Condition.GOOD,
    "excellent": Condition.GOOD,
    "tres bon": Condition.GOOD,
    "bon": Condition.GOOD,
    "renove": Condition.RENOVATED,
    "refait a neuf": Condition.RENOVATED,
    "a rafraichir": Condition.TO_REFRESH,
    "a renover": Condition.MAJOR_WORKS,
    "a rehabiliter": Condition.MAJOR_WORKS,
    "travaux a prevoir": "",  # small or large: only enough to doubt a « Bon » beside it
}
_READ = {
    "floor": labels.floor,
    "heating": labels.heating,
    "orientations": labels.orientations,
}


def _bare(text: str) -> str:
    """Some sites lose their accents in their own encoding: most of them were on an « e »."""
    return bare(text.replace("\ufffd", "e"))


def _key(text: str) -> str:
    """« Nombre de pièce(s) : » and « Pièces » are the same label."""
    words = (word for word in _bare(text).split() if not _FILLER.fullmatch(word))
    return " ".join(word.rstrip("s") if len(word) > 3 else word for word in words)


_LABEL = {_key(label): name for name, texts in _LABELS.items() for label in texts.split(",")}

_HIDDEN = {"nav", "footer", "form", "select", "del", "s"}  # the last two: an old price
_PARTS = ["main", "article", "section"]  # the top of one of them is that of the home
UNSEEN = "data-scout-unseen"
"""What the extension adds to an element whose words nobody sees: see ``popup.js``."""
_FIGURE = r"(?:[0-9]{1,3}(?:[ .'’][0-9]{3}){1,3}(?![0-9])|[0-9]{1,9})(?:[.,][0-9]{1,2})?"
_M2 = r"(?:m²|m2|m\ufffd)(?![0-9])"  # some sites lose « ² » and « € » in their own encoding
_EURO = r"(?:€|\ufffd|euros?\b)"
_UNIT = re.compile(rf"(?:{_M2}|{_EURO})", re.I)
_PRICE = re.compile(
    rf"(?P<before>[^0-9€]{{0,60}})(?P<figure>{_FIGURE}) ?{_EURO}"
    rf"(?! ?(?:/|par|le|du|au) ?(?:{_M2}|m[èe]tre))(?P<after>.*)",
    re.I,
)
_NOT_THE_PRICE = re.compile(
    r"honoraires?\b(?! (?:inclus|compris))|[a-z] au m2|\b(?:frais|taxe|charge|loyer|mensualite"
    r"|apport|net|hors|estim|rente|bouquet|mise a|jusqu|capital\b)|\b(?:moins|remise) de$"
)
_SPENT = re.compile(r"\bannuel|\b(?:entre|et)$")  # before an amount: « entre 1 200 € et 1 700 € »
_A_YEAR = re.compile(r"^(?:par )?an(?:nuels?)?\b")  # after it
_FEES = re.compile(
    r"(annuel(?: d[eu]s?)?(?: la| les)? )?\b(?<!hors )(?:charges(?! compris)|quote.part)\b"
    rf"((?:(?!taxe|[ée]nerg)[^0-9€.,;]){{0,90}}?)({_FIGURE}) ?(?:{_EURO}|EUR\b)(.{{0,9}})",
    re.I,
)
_AREA = re.compile(rf"(?:env(?:iron|\.)? ?)?({_FIGURE}) ?({_M2})?(?: ?env(?:iron|\.)?)?", re.I)
_SIZE = re.compile(
    r"(?<![0-9])([0-9]{1,2}) ?pi.ces?(?:\(s\))?(?:[ ,|·•–-]{1,5}| de )"
    r"(?:([0-9]{1,2}) ?chambres?(?:\(s\))?[ ,|·•–-]{1,5})?"
    rf"({_FIGURE}) ?{_M2}(?! (?:de |en )?(?:terrain|jardin|parcelle|terrasse))",
    re.I,
)
"""« 5 pièces, 112 m² » in a title or in a line."""
_PLOT = re.compile(rf"\bterrains?\b[^0-9]{{0,40}}({_FIGURE}) ?{_M2}", re.I)
_COUNT = re.compile(r"([0-9]{1,2})(?: [a-zéè]{1,12}(?:\(s\)|\.)?)?", re.I)  # « 4 ch. »
_BOX = re.compile(r"(oui|[1-9][0-9]?(?:(?: [0-9]{1,2})? m2)?)|non|0")
_TOGETHER = re.compile(rf"([^0-9]{{0,60}}?)({_FIGURE}(?: ?{_M2})?)([^0-9]{{0,60}})", re.I)
_OTHERS = re.compile(
    r"\b(?:biens?|annonces?) (?:immobiliers? )?similaires?|\bautres (?:biens|annonces)"
    r"|\b(?:aimerez|apprecierez|pourriez) (?:aussi|egalement)"
    # « Peut » and « pourrait » are said of this one.
    r"|\bp(?:ourraient|euvent) (?:aussi |egalement )?vous (?:plaire|interesser)"
    r"|^en decouvrir plus$"
    r"|^(?:nos |les )?(?:derniers )?biens (?:deja |recemment )?vendus$"
    r"|^nos (?:dernieres ventes|coups de c(?:oe|œ)ur)$"
)
_SOLD = re.compile(
    r"(?:ancien )?(?:deja )?(?:vendue?|sold|reservee?"
    r"|sous (?:compromis|offre|promesse)(?: de vente| d achat)?|compromis (?:signe|en cours)"
    r"|offre acceptee)(?: par (?:nos soins|l agence|notre agence)\b.{0,60})?"
)
_WAS_SOLD = re.compile(
    r"\b(?:il|elle|bien|maison|appartement) (?:a (?:deja )?ete vendu|n est plus disponible)"
    r"|\bannonce (?:n est plus (?:disponible|en ligne)|n existe plus|a expire|est expiree"
    r"|(?:est|a ete) (?:desactivee|retiree|supprimee))"
)
_REPORT = re.compile(r"\bsignale[rz]\b")
"""« Signaler : cette annonce n'existe plus »: what a visitor may tell the site."""
_UNDER_OFFER = re.compile(r"\W{0,5}sous (?:compromis|offre) ?[:!*–—-]", re.I)
_SALE = re.compile(
    r"€|\b(?:ventes?|vendre|vendue?s?|achat|acheter|acqu[ée]reurs?|prix|honoraires|mandat)\b", re.I
)
_RENTAL = re.compile(r"\b(?:a louer|locations?)\b")
_FOR_SALE = re.compile(r"\b(?:vente|vendre|achat)\b")
_LEASE = re.compile(r"\b(?:depot de garantie|a la charge du locataire)\b")
_NO_LEASE = re.compile(r"(?:/|par) ?m[²2è]|%|bar[èe]me|compromis|promesse|r[ée]servation", re.I)
"""« Honoraires de location : 8 €/m² », in the fees of an agency; « 5 % au compromis »."""
_PICTURE = re.compile(r"\.(?:jpe?g|png|webp)$", re.I)
_JS = re.compile(r"\s*javascript:", re.I)  # a button, which leads to no other page
_HOMES = re.compile(r"annonce|detail|biens?\b|vente|achat", re.I)
_FOR_WORK = re.compile(
    r"\bimmeuble (?:a )?(?:usages? )?(?:de )?"
    r"(?:commercia(?:l|ux)|professionnels?|tertiaires?|industriels?|bureaux|commerces?)\b"
)
_WORK_FIRST = re.compile(
    r"(?:a vendre|vends?|vente)(?: d)?(?: une?| des?)? (?:local|locaux|murs|bureaux?)\b"
)
_LIVED_IN = re.compile(
    r"\b(?:app?artements?|apparts?|app?ts?|logements?|logts?|habitations?|habitables?|habitats?"
    r"|habiter|residentiel(?:le)?s?|studios?|studettes?|maisons?|duplex|triplex|souplex|lofts?"
    r"|mixtes?|chambres?(?! (?:froides?|de commerce|des notaires))|[tf] ?[1-9](?: ?bis)?)\b"
)
_A_HEAD = re.compile(r"/ ?hab", re.I)  # « 45 m²/hab. » of green spaces, in the town
_LEAST = 7  # m² for each room of a home. Of 4,142 homes for sale, the smallest has eight
_CARD = 24  # pieces of text and pictures. The largest one met has twelve
_MOST = 10_000  # pieces in a page, letters in a piece. The most met: 3,516 and 4,812
_TOO_FEW = 300  # letters of a page, menus apart: the home is not there, or its page is odd
_ELSE = "link to another"
_LETTERS = {*"ABCDEFG"}


class _Bit(NamedTuple):
    """A piece of the text of a page, as long as no element cuts it."""

    text: str
    shared: float  # how deep is the closest element that also holds the piece before
    place: Tag
    inside: str = ""  # « h1 », « a », or ``_ELSE``
    photo: str = ""  # the address of a picture: then there is no text
    leads: bool = False  # to another listing of the site: neither


def read_any(
    page: Page,
    *,
    source: str,
    external_id: str,
    seller: Seller | None = Seller.PROFESSIONAL,
    sold_too: bool = False,
) -> ListingDraft:
    """The home that this page is about, and nothing of the others that it shows. ``seller``: who
    sells on this site, when it is always the same. ``sold_too``: to know which home is over.

    The surest first, and a later one never replaces what an earlier one said:
    1. What is written next to a label: a row of a table, « Surface habitable : 112 m² »,
       « 5 pièces » under an icon that has a name.
    2. The structured data of the page (JSON-LD), when they are about this home.
    3. The titles and the address of the page, for the kind, the town, the rooms and the
       plot, then the area written just after the rooms.
    The price is the one on the screen, never the one of the data. A figure of the
    description is never taken for a field, but for the fees of a condominium: the law has
    every agency write them in the same words. Claude reads the rest of the description.

    ``NoHomeError`` when the page says that it is no home for sale: a rental, a holiday let, a
    shop, an office, a car park, a whole new building. ``SoldError`` when it says so of this
    home. ``SiteChangedError`` when it gives neither a price nor an area, or little else: whoever
    asked took it for a listing, and can't tell a page that changed from one that never was one.
    """
    soup = read_html(page.text)
    seen = _own(list(islice(_bits(soup, page.url), _MOST)))
    bits = _joined(seen)
    if not sold_too and _is_sold(bits):
        raise SoldError(GONE)
    scales = _scales(bits)
    every, spent = _told(bits, {at for scale in scales for at in scale})
    told = {name: values[0] for name, values in every.items()}
    told |= {name: max(times, told.get(name, 0)) for name, times in _listed(bits).items()}
    data = _structured(soup)
    path = unquote(urlsplit(page.url).path)
    head = {str(tag.get("property")): str(tag.get("content") or "") for tag in soup("meta")}
    shown, *titles = names = _names(soup, head, bits)
    of_what = told.get("type", "")
    of_the_home = of_what if _kind_of(of_what) in (Kind.HOUSE, Kind.APARTMENT) else ""
    called = [told.get("kind", of_the_home), shown, path, *titles, of_what, told.get("sale", "")]
    kind, price = _kind(called), _price(bits)
    if kind is Kind.OTHER or (price is None and _is_rental(bits, called)):
        raise NoHomeError(_NO_HOME)
    description = _description(bits)
    if kind is Kind.BUILDING and _is_for_work([shown, *titles], description, bits):
        raise NoHomeError(_NO_HOME)
    forms = {form for form, said in OUTRIGHT.items() if any(map(said.search, called))}
    lines = (bit.text for bit in bits if len(bit.text) < 90 and bit.inside != "a")
    size = next(filter(None, map(_SIZE.search, lines)), None)
    living = told.get("living_area") or _on_the_screen(data.get("living_area"), bits)
    land = told.get("land_area") or data.get("land_area")
    rooms = told.get("rooms") or _rooms(names)
    bedrooms = told.get("bedrooms") or data.get("bedrooms") or (size and number(size[2]))
    if kind is Kind.LAND:
        plot = next(filter(None, map(_PLOT.search, names)), None)
        land = land or told.get("area") or living or (plot and number(plot[1]))
        living = rooms = bedrooms = None
    else:
        told_ones = (living, _beside_the_rooms(bits, spent, every), size and number(size[3]))
        # « Surface » among the last: some sites give that of the land there. And « 15 m²
        # habitables » in a house of six rooms is the size of its attic.
        several = (*told_ones, told.get("area"), told.get("carrez"))
        living = next((one for one in several if one and one >= _LEAST * (rooms or 0)), None)
        if living and bedrooms and living < _LEAST * (bedrooms + 1):  # « 13 », by a slip
            bedrooms = None
    ticked = {name: name in every and all(every[name]) for name in _TICKED}
    # « Garage : oui » and « Garage : 16 m² » are at least one place, without a count.
    counts = (map(number, every.get(name, ())) for name in ("parking", "garage"))
    places = labels.total(*(max(filter(None, found), default=0) for found in counts))
    conditions = set(every.get("condition") or [data.get("condition")])
    signs = sum(map(bool, (price, living or land, kind or rooms or bedrooms)))
    besides = [path, description[:200]]
    town = _town(soup, data, names, bits, told.get("postcode", ""), besides) if signs > 1 else {}
    # An amount alone, as in legal notices, is not the price of a home. Nor is « maison » with
    # an amount, as in articles and lists, when nothing tells its size nor its town.
    if signs < 2 or not (living or land or rooms or bedrooms or town):
        raise SiteChangedError(CHANGED) from LookupError("neither a price nor an area")
    if price is None and not _is_for_sale(bits, called):
        raise SiteChangedError(CHANGED) from LookupError("no price, nor a word about a sale")
    # No sign: a list of homes begins with « Maison » too.
    kind = kind or _kind_beside(_beside_the_title(bits, names)[1])
    if not (price or kind or town):  # a list, once the homes that it leads to are left out
        raise SiteChangedError(CHANGED) from LookupError("neither a price, a kind nor a town")
    return ListingDraft(
        source=source,
        external_id=external_id,
        channel=Channel.SITE,
        url=page.url,
        title=_title(names, town.get("city", "")),
        description=description,
        published_at=moment(data.get("published")),
        photos=_photos(seen, data.get("photos"), head.get("og:image", "")),
        facts=facts(
            Origin.FIELD,
            transaction=Transaction.SALE,
            kind=kind,
            sale_forms=frozenset(forms) or None,
            price=price,
            living_area=living,
            land_area=land if kind is not Kind.APARTMENT else None,  # that of the whole building
            garden_area=told.get("garden_area"),
            rooms=rooms,
            bedrooms=bedrooms,
            bathrooms=told.get("both") or labels.total(told.get("bath"), told.get("shower")),
            condo_fees=max(every.get("fees", [(False, _fees(bits))]))[1],
            condition=conditions.pop() if len(conditions) == 1 else None,
            floor=told.get("floor") if kind is Kind.APARTMENT else None,  # a house has some too
            lift=ticked["lift"] or None,
            heating=told.get("heating"),
            orientations=told.get("orientations"),
            parking_spaces=places,
            parking=None if places else ticked["parking"] or ticked["garage"] or None,
            pool=ticked["pool"] or None,
            outdoor_spaces=labels.ticked(
                {
                    OutdoorSpace.BALCONY: ticked["balcony"],
                    OutdoorSpace.TERRACE: ticked["terrace"],
                }
            ),
            storage_rooms=labels.ticked(
                {StorageRoom.CELLAR: ticked["cellar"], StorageRoom.ATTIC: ticked["attic"]}
            ),
            **town,
            **_classes(every, data, seen, bits, scales),
            year_built=told.get("year_built") or data.get("year_built"),
            seller=seller,
        ),
    )


class Left(NamedTuple):
    """What a page shows of its home, for whoever reads it as a person does."""

    text: str  # one line for each piece of the page
    photos: tuple[str, ...] = ()


def left_to_read(page: Page) -> Left:
    """The words and the photos of a page that no rule can read, without its menus, the top of its
    site, where the user may be named, nor the other homes that it shows. All of its words but
    these when hardly any would be left."""
    soup, whole = read_html(page.text), page.text
    words = (one for one in soup.descendants if type(one) is NavigableString)
    pieces = [(one, _Bit(" ".join(one.split()), 0.0, one.parent)) for one in islice(words, _MOST)]
    late = [one for one, bit in pieces if _is_kept_for_later(bit)]
    if away := [*late, *soup.find_all(_is_the_top)]:
        for one in away:
            one.extract()
        whole = str(soup)
    seen = _own(list(islice(_bits(soup, page.url), _MOST)))
    text = "\n".join(bit.text for bit in _joined(seen))
    main = soup.find("meta", property="og:image")
    photos = _photos(seen, _structured(soup).get("photos"), str((main or {}).get("content") or ""))
    return Left(text if len(text) >= _TOO_FEW else plain(whole), photos)


# ---- What the page shows ----


def _bits(soup: BeautifulSoup, here: str) -> Iterator[_Bit]:
    """The text of the page in its order, without what is hidden, nor its menus and forms."""
    # Some old sites put their whole page in a form, title included.
    titles = soup("h1", limit=3)
    whole = {id(one) for title in titles for one in title.parents if one.name == "form"}
    stack, shared = [(iter((soup.body or soup).contents), "")], 0.0
    while stack:
        children, inside = stack[-1]
        child = next(children, None)
        if child is None:
            stack.pop()
            shared = min(shared, len(stack))
        elif isinstance(child, Tag):
            if child.name == "img":
                yield _Bit("", shared, child, inside, _address(child, here))
                shared = len(stack)
            elif id(child) in whole or not _is_hidden(child):
                link = (child.get("href") or "") if child.name == "a" else ""
                photo = _absolute(link, here) if _PICTURE.search(link) else ""
                leads = not photo and _is_another(here, link)
                if leads:
                    inside = _ELSE
                elif child.name in ("h1", "a") and inside in ("", "a") and not _JS.match(link):
                    inside = child.name
                # Of a button, only the photo that it makes larger: its words are its own.
                stack.append((iter(child("img") if child.name == "button" else child), inside))
                said = "" if child.contents else _drawn(child)
                if photo or leads or said:
                    yield _Bit(said, shared, child, inside, photo, leads)
                    shared = len(stack)
        elif type(child) is NavigableString and (text := " ".join(child[:_MOST].split())):
            yield _Bit(text, shared, child.parent, inside)
            shared = len(stack)


def _is_hidden(element: Tag) -> bool:
    return element.name in _HIDDEN or _is_not_drawn(element)


def _is_not_drawn(element: Tag) -> bool:
    return re.search(r"display ?: ?none", element.get("style") or "") is not None


def _drawn(element: Tag) -> str:
    """« DPE : D » for an empty element, that a script fills: ``data-class="D"
    data-unit="kWh/m²"``."""
    data = [str(value) for name, value in element.attrs.items() if name.startswith("data-")]
    letter = next((one for one in data if one in _LETTERS), "")
    unit = re.search(r"\b(?:(kwh)|kg ?(?:eq ?)?co)", " ".join(data)[:300], re.I) if letter else None
    return f"{'DPE' if unit[1] else 'GES'} : {letter}" if unit else ""


def _absolute(link: str, here: str) -> str:
    try:
        return urljoin(here, link.strip())
    except ValueError:
        return ""


def _is_another(here: str, link: str) -> bool:
    """Whether a link leads to another page of the site, with a number, named after a home."""
    if not link:
        return False
    ours, there = urlsplit(here), urlsplit(_absolute(link, here))
    if there.netloc.removeprefix("www.") != ours.netloc.removeprefix("www."):
        return False
    if there.path.strip("/") == ours.path.strip("/"):
        return False
    if "/programme" in there.path:  # the one that this home is part of
        return False
    # Not a search for « a figure, then no slash until the end »: from each figure of a link that
    # has a million of them, it would go to the end again. And nothing else runs meanwhile.
    numbered = re.search("[0-9]", there.path.rstrip("/").rpartition("/")[2])
    return bool(numbered and (_HOMES.search(there.path) or _kind_of(there.path)))


def _own(bits: list[_Bit]) -> list[_Bit]:
    """What is about this home."""
    others: set[int] = set()
    for at, bit in enumerate(bits):
        if bit.inside == _ELSE:
            others.add(at)
        if at in others or not bit.text or len(bit.text) > 120:
            continue
        if re.search(_EURO, bit.text, re.I) or _SOLD.fullmatch(_bare(bit.text)):
            others.update(_card(bits, at))
        elif bit.inside != "a" and _OTHERS.search(_bare(bit.text)):
            after = " ".join(one.text for one in bits[at + 1 : at + 4])
            if not re.match("sur ce(?:t|tte)? ", _bare(after)):  # « En découvrir plus » before it
                others.update(range(at, len(bits)))
                break
    kept, shared = [], 0.0
    for at, bit in enumerate(bits):
        shared = min(shared, bit.shared) if kept else bit.shared
        if at not in others:
            kept.append(bit._replace(shared=shared))
            shared = float("inf")
    return kept


def _around(bits: Sequence[_Bit], at: int, most: float) -> Iterator[tuple[int, int]]:
    """The elements around a piece, from the closest: where each one begins and ends."""
    low, high = at, at + 1
    while True:
        after = bits[high].shared if high < len(bits) else 0
        depth = max(bits[low].shared if low else 0, after)
        if depth <= 0:
            return
        while low and bits[low].shared >= depth and high - low <= most:
            low -= 1
        while high < len(bits) and bits[high].shared >= depth and high - low <= most:
            high += 1
        if high - low > most:
            return
        yield low, high


def _card(bits: list[_Bit], at: int) -> range:
    """The small element around a figure that leads to another listing, if there is one, with
    the pictures that go with it."""
    card = range(0)
    for low, high in _around(bits, at, _CARD):
        if any(bit.inside == "h1" for bit in bits[low:high]):
            break
        if card and any(bit.text for bit in (*bits[low : card.start], *bits[card.stop : high])):
            break
        if card or any(bit.leads for bit in bits[low:high]):
            card = range(low, high)
    return card


def _joined(bits: list[_Bit]) -> list[_Bit]:
    """Only the texts, each figure with its unit and each label with its colon."""
    kept: list[_Bit] = []
    shared = float("inf")
    for bit in bits:
        shared = min(shared, bit.shared)
        if not bit.text:
            continue
        last = kept[-1].text if kept else ""
        raised = bit.place.name in ("sup", "sub")
        is_a_unit = last[-1:].isdigit() and _UNIT.match(bit.text)
        if last and len(last) < 200 and (is_a_unit or raised or bit.text == ":"):
            kept[-1] = kept[-1]._replace(text=f"{last}{'' if raised else ' '}{bit.text}")
        else:
            kept.append(bit._replace(shared=shared))
        shared = float("inf")
    return kept


# ---- What stands next to a label ----


def _told(bits: list[_Bit], graded: set[int]) -> tuple[dict[str, list[Any]], dict[int, str]]:
    """The values of each label that we know, in their order, and the label of each value."""
    told: dict[str, list[Any]] = defaultdict(list)
    spent: dict[int, str] = {}
    for at, bit in enumerate(bits):
        if bit.inside == "a" or _A_HEAD.search(bit.text):
            continue
        name = _LABEL.get(_key(bit.text))
        found = _beside(bits, at, name, graded) if name else _said_at_once(bit.text, at)
        if found and (found[2] == at or found[2] not in spent):  # a value has a single label
            told[found[0]].append(found[1])
            for box in found[1] if found[0] == "others" else ():
                told[box].append(True)
            spent.setdefault(found[2], found[0])
    return dict(told), spent


_Found = tuple[str, Any, int]
"""The name of a fact, its value, and which piece of the page says it."""


def _beside(bits: list[_Bit], at: int, name: str, graded: set[int]) -> _Found | None:
    """What stands just before a label or just after it, whichever is closer in the page.
    When both are as close, only one of them may have a meaning."""
    before = bits[at].shared if at and not bits[at].text.endswith(":") else 0
    if at and bits[at - 1].shared > before:  # « Cuisine 12 m² », then « Jardin » without a size
        before = 0
    after = bits[at + 1].shared if at + 1 < len(bits) else 0
    if name == "others":  # the title of a list, and not one of its items
        items = list(takewhile(lambda bit: bit.shared > after, bits[at + 2 : at + 40]))
        level = min((bit.shared for bit in items), default=0)
        # « Stationnement », then its own « — »: a row of the table that comes after this one.
        rows = [bit.shared > level for bit in items]
        alone = zip((*bits[at + 1 : at + 2], *items), (*rows, False), strict=False)
        listed = " - ".join(bit.text for bit, is_a_label in alone if not is_a_label)
        ticked = _value(name, listed, "") if before < after else None
        return (name, ticked, at + 1) if ticked else None
    found = [
        (name, value, where)
        for shared, where in ((before, at - 1), (after, at + 1))
        if shared and shared == max(before, after) and where not in graded
        if (value := _value(name, bits[where].text, bits[at].text)) is not None
    ]
    return found[0] if len(found) == 1 else None


def _said_at_once(text: str, at: int) -> _Found | None:
    """« Surface habitable : 112 m² », « 5 pièces », « Classe énergie D », « Exposition sud »."""
    label, _, value = text.partition(":")
    if not value and len(text) < 40:
        words = text.split()
        for cut in range(1, len(words)):
            name = _LABEL.get(_key(" ".join(words[:cut])))
            read = _value(name, " ".join(words[cut:]), "") if name in _BESIDE else None
            if read is not None:
                return name, read, at
    if _key(label) not in _LABEL:
        found = _TOGETHER.fullmatch(text)
        if not found:
            return None
        before, value, after = found.groups()
        label = f"{before} {after}"
        if value.isdigit() and not _key(after) and _LABEL.get(_key(before)) in _ROOMS:
            return None  # « Chambre 1 » is the first one, and not how many there are
    name = _LABEL.get(_key(label))
    read = _value(name, value, label) if name else None
    return None if read is None else (name, read, at)


def _listed(bits: list[_Bit]) -> dict[str, int]:
    """How many rooms of each sort has a list with a line for each: « 1 Salle de bains »."""
    lines = [bit for bit in bits if bit.text.startswith("1 ")]
    held = Counter((_LABEL.get(_key(bit.text[2:])), id(bit.place.parent)) for bit in lines)
    return {name: n for (name, _), n in reversed(held.most_common()) if name in _ROOMS and n > 1}


def _value(name: str, text: str, label: str) -> Any:
    """What a text means next to this label. None when it is about something else."""
    text = text.strip(" :*-–—")
    if name in _AREAS:
        found = _AREA.fullmatch(text)  # « Terrain : 10 » counts those for sale
        in_metres = found and (found[2] or "m2" in _bare(label) or _key(label) == "surface terrain")
        return number(found[1]) if in_metres else None
    if name in _COUNTS and (found := _COUNT.fullmatch(text)):
        return int(found[1])
    if name in _COUNTS | _TICKED:
        found = _BOX.fullmatch(_bare(text)) if name in _TICKED else None
        return found[1] is not None if found else None
    if name == "others":  # « Cave - Terrasse - Ascenseur »
        listed = re.split(" - |,", text, maxsplit=40)
        keys = (_key(one).removeprefix("garage ") for one in listed)  # « Garage / Parking »
        return {_LABEL.get(key) for key in keys} & _TICKED or None
    if name == "condition":  # « En bon état »
        return _CONDITIONS.get(_bare(text).removeprefix("en ").removesuffix(" etat"))
    if name in _CLASSES:
        found = _GRADE.fullmatch(text)
        return found[1] if found else None
    if name == "postcode":
        return text if re.fullmatch("[0-9]{5}", text) else None
    if name == "fees":
        found, times = _PRICE.fullmatch(text), _times_a_year(f"{label} {text}")
        amount = times * (number(found["figure"]) or 0) if found else 0
        return (times == 1, amount) if amount else None  # what is said by the year comes first
    if name == "year_built":
        return int(text) if re.fullmatch("(?:1[0-9]|20)[0-9]{2}", text) else None
    if name == "floor" and re.search(r"\bn(?:om)?b|s\b", label, re.I):  # those of the building
        return None
    if name in _READ:
        return _READ[name](text)
    return text


def _fees(bits: list[_Bit]) -> float:
    """Those of a year, in the sentence that the law asks for: « charges annuelles : 1 200 € »,
    « quote-part du budget prévisionnel : 1 200 €/an »."""
    for bit in bits:
        for found in islice(_FEES.finditer(bit.text if bit.inside != "a" else ""), 4):
            yearly, between, figure, after = found.groups()
            if yearly or "annuel" in between.lower() or _A_YEAR.match(_bare(after)):
                return number(figure) or 0
    return 0


def _times_a_year(text: str) -> int:
    """0 when nothing tells the period of the fees."""
    text = _bare(text)
    if re.search(r"\b(?:mois|mensuel)", text):
        return 12
    return int(bool(re.search(r"\b(?:an|annee|annuel)", text)))


# ---- What the page is about ----


def _names(soup: BeautifulSoup, head: dict[str, str], bits: list[_Bit]) -> list[str]:
    """The titles of the page, the one on the screen first, without the name of the site."""
    shown = " ".join(dict.fromkeys(bit.text for bit in bits if bit.inside == "h1"))
    site = _bare(head.get("og:site_name", ""))
    title = soup.title.get_text(" ") if soup.title else ""
    return [
        " - ".join(
            piece
            for piece in re.split(r"\s*[|·•]\s*|\s+[-–—]\s+", " ".join(name.split())[:300])
            if _bare(piece) != site
        )
        for name in (shown, head.get("og:title", ""), title)
    ]


def _beside_the_title(bits: list[_Bit], names: list[str]) -> tuple[str, list[str]]:
    """The line just above it, and the short ones that come just after it."""
    called = {_bare(name) for name in names} - {""}
    titles = (at for at, bit in enumerate(bits) if bit.inside == "h1")
    others = (at for at, bit in enumerate(bits) if _bare(bit.text) in called)
    title = next(chain(titles, others), 0)
    above = bits[title - 1].text if title and bits[title - 1].inside != "a" else ""
    near = bits[title : title + 12]
    return above, [bit.text for bit in near if len(bit.text) < 90 and bit.inside != "h1"]


def _kind(called: list[str]) -> Kind | None:
    kinds = filter(None, map(_kind_of, called))
    perhaps = any(_PERHAPS & set(_bare(text).split()[:2]) for text in called)
    return next(kinds, Kind.HOUSE if perhaps else None)


def _kind_beside(near: list[str]) -> Kind | None:
    """« - Appartement », unless another line there begins with « Maison »."""
    begun = {_KIND.get(_bare(line).partition(" ")[0]) for line in near}
    homes = begun & {Kind.HOUSE, Kind.APARTMENT}
    return homes.pop() if len(homes) == 1 else None


def _kind_of(text: str) -> Kind | None:
    """The first word that names a kind of home, or something else that is for sale."""
    words = [word for word in _bare(text[:300]).split() if len(word) > 2 or not word.isalpha()]
    for at, word in enumerate(words):
        kind = _KIND.get(word)
        if {word, *words[at + 1 : at + 2]} == {"maison", "appartement"}:  # « maison/appartement »
            return None
        # « À vendre local commercial », but « T3, parking » and « Résidence avec parking ».
        first = at < 2 and words[0].isalpha()
        if kind and (kind is not Kind.OTHER or first or word == "fonds"):
            on_its_land = kind is Kind.LAND and _PERHAPS & set(words[:at])
            return Kind.HOUSE if on_its_land else kind
    return None


def _is_for_work(names: list[str], description: str, bits: list[_Bit]) -> bool:
    """« Immeuble commercial », or a building whose description begins with « À vendre local
    commercial ». Not when anything in the page speaks of a place to live in: a shop with flats
    above it is what many buy a building for. In a doubt, it is shown."""
    titles, text = _bare(" ; ".join(names)), _bare(description)
    if not (_FOR_WORK.search(titles) or _WORK_FIRST.match(text)):
        return False
    # « Nos appartements » is the way to others.
    said = (_bare(bit.text) for bit in bits if bit.inside != "a" and not bit.leads)
    return not any(map(_LIVED_IN.search, (titles, *said)))


def _rooms(names: list[str]) -> int | None:
    found = re.search(r"\b([0-9]{1,2}) ?pieces?\b|\b[tf]([1-9])\b", _bare(" ; ".join(names)))
    return int(found[1] or found[2]) if found else None


def _beside_the_rooms(
    bits: list[_Bit], spent: dict[int, str], every: dict[str, list[Any]]
) -> float | None:
    """« 112 m² », without a label, just before « 5 pièces » or « 3 chambres », or just after. Not
    in a list of homes, which gives several numbers of rooms."""
    if any(len({*every.get(name, ())}) > 1 for name in ("rooms", "bedrooms")):
        return None
    counts = [at for at in range(len(bits)) if spent.get(at) in ("rooms", "bedrooms")]
    for at in (*(at - 1 for at in counts), *(at + 1 for at in counts)):
        if 0 <= at < len(bits) and at not in spent:
            found = _AREA.fullmatch(bits[at].text)
            if found and found[2]:
                return number(found[1])
    return None


def _prices(bits: list[_Bit]) -> Iterator[tuple[int, str]]:
    """Each amount of the page, and the words before it. Neither « 0 € », on request, nor what is
    spent in a year: « énergie : entre 1 200 € et 1 700 € par an »."""
    for at, bit in enumerate(bits):
        if len(bit.text) <= 130 and bit.inside != "a" and (found := _PRICE.fullmatch(bit.text)):
            # « Charges : 1 200 € par an » just before says nothing of this one.
            last = re.split(_EURO, bits[at - 1].text if at else "")[-1]
            before = _bare(found["before"]) or _A_YEAR.sub("", _bare(last[-60:]))
            after = found["after"] or "".join(one.text for one in bits[at + 1 : at + 2])
            amount = round(number(found["figure"]) or 0)
            if amount and not (_SPENT.search(before) or _A_YEAR.match(_bare(after[:20]))):
                yield amount, before


def _price(bits: list[_Bit]) -> int | None:
    """What the home costs, fees included."""
    for amount, before in _prices(bits):
        if amount >= 5000 and not _NOT_THE_PRICE.search(before):
            if before.endswith(("a partir de", "a partir")):  # the cheapest of a whole building
                raise NoHomeError(_NO_HOME)
            return amount
    return None


def _is_rental(bits: list[_Bit], called: list[str]) -> bool:
    """For a page without a price: a title says so, or its first amount is a small one, or its
    text gives the terms of a lease."""
    first = _bare(" ; ".join(called[1:3]))  # the title on the screen, and the address
    if _FOR_SALE.search(first) and not _RENTAL.search(first):  # maybe with its tenant and his rent
        return False
    lines = [bit.text for bit in bits if bit.inside != "a"]
    terms = (at for at, line in enumerate(lines) if _LEASE.search(_bare(line)))
    if any(not _NO_LEASE.search(" ".join(lines[max(at - 1, 0) : at + 2])) for at in terms):
        return not any(OUTRIGHT[SaleForm.TENANTED].search(_bare(line)) for line in lines)
    _, before = next(_prices(bits), (0, "frais"))
    small = "loyer" in before or not _NOT_THE_PRICE.search(before)
    return small or any(_RENTAL.search(_bare(text)) for text in called)


def _is_for_sale(bits: list[_Bit], called: list[str]) -> bool:
    """For a page without a price: a word of it says so, or an amount, were it « 0 € ». A builder
    shows the houses that he has built, with their area and their bedrooms."""
    lines = (bit.text for bit in bits if bit.inside != "a")
    return any(map(_SALE.search, chain(called, lines)))


def _is_sold(bits: list[_Bit]) -> bool:
    """A banner of this home says so. When all of them are there, none is shown."""
    bits = [bit for bit in bits if not _is_kept_for_later(bit)]
    banners = {banner for bit in bits if (banner := _banner(bit))}
    return 0 < len(banners) < 3 or any(map(_says_over, bits))


def _is_kept_for_later(bit: _Bit) -> bool:
    """« Cette annonce n'est plus disponible », in a window that many a page keeps closed until
    that day. What is unfolded at a click is not seen either, but is about the home."""
    return bool(_banner(bit) or _says_over(bit)) and _is_unseen(bit.place)


def _banner(bit: _Bit) -> str | None:
    if len(bit.text) >= 90 or bit.inside == "a":
        return None
    shown = re.split(r"[!*|(]| [-–—] ", bit.text)[0].strip()
    words = _bare(shown)
    if words == "reserve" and shown.endswith("e"):  # « Réserve », a room, and not « Réservé »
        return None
    return words if _SOLD.fullmatch(words) else None


def _says_over(bit: _Bit) -> bool:
    if bit.inside != "a" and _UNDER_OFFER.match(bit.text):
        return True  # « Sous compromis : belle maison… », where its text begins
    words = _bare(bit.text) if len(bit.text) < 160 else ""
    return _WAS_SOLD.search(words) is not None and not _REPORT.search(words)


def _is_the_top(place: Tag) -> bool:
    """The same on all the pages of a site: its name, its menus, and who is signed in. Of 2,655
    pages of agencies, none says there what its home costs."""
    is_a_top = place.name == "header" or place.get("role") == "banner"
    return is_a_top and not place.find("h1") and place.find_parent(_PARTS) is None


def _is_unseen(place: Tag) -> bool:
    """The page says it of this element, or of one around it. Or the browser did, of a page that
    its visitor has sent: only the browser knows its styles."""
    return place.has_attr(UNSEEN) or any(
        one.has_attr("hidden")
        or _is_not_drawn(one)
        or one.get("aria-hidden") == "true"
        or (one.name == "dialog" and not one.has_attr("open"))
        for one in (place, *place.parents)
    )


# ---- Where it is ----

_CODE = re.compile(r"(?<![0-9])[0-9]{5}(?![0-9])")
_FAR = 60  # kilometres between an agency and a home that it sells
_PLACE = re.compile(r"[^0-9()€]{2,60}[(–-] ?[0-9]{5} ?\)?")
_AWAY = (
    "(?:(?:nord|sud|est|ouest) (?:de |d )"
    "|(?:kms?|kilometres?|min|mn|minutes?|proche|(?<!des )(?<!les )pres|proximite) (?:de |d )?)"
)


def _town(
    soup: BeautifulSoup,
    data: dict[str, Any],
    names: list[str],
    bits: list[_Bit],
    labelled: str,
    besides: list[str],
) -> dict[str, str]:
    """The town of the home, never the one of the agency. Without a name when the titles only
    say which one is close: « à 8 km au nord de Nantes », « proche Clisson »."""
    called, found = list(map(_bare, names)), {}
    for found in _towns(soup, data, names, bits, labelled, besides):
        away = re.compile(rf"\b{_AWAY}{_bare(found['city'])}\b")
        if not any(map(away.search, called)):
            return found
    return found and {"city": ""}


def _towns(
    soup: BeautifulSoup,
    data: dict[str, Any],
    names: list[str],
    bits: list[_Bit],
    labelled: str,
    besides: list[str],
) -> Iterator[dict[str, str]]:
    """The surest first."""
    city, code = str(data.get("city") or "")[:60], str(data.get("postcode") or "")
    called = [*names, besides[0]]
    for text in (f"{city} {code}", *(f"{one} {labelled}" for one in called)):
        yield from islice(_coded(text), 1)
    nearby = _nearby(soup)
    above, near = _beside_the_title(bits, names)
    beside = [found for text in near for found in islice(_coded(text), 1)]
    if ours := nearby.get(name_key(above)):  # « NANTES ». Then another code is the agency's
        yield from (found for found in beside if found["city"] == ours)
        yield {"city": ours}
    if city and re.fullmatch("[0-9]{5}", code):  # a town that merged since
        yield {"city": city, "postcode": code}
    if load_towns().named(city) and any(f" {_bare(city)} " in f" {_bare(one)} " for one in called):
        yield {"city": city}
    # « Vue », « Bourg », « Loué »: a town, unless the page writes it in small letters.
    written = " ".join((*names, *near, besides[-1]))
    small = {_bare(word) for word in re.findall(r"\b[a-zà-ÿ]\w*", written)}
    titled = [run for name in names for run in _runs(name) if run not in small]
    lines = [run for run in (_bare(_CODE.sub("", text)) for text in near) if run not in small]
    in_titles, in_lines, in_address, in_text = (
        f" {_bare(text)} " for text in (" ; ".join(names), " ; ".join(near), *besides)
    )
    for one in _named([*titled, *lines], (in_address,), nearby):
        yield next((found for found in beside if found["city"] == one["city"]), one)
    yield from _alone(bits)  # after what the address confirms: it may be where the agency is
    yield from beside
    yield from _named(titled, (in_lines, in_text), nearby)
    # A line may be the town of the agency, and the text names those around: no proof together.
    yield from _named(lines, (in_titles,), nearby)


def _named(
    runs: Iterable[str], places: Iterable[str], nearby: dict[str, str]
) -> Iterator[dict[str, str]]:
    """The towns close by that these words name, when one of those places names them too."""
    for run in runs:
        known = nearby.get(name_key(run))
        if known and any(f" {run} " in place for place in places):
            yield {"city": known}


def _alone(bits: list[_Bit]) -> Iterator[dict[str, str]]:
    """« REZÉ (44400) » and nothing else on its line, when no other line names another town so.
    Not « 44400 Rezé »: thus end addresses, that of the agency before all."""
    lines = (bit.text for bit in bits if bit.inside != "a" and _PLACE.fullmatch(bit.text))
    held = {}
    for line in islice(lines, 20):
        for found in islice(_coded(line), 1):
            if name_key(found["city"]).startswith(name_key(_CODE.sub("", line))):
                held[found["city"]] = found
    yield from held.values() if len(held) == 1 else ()


def _runs(text: str) -> Iterator[str]:
    """Each group of its words that may be the name of a town, the longest first."""
    words = _bare(text).split()
    for size in range(min(len(words), 6), 0, -1):
        for start in range(len(words) - size + 1):
            yield " ".join(words[start : start + size])


def _coded(text: str, limit: int = 4) -> Iterator[dict[str, str]]:
    """« Maison à Rezé (44400) », « 44400 REZE »."""
    towns = load_towns()
    for found in islice(_CODE.finditer(text), limit):
        code = found[0]
        before = _bare(text[max(found.start() - 60, 0) : found.start()]).split()[-6:]
        after = _bare(text[found.end() : found.end() + 60]).split()[:6]
        around = towns.named("", code)
        wholes = (towns.get(town.part_of) for town in around if town.part_of)
        names = {name_key(t.name): t.name for t in (*filter(None, wholes), *around)}
        runs = {
            name_key(" ".join(words[start:end]))
            for words in (before, after)
            for start in range(len(words))
            for end in range(start + 1, len(words) + 1)
        }
        for run in sorted(runs, key=len, reverse=True):
            begins = len(run) > 6 and run not in _PERHAPS
            begun = (key for key in names if begins and key.startswith(run))
            if key := run if run in names else next(begun, None):
                yield {"city": names[key], "postcode": code}
                break


def _nearby(soup: BeautifulSoup) -> dict[str, str]:
    """The towns around the first that the page names with its code, by every way to write them.

    Many towns share their name, and many words are a town somewhere: « Plan », « Louer ».
    An agency sells around its own address, which most pages give.
    """
    for place in _coded(soup.get_text(" "), limit=60):
        for town in load_towns().named(place["city"], place["postcode"])[:1]:
            return _names_around(town.insee)
    return _large_towns()


@lru_cache(maxsize=1)
def _large_towns() -> dict[str, str]:
    """All that is left when a page gives no postcode at all, not even that of its agency."""
    everywhere = load_towns().within(46.6, 2.4, 1_000)
    return {name_key(town.name): town.name for town in everywhere if town.population > 30_000}


@lru_cache(maxsize=64)
def _names_around(insee: str) -> dict[str, str]:
    """Each town around this one by its name, and by a beginning that no other shares."""
    towns = load_towns()
    here = towns.get(insee)
    near = towns.within(here.latitude, here.longitude, _FAR) if here else []
    begun = defaultdict(set)
    for town in near:
        words = re.split("[-' ]", town.name)
        for size in range(2, len(words)):
            begun[name_key(" ".join(words[:size]))].add(town.name)
    short = {key: next(iter(held)) for key, held in begun.items() if len(held) == 1}
    return short | {name_key(town.name): town.name for town in near}


# ---- Its energy ----

_GRADE = re.compile(r"(?i:classe )?([A-G])(?: ?[0-9(:–—-].{0,60})?", re.S)
_UNITS = "kwh kwhep kwhef ep ef kg kgco2 kgeqco2 eqco2 co2 m2 m an par"
_ENERGY = r"dpe|[ée]nerg[a-zé]{0,10}|conso[a-z]{0,12}"
_CLIMATE = r"ges|climat[a-z]{0,6}|[ée]missions?"
_NAMED_GRADE = re.compile(
    rf"(?:.*[^a-zé])?(?:(?P<energy>{_ENERGY})|(?P<climate>{_CLIMATE}|gaz|co2))"
    r"(?:[-_/.][a-z0-9]{0,12}){0,3}?[-_/. ]{1,3}\(?(?P<grade>[A-G])(?![a-z0-9'’é]|.venir)",
    re.I,
)
"""« dpe-ges-B » in the name of a picture or of a style: the last word tells which one."""
_SAID_GRADE = re.compile(
    rf"(?<![a-zé])(?:(?P<energy>(?i:{_ENERGY}))|(?P<climate>(?i:{_CLIMATE})))"
    r"\W{0,4}(?P<grade>[A-G])(?! (?i:venir|r[ée]al|faire))(?=\W*$|[,.;)/|]| [^a-z])"
)
"""« Classe énergie : D » in a sentence, and not « DPE A VENIR »."""


_MEASURED = re.compile(
    r"(?<![\w'’])([A-G])[ :(–=-]{1,4}[0-9]{1,3}(?:[.,][0-9]{1,2})? ?(?i:(kwh)|kg)"
)
"""« C 151 kWh/m²/an », « A : 4 kg CO₂ »: the unit tells which one."""


def _classes(
    every: dict[str, list[Any]],
    data: dict[str, Any],
    seen: list[_Bit],
    bits: list[_Bit],
    scales: list[list[int]],
) -> dict[str, str]:
    """The classes of energy and climate. A scale from A to G says nothing by itself."""
    shown = {name: {*every.get(name, ()), data.get(name)} - {None} for name in _CLASSES}
    named: dict[str, set[str]] = {name: set() for name in _CLASSES}
    for scale in scales[:4]:
        topic, letter = _odd_one_out(bits, scale)
        if topic:
            shown[topic].add(letter)
    for topic, letter in _under_a_title(seen, {id(bits[at].place) for at in chain(*scales)}):
        shown[topic].add(letter)
    for bit in bits:
        for one in islice(_MEASURED.finditer(bit.text), 4):
            shown["energy_class" if one[2] else "ghg_class"].add(one[1])
        found = list(islice(_SAID_GRADE.finditer(bit.text), 4))
        if {one["climate"] is None for one in found} == {True, False}:
            for one in found:
                shown["ghg_class" if one["climate"] else "energy_class"].add(one["grade"])
    # Each element once: a page may put a thousand styles around ten thousand pieces.
    around = {id(tag): tag for bit in seen for tag in _close(bit.place)}
    styles = (style for tag in around.values() for style in tag.get("class") or ())
    for name in (*(unquote(bit.photo[-80:]) for bit in seen), *styles):
        if one := _NAMED_GRADE.match(name[-80:]):
            named["ghg_class" if one["climate"] else "energy_class"].add(one["grade"].upper())
    # Not the climate of an id: whoever writes them says « ges-indice-a » of every home.
    for name in (one for tag in around.values() for one in (tag.get("id") or "").split()):
        if (one := _NAMED_GRADE.match(name[-80:])) and not one["climate"]:
            named["energy_class"].add(one["grade"].upper())
    likely = {name: shown[name] or named[name] for name in _CLASSES}
    return {name: next(iter(letters)) for name, letters in likely.items() if len(letters) == 1}


def _under_a_title(seen: list[_Bit], graded: set[int]) -> list[tuple[str, str]]:
    """« Performance énergétique », « kWh/m²/an », « 132 », then « C »: the class that a title
    names, and the only letter under it. The title may be a picture: « ges.png »."""
    topic, letters, found = "", [], []
    for bit in seen:
        title = bit.text or bit.photo.rpartition("/")[2]
        words = (word for word in _bare(title).split() if not word.isdigit())
        alone = id(bit.place) not in graded and not _MEASURED.search(title)
        if alone and (letter := _letter(bit)):
            letters.append(letter)
        elif {*words} - {*_UNITS.split()}:
            found.append((topic, letters))
            # Where a letter stands before its title, the one after it is about the next title.
            topic, letters = _about(title) if alone and (topic or not letters) else "", []
    found.append((topic, letters))
    return [(topic, letters[0]) for topic, letters in found if topic and len(letters) == 1]


def _letter(bit: _Bit) -> str:
    found = _GRADE.fullmatch(bit.text)
    return found[1] if found else ""


def _scales(bits: list[_Bit]) -> list[list[int]]:
    """Where at least four classes stand in their order, each time that they do."""
    scales: list[list[int]] = [[]]
    for at, bit in enumerate(bits):
        if letter := _letter(bit):
            if scales[-1] and letter <= _letter(bits[scales[-1][-1]]):
                scales.append([])
            scales[-1].append(at)
    return [scale for scale in scales if len(scale) > 3]


def _odd_one_out(bits: list[_Bit], scale: list[int]) -> tuple[str, str]:
    """What a scale is about, and which of its letters isn't made like the others."""
    chains = [[bits[at].place, *islice(bits[at].place.parents, 8)] for at in scale]
    common = set.intersection(*({id(one) for one in chain} for chain in chains))
    tops = [[one for one in chain if id(one) not in common][-1:] for chain in chains]
    whole = next((one for one in chains[0] if id(one) in common), None)
    if whole is None or not all(tops):
        return "", ""
    # In a drawing, each letter is alone in the same « g »: its own element is the odd one.
    for made in ([top for (top,) in tops], [bits[at].place for at in scale]):
        looks = list(map(_style, made))
        counts = Counter(looks).most_common()
        if len(counts) == 2 and counts[1][1] == 1:
            odd = scale[looks.index(counts[1][0])]
            return _topic(whole, bits[max(scale[0] - 6, 0) : scale[0]]), _letter(bits[odd])
    return "", ""


def _style(tag: Tag) -> str:
    """How an element is made, without what differs from one letter to the next."""
    look = f"{tag.name} {' '.join(tag.get('class') or ())}".lower()
    return re.sub(r"(?<![a-z])[a-g](?![a-z])|[0-9]", "", look)


def _topic(scale: Tag, before: list[_Bit]) -> str:
    """Its units, else the words just before it."""
    if unit := re.search(r"(kwh)|kg", scale.get_text()[:3000], re.I):
        return "energy_class" if unit[1] else "ghg_class"
    titles = (_about(bit.text) for bit in reversed(before) if not re.search("[0-9]", bit.text))
    return next(filter(None, titles), "")


def _about(title: str) -> str:
    """Which class some words name, when it is only one of them."""
    words = _bare(title).replace("consommation gaz", "ges")  # thus do some call the climate
    energy, climate = (re.search(rf"\b(?:{one})\b", words) for one in (_ENERGY, _CLIMATE))
    if bool(energy) == bool(climate):
        return ""
    return "energy_class" if energy else "ghg_class"


# ---- Structured data ----

_ABOUT = {"realestatelisting", "product", "house", "apartment", "singlefamilyresidence"}


def _structured(soup: BeautifulSoup) -> dict[str, Any]:
    """What the page tells search engines about its home."""
    data: dict[str, Any] = {}
    about = next((item for item in json_ld(soup) if _types(item) & _ABOUT), {})
    for part in _parts(about):
        size, address = part.get("floorSize"), part.get("address")
        found = {
            "living_area": number(dig(size, "value") if isinstance(size, dict) else size),
            "bedrooms": number(part.get("numberOfBedrooms")),
            "year_built": _value("year_built", str(part.get("yearBuilt")), ""),
            "city": dig(address, "addressLocality"),
            "postcode": dig(address, "postalCode"),
            "published": part.get("datePosted"),
            "photos": part.get("image"),
        }
        for one in dig_list(part, "additionalProperty")[:60]:
            if name := _LABEL.get(_key(str(dig(one, "name")))):
                found.setdefault(name, _value(name, str(dig(one, "value")), "m2"))
        for name, value in found.items():
            if value:
                data.setdefault(name, value)
    return data


def _types(item: dict[str, Any]) -> set[str]:
    kinds = item.get("@type")
    return {str(kind).lower() for kind in (kinds if isinstance(kinds, list) else [kinds])}


def _parts(item: dict[str, Any], depth: int = 3) -> Iterator[dict[str, Any]]:
    yield item
    for name in ("offers", "itemOffered", "about", "mainEntity"):
        inner = item.get(name)
        inner = inner[0] if isinstance(inner, list) and inner else inner
        if isinstance(inner, dict) and depth:
            yield from _parts(inner, depth - 1)


def _on_the_screen(area: float | None, bits: list[_Bit]) -> float | None:
    """The area as the page shows it: some data leave its decimals out, others give another one."""
    if area is None:
        return None
    shown = re.compile(rf"(?<![0-9])({int(area)}(?:[.,][0-9]{{1,2}})?) ?{_M2}", re.I)
    found = next(filter(None, (shown.search(bit.text) for bit in bits)), None)
    return number(found[1]) if found else None


# ---- Its text and its photos ----

_LEGAL = re.compile(
    r"\b(?:rcs|rsac|georisques|bareme|simulation|honoraires (?:inclus|a la charge)"
    r"|montant (?:estime|moyen))\b"
)
_NOT_WRITTEN = (
    "vendre vente achat piece chambre ref immobilier bien residence quartier centre ville"
    " exclusivite detail avec dans des sur"
)
_OF_THE_HOME = re.compile(
    r"\b(?:maison|appartement|studio|terrain|immeuble|pieces?|chambres?|cuisine|sejour|salon"
    r"|jardin|garage|parking|cave|terrasse|balcon|[0-9]+ ?m2|chauffage|vue)\b"
)
_TITLE = re.compile("h[1-6]")
_ENERGY_IS = re.compile(r"diagnostics? de performances? [ée]nerg[ée]tiques?\b", re.I)
_NOT_A_PHOTO = re.compile(
    r"logo|avatar|agent|banner|placeholder|(?<![a-z])no[-_]?(?:photo|image)|\.svg\b", re.I
)
_NOT_OF_A_HOME = re.compile("branding|agent|advis|conseiller|contact|mandataire|negociat", re.I)
"""In the styles around a picture: the agency, or whoever sells for it."""
_DRAWN = re.compile(r"\.(?:png|gif)$", re.I)
_SIZED = re.compile(r"-[0-9]{2,4}x[0-9]{2,4}(?=\.[a-z]{3,4}$)", re.I)  # « facade-1600x900.jpg »
_FIRST_PAGE = re.compile(r"(?:https?://[^/?#]{1,99})?/|https?://[^/?#]{1,99}")


def _title(names: list[str], city: str) -> str:
    """What a person wrote for this home. « Maison 5 pièces 120 m² Nantes » is left out."""
    title = next(filter(None, names), "")
    return plain(title) if _written(title, city) > 1 else ""


def _written(text: str, city: str = "") -> int:
    """How many of its words a program would not have put there by itself."""
    known = {*_NOT_WRITTEN.split(), *_KIND, *_PERHAPS, *_bare(city).split()}
    words = (word for word in _bare(text).split() if word.isalpha() and len(word) > 2)
    return sum(word not in known and word.rstrip("s") not in known for word in words)


def _description(bits: list[_Bit]) -> str:
    """The long text that speaks the most of a home, with all that goes on with it."""
    homely = [
        0 if bit.inside == "a" else len(_OF_THE_HOME.findall(_bare(bit.text[:3000])))
        for bit in bits
    ]
    called = {bit.text for bit in bits if bit.inside == "h1" and len(bit.text) > 60}
    titles = {
        at
        for at, bit in enumerate(bits)
        # The one of the page may be written again, in the path that leads there.
        if _is_a_title(bit) or (not bit.inside and bit.text in called)
    }
    seeds = [at for at, bit in enumerate(bits) if len(bit.text) > 60 and at not in titles]
    seeds.sort(key=lambda at: (homely[at], len(bits[at].text)), reverse=True)

    def words(run: slice) -> int:
        """With those of the title just above."""
        return sum(homely[run]) + sum(homely[at] for at in titles & {run.start - 1})

    runs = [_text_around(bits, seed, homely, titles) for seed in seeds[:4]]
    texts = [bit.text for bit in bits[max([slice(0, 0), *runs], key=words)]]
    while texts and _LEGAL.search(_bare(texts[-1][:120])):
        texts.pop()
    # « Description », « 118 m² », « Retour »
    return plain("\n".join(dropwhile(lambda text: _written(text) < 2, texts)))


def _is_a_title(bit: _Bit) -> bool:
    if len(bit.text) > 100:
        return False
    around = (bit.place, *islice(bit.place.parents, 2))
    return any(_TITLE.fullmatch(tag.name) for tag in around) or bool(_ENERGY_IS.match(bit.text))


def _text_around(bits: list[_Bit], seed: int, homely: list[int], titles: set[int]) -> slice:
    """What goes on with a long piece of text, from the title above it to the next one."""
    above = max((at + 1 for at in titles if at < seed), default=0)
    below = min((at for at in titles if at > seed), default=len(bits))
    low, high = seed, seed + 1
    for step, (start, end) in enumerate(_around(bits, seed, float("inf"))):
        start, end = max(start, above), min(end, below)
        added = [*range(start, low), *range(high, end)]
        # Right beside it, a short line is text too: « 2 chambres ». In a table, it is deeper.
        beside = {at for at in added if step == 0 and _depth(bits, at) == _depth(bits, seed)}
        sizes = [len(bits[at].text) for at in added]
        text = sum(size for at, size in zip(added, sizes, strict=True) if size > 50 or at in beside)
        goes_on = step == 0 or any(homely[at] for at in added)
        if added and not (goes_on and text >= 0.6 * sum(sizes)):
            break
        low, high = start, end
    return slice(low, high)


def _depth(bits: list[_Bit], at: int) -> float:
    """That of the closest element that also holds another piece."""
    return max(bit.shared for bit in bits[at : at + 2])


def _address(image: Tag, here: str) -> str:
    for name in ("data-src", "data-lazy-src", "src"):
        value = image.get(name)
        if isinstance(value, str) and value.strip():
            return _absolute(value, here)
    return ""


def _photos(bits: list[_Bit], said: Any, main: str) -> tuple[str, ...]:
    """Those that the page lists for search engines, else those that it links to, else those of
    one folder: sites keep the photos of a home apart from their logos and from the faces of
    their agents. It is the folder of the main picture of the page or of a link, else the
    fullest. When it has almost none, each photo may have a folder of its own."""
    said = said if isinstance(said, list) else [said]
    named = (one if isinstance(one, str) else dig(one, "url") for one in said)
    listed = [one for one in named if isinstance(one, str)]
    ours = {_folder(one) for one in (main, *listed) if one}
    links, folders = [], defaultdict(list)
    for bit in _of_a_home(bits):
        (links if bit.place.name == "a" else folders[_folder(bit.photo)]).append(bit.photo)
    ours |= set(map(_folder, links))
    best = max(folders, key=lambda one: (one in ours, *_fullness(folders[one])), default="")
    shown = _once(folders[best]) if best in ours or len(folders[best]) > 1 else []
    if 0 < len(shown) < 3:
        shown = _in_a_row(bits, shown[0]) or shown
    found = (web_addresses(_once(one)) for one in (listed, links, shown))
    return max(found, key=lambda photos: min(len(photos), 2))


def _in_a_row(bits: list[_Bit], photo: str) -> list[str]:
    """This photo and those around it, without a word between them, when each has its own folder.
    Two in a folder are the same one, large and small."""
    rows = (list(row) for drawn, row in groupby(bits, lambda bit: bool(bit.photo)) if drawn)
    row = next(row for row in rows if any(bit.photo == photo for bit in row))
    photos = [bit.photo for bit in _of_a_home(row)]
    first = {_folder(one): one for one in reversed(photos)}
    return [*first.values()][::-1] if len(first) > 3 and len(photos) <= 2 * len(first) else []


def _once(photos: list[str]) -> list[str]:
    """A gallery has each photo small and large, by two addresses: the first is kept."""
    kept: dict[str, str] = {}
    for one in photos:
        path = one.partition("?")[0]
        kept.setdefault(_SIZED.sub("", path) if _PICTURE.search(path) else one, one)
    return list(kept.values())


def _fullness(folder: list[str]) -> tuple[int, int]:
    """Icons are drawn, and so are the scales of energy. A photo hardly ever is."""
    drawn = sum(_DRAWN.search(one.partition("?")[0]) is not None for one in folder)
    return len(folder) - drawn, len(folder)


def _of_a_home(bits: list[_Bit]) -> Iterator[_Bit]:
    """The pictures, but for logos, banners and portraits."""
    around = {id(tag): tag for bit in bits if bit.photo for tag in _close(bit.place)}
    others = {
        key
        for key, tag in around.items()
        if _NOT_OF_A_HOME.search(" ".join(tag.get("class") or ()))
        or (tag.name == "a" and _FIRST_PAGE.fullmatch(tag.get("href") or ""))  # a logo
    }
    for bit in bits:
        path = bit.photo.partition("//")[2].partition("/")[2]  # « www.agents.example » is a site
        if path and not _NOT_A_PHOTO.search(path) and others.isdisjoint(map(id, _close(bit.place))):
            yield bit


def _close(place: Tag) -> tuple[Tag, ...]:
    """An element and the three around it."""
    return place, *islice(place.parents, 3)


def _folder(address: str) -> str:
    return address.partition("?")[0].rpartition("/")[0]
