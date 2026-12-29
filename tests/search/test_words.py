"""Fixed expressions of a description, in sentences invented for the tests."""

from dataclasses import replace
from time import process_time

import pytest

from scout.core.listing import (
    Channel,
    Fact,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    strongest,
)
from scout.search.words import first_bid, may_be_an_offer, says_sold, with_words
from tests.patience import in_time


def said(
    description: str, title: str = "", kind: Kind | None = Kind.HOUSE
) -> tuple[bool, str] | None:
    """The answer that these texts give, and its quote."""
    draft = ListingDraft(
        source="exemple",
        external_id="A1",
        channel=Channel.SITE,
        title=title,
        description=description,
        facts=(Fact("rooms", 5, Origin.FIELD),),
    )
    after = with_words(draft, kind)
    assert after.facts[:1] == draft.facts
    if after == draft:
        return None
    (fact,) = after.facts[1:]
    assert (fact.name, fact.origin) == ("detached", Origin.WORDS)
    return fact.value, fact.quote


@pytest.mark.parametrize(
    ("description", "quote"),
    [
        ("Belle maison individuelle de 2012.", "maison individuelle"),
        ("Une maison familiale, individuelle et claire.", "maison familiale, individuelle"),
        ("Maison des années 1930 individuelle", "Maison des années 1930 individuelle"),
        ("Une maison d'architecte individuelle", "maison d'architecte individuelle"),
        ("MAISON INDIVIDUELLE - 4 CHAMBRES", "MAISON INDIVIDUELLE"),
        ("Maison individuelle, semi plain-pied", "Maison individuelle"),
        ("PAVILLON INDIVIDUEL", "PAVILLON INDIVIDUEL"),
        ("Maison de ville non-mitoyenne.", "Maison de ville non-mitoyenne"),
        ("Longère sans aucune mitoyenneté", "sans aucune mitoyenneté"),
        ("Elle est libre de toute mitoyenneté.", "libre de toute mitoyenneté"),
        ("Maison T5 de 120 m² entièrement rénovée, individuelle", None),
        ("La maison est totalement individuelle", "maison est totalement individuelle"),
        ("Pavillon récent individuel", "Pavillon récent individuel"),
        ("Une première maison individuelle", "maison individuelle"),
    ],
)
def test_a_house_may_say_that_it_shares_no_wall(description, quote):
    assert said(description) == (True, quote or description)


@pytest.mark.parametrize(
    ("description", "quote"),
    [
        ("Une maison semi-individuelle à rafraîchir", "semi-individuelle"),
        ("Maison semi individuelle avec garage", "semi individuelle"),  # and not « maison …elle »
        ("MAISON - SEMI -INDIVIDUELLE - JARDIN", "SEMI -INDIVIDUELLE"),
        ("Plain-pied semi-mitoyen", "semi-mitoyen"),
        ("Maison de ville, mitoyenne, de 95 m²", "Maison de ville, mitoyenne"),
        ("Maison 1930 double mitoyenne", "Maison 1930 double mitoyenne"),
        ("Maison jumelée par le garage", "Maison jumelée"),
        ("Elle est mitoyenne d’un seul côté.", "mitoyenne d’un seul côté"),
        ("MITOYENNE DES DEUX COTES", "MITOYENNE DES DEUX COTES"),
        ("Rénovée, avec une seule mitoyenneté", "une seule mitoyenneté"),
        ("Une maison  de\u00a0ville mitoyenne", "maison de ville mitoyenne"),
    ],
)
def test_a_house_may_say_that_it_shares_a_wall(description, quote):
    assert said(description) == (False, quote)


@pytest.mark.parametrize(
    "description",
    [
        "",
        "Maison avec jardin.",
        "Maison avec une cave individuelle",
        "Maison dotée d'un chauffage individuel",
        "Belle maison T4 chauffage individuel gaz",
        "Maison rénovée assainissement individuel",
        "Maison de ville, garage individuel",
        "Pavillon tout confort portail individuel",
        "Maison neuve garage jumelé",
        "Maison 100 m2 garage mitoyen",
        "Quartier calme proche maison mitoyenne",
        "Maison nullement mitoyenne",
        "Maison en rien mitoyenne",
        "La maison offre un garage mitoyen",
        "Une maison et sa grange mitoyenne",
        "Cette maison n'est pas mitoyenne",  # for Claude
        "Aucune maison mitoyenne ne gêne la vue",
        "Quartier calme de maisons individuelles",
        "Garage et terrasse. La deuxième maison individuelle, de type 2,",  # and the first one?
        "Avec une seconde maison individuelle au fond du jardin",
        "Maison en pierre. Individuelle ? À vous de voir.",
        "Maison individuelle. Elle est mitoyenne d'un côté.",  # which is right?
    ],
)
def test_in_doubt_nothing_is_said(description):
    assert said(description) is None


@pytest.mark.parametrize(
    ("description", "quote"),
    [
        ("Première offre possible : 190 000 €, honoraires inclus.", "Première offre possible"),
        ("Prix de la 1ère offre possible : 190 000 €.", "1ère offre possible"),
        ("Première proposition possible : 190 000 €.", "Première proposition possible"),
        ("Le prix affiché est le prix de première offre.", "prix de première offre"),
        ("Il correspond à un prix de première proposition.", "prix de première proposition"),
        ("Un prix de présentation minimum, qui n'engage à rien", "prix de présentation minimum"),
        ("MISE À PRIX : 80 000 €", "MISE À PRIX"),
        ("Une vente interactive. Prix de départ : 150 000 €.", "vente interactive"),
        ("Prix de départ 150 000 €. Fin des enchères lundi.", "enchères"),
        ("Nos ventes aux enchères. Prix de départ : 9 000 €, palier d'enchère : 500 €.", "enchère"),
        ("Cet appartement est proposé en vente interactive.", "est proposé en vente interactive"),
        ("ELLE EST PROPOSÉE A LA VENTE INTERACTIVE", "EST PROPOSÉE A LA VENTE INTERACTIVE"),
        ("La maison sera vendue aux enchères.", "sera vendue aux enchères"),
        ("Le bien est mis en vente aux enchères.", "est mis en vente aux enchères"),
        ("Cette très belle maison de bourg sera vendue aux enchères", "sera vendue aux enchères"),
        ("Notre agence l'annonce en vente interactive. Prix de départ : 9 €", "vente interactive"),
    ],
)
def test_the_price_of_a_home_may_be_no_more_than_a_first_bid(description, quote):
    assert first_bid("Maison à Angers", description) == quote


@pytest.mark.parametrize(
    "description",
    [
        "Notre agence est spécialisée dans les ventes interactives.",
        "Découvrez aussi nos ventes interactives et nos ventes aux enchères.",
        "Prix de départ : 150 000 €, honoraires en sus.",  # not one word of bids
        "Prix de départ : 150 000 €. Spécialiste des ventes interactives.",
        "Prix de départ : 150 000 €. Retrouvez nos ventes aux enchères.",
        "Prix de départ : 150 000 €. Retrouvez nos ventes immobilières aux enchères.",
        "Prix de départ : 150 000 €. Spécialiste de la vente aux enchères.",
        "Le mobilier sera vendu aux enchères.",
        "Le mobilier de la maison sera vendu aux enchères.",
        "La maison voisine est vendue aux enchères.",
        "La maison d'à côté est vendue aux enchères.",
        "Ce bien n'est pas vendu aux enchères : prix ferme.",
        "Prix ferme, remise à prix coûtant du mobilier.",
        "La première offre au prix sera acceptée.",
    ],
)
def test_what_goes_to_the_highest_bidder_has_to_be_this_home(description):
    assert first_bid("Maison à Angers", description) is None


def test_a_title_that_speaks_of_bids_is_enough():
    assert first_bid("Vente interactive : maison à Angers", "Un jardin.") == "Vente interactive"


def test_a_home_sold_to_the_highest_bidder_has_no_price_yet():
    fields = {"price": 150_000, "sale_forms": frozenset({SaleForm.TENANTED}), "rooms": 4}
    draft = ListingDraft(
        source="exemple",
        external_id="A1",
        channel=Channel.SITE,
        description="Mise à prix : 150 000 €.",
        facts=tuple(Fact(name, value, Origin.FIELD) for name, value in fields.items()),
    )
    found = with_words(draft, Kind.APARTMENT)
    both = {SaleForm.TENANTED, SaleForm.AUCTION}
    assert (found.known.sale_forms, found.known.price, found.known.rooms) == (both, None, 4)
    told = Fact("sale_forms", both, Origin.FIELD, "Mise à prix")
    assert strongest(found.facts)["sale_forms"] == told
    # Claude reads the text, and sees one of the two: neither goes away.
    for form in both:
        read = Fact("sale_forms", {form}, Origin.TEXT, "les mots de l'annonce")
        assert replace(found, facts=(*found.facts, read)).known.sale_forms == both


def test_a_site_that_has_a_field_for_auctions_is_taken_at_its_word():
    draft = ListingDraft(
        source="exemple",
        external_id="A1",
        channel=Channel.SITE,
        description="Mise à prix : 150 000 €.",
        facts=(Fact("sale_forms", {SaleForm.AUCTION}, Origin.FIELD),),
    )
    assert with_words(draft, Kind.HOUSE) == draft


def area(description: str, stated: float | None, title: str = "") -> tuple[float, str] | None:
    """What is left to live in, and its proof, when the site states this area."""
    fields = () if stated is None else (Fact("living_area", stated, Origin.FIELD),)
    draft = ListingDraft(
        source="exemple",
        external_id="A1",
        channel=Channel.SITE,
        title=title,
        description=description,
        facts=(*fields, Fact("rooms", 5, Origin.FIELD)),
    )
    after = with_words(draft, Kind.APARTMENT)
    assert after.known.rooms == 5
    if after == draft:
        return None
    (fact,) = (one for one in after.facts if one.name == "living_area")
    assert fact.origin is Origin.WORDS
    return fact.value, fact.quote


@pytest.mark.parametrize(
    ("description", "stated", "expected"),
    [
        ("Une surface de 187 m² au sol (121 m² habitables).", 187, 121),
        ("Studio de 12,19 m² Carrez (19 m² au sol), rénové.", 19, 12.19),
        ("D'environ 87m2 au sol (72 m2 habitables)", 87, 72),
        ("Environ 154 m2 habitables et plus de 163 m2 au sol", 163, 154),
        ("Type 3 de 69,03 m2 (45,78 m2 loi Carrez) avec terrasse", 69, 45.78),
        ("Appartement de 150m² (dont 130m² habitables)", 150, 130),
        ("Une surface de 200 m², dont environ 160 m² habitables", 200, 160),
        ("145 m² habitables (165 m² utiles)", 165, 145),
        ("🏠 87 m² habitables – 108 m² au sol 🛏️ 3 chambres", 108, 87),
        ("8,46 m² Carrez et 15,59 m² au sol", 15, 8.46),  # the field is cut short
        ("Duplex : 75m² de surface utile (65m² carrez et environ 87 m² au sol)", 75, 65),
        ("Une surface de 79,5 m² (loi Carrez) / 93 m² de surface au sol", 92, 79.5),
        ("139 m² habitables (169,59 m² au sol). Bref : 139,12 m² Carrez, 170 m² au sol", 170, 139),
    ],
)
def test_an_area_on_the_ground_is_not_an_area_to_live_in(description, stated, expected):
    value, quote = area(description, stated)
    assert value == expected
    assert quote in description
    assert area("Au calme.", stated, title=description) == (value, quote)


@pytest.mark.parametrize(
    ("description", "stated"),
    [
        ("Une surface de 187 m² au sol (121 m² habitables).", 121),  # the site is right
        ("Une surface de 187 m² au sol (121 m² habitables).", 150),  # it means something else
        ("Une surface de 187 m² au sol (121 m² habitables).", None),
        ("Environ 190 m² au sol sur trois niveaux", 190),  # and to live in, nobody knows
        ("Maison de 120 m² et 40 m² habitables dans l'annexe", 120),
        ("Maison de 120 m², 40 m² habitables", 120),
        ("Greniers de 102 m² au sol soit 65 m² habitables supplémentaires", 102),
        ("Maison de 120 m² au sol. Annexe de 40 m² habitables", 120),
        ("80 m² Carrez (95 m² habitables)", 80),
        ("110 m² au sol (90 m² habitables), ou 110 m² au sol (95 m² habitables)", 110),
        ("Terrain de 2 089 m² (89 m² habitables)", 89),
    ],
)
def test_in_doubt_the_area_that_the_site_states_is_kept(description, stated):
    assert area(description, stated) is None


def test_the_title_counts_too_and_only_for_a_house():
    title = "Maison individuelle à Angers"
    assert said("Quatre chambres.", title) == (True, "Maison individuelle")
    assert said("Elle est mitoyenne d'un côté.", title) is None
    for kind in (Kind.APARTMENT, Kind.LAND, None):
        assert said("Dans une maison individuelle", kind=kind) is None


def test_a_text_written_to_slow_scout_down_takes_a_moment():
    text = "maison " * 20_000 + "a" * 100_000 + " " * 100_000 + "maison de " * 20_000
    areas = "90 m² " * 20_000 + "9" * 100_000 + "90 m² au sol (" * 20_000
    started = process_time()
    assert said(text) is None
    assert area(areas, 90) is None
    assert not announced("déjà " * 20_000 + "vendu " * 20_000 + "- " * 100_000)
    in_time(process_time() - started, 2)


@pytest.mark.parametrize(
    "title",
    ["Vendu avec megagence", "MAISON VENDUE - AGENCE MÉGAGENCE", "Maison vendue – Mégagence"],
)
def test_the_name_of_the_network_may_be_written_without_its_accents(title):
    assert announced("Maison de trois chambres.", title, site="Mégagence")
    assert not announced("Maison de trois chambres.", title, site="Exemple")


def announced(
    description: str, title: str = "", *, site: str = "Exemple", town: str | None = "Brevigny"
) -> bool:
    draft = ListingDraft(
        source="exemple",
        external_id="A1",
        channel=Channel.SITE,
        title=title,
        description=description,
        facts=(Fact("city", town, Origin.FIELD),) if town else (),
    )
    return says_sold(draft, site)


@pytest.mark.parametrize(
    "description",
    [
        "_ VENDU avec EXEMPLE BREVIGNY _. Cette jolie maison offre trois chambres.",
        "VENDU AVEC EXEMPLE BREVIGNY-SUR-LOIRE_. Cette jolie maison",
        "Vendu avec notre agence. Maison de trois chambres.",
        "_ SOUS COMPROMIS _ Maison de trois chambres",
        "*** Sous compromis avec Exemple ***. Maison de trois chambres",
        "SOUS COMPROMIS BREVIGNY – À deux pas de la gare",
        "Sous compromis.\nMaison de trois chambres",
        "Compromis signé avec Exemple. Maison de trois chambres",
        "Promesse de vente signée. Maison de trois chambres",
        "Maison au calme. !!!! TROP TARD, SOUS COMPROMIS !!!! Trois chambres.",
        "🔴 SOUS OFFRE 🔴 Maison de trois chambres",
        "SOUS OFFRE - MAISON BOURGEOISE",
        "Offre acceptée ! Maison de trois chambres",
        "Déjà vendu ! Maison de trois chambres",
        "VENDU\n\nMaison de trois chambres",
        "Maison vendue. Ce bien a été vendu par notre équipe.",
        "Ce bien a été vendu par notre équipe. Vous vendez ? Appelez-nous.",
        "Vendu",
        "VENDU : ce bel appartement de type 3 est au calme.",
        "VENDU - Appartement de 49 m² au deuxième étage",
        "VENDUE – BREVIGNY, à 700 m du bourg - Maison de trois chambres",
        "VENDU par Exemple - Maison de trois chambres",
        "VENDU PAR VOTRE AGENCE EXEMPLE DE BREVIGNY – Maison de trois chambres",
        "Déjà VENDU par une consœur - Ce lumineux deux pièces",
        "Déjà vendu en EXCLUSIVITÉ - Au centre du bourg",
        "*** VENDU EXEMPLE IMMO *** Au calme, maison de trois chambres",
        "*** VENDU VENTE EXEMPLE IMMO *** Au calme, maison de trois chambres",
        "**** VENDU PAR EXEMPLE **** Au calme, maison de trois chambres",
        "VENDUE Brevigny maison de trois chambres",
        "VENDU à BREVIGNY - proche du bourg - Maison de trois chambres",
        "VENDU - VENDU - VENDU, maison de trois chambres",
        "VENDU VENDU VENDU maison de trois chambres",
        "VENDU - NON DISPONIBLE",
        "VENDU - N'EST PLUS DISPONIBLE",
        "VENDU - Clermont-Ferrand, maison de trois chambres",
        "VENDU : Cléon, maison de trois chambres",
        "VENDU : BAILLEUL, maison de trois chambres",
        "VENDU - Idéalement située au bout du bourg avec son grand garage, maison",
        "VENDU - APPARTEMENT LOUÉ, au deuxième étage",
        "Vendu : ce bel appartement de type 3 est au calme.",
        "Vendu - Brevigny, au bout du bourg, maison de trois chambres",
    ],
)
def test_a_listing_may_announce_that_the_home_is_sold(description):
    assert announced(description)


def test_the_name_behind_it_is_the_whole_one():
    """Of the agency or of the town, whatever its capitals, its accents and its hyphens."""
    agency, town = "Bel Exemple Immobilier", "Saint-Brévigny-sur-Loire"
    for text in ("VENDU BEL EXEMPLE IMMO", "VENDUE Saint Brevigny sur Loire maison de bourg"):
        assert announced(text, site=agency, town=town)
        assert announced("Maison de trois chambres.", text, site=agency, town=town)
        assert not announced(text, town=None)
    for text in ("VENDU BEL APPARTEMENT T3", "VENDU À SAINT-LOUP", "VENDU PAR AGENCE"):
        assert not announced(text, site=agency, town=town)
    assert not announced("VENDU PAR AGENCE IMMOBILIÈRE", site="L'Agence Immobilière", town=town)


def test_a_name_that_says_how_a_home_is_sold_proves_nothing():
    """Loué is a town, and nothing tells it from a home sold with its tenant."""
    assert not announced("VENDU LOUÉ - Maison de trois chambres", town="Loué")
    assert not announced("VENDU LIBRE - Maison de trois chambres", site="Libre Immo")
    assert not announced("VENDU CLÉ EN MAIN - Maison de trois chambres", site="La Clé Immobilier")
    assert not announced("VENDU VIAGER OCCUPÉ - Maison", site="Viager Immo")


@pytest.mark.parametrize(
    "description",
    [
        "",
        "Maison de trois chambres avec jardin.",
        "Vendu loué, 650 € par mois.",
        "VENDUE LOUÉE - Maison de trois chambres",
        "VENDU LOCATAIRE EN PLACE - Maison de trois chambres",
        "VENDU NON MEUBLÉ - Studio au calme",
        "VENDU À RESTAURER - Maison de bourg",
        "VENDU SOUS BAIL - Bel immeuble",
        "VENDU BRUT DE BÉTON - Grand plateau",
        "VENDU PLUS VITE AVEC NOUS ! Maison de trois chambres",
        "VENDU CLÉS EN MAIN - Maison de trois chambres",
        "VENDU PAR SON PROPRIÉTAIRE - Maison de trois chambres",
        "VENDUE SANS TRAVAUX - Maison de trois chambres",
        "VENDU AU PRIX DU MARCHÉ - Maison de trois chambres",
        "VENDU À PRIX RÉDUIT - Maison de trois chambres",
        "VENDUE ENTIÈREMENT MEUBLÉE - Maison de trois chambres",
        "VENDU TOUT ÉQUIPÉ - Maison de trois chambres",
        "VENDUE et livrée au printemps, maison de trois chambres",
        "Vendue à Brevigny, maison de trois chambres",
        "Maison de trois chambres. VENDUE Meublée ou non",
        "Trois lots au choix. Lot A : VENDU EXEMPLE IMMO. Lot B : libre.",
        "Maison vendue, louée 650 € par mois.",
        "Maison vendue\nlouée 650 € par mois",
        "*** Vendue entièrement meublée ***",
        "Vendu avec deux garages.",
        "Vendu avec un exemple de plan.",
        "Bien vendu par notre agence en exclusivité.",  # it is the one that sells it
        "Appartement vendu occupé",
        "Maison vendue en l'état.",
        "Bien vendu en viager.",
        "Vendu - loué 650 € par mois.",
        "VENDUE : LIBRE DE TOUTE OCCUPATION",
        "Vendu – en l'état, sans garantie.",
        "Vendu - avec deux garages.",
        "Vendu : 3 lots sur 5, il en reste deux.",
        "Déjà vendu : 3 lots sur 5.",
        "Maison vendue - trois chambres, un jardin",
        "Vendu par un particulier.",
        "Une maison saine, sans aucun compromis.",
        "Le parfait compromis entre la ville et la campagne.",
        "Compromis idéal entre la ville et la campagne.",
        "Vous pouvez signer le compromis dès maintenant.",
        "Trois lots, dont un sous compromis.",  # the others are for sale
        "Le garage a été vendu. La maison reste disponible.",
        "Offre de prêt refusée : la maison est de nouveau disponible.",
        "Vendeurs pressés ! Maison de trois chambres",
        "Sous comble, une chambre.",
    ],
)
def test_a_home_is_never_said_to_be_sold_in_doubt(description):
    assert not announced(description)


@pytest.mark.parametrize(
    "still_for_sale",
    [
        *("AVEC GARAGE", "BAIL EN COURS", "CLEF EN MAIN", "CLÉS EN MAIN", "EN L'ÉTAT", "LIBRE"),
        *("LIBÉRÉ EN MAI", "LOCATAIRE EN PLACE", "LOUÉ", "MEUBLÉ", "NON MEUBLÉ", "OCCUPÉ"),
        *("PAS ENCORE LOUÉ", "SANS TRAVAUX", "SOUS BAIL", "VIAGER OCCUPÉ", "VIDE", "ÉQUIPÉ"),
        *("À RÉNOVER", "À RESTAURER", "ENTIÈREMENT LOUÉ", "PARTIELLEMENT OCCUPÉ", "SEMI-MEUBLÉ"),
        *("TOUT ÉQUIPÉ", "COMPLÈTEMENT MEUBLÉ", "3 LOTS SUR 5"),
        *("ACTUELLEMENT LOUÉ", "BIEN LOUÉ", "DANS L'ÉTAT", "TEL QUEL", "TRÈS BON ÉTAT", "NEUF"),
        *("RÉNOVÉ", "LOYER 650 €", "ACTUELLEMENT EN LOCATION", "RENTABILITÉ 6 %", "PRIX EN BAISSE"),
        *("NUE PROPRIÉTÉ", "PARKING EN SUS", "GARAGE COMPRIS", "DISPONIBLE DE SUITE", "SUR PLAN"),
    ],
)
def test_what_comes_after_a_dash_may_say_how_it_is_sold(still_for_sale):
    for words in (still_for_sale, still_for_sale.lower()):
        assert not announced(f"VENDU - {words} - Maison de trois chambres")
        assert not announced(f"Vendu : {words}. Maison de trois chambres")
        assert not announced("Maison de trois chambres.", f"VENDU – {words}")


def test_the_title_may_announce_it_too_and_each_network_has_its_name():
    assert announced("Maison de trois chambres.", "Sous compromis - Maison à Angers")
    assert not announced("Maison de trois chambres.", "Maison à Angers")
    assert announced("Vendu avec Century 21 Brevigny", site="Century 21")
    assert not announced("Vendu avec Century 21 Brevigny", site="Exemple")


def test_a_home_said_a_thousand_times_does_not_slow_scout_down():
    started = process_time()
    for words in ("la maison ", "elle est ", "cette belle maison est ", "la\u00a0"):
        assert first_bid("", words * 40_000) is None
        assert not announced(words * 40_000)
    assert first_bid("", "prix de départ, nos ventes aux enchères " * 10_000) is None
    assert announced("vendu - " * 40_000)
    in_time(process_time() - started, 6)


def test_marks_by_the_thousand_do_not_slow_scout_down():
    text = "!*" * 50_000 + "- " * 50_000 + "ce bien " * 20_000 + "sous\u00a0" * 20_000
    started = process_time()
    assert not announced(text, text)
    in_time(process_time() - started, 2)


@pytest.mark.parametrize(
    "price",
    [
        "300 000 €",
        "300\u202f000\u00a0€",
        "300.000 euros",
        "1 250 000,00 €",
        "99500€",
        "300 000\n€",
        "€ 300,000",
        "EUR 300 000",
        "300 k€",
        "1,2 M€",
        "prix : 300 000 FAI",
        "Prix sur demande",
        "nous consulter",
        "viager occupé",
        "mise à prix en ligne",
    ],
)
def test_a_home_for_sale_with_its_price_and_its_size_may_be_an_offer(price):
    assert may_be_an_offer(f"À vendre, 112 m² au calme. {price}")
    assert not may_be_an_offer(f"À vendre, belle maison au calme. {price}")


@pytest.mark.parametrize("price", ["300 000 €", "5 000 €", "Prix sur demande", "viager occupé"])
def test_less_is_enough_when_an_offer_is_expected(price):
    """A text pasted by hand, or the address of a listing: nobody sends them by a slip."""
    assert may_be_an_offer(f"Belle maison au calme. {price}", expected=True)
    assert may_be_an_offer(f"112 m² au calme. {price}", expected=True)
    assert not may_be_an_offer(f"112 m² au calme. {price}")
    assert not may_be_an_offer(f"À vendre, au calme. {price}", expected=True)


@pytest.mark.parametrize(
    "words",
    [
        "À vendre",
        "En vente",
        "Ventes",
        "Je vends",
        "Vendue louée",
        "Honoraires à la charge du vendeur",
        "Honoraires d’agence inclus",
        "Frais d'agence compris",
        "Prix FAI",
        "5 % à la charge de l'acquéreur",
        "DPE : C",
        "Classe énergie C",
        "Consommation énergétique : 120 kWh",
        "Les risques sont décrits sur Géorisques",
    ],
)
def test_a_sale_is_told_in_many_ways(words):
    assert may_be_an_offer(f"{words}. 112 m² au calme, 300 000 €")


@pytest.mark.parametrize(
    "words",
    [
        "Votre agence",
        "Conditions générales de vente",
        "Honoraires du médecin",
        "Mandat de prélèvement",
        "Prêt immobilier",
        "À louer",
    ],
)
def test_what_a_bank_or_a_doctor_writes_tells_of_no_sale(words):
    assert not may_be_an_offer(f"{words}. 112 m² au calme, 300 000 €")


@pytest.mark.parametrize(
    "size",
    [
        "112 m²",
        "112m2",
        "112,5 M²",
        "112 mètres carrés",
        "1,2 hectare",
        "12 ares 40",
        "5 pièces",
        "5 pièce(s)",
        "cinq belles pièces",
        "deux chambres",
        "un T3 lumineux",
        "F4",
        "un studio",
    ],
)
def test_a_size_is_said_in_many_ways(size):
    assert may_be_an_offer(f"À vendre, {size}, 300 000 €")
    assert not may_be_an_offer(f"À vendre, {size}, au calme")


@pytest.mark.parametrize(
    "private",
    [
        "2 pièces jointes. Votre facture de 1 250 € est prête.",
        "Apportez deux pièces d'identité et 1 250 €.",
        "Joignez 3 pièces justificatives. Montant dû : 12 204,17 €.",
        "Solde du compte : 12 204,17 €. Virement de 1 500 euros reçu.",
        "112 m² à louer 780 € par mois",
        "La tumeur est au stade T2. Le traitement coûte 1 250 €.",
        "Vente de votre studio : il vous reste 4 999 € à payer.",  # no home is sold for so little
        "TVA sur les ventes, T4 2026 : 12 500 € à payer.",
        "Solde : 12 204,17 €. CB STUDIO PILATES 45,00 €.",
        "Contrat habitation. Appartement 3 pièces, 68 m². Capital mobilier : 15 000 €.",
        "Votre réservation : 2 chambres, 12 500 €. Conditions générales de vente.",
        "",
    ],
)
def test_what_a_slip_sends_is_no_offer(private):
    assert not may_be_an_offer(private)


@pytest.mark.parametrize(
    "words",
    [
        *("1 234 ", "123", "1 000 000 000 ", "prix ", "deux belles ", "12 m ", "€ 1", "5 "),
        *("classe ", "honoraires à la ", "générales de vente ", "300 000 € 5 m² "),
    ],
)
def test_figures_by_the_thousand_do_not_slow_scout_down(words):
    started = process_time()
    may_be_an_offer(words * 40_000)
    may_be_an_offer(words * 40_000, expected=True)
    in_time(process_time() - started, 5)  # half a second on a recent computer
