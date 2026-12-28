"""The sentence of a listing that speaks of a criterion, and the prices that it gives."""

import pytest

from scout.core.criteria import CRITERIA
from scout.core.listing import SaleForm
from scout.core.mentions import _LONGEST, _WORDS, mention, prices_in

BY_LAW = (
    "Les informations sur les risques auxquels ce bien est exposé sont disponibles sur le site"
    " Géorisques."
)


def test_whatever_a_description_may_settle_has_its_words():
    spoken_of = {key for key, spec in CRITERIA.items() if spec.described and spec.judged_from < 7}
    computed = {"price_margin", "price_per_m2"}
    its_own_way = {"words", "sale_forms"}  # the user's words, and one entry per kind of sale
    assert set(_WORDS) == (spoken_of - computed - its_own_way) | set(SaleForm)


@pytest.mark.parametrize(
    ("key", "sentence"),
    [
        ("detached", "Maison jumelée par le garage."),
        ("detached", "Maison SEMI-INDIVIDUELLE."),
        ("newness", "Construction neuve."),
        ("condition", "Toiture refaite en 2019."),
        (SaleForm.LIFE_ANNUITY, "Vente en viager occupé."),
        (SaleForm.LIFE_ANNUITY, "Bouquet : 45 000 €, puis une rente."),
        (SaleForm.LIFE_ANNUITY, "Rente de 450 €."),
        (SaleForm.LIFE_ANNUITY, "Avec droit d’usage et d’habitation."),
        (SaleForm.LIFE_ANNUITY, "Vente à terme."),
        (SaleForm.BARE_OWNERSHIP, "Vendu en nue-propriété."),
        (SaleForm.BARE_OWNERSHIP, "Usufruit réservé."),
        (SaleForm.AUCTION, "Vente notariale interactive."),
        (SaleForm.AUCTION, "Vente en 36h immo."),
        (SaleForm.AUCTION, "Vente par appel d’offres."),
        (SaleForm.AUCTION, "Première offre possible : 90 000 €."),
        (SaleForm.AUCTION, "Première proposition possible : 90 000 €."),
        (SaleForm.AUCTION, "Le prix affiché est un prix de première offre."),
        (SaleForm.AUCTION, "Le prix affiché est un prix de première proposition."),
        (SaleForm.AUCTION, "Prix de présentation minimum : 90 000 €."),
        (SaleForm.TENANTED, "Bail en cours."),
        (SaleForm.TENANTED, "Vendu occupé."),
        (SaleForm.TENANTED, "La maison est actuellement occupée."),
        (SaleForm.TENANTED, "Loyer de 650 € par mois."),
        (SaleForm.MANAGED_RESIDENCE, "Studio en résidence étudiante."),
        (SaleForm.MANAGED_RESIDENCE, "Résidence avec services."),
        (SaleForm.MANAGED_RESIDENCE, "Dans une résidence hôtelière."),
        (SaleForm.MANAGED_RESIDENCE, "Chambre en EHPAD."),
        ("condo_fees", "Charges de copropriété : 1 200 € par an."),
        ("land_area", "Sur une parcelle de 6 ares."),
        ("bathrooms", "Une salle d’eau à l’étage."),
        ("single_level", "Chambre au rez-de-chaussée."),
        ("garden", "Beau potager."),
        ("outdoor_spaces", "Terrasse de 20 m²."),
        ("pool", "Terrain piscinable."),
        ("orientations", "Séjour exposé sud."),
        ("orientations", "Plein ouest."),
        ("views", "Sans vis-à-vis."),
        ("parking", "Un carport."),
        ("storage_rooms", "Combles aménageables."),
        ("floor", "Au 3e étage."),
        ("lift", "Sans ascenseur."),
        ("energy_class", "DPE en cours."),
        ("ghg_class", "GES : B."),
        ("heating", "Pompe à chaleur de 2022."),
        ("year_built", "Maison des années 70."),
    ],
)
def test_a_sentence_is_found_by_its_words(key, sentence):
    text = f"Une belle annonce. {sentence} À visiter sans tarder."
    assert mention(text, key) == sentence


@pytest.mark.parametrize(
    ("key", "text"),
    [
        ("orientations", BY_LAW),
        ("orientations", BY_LAW.replace(" sont", ", y compris au débroussaillement, sont")),
        ("parking", "Boxeur et garagiste s’abstenir."),
        ("ghg_class", "Une gestion sans souci."),
        ("floor", "Un étagement de terrasses."),
        (SaleForm.TENANTED, "La cuisine occupe le rez-de-jardin."),
        ("garden", ""),
        ("price", "Prix : 200 000 €."),  # no text settles a price: it has no words
    ],
)
def test_a_word_that_only_looks_alike_is_left_alone(key, text):
    assert mention(text, key) is None


@pytest.mark.parametrize(
    ("form", "text"),
    [
        (SaleForm.LIFE_ANNUITY, "Un bouquet de services au pied de l’immeuble."),
        (SaleForm.LIFE_ANNUITY, "Droit d’usage d’une cour commune."),
        (SaleForm.TENANTED, "Maison actuellement occupée par ses propriétaires."),
        (SaleForm.TENANTED, "Le locataire est parti, plus aucun loyer."),
        (SaleForm.MANAGED_RESIDENCE, "Vendu pour départ en maison de retraite."),
        (SaleForm.MANAGED_RESIDENCE, "Idéale résidence de vacances."),
        (SaleForm.MANAGED_RESIDENCE, "Résidence avec service de gardiennage."),
        ("detached", "Maison mitoyenne."),  # not a kind of sale
    ],
)
def test_outright_only_the_words_that_settle_a_sale_count(form, text):
    """They are looked for even once Claude has read the text, and has seen no such sale."""
    assert mention(text, form, outright=True) is None


@pytest.mark.parametrize(
    ("form", "text"),
    [
        (SaleForm.LIFE_ANNUITY, "Vente en viager."),
        (SaleForm.BARE_OWNERSHIP, "Vente en nue-propriété."),
        (SaleForm.AUCTION, "Vente aux enchères."),
        (SaleForm.TENANTED, "Vendu loué."),
        (SaleForm.MANAGED_RESIDENCE, "Résidence étudiante."),
    ],
)
def test_a_sale_named_outright_is_always_heard(form, text):
    assert mention(text, form, outright=True) == mention(text, form) == text


def test_what_the_law_adds_does_not_hide_the_exposure():
    assert mention(f"{BY_LAW} Jardin exposé sud-ouest.", "orientations") == (
        "Jardin exposé sud-ouest."
    )


def test_the_first_sentence_speaks_whatever_the_order_of_the_questions():
    text = "Vendu loué. Vente aux enchères."
    for of in (("auction", "tenanted"), ("tenanted", "auction")):
        assert mention(text, *of) == "Vendu loué."


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("Maison\nGarage double\nCave", "Garage double"),
        ("Au rez-de-chaussée :\n  •  Garage\n  •  Cave", "Garage"),
        ("Séjour - Garage - Cave", "Garage"),
        ("Séjour de 30,5 m², garage. Cave.", "Séjour de 30,5 m², garage."),
        ("Avec   un\tgarage !", "Avec un garage !"),
        ("Un garage", "Un garage"),
    ],
)
def test_a_quote_is_one_sentence_or_one_line(text, quote):
    assert mention(text, "parking") == quote


@pytest.mark.parametrize(
    ("before", "after"), [("", "suite " * 60), ("début " * 60, ""), ("début " * 60, "suite " * 60)]
)
def test_an_endless_sentence_is_cut_around_the_word(before, after):
    quote = mention(f"{before}garage {after}".strip(), "parking")
    assert "garage" in quote
    assert len(quote) <= _LONGEST + len("… ") + len(" …")
    assert (quote.startswith("… "), quote.endswith(" …")) == (bool(before), bool(after))
    assert set(quote.split()) <= {"…", "début", "garage", "suite"}, "no word is cut in two"


@pytest.mark.parametrize(
    ("text", "prices"),
    [
        ("Maison 112 m²\n300 000 €\nNantes 44000", {"300000"}),
        ("300 000 €, soit 300.000,00 euros. Prix : 300000", {"300000"}),
        ("310 000 €\n300 000 €", {"310000", "300000"}),  # one has gone down, or two homes
        ("250 k€ ou 1,2 M€", {"250", "2"}),
        ("300 000 € (2 678 €/m²)", {"300000"}),
        ("Prix au m² : 5 200 €", set()),
        ("5 200 euros par mètre carré", set()),
        ("300 000 € le mandat", {"300000"}),
        ("Nantes 44000\n300 000 €", {"300000"}),  # a postcode of the line above
        ("Honoraires : 1 990 €. Loyer : 650 €", set()),
        ("Prix sur demande", set()),
    ],
)
def test_the_prices_that_a_home_may_have(text, prices):
    assert prices_in(text) == prices
