"""What a quote proves. Every text here is invented, but the turns of phrase are those of real
listings, and the wrong proofs those that Claude really gave."""

import time
from typing import Any

import pytest

from scout.brain.proofs import Written, quoted
from scout.core.listing import Fact, SaleForm

HOUSE = (
    "Maison 5 pièces 118 m²\n"
    "Au calme d’une impasse, maison semi-individuelle de 1987.\n"
    "Séjour plein sud, trois chambres, jardin clos de 1 520 m². DPE : C. Prix : 215 000 €."
)


def proven(name: str, value: Any, quote: str, text: str | None = None) -> dict[str, Fact]:
    """What is kept, by name. The text is the quote itself, unless another one is given."""
    facts = Written.of(quote if text is None else text).facts(name, value, quote)
    return {fact.name: fact for fact in facts}


def read(name: str, value: Any, quote: str, text: str | None = None) -> Any:
    fact = proven(name, value, quote, text).get(name)
    return fact and fact.value


# --- Where the words are ---


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        ("JARDIN CLOS", "jardin clos"),
        ("au calme d'une impasse", "Au calme d’une impasse"),
        ("« Séjour plein sud »", "Séjour plein sud"),
        ("semi–individuelle de 1987.", "semi-individuelle de 1987"),
        ("Sejour plein sud", "Séjour plein sud"),
        ("de 1987. Séjour plein sud", "de 1987. Séjour plein sud"),  # over two lines
        ("trois chambres … DPE : C", "trois chambres … DPE : C"),
        ("trois chambres [...] DPE : C", "trois chambres … DPE : C"),
        ("Maison 5 pièces", "Maison 5 pièces"),  # the title is read too
        ("jardin clos de 1520m²", "jardin clos de 1 520 m²"),
        ("chambre", None),  # inside « chambres »
        ("rois chambres", None),
        ("jardin clos de 1 520 m² arboré", None),
        ("…", None),
        ("C", None),  # one letter proves nothing
    ],
)
def test_words_are_looked_for_as_a_reader_would(quote, found):
    assert quoted(quote, HOUSE) == found


def test_an_at_sign_is_quoted_as_claude_was_shown_it():
    assert quoted("maison(at)exemple", "Écrire : maison@exemple") == "maison@exemple"


@pytest.mark.parametrize(
    ("quote", "text", "found"),
    [
        ("cave voûtée", "Belle cave voutée, cellier", "cave voutée"),  # Claude corrects it
        ("CHAUFFAGE ELECTRIQUE", "chauffage électrique récent", "chauffage électrique"),
        ("jardin de 480 m2", "un jardin de 480 m² clos", "jardin de 480 m²"),
        ("cave voûtée", "Belle cave vou\u0302te\u0301e, cellier", "cave vou\u0302te\u0301e"),
        ("95 m² habitables", "Maison de 95m² habitables", "95m² habitables"),  # half of them
        ("au cœur du village", "au coeur du village", "au coeur du village"),
        ("4 chambres", "Maison 4chambres", "4chambres"),
        ("jardin clos", "jar\u200bdin clo\u00ads", "jardin clos"),  # what nobody sees
    ],
)
def test_what_claude_writes_its_own_way_makes_no_other_words(quote, text, found):
    assert quoted(quote, text) == found


def test_a_letter_that_grows_in_lower_case_shifts_nothing():
    assert quoted("jardin clos", "İİ ßß STRAẞE, jardin clos") == "jardin clos"


def test_an_endless_quote_is_cut_between_two_words():
    text = "un jardin arboré " * 200
    quote = quoted(text, text)
    assert len(quote) <= 302
    assert quote.endswith(("un …", "jardin …", "arboré …"))


@pytest.mark.parametrize("letter", ["a", "1", "e\u0301\u0302\u0303", "\ufdfa"])
def test_an_endless_quote_without_a_space_is_cut_too(letter):
    text = letter * 4_000
    assert 50 < len(quoted(text, text)) <= 602


def test_what_is_cut_from_a_quote_proves_nothing():
    """The user is not shown it."""
    text = "jardin arboré " * 30 + "et piscine"
    assert read("garden", True, text)
    assert read("pool", True, text) is None
    assert read("pool", True, "et piscine", text)


@pytest.mark.parametrize(
    ("name", "value"),
    [("garden", True), ("single_level", False), ("views", ["open"]), ("sale_forms", ["auction"])],
)
def test_words_that_are_not_in_the_text_prove_nothing(name, value):
    quote = "vente aux enchères, jardin, vue dégagée, chambres à l'étage"
    assert proven(name, value, quote, HOUSE) == {}


def test_a_type_is_a_number_of_rooms_beside_a_home():
    assert read("rooms", 3, "type 3", "Bel appartement de type 3 avec balcon") == 3
    assert read("rooms", 2, "type 3", "Bel appartement de type 3 avec balcon") is None
    assert read("rooms", 2, "type 2", "Maison avec borne de recharge de type 2") is None


def test_words_are_read_whatever_the_spaces_between_them():
    assert read("bathrooms", 1, "salle de bains", "Une salle  de\n\n bains.") == 1
    assert read("postcode", "49998", "(49998)", "À Montreval(49998)centre") == "49998"


@pytest.mark.parametrize(
    ("quote", "text", "found"),
    [
        ("DPE … D", "Une maison. DPE énergie : D, GES : B.", "DPE … D"),
        ("chambres … 3", "Chambres au premier étage : 3", "Chambres … 3"),
        ("3 … chambres", "Avec 3 belles chambres", "3 … chambres"),
        ("DPE … D", "Le DPE sera fait. DPE : D", "DPE … D"),  # not beside the first one
        ("DPE … D", "Le DPE sera remis au moment d'une visite.", None),
        ("DPE … C", "DPE vierge, T2 au RDC.", None),
        ("chambres … 3", f"Des chambres. {'Très beau jardin. ' * 9}À 3 km du bourg.", None),
        ("D … 3", "D 3", None),
    ],
)
def test_a_lone_figure_counts_beside_the_words_it_goes_with(quote, text, found):
    """The instructions ask for it: « avec le chiffre ou la lettre qu'il donne »."""
    assert quoted(quote, text) == found


AT_ONCE = 0.4
"""Seconds. Ten times what the slowest of these takes here."""


@pytest.mark.parametrize(
    "piece",
    [
        *("a", "a ", "1", "1 ", "1ha", "½", "\ufdfa", "D : ", "dpe d "),
        *("demi ", "35 m² de ", "r+1 ", "étage chambre ", "années 70/", "rénovée de "),
        # The words that a pattern repeats, then the one that it looks for.
        f"pas {'de la ' * 8}jardin ",
        f"sans {'grande place de ' * 3}jardin ",
        f"ni {'vente en tout ' * 3}viager ",
        f"travaux {'très ' * 6}à prévoir ",
        f"chauffage {'très ' * 12}électrique ",
        "exposée : vers est ",
        "3 chambres et leur suite, ",
    ],
)
def test_a_text_made_to_be_slow_is_read_at_once(piece):
    trap = (piece * 16_000)[:16_000]  # twice what Claude is ever shown of a listing
    written = Written.of(trap)
    for quote in (trap, f"{piece * 9} … {piece}"):
        for name, value in (
            ("garden", False),
            ("detached", True),
            ("single_level", False),
            ("condition", "to_refresh"),
            ("heating", ["electric"]),
            ("orientations", ["east"]),
            ("sale_forms", ["life_annuity"]),
            ("bedrooms", 3),
            ("land_area", 9),
            ("living_area", 35),
            ("year_built", 1970),
            ("floor", 1),
            ("energy_class", "D"),
            ("condo_fees", 0),
        ):
            took = []
            while len(took) < 5 and min(took, default=AT_ONCE) >= AT_ONCE:  # or it was busy
                start = time.perf_counter()
                written.facts(name, value, quote)
                took.append(time.perf_counter() - start)
            assert min(took) < AT_ONCE, name


# --- Yes and no ---


@pytest.mark.parametrize(
    ("name", "nothing", "quote"),
    [
        # As two models answered on real listings: each would have discarded a home.
        ("parking_spaces", 0, "on y accède à pied"),
        ("storage_rooms", [], "atelier de 65 m²"),
        ("outdoor_spaces", [], "une cour pavée de 18 m²"),
        ("heating", [], "DPE : F"),
        ("orientations", [], "exposition idéale"),
        ("pool", False, "l'ancienne piscine a été rebouchée"),
        # What they could answer one day.
        ("garden", False, "jardin clos"),
        ("lift", False, "immeuble avec ascenseur"),
        ("garden", False, "sans travaux, jardin clos"),
        ("garden", False, "sans vis-à-vis, jardin clos"),
        ("garden", False, "aucune nuisance, grand jardin"),
        ("garden", False, "à deux pas d'un parc"),
        ("garden", False, "à quelques pas d'un parc"),
        ("garden", False, "à 2 pas d'un parc"),
        ("garden", False, "jardin : non communiqué"),
        ("pool", False, "sans vis-à-vis avec piscine"),
        ("lift", False, "ascenseur, 0 charges"),
        ("parking_spaces", 0, "sans travaux et garage"),
        ("orientations", [], "pas d'exposition au nord"),
        ("views", [], "vis-à-vis"),
        ("sale_forms", [], "vente classique"),
        ("rooms", 0, "aucune pièce"),
        ("bedrooms", 0, "3 chambres"),
        ("bedrooms", 0, "une pièce à vivre de 40 m²"),
        ("bathrooms", 0, "une salle de bains"),
        ("bathrooms", 0, "Studio de 24 m²"),
        ("bedrooms", 0, "3 chambres, 0 travaux"),
        ("lift", False, "au 1er étage sur 5"),
        ("outdoor_spaces", [], "sans balcon, avec terrasse"),
        ("parking_spaces", 0, "pas de garage, une place de parking"),
        ("condo_fees", 0, "charges : 100 €"),
    ],
)
def test_a_no_needs_the_words_that_say_so(name, nothing, quote):
    assert read(name, nothing, quote) is None


@pytest.mark.parametrize(
    ("name", "nothing", "quote"),
    [
        ("garden", False, "ne dispose pas d'espace extérieur"),
        ("outdoor_spaces", [], "ne dispose pas d'espace extérieur"),
        ("garden", False, "ni cour, ni jardin"),
        ("lift", False, "Ascenseur : non"),
        ("lift", False, "sans ascenseur"),
        ("lift", False, "immeuble dépourvu d'ascenseur"),
        ("lift", False, "non desservi par un ascenseur"),
        ("lift", False, "absence d'un ascenseur"),
        ("garden", False, "absence de jardin"),
        ("parking_spaces", 0, "aucune place de parking"),
        ("parking_spaces", 0, "pas de place de stationnement"),
        ("parking_spaces", 0, "Garage : 0"),
        ("storage_rooms", [], "pas de cave ni de grenier"),
        ("heating", [], "pas de chauffage"),
        ("bedrooms", 0, "Studio de 24 m²"),
        ("bedrooms", 0, "T1 bis"),
        ("bedrooms", 0, "Appartement 1 pièce"),
        ("bathrooms", 0, "sans salle de bains"),
        ("condo_fees", 0, "sans les contraintes ni les charges de copropriété"),
        ("condo_fees", 0, "0 € de charges"),
        ("condo_fees", 0, "pas de copropriété"),
    ],
)
def test_a_no_that_is_written_is_a_fact(name, nothing, quote):
    kept = read(name, nothing, quote)
    assert kept is not None
    assert not kept


def test_a_no_is_heard_around_the_words_quoted():
    assert read("garden", False, "jardin", "Appartement sans jardin.") is False
    assert read("garden", True, "jardin", "Appartement sans jardin.") is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("garden", True, "pas de jardin"),
        ("pool", True, "pas de piscine"),
        ("outdoor_spaces", ["balcony"], "sans balcon"),
        ("storage_rooms", ["cellar"], "ni cave ni grenier"),
        ("parking_spaces", 1, "aucune place de parking"),
        ("lift", True, "pas d'ascenseur"),
        ("single_level", True, "pas de plain-pied"),
        ("garden", True, "aucun vis-à-vis"),
    ],
)
def test_a_refusal_proves_nothing_of_what_it_names(name, value, quote):
    assert read(name, value, quote) is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("garden", True, "possibilité de jardin"),
        ("garden", True, "à deux pas d'un parc"),
        ("pool", True, "terrain piscinable"),
        ("pool", True, "possibilité d'installer une piscine"),
        ("pool", True, "piscine municipale"),
        ("garden", True, "appartement en rez-de-jardin"),
        ("garden", True, "appartement en rez de jardin"),
        ("garden", True, "jardin d'hiver"),
        ("garden", True, "parking souterrain"),
        ("parking_spaces", 1, "garage à créer"),
        ("parking_spaces", 1, "parking en option"),
        ("outdoor_spaces", ["terrace"], "terrasse à prévoir"),
    ],
)
def test_neither_does_a_plan_nor_what_is_nearby(name, value, quote):
    assert read(name, value, quote) is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("garden", True, "sans oublier le jardin"),
        ("garden", True, "sans vis-à-vis, jardin clos"),
        ("garden", True, "aucun vis-à-vis, grand jardin"),
        ("garden", True, "400 m² arborés"),
        ("garden", True, "pas moins de 400 m² arborés"),
        ("parking_spaces", 2, "pas moins de 2 garages"),
        ("bedrooms", 3, "3 chambres possible 4ème"),
        ("parking_spaces", 1, "un garage non attenant"),
        ("parking_spaces", 1, "garage - non attenant"),
        ("storage_rooms", ["cellar"], "ascenseur : non cave : oui"),  # two lines of a table
    ],
)
def test_not_every_no_is_a_refusal(name, value, quote):
    kept = read(name, value, quote)
    assert (sorted(kept) if isinstance(value, list) else kept) == value


# --- One value among a few ---


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("detached", True, "maison individuelle"),
        ("detached", True, "villa indépendante"),
        ("detached", True, "pavillon quatre façades"),
        ("detached", True, "sans mitoyenneté"),
        ("detached", False, "maison semi-individuelle"),
        ("detached", False, "mitoyenne d'un seul côté"),
        ("detached", False, "jumelée par le garage"),
        ("detached", False, "longère attenante à une grange"),
        ("single_level", True, "maison de plain pied"),
        ("single_level", True, "maison sans étage"),
        ("single_level", True, "chambre au RDC"),
        ("single_level", False, "les chambres sont à l'étage"),
        ("single_level", False, "trois chambres sous les toits"),
        ("top_floor", True, "au 4e et dernier étage"),
        ("top_floor", False, "au 1er étage sur 5"),
        ("top_floor", False, "en rez-de-chaussée"),
        ("newness", "new", "vente en VEFA"),
        ("newness", "new", "appartement neuf"),
        ("newness", "existing", "belle maison ancienne"),
        ("newness", "existing", "maison de 1930"),
        ("condition", "renovated", "entièrement refaite"),
        ("condition", "major_works", "à rénover entièrement"),
        ("condition", "major_works", "prévoir une rénovation complète"),
        ("condition", "to_refresh", "un rafraîchissement à prévoir"),
        ("condition", "to_refresh", "quelques peintures à prévoir"),
        ("condition", "good", "aucuns travaux à prévoir"),
        ("condition", "good", "ne nécessite aucuns travaux"),
        ("condition", "good", "cuisine refaite, toiture à refaire"),
        ("condition", "major_works", "cuisine refaite, toiture à refaire"),
        ("transaction", "sale", "maison à vendre"),
        ("transaction", "rent", "loyer de 800 € par mois"),
        ("transaction", "sale", "215 000 €"),
        ("kind", "house", "longère en pierre"),
        ("kind", "house", "bâtisse de caractère"),
        ("kind", "apartment", "T3 dans un petit immeuble"),
        ("kind", "building", "immeuble de rapport"),
        ("kind", "other", "local commercial"),
    ],
)
def test_a_choice_is_kept_when_its_proof_names_it(name, value, quote):
    assert read(name, value, quote) == value


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        # The contrary of what is written.
        ("detached", False, "maison individuelle"),
        ("detached", True, "maison mitoyenne"),
        ("detached", True, "maison semi-individuelle"),
        ("single_level", False, "maison de plain-pied"),
        ("single_level", False, "une chambre au rez-de-chaussée"),
        ("single_level", True, "une chambre à l'étage"),
        ("top_floor", False, "au dernier étage"),
        ("top_floor", True, "au 1er étage sur 5"),
        ("top_floor", False, "5e étage sur 5"),
        ("detached", True, "sans mitoyenneté à gauche, mitoyenne à droite"),
        ("newness", "new", "maison ancienne"),
        ("newness", "existing", "appartement neuf"),
        ("condition", "major_works", "aucuns travaux à prévoir"),
        ("condition", "major_works", "entièrement refaite à neuf"),
        ("condition", "major_works", "travaux de rénovation terminés"),
        ("condition", "to_refresh", "peintures refaites"),
        ("condition", "renovated", "à rénover entièrement"),
        ("transaction", "rent", "maison à vendre"),
        ("transaction", "sale", "studio à louer"),
        ("kind", "house", "appartement avec terrasse"),
        ("kind", "other", "appartement avec terrasse"),
        ("kind", "house", "au calme, 5 pièces"),
        # Something else.
        ("detached", True, "chauffage individuel"),
        ("detached", True, "bien individuel, hors copropriété"),
        ("detached", True, "belle maison au calme"),
        ("detached", False, "belle maison avec jardin"),
        ("detached", False, "maison de ville"),
        ("detached", False, "garage attenant à la cuisine"),
        ("detached", False, "salle de bains attenante à la chambre"),
        ("detached", False, "salle d'eau attenante à la chambre"),
        ("detached", False, "garage accolé"),
        ("kind", "building", "dans un immeuble récent"),
        ("kind", "building", "dans un petit immeuble"),
        ("kind", "building", "commerces au pied de l'immeuble"),
        ("kind", "building", "cet immeuble a du charme"),
        ("single_level", True, "trois chambres"),
        ("single_level", False, "trois chambres"),
        ("newness", "new", "cuisine neuve"),
        ("condition", "major_works", "une cave et un grenier"),
    ],
)
def test_a_choice_that_its_proof_does_not_name_is_dropped(name, value, quote):
    assert read(name, value, quote) is None


BEDROOMS_UPSTAIRS = "Au rez-de-chaussée, un séjour et un bureau. À l'étage, trois chambres."
ONE_DOWNSTAIRS = "Au rez-de-chaussée, un séjour et une chambre. À l'étage, trois chambres."


@pytest.mark.parametrize(
    ("value", "quote", "text", "proof"),
    [
        (False, "trois chambres", BEDROOMS_UPSTAIRS, "étage … trois chambres"),
        (True, "une chambre", ONE_DOWNSTAIRS, "rez-de-chaussée … une chambre"),
        (True, "chambre au RDC", "Une chambre au RDC, trois à l'étage.", "chambre au RDC"),
    ],
)
def test_a_level_goes_with_the_bedrooms_named_after_it(value, quote, text, proof):
    assert proven("single_level", value, quote, text)["single_level"].quote == proof


@pytest.mark.parametrize(
    ("value", "quote", "text"),
    [
        (True, "trois chambres", BEDROOMS_UPSTAIRS),
        (False, "un bureau", BEDROOMS_UPSTAIRS),
        (False, "trois chambres", "Trois chambres. À l'étage, un grenier."),
        # Claude has missed the one downstairs, and the home would be discarded for it.
        (False, "À l'étage, trois chambres", ONE_DOWNSTAIRS),
    ],
)
def test_bedrooms_are_not_on_another_level_than_theirs(value, quote, text):
    assert read("single_level", value, quote, text) is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("heating", "gas", "chaudière gaz de ville"),
        ("heating", "heat_pump", "PAC air/eau"),
        ("heating", "electric", "radiateurs électriques à inertie"),
        ("heating", "wood", "poêle à granulés"),
        ("heating", "wood", "chauffage central au bois"),
        ("heating", "collective", "chauffage urbain"),
        ("heating", "other", "chaudière fioul"),
        ("orientations", "east", "exposition plein est"),
        ("orientations", "east", "séjour traversant est/ouest"),
        ("orientations", "south", "terrasse plein sud"),
        ("outdoor_spaces", "terrace", "patio ensoleillé"),
        ("storage_rooms", "attic", "combles aménageables"),
    ],
)
def test_each_value_of_a_list_has_its_own_words(name, value, quote):
    assert read(name, [value], quote) == {value}


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("heating", "gas", "chauffage électrique"),
        ("heating", "gas", "DPE : D, gaz à effet de serre : B"),
        ("heating", "electric", "volets roulants électriques"),
        ("heating", "wood", "terrasse en bois"),
        ("orientations", "north", "séjour plein sud"),
        ("orientations", "east", "la maison est au calme"),
        ("outdoor_spaces", "loggia", "grand balcon"),
        ("storage_rooms", "cellar", "grenier"),
    ],
)
def test_the_words_of_another_one_prove_nothing(name, value, quote):
    assert read(name, [value], quote) is None


def test_a_list_is_completed_from_the_text():
    """Claude names two and quotes one: the other is looked for, and shown with its words."""
    text = "Chauffage au gaz. Séjour avec poêle à bois. Volets électriques."
    heating = proven("heating", ["gas", "wood", "electric"], "Chauffage au gaz", text)["heating"]
    assert heating.value == {"gas", "wood"}
    assert heating.quote == "Chauffage au gaz … poêle"


# --- The kind of sale ---


@pytest.mark.parametrize(
    ("form", "quote"),
    [
        ("life_annuity", "viager occupé, bouquet de 50 000 €"),
        ("life_annuity", "vente libre en viager"),
        ("life_annuity", "viager sans rente"),
        ("life_annuity", "rente mensuelle de 400 €"),
        ("life_annuity", "réserve du droit d'usage et d'habitation"),
        ("bare_ownership", "vente en nue-propriété"),
        ("bare_ownership", "vente en démembrement"),
        ("auction", "vente notariale interactive"),
        ("auction", "36h immo"),
        ("auction", "vente par appel d'offres"),
        ("tenanted", "le bien est actuellement loué"),
        ("tenanted", "locataire en place"),
        ("tenanted", "loué 650 € hors charges"),
        ("tenanted", "loyer actuel de 700 €"),
        ("managed_residence", "résidence étudiante"),
        ("managed_residence", "résidence services seniors"),
        ("managed_residence", "chambre d'EHPAD"),
    ],
)
def test_a_kind_of_sale_that_its_proof_names_is_a_fact(form, quote):
    assert set(proven("sale_forms", [form], quote)) == {"sale_forms"}


@pytest.mark.parametrize(
    ("form", "quote"),
    [
        ("tenanted", "local professionnel"),  # really answered
        ("tenanted", "idéal investissement locatif"),
        ("tenanted", "loyer estimé à 650 €"),
        ("tenanted", "T2 en location"),
        ("tenanted", "peut être loué 700 €"),
        ("tenanted", "a été loué dix ans"),
        ("tenanted", "était loué 700 €"),
        ("tenanted", "anciennement loué"),
        ("tenanted", "précédemment loué"),
        ("life_annuity", "bouquet de services"),
        ("life_annuity", "maison avec trois chambres"),
        ("managed_residence", "proche de tous services"),
        ("managed_residence", "dans une résidence calme"),
        ("managed_residence", "à deux pas d'une maison de retraite"),
    ],
)
def test_a_kind_of_sale_that_its_proof_does_not_settle_is_a_doubt(form, quote):
    """Discarded for these words, a good home would be lost. Kept without a word, a tenanted
    one would be visited for nothing."""
    kept = proven("sale_forms", [form], quote)
    assert set(kept) == {"sale_unsure"}
    assert kept["sale_unsure"].value == {form}
    assert kept["sale_unsure"].quote == quote


@pytest.mark.parametrize(
    ("form", "quote"),
    [
        ("life_annuity", "pas de viager"),
        ("life_annuity", "ce n'est pas un viager"),
        ("life_annuity", "hors viager"),
        ("life_annuity", "Viager : s'abstenir"),
        ("life_annuity", "agence spécialisée en viager"),
        ("life_annuity", "agence spécialisée dans le viager"),
        ("life_annuity", "votre spécialiste du viager"),
        ("tenanted", "non loué"),
        ("tenanted", "n'est plus loué"),
        ("tenanted", "n'a jamais été loué"),
        ("tenanted", "libre de tout bail"),
        ("tenanted", "vendu libre de toute occupation"),
    ],
)
def test_a_kind_of_sale_that_the_listing_denies_is_nothing(form, quote):
    assert proven("sale_forms", [form], quote) == {}


def test_kinds_of_sale_are_settled_one_by_one():
    given = ["life_annuity", "tenanted", "auction"]
    kept = proven("sale_forms", given, "Vendu loué, hors viager")
    assert kept["sale_forms"].value == {SaleForm.TENANTED}
    assert kept["sale_unsure"].value == {SaleForm.AUCTION}


# --- Figures and letters ---


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("garden_area", 1_520, "jardin clos de 1 520 m²"),
        ("garden_area", 1_520, "jardin clos de 1\u202f520 m²"),
        ("garden_area", 1_520, "jardin clos de 1.520 m²"),
        ("land_area", 1_150, "terrain de 11 ares 50"),
        ("land_area", 12_000, "terrain de 1,2 ha"),
        ("land_area", 12_000, "terrain de 1ha20"),
        ("land_area", 12_035, "terrain de 1ha20a35ca"),
        ("land_area", 1_250, "12a50 de terrain"),
        ("land_area", 10_000, "plus d'un hectare"),
        ("land_area", 5_000, "un demi-hectare"),
        ("land_area", 25_000, "deux hectares et demi"),
        ("living_area", 118.6, "118,60 m² habitables"),
        ("living_area", 118, "118,60 m² habitables"),
        ("year_built", 1970, "maison des années 70"),
        ("year_built", 1975, "maison des années 70"),
        ("year_built", 1975, "maison des années 1970, vers 1975"),
        ("year_built", 1930, "maison des années trente"),
        ("year_built", 1990, "maison des années quatre-vingt-dix"),
        ("year_built", 2020, "maison des années 20"),
    ],
)
def test_a_figure_is_found_however_it_is_written(name, value, quote):
    assert read(name, value, quote) == value


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("year_built", 2070, "maison des années 70"),
        ("year_built", 1870, "maison des années 70"),
        ("year_built", 1985, "maison des années 70"),
        ("land_area", 10_000, "terrain de 12 ares"),
        ("land_area", 1_300, "terrain de 12 ares"),
        ("land_area", 20_000, "un hectare"),
        ("land_area", 50_000, "1,5 hectare"),
        ("land_area", 40_000, "3/4 ha"),
        ("land_area", 1_200, "immeuble de 12 appartements"),
        ("land_area", 1_520, "1 5200 m²"),
        ("land_area", 1_500, "12 ares de jardin, puis 3 ares de verger"),
        ("postcode", "4999", "Montreval (49998)"),
        ("living_area", 4_118, "T4 118 m²"),
    ],
)
def test_another_figure_is_not_proven(name, value, quote):
    assert read(name, value, quote) is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("living_area", 118, "118 m² habitables"),
        ("living_area", 118, "Maison 5 pièces 118 m²"),
        ("living_area", 90, "3 chambres 90 m²"),  # of the whole flat
        ("living_area", 118, "118 m² de surface habitable"),
        ("land_area", 520, "terrain de 520 m²"),
        ("land_area", 520, "520 m² de terrain"),
        ("land_area", 520, "sur 520 m²"),
        ("land_area", 520, "garage et terrasse sur 520 m²"),
        ("land_area", 520, "jardin de 520 m²"),
        ("garden_area", 520, "jardin clos d'environ 520 m²"),
    ],
)
def test_an_area_is_the_one_of_what_it_is_said_of(name, value, quote):
    assert read(name, value, quote) == value


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("living_area", 35, "séjour de 35 m²"),
        ("living_area", 35, "35 m² de séjour"),
        ("living_area", 520, "terrain de 520 m²"),
        ("living_area", 20, "garage : 20 m²"),
        ("land_area", 118, "118 m² habitables"),
        ("land_area", 118, "maison de 118 m²"),
        ("garden_area", 520, "terrain de 520 m²"),
        ("garden_area", 15, "terrasse de 15 m²"),
    ],
)
def test_the_area_of_something_else_is_dropped(name, value, quote):
    assert read(name, value, quote) is None


@pytest.mark.parametrize(
    ("year", "quote", "text"),
    [
        (1930, "maison de 1930", None),
        (1930, "maison rénovée de 1930", None),
        (1962, "immeuble de 1962 ravalé", None),
        (1970, "cuisine d'une maison des années 70", None),
        (2012, "RT 2012", None),
    ],
)
def test_the_year_of_the_home_is_kept(year, quote, text):
    assert read("year_built", year, quote, text) == year


@pytest.mark.parametrize(
    ("year", "quote", "text"),
    [
        (2019, "toiture refaite en 2019", None),
        (2019, "maison rénovée en 2019", None),
        (2019, "maison rénovée de fond en comble en 2019", None),
        (2019, "chaudière de 2019", None),
        (1970, "cuisine des années 70", None),
        (2019, "en 2019", "Maison entièrement rénovée en 2019."),
    ],
)
def test_the_year_of_its_works_is_not(year, quote, text):
    assert read("year_built", year, quote, text) is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("bedrooms", 4, "deux chambres … deux grandes chambres"),
        ("bedrooms", 5, "suite parentale … quatre belles chambres supplémentaires"),
        ("bedrooms", 4, "4 chambres dont 2 au rez-de-chaussée"),
        ("bedrooms", 1, "Chambre : 12 m²"),
        ("bedrooms", 1, "une chambre, garage double"),
        ("bedrooms", 2, "T3 chambres spacieuses"),
        ("rooms", 4, "Séjour, cuisine, 3 chambres"),
        ("bathrooms", 2, "une salle d'eau avec WC … une salle d'eau"),
        ("bathrooms", 4, "salle de bains … ont chacune leur salle d'eau … une salle de bains"),
        ("parking_spaces", 2, "garage attenant et place de parking"),
        ("parking_spaces", 3, "Garage double + carport"),
        ("parking_spaces", 2, "garage 2 voitures"),
        ("parking_spaces", 3, "des garages"),
    ],
)
def test_what_is_counted_may_be_in_several_places(name, value, quote):
    text = quote.replace(" … ", ". Et aussi ")
    assert read(name, value, quote, text) == value


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("bedrooms", 9, "3 chambres"),
        ("bedrooms", 4, "trois chambres"),
        ("bedrooms", 14, "3 chambres de 12 m²"),
        ("rooms", 10, "T4"),
        ("bathrooms", 4, "une salle de bains"),
        ("parking_spaces", 9, "un garage"),
        ("parking_spaces", 60, "des garages"),
    ],
)
def test_nobody_counts_more_than_there_are(name, value, quote):
    assert read(name, value, quote) is None


@pytest.mark.parametrize(
    ("name", "value", "quote"),
    [
        ("bedrooms", 2, "3 chambres"),
        ("bedrooms", 2, "trois belles chambres"),
        ("bedrooms", 2, "4 chambres dont 2 au rez-de-chaussée"),
        ("bedrooms", 3, "chambres : 4"),
        ("bedrooms", 3, "T4"),  # it says nothing of them
        ("rooms", 1, "T4"),
        ("rooms", 2, "Maison 5 pièces"),
        ("rooms", 3, "séjour et 3 chambres"),
        ("bathrooms", 1, "2SDB"),
        ("parking_spaces", 1, "garage double"),
    ],
)
def test_nor_less(name, value, quote):
    """Three bedrooms read as two would discard the home of a family."""
    assert read(name, value, quote) is None


@pytest.mark.parametrize(
    ("value", "quote", "kept"),
    [
        (2, "au 2e étage", 2),
        (2, "au deuxième étage sur cinq", 2),
        (0, "en rez-de-chaussée", 0),
        (0, "au RDC", 0),
        (-1, "en souplex", -1),
        (2, "2/5", 2),
        (3, "Étage : 3", 3),
        (2, "en R+2", 2),
        (-2, "parking au -2", -2),
        (5, "au 2e étage", None),
        (5, "2e étage sur 5", None),
        (3, "appartement avec 3 chambres", None),
        (-3, "2-3 pièces", None),
        (12, "travaux de 2012/2013", None),
        (5, "au dernier étage", None),
        (5, "Maison", None),
    ],
)
def test_a_floor_is_the_one_that_is_written(value, quote, kept):
    assert read("floor", value, quote) == kept


@pytest.mark.parametrize(
    ("value", "quote", "kept"),
    [
        (1_200, "charges annuelles : 1 200 €", 1_200),
        (1_200, "charges de 100 €/mois", 1_200),
        (1_200, "300 € de charges par trimestre", 1_200),
        (9_000, "charges : 100 €", None),
        (100, "charges de 100 €/mois", None),
        (300, "300 € de charges par trimestre", None),
        (24_000, "2 000 € de charges par an", None),
        (50, "charges de copropriété", None),
    ],
)
def test_condominium_fees_are_those_of_a_year(value, quote, kept):
    assert read("condo_fees", value, quote) == kept


@pytest.mark.parametrize(
    ("name", "letter", "quote"),
    [
        ("energy_class", "D", "DPE : D, GES : B"),
        ("ghg_class", "B", "DPE : D, GES : B"),
        ("energy_class", "D", "DPE/GES : D/B"),
        ("ghg_class", "B", "DPE/GES : D/B"),
        ("energy_class", "D", "DPE : D/B"),
        ("ghg_class", "B", "DPE : D/B"),
        ("energy_class", "D", "Étiquette énergie D et climat B"),
        ("ghg_class", "B", "Étiquette énergie D et climat B"),
        ("energy_class", "D", "chauffage au gaz, DPE D"),
        ("energy_class", "D", "classé D au DPE"),
        ("energy_class", "D", "Classe D"),
        ("energy_class", "D", "dpe d ges b"),
        ("ghg_class", "B", "dpe d ges b"),
        ("energy_class", "A", "dpe a, ges a"),
    ],
)
def test_a_letter_goes_with_its_label(name, letter, quote):
    assert read(name, letter, quote) == letter


@pytest.mark.parametrize(
    ("name", "letter", "quote"),
    [
        ("energy_class", "B", "GES : B"),
        ("energy_class", "B", "DPE : D, GES : B"),
        ("ghg_class", "D", "DPE : D, GES : B"),
        ("ghg_class", "D", "DPE : D"),
        ("energy_class", "B", "DPE : D/B"),
        ("energy_class", "A", "Le DPE a été réalisé"),
        ("energy_class", "A", "le dpe a été réalisé"),
        ("energy_class", "D", "de belles économies d'énergie"),
        ("energy_class", "C", "c'est une maison à énergie positive"),
        ("energy_class", "A", "DPE en cours, à 5 min de l'A7"),
        ("energy_class", "A", "DPE : A VENIR"),
        ("energy_class", "A", "dpe vierge, on a tout refait"),
        ("energy_class", "C", "DPE vierge, T2 au RDC"),
        ("energy_class", "A", "DPE à réaliser"),
    ],
)
def test_no_other_letter_is_one(name, letter, quote):
    assert read(name, letter, quote) is None


def test_a_letter_is_read_with_what_follows_it():
    assert read("energy_class", "A", "DPE : A", "Maison. DPE : A VENIR.") is None
    assert read("energy_class", "A", "DPE : A", "Maison. DPE : A. Visite rapide.") == "A"
