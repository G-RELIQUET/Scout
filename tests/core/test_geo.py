import pytest

from scout.core.french import bare
from scout.core.geo import FILE, Town, Towns, distance, load_towns
from scout.core.listing import Facts

NANTES = "44109"
SAINT_HERBLAIN = "44162"
PARIS, PARIS_20 = "75056", "75120"


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


def codes(found: tuple[Town, ...]) -> set[str]:
    return {town.insee for town in found}


@pytest.mark.parametrize(
    ("name", "code", "expected"),
    [
        ("Nantes", "44000", {NANTES}),
        ("NANTES", None, {NANTES}),
        ("l-hay-les-roses", "94240", {"94038"}),
        ("st-herblain", None, {SAINT_HERBLAIN}),
        ("la-baule", "44500", {"44055"}),  # La Baule-Escoublac, found by its postcode
        ("villy-lez-falaise", "14700", {"14759"}),
        ("saint-barthelemy-danjou", "49267", {"49267"}),  # the site wrote the INSEE code
        ("vand-uvre-les-nancy", None, {"54547"}),  # the site lost the « œ »
        ("Ancenis", None, {"44003"}),  # now Ancenis-Saint-Géréon
        ("Herblay", "95220", {"95306"}),  # now Herblay-sur-Seine: same code, two names
        ("Cordieux", None, {"01120"}),  # a former town keeps its own position
        ("paris", "75020", {PARIS_20}),
        ("paris-20e-arrondissement", "75020", {PARIS_20}),
        ("Paris 20", None, {PARIS_20}),
        ("paris-01", "75001", {"75101"}),
        ("Lyon 3ème", None, {"69383"}),
        ("paris", None, {PARIS}),  # nobody knows which district
        ("Le Cap d'Agde", None, set()),  # a place, not a town
        ("", None, set()),
        ("", "44800", {SAINT_HERBLAIN}),
    ],
)
def test_a_name_leads_to_its_town(
    towns: Towns, name: str, code: str | None, expected: set[str]
) -> None:
    assert codes(towns.named(name, code)) == expected


def test_a_shared_name_gives_every_town_and_its_code_settles_it(towns: Towns) -> None:
    assert codes(towns.named("Saint-Denis")) == {"11339", "30247", "93066", "97411"}
    assert codes(towns.named("Saint-Denis", "97400")) == {"97411"}


def test_a_name_and_a_code_that_disagree_give_both_towns(towns: Towns) -> None:
    assert codes(towns.named("Nantes", "44800")) == {NANTES, SAINT_HERBLAIN}


def test_an_unknown_code_leaves_the_name(towns: Towns) -> None:
    assert codes(towns.named("Nantes", "99999")) == {NANTES}


def test_the_place_of_a_listing_comes_from_the_best_thing_it_says(towns: Towns) -> None:
    assert codes(towns.of(Facts(insee=NANTES, city="Paris"))) == {NANTES}
    assert codes(towns.of(Facts(city="Nantes", postcode="44300"))) == {NANTES}
    assert codes(towns.of(Facts(insee="00000", postcode="44800"))) == {SAINT_HERBLAIN}
    assert codes(towns.of(Facts(insee=PARIS, postcode="75020"))) == {PARIS_20}
    assert codes(towns.of(Facts(insee=PARIS, postcode="75000"))) == {PARIS}
    assert towns.of(Facts()) == ()


def test_a_city_covers_its_districts_and_a_district_is_reached_through_its_city(
    towns: Towns,
) -> None:
    assert len(towns.covering([PARIS])) == 21
    assert towns.covering([PARIS_20]) == {PARIS_20}
    assert towns.reachable([PARIS_20]) == {PARIS_20, PARIS}
    assert towns.reachable([NANTES]) == {NANTES}


def test_a_radius_holds_the_towns_whose_centre_is_inside(towns: Towns) -> None:
    nantes = towns.get(NANTES)
    assert nantes is not None
    near = codes(tuple(towns.within(nantes.latitude, nantes.longitude, 10)))
    assert {NANTES, SAINT_HERBLAIN} <= near
    assert "44184" not in near  # Saint-Nazaire, 50 km away


def test_a_point_belongs_to_the_town_whose_centre_is_the_closest(towns: Towns) -> None:
    def around(latitude: float, longitude: float) -> str | None:
        town = towns.nearest(latitude, longitude)
        return town and town.name

    assert around(47.2316, -1.5483) == "Nantes"
    assert around(48.8646, 2.3984) == "Paris 20e Arrondissement"
    assert around(43.6776, 4.6309) == "Fourques"  # in Arles, whose centre is 15 km away
    assert around(45.0, -8.0) is None  # at sea


def test_suggestions_put_the_exact_name_then_the_largest_town_first(towns: Towns) -> None:
    assert [town.name for town in towns.suggest("nante", limit=2)] == ["Nantes", "Nanterre"]
    assert towns.suggest("Nant")[0].name == "Nant"  # 900 people, but the exact name
    first, second = towns.suggest("saint-denis", limit=2)  # La Réunion, then Seine-Saint-Denis
    assert (first.insee, second.insee) == ("97411", "93066")
    assert SAINT_HERBLAIN in codes(tuple(towns.suggest("4480")))
    assert towns.suggest("lens")[0].name == "Lens"
    assert towns.suggest(" - ") == []


def test_every_name_is_there_as_it_is_written_on_a_map(towns: Towns) -> None:
    """« À Rodez » and « à Morez », a former town, are no orders: see ``presentable``."""
    assert {"Rodez", "Villy-lez-Falaise", "Morez", "Hauts de Bienne"} <= towns.names
    assert not {"rodez", "Appelez", ""} & towns.names


def test_distances_are_right() -> None:
    assert distance(47.2184, -1.5536, 48.8566, 2.3522) == pytest.approx(342.7, abs=0.5)
    assert distance(47, 2, 47, 2) == 0


def test_the_file_is_whole_and_says_where_it_comes_from(towns: Towns) -> None:
    source, licence = FILE.read_text(encoding="utf-8").splitlines()[:2]
    assert "geo.api.gouv.fr" in source
    assert "Licence Ouverte 2.0" in licence
    assert len(towns._by_insee) > 36_000
    assert all(
        towns.get(town.part_of) for town in towns._by_insee.values() if town.part_of is not None
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("L'Haÿ-les-Roses", "l hay les roses"),
        ("Vandœuvre", "vandoeuvre"),
        ("  Garage, 20 m² ! ", "garage 20 m2"),
        ("e\u0301te\u0301", "ete"),  # accents written apart
        ("l’ascenseur", "l ascenseur"),
        ("🌿", ""),
    ],
)
def test_bare_words(text: str, expected: str) -> None:
    assert bare(text) == expected
