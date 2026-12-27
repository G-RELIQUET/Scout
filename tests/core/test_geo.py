import pytest

from scout.core import geo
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
        ("STES MARIES DE LA MER", None, {"13096"}),
        ("la-baule", "44500", {"44055"}),  # La Baule-Escoublac, found by its postcode
        ("villy-lez-falaise", "14700", {"14759"}),
        ("saint-barthelemy-danjou", "49267", {"49267"}),  # the site wrote the INSEE code
        ("vand-uvre-les-nancy", None, {"54547"}),  # the site lost the « œ »
        ("Ancenis", None, {"44003"}),  # now Ancenis-Saint-Géréon, and one of its places
        ("Herblay", "95220", {"95306"}),  # now Herblay-sur-Seine: same code, two names
        ("Cordieux", None, {"01120"}),  # a former town keeps its own position
        ("paris", "75020", {PARIS_20}),
        ("paris-20e-arrondissement", "75020", {PARIS_20}),
        ("Paris 20", None, {PARIS_20}),
        ("paris-01", "75001", {"75101"}),
        ("Lyon 3ème", None, {"69383"}),
        ("paris", None, {PARIS}),  # nobody knows which district
        ("Atlantide", None, set()),
        ("", None, set()),
        ("", "44800", {SAINT_HERBLAIN}),
    ],
)
def test_a_name_leads_to_its_town(
    towns: Towns, name: str, code: str | None, expected: set[str]
) -> None:
    assert codes(towns.named(name, code)) == expected


@pytest.mark.parametrize(
    ("name", "today"),
    [
        ("Cordieux", "01262"),  # a former town, now a part of Montluel
        ("L'Estaque", "13216"),  # a place of a district, that of Marseille
        ("Paris 20", PARIS_20),  # a district stays one
        ("Paris", PARIS),
        ("Nantes", NANTES),
    ],
)
def test_what_a_town_is_a_part_of_today(towns: Towns, name: str, today: str) -> None:
    (town,) = towns.named(name)
    assert towns.today(town).insee == today


def test_a_shared_name_gives_every_town_and_its_code_settles_it(towns: Towns) -> None:
    assert codes(towns.named("Saint-Denis")) == {"11339", "30247", "93066", "97411"}
    assert codes(towns.named("Saint-Denis", "97400")) == {"97411"}


@pytest.mark.parametrize(
    ("name", "code", "whole"),
    [
        pytest.param("OLONNE SUR MER", None, "Les Sables-d'Olonne", id="former town"),
        pytest.param("st-gereon", "44150", "Ancenis-Saint-Géréon", id="former town, its code"),
        pytest.param("Le Cap d'Agde", None, "Agde", id="place"),
        pytest.param("cap-d-agde", "34300", "Agde", id="place without its article"),
        pytest.param("La Valentine", "13011", "Marseille 11e Arrondissement", id="in a city"),
    ],
)
def test_a_former_town_or_a_place_leads_to_the_town_that_holds_it(
    towns: Towns, name: str, code: str | None, whole: str
) -> None:
    (found,) = towns.named(name, code)
    assert towns.get(found.part_of).name == whole
    assert not found.postcodes
    assert found.insee in towns.covering([found.part_of])


def test_a_name_loses_its_article_on_some_sites(towns: Towns) -> None:
    assert {t.name for t in towns.named("pavillons sous bois")} == {"Les Pavillons-sous-Bois"}
    assert {t.name for t in towns.named("sables dolonne")} == {"Les Sables-d'Olonne"}
    # But the town that has exactly this name comes first.
    assert {t.name for t in towns.named("baule")} == {"Baule"}


def test_a_place_never_takes_the_name_of_a_town(towns: Towns) -> None:
    """« Cherbourg » is a place now, « Saint-Denis » is one in two towns: neither is in doubt."""
    names = [t.name for t in towns.named("Saint-Denis")]
    assert set(names) == {"Saint-Denis"}
    assert "Cherbourg-en-Cotentin" in {t.name for t in towns.named("Cherbourg")}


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


@pytest.mark.parametrize(
    ("place", "spot", "agree"),
    [
        ({"city": "Nantes", "postcode": "44200"}, (47.19, -1.53), True),
        ({"city": "Nantes", "postcode": "44200"}, (47.35, -1.18), False),  # in Ancenis
        ({"city": "Saint-Malo", "postcode": "35400"}, (48.75, -2.05), False),  # at sea
        # In one of the towns that merged, 13 km from the centre of the new one.
        ({"city": "Chemillé-en-Anjou", "postcode": "49120"}, (47.29, -0.83), True),
        ({"insee": PARIS_20}, (48.86, 2.40), True),
        ({"city": "Paris"}, (48.83, 2.32), True),
        ({"city": "Saint-Denis"}, (48.93, 2.35), True),  # one of four: it may be this one
        ({"city": "Lieu Inventé"}, (48.75, -2.05), True),  # nothing to hold it against
        ({}, (48.75, -2.05), True),
    ],
)
def test_a_position_far_from_its_town_is_a_mistake(
    towns: Towns, place: dict[str, str], spot: tuple[float, float], agree: bool
) -> None:
    assert towns.agree(Facts(**place, latitude=spot[0], longitude=spot[1])) is agree


def test_a_city_covers_its_districts_and_a_district_is_reached_through_its_city(
    towns: Towns,
) -> None:
    assert len(towns.covering([PARIS])) == 21
    assert towns.covering([PARIS_20]) == {PARIS_20}
    assert towns.reachable([PARIS_20]) == {PARIS_20, PARIS}
    assert towns.reachable([NANTES]) == {NANTES}


def test_a_city_covers_the_places_of_its_districts_and_they_lead_back_to_it(towns: Towns) -> None:
    place = "13213-chateau-gombert"
    assert place in towns.covering(["13055"])
    assert towns.reachable([place]) == {place, "13213", "13055"}
    assert "13212" not in towns.reachable([place])


def test_a_point_is_in_a_town_never_in_one_of_its_places(towns: Towns) -> None:
    antibes = towns.get("06004")
    assert towns.nearest(antibes.latitude, antibes.longitude) is antibes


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


def test_a_site_that_sends_positions_without_end_fills_nothing(monkeypatch) -> None:
    monkeypatch.setattr(geo, "_SPOTS", 3)
    reze = Town("44143", "Rezé", ("44400",), 47.18, -1.55)
    towns = Towns([reze])
    assert {towns.nearest(47.18, -1.55 + step / 1_000) for step in range(10)} == {reze}
    assert len(towns._nearest) <= 3


def test_suggestions_put_the_exact_name_then_the_largest_town_first(towns: Towns) -> None:
    assert [town.name for town in towns.suggest("nante", limit=2)] == ["Nantes", "Nanterre"]
    assert towns.suggest("Nant")[0].name == "Nant"  # 900 people, but the exact name
    first, second = towns.suggest("saint-denis", limit=2)  # La Réunion, then Seine-Saint-Denis
    assert (first.insee, second.insee) == ("97411", "93066")
    assert SAINT_HERBLAIN in codes(tuple(towns.suggest("4480")))
    assert towns.suggest("lens")[0].name == "Lens"
    assert towns.suggest(" - ") == []


def test_a_place_can_be_chosen_by_its_name(towns: Towns) -> None:
    assert [t.name for t in towns.suggest("porticcio")] == ["Porticcio"]
    # After the towns, that more people look for.
    assert towns.suggest("saint-denis")[0].insee == "97411"


def test_every_name_is_there_as_it_is_written_on_a_map(towns: Towns) -> None:
    """« À Rodez » and « à Morez », a former town, are no orders: see ``presentable``."""
    assert {"Rodez", "Villy-lez-Falaise", "Morez", "Hauts de Bienne"} <= towns.names
    assert not {"rodez", "Appelez", ""} & towns.names


def test_the_towns_around_one(towns: Towns) -> None:
    """« 44143 » is Rezé, 3 km away, and « 44003 » Ancenis, 35 km away."""
    near, far = towns.around({"44109"}, 15), towns.around({"44109"}, 40)
    assert {"44109", "44143"} <= near < far
    assert "44003" in far - near
    assert towns.around({"44109"}, 15) == near
    both = towns.around({"44109", "44003"}, 15)
    assert both == near | towns.around({"44003"}, 15)
    assert towns.around({"99999"}, 15) == towns.around((), 15) == frozenset()


def test_distances_are_right() -> None:
    assert distance(47.2184, -1.5536, 48.8566, 2.3522) == pytest.approx(342.7, abs=0.5)
    assert distance(47, 2, 47, 2) == 0


def test_the_file_is_whole_and_says_where_it_comes_from(towns: Towns) -> None:
    towns_from, places_from, licence = FILE.read_text(encoding="utf-8").splitlines()[:3]
    assert "geo.api.gouv.fr" in towns_from
    assert "La Poste" in places_from
    assert "Licence Ouverte 2.0" in licence
    assert len(towns._by_insee) > 38_000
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
