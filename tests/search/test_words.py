"""Fixed expressions of a description, in sentences invented for the tests."""

from time import process_time

import pytest

from scout.core.listing import Channel, Fact, Kind, ListingDraft, Origin
from scout.search.words import says_sold, with_words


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
        "Maison en pierre. Individuelle ? À vous de voir.",
        "Maison individuelle. Elle est mitoyenne d'un côté.",  # which is right?
    ],
)
def test_in_doubt_nothing_is_said(description):
    assert said(description) is None


def test_the_title_counts_too_and_only_for_a_house():
    title = "Maison individuelle à Angers"
    assert said("Quatre chambres.", title) == (True, "Maison individuelle")
    assert said("Elle est mitoyenne d'un côté.", title) is None
    for kind in (Kind.APARTMENT, Kind.LAND, None):
        assert said("Dans une maison individuelle", kind=kind) is None


def test_a_text_written_to_slow_scout_down_takes_a_moment():
    text = "maison " * 20_000 + "a" * 100_000 + " " * 100_000 + "maison de " * 20_000
    started = process_time()
    assert said(text) is None
    assert process_time() - started < 2


def announced(description: str, title: str = "", site: str = "Exemple") -> bool:
    draft = ListingDraft(
        source="exemple",
        external_id="A1",
        channel=Channel.SITE,
        title=title,
        description=description,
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
    ],
)
def test_a_listing_may_announce_that_the_home_is_sold(description):
    assert announced(description)


@pytest.mark.parametrize(
    "description",
    [
        "",
        "Maison de trois chambres avec jardin.",
        "Vendu loué, 650 € par mois.",
        "VENDUE LOUÉE - Maison de trois chambres",
        "Maison vendue, louée 650 € par mois.",
        "Maison vendue\nlouée 650 € par mois",
        "*** Vendue entièrement meublée ***",
        "Vendu avec deux garages.",
        "Vendu avec un exemple de plan.",
        "Bien vendu par notre agence en exclusivité.",  # it is the one that sells it
        "Appartement vendu occupé",
        "Maison vendue en l'état.",
        "Bien vendu en viager.",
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


def test_the_title_may_announce_it_too_and_each_network_has_its_name():
    assert announced("Maison de trois chambres.", "Sous compromis - Maison à Angers")
    assert not announced("Maison de trois chambres.", "Maison à Angers")
    assert announced("Vendu avec Century 21 Brevigny", site="Century 21")
    assert not announced("Vendu avec Century 21 Brevigny", site="Exemple")


def test_marks_by_the_thousand_do_not_slow_scout_down():
    text = "!*" * 50_000 + "- " * 50_000 + "ce bien " * 20_000 + "sous\u00a0" * 20_000
    started = process_time()
    assert not announced(text, text)
    assert process_time() - started < 2
