"""The agencies near a search, the list that comes with Scout, and the tool that makes it."""

import json
import sys

import pytest

from scout.core.agency import Agency
from scout.core.geo import distance, load_towns
from scout.core.listing import Kind, Origin
from scout.core.scope import Scope, Zone
from scout.search.closed import is_closed
from scout.search.local import directory
from scout.search.local.directory import AROUND, MOST, load_agencies, near
from scout.search.sources.text import facts
from tests.search.test_closed import NETWORKS, PORTALS
from tools import update_agencies

NANTES, REZE, ANCENIS, ANGERS = "44109", "44143", "44003", "49007"


def centre(insee):
    town = load_towns().get(insee)
    return town.latitude, town.longitude


def agency(site, *offices):
    return Agency(site=site, name=site, home=f"https://{site}/", offices=offices)


def scope(*towns):
    return Scope(tuple(Zone(frozenset({Kind.HOUSE}), frozenset(codes)) for codes in towns))


def sites(agencies, *towns):
    return [found.site for found in near(tuple(agencies), scope(*towns), load_towns())]


def north_of(insee, kilometers):
    latitude, longitude = centre(insee)
    return latitude + kilometers / 111.195, longitude


# The agencies near a search.


def test_the_nearest_come_first_and_the_far_ones_are_left_out():
    held = [
        agency("reze.example", centre(REZE)),
        agency("nantes.example", centre(NANTES)),
        agency("angers.example", centre(ANGERS)),
        agency("ancenis.example", centre(ANCENIS)),
    ]
    assert sites(held, {NANTES}) == ["nantes.example", "reze.example"]
    assert sites(held, {NANTES, ANCENIS}) == ["ancenis.example", "nantes.example", "reze.example"]


def test_the_limit_is_fifteen_kilometers():
    inside, outside = north_of(NANTES, AROUND - 0.1), north_of(NANTES, AROUND + 0.1)
    held = [agency("dedans.example", inside), agency("dehors.example", outside)]
    assert sites(held, {NANTES}) == ["dedans.example"]


def test_an_agency_is_as_near_as_its_nearest_office():
    everywhere = agency("partout.example", centre(ANGERS), north_of(NANTES, 1))
    held = [agency("deux.example", north_of(NANTES, 2)), everywhere]
    assert sites(held, {NANTES}) == ["partout.example", "deux.example"]


def test_each_has_the_town_of_the_office_that_counts():
    everywhere = agency("partout.example", centre(ANGERS), centre(REZE))
    towns = {NANTES: "Rezé", ANGERS: "Angers"}
    for code, name in towns.items():
        (found,) = near((everywhere,), scope({code}), load_towns())
        assert (found.town, found.offices) == (name, everywhere.offices)
    assert everywhere.town is None


def test_two_at_the_same_distance_come_in_the_order_of_their_site():
    held = [agency(f"{letter}.example", centre(NANTES)) for letter in "cab"]
    assert sites(held, {NANTES}) == ["a.example", "b.example", "c.example"]


def test_only_the_nearest_are_kept_when_there_are_too_many():
    held = [agency(f"{n:03}.example", north_of(NANTES, n / 100)) for n in range(MOST + 5)]
    assert sites(reversed(held), {NANTES}) == [f"{n:03}.example" for n in range(MOST)]


def test_every_search_counts_and_an_unknown_town_does_not():
    held = [agency("nantes.example", centre(NANTES)), agency("angers.example", centre(ANGERS))]
    assert sites(held, {NANTES}, {ANGERS, "99999"}) == ["angers.example", "nantes.example"]
    assert sites(held, {"99999"}) == sites(held) == []


def test_it_finds_what_measuring_every_distance_would():
    towns, some = load_towns(), load_agencies()[::7]
    codes = {town.insee for town in towns.within(*centre(NANTES), 60)}
    centres = [centre(code) for code in codes]
    far = {
        one.site: min(distance(*office, *spot) for office in one.offices for spot in centres)
        for one in some
    }
    expected = sorted((far, site) for site, far in far.items() if far <= AROUND)
    assert len(expected) > 20
    assert sites(some, codes) == [site for _, site in expected]


# The list that comes with Scout.


def test_the_list_that_comes_with_scout_is_clean():
    lines = directory.FILE.read_text(encoding="utf-8").splitlines()
    assert "OpenStreetMap" in lines[0]
    assert "ODbL" in lines[1]
    rows = [line.split(";") for line in lines[3:]]
    assert len(rows) == len({*lines[3:]}) > 3000
    assert rows == sorted(rows, key=lambda row: (row[0], float(row[-2]), float(row[-1])))
    agencies = load_agencies()
    assert load_agencies() is agencies
    assert len({one.site for one in agencies}) == len(agencies)
    towns = load_towns()
    for one in agencies:
        assert one.home in (f"https://{one.site}/", f"https://www.{one.site}/")
        assert one.site == one.site.lower().removeprefix("www.")
        assert one.name == one.name.strip() != ""
        name = update_agencies.domain(one.site)
        assert update_agencies.aside(name, [one.site, one.name]) is None, one.site
        for latitude, longitude in one.offices:
            assert facts(Origin.FIELD, latitude=latitude, longitude=longitude), one.site
        if len(one.offices) >= update_agencies.MANY:  # the others can't be in that many
            around = {towns.nearest(*office).insee[:2] for office in one.offices}
            assert len(around) < update_agencies.MANY, one.site


def test_the_list_that_comes_with_scout_has_none_that_keeps_robots_out():
    assert not [one.site for one in load_agencies() if is_closed(one.site)]
    assert not {name for one in load_agencies() for name in NETWORKS if name in one.name}


# The tool that makes it.


def drawn(website, name="Agence", town=NANTES, **tags):
    """An office as OpenStreetMap has it."""
    latitude, longitude = centre(town)
    said = {"office": "estate_agent", "name": name, "website": website, **tags}
    return {"type": "node", "lat": latitude, "lon": longitude, "tags": said}


@pytest.fixture
def rebuilt(monkeypatch, tmp_path):
    """What the tool makes of an answer: name and home of each site, and the text of the file."""

    def run(*elements, **rest):
        answer, file = tmp_path / "france.json", tmp_path / "agencies.csv"
        held = {"osm3s": {"timestamp_osm_base": "2026-12-24T08:00:00Z"}, "elements": elements}
        answer.write_text(json.dumps(held | rest), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["update_agencies.py", str(answer)])
        monkeypatch.setattr(update_agencies, "FILE", file)
        monkeypatch.setattr(directory, "FILE", file)
        update_agencies.main()
        found = directory.load_agencies.__wrapped__()
        return {one.site: one for one in found}, file.read_text(encoding="utf-8")

    return run


def test_a_site_has_one_form_whatever_the_way_it_is_written(rebuilt):
    found, _ = rebuilt(
        drawn("http://www.Agence.example/accueil?utm_source=carte"),
        drawn("agence.example", town=REZE),
        drawn("https://www.agence.example/fr/", town=ANCENIS),
        drawn("https://www.agence.example", "Agence, à la même place", ANCENIS),
        drawn("", url="https://loire.example/index.php", town=ANGERS),
        drawn("", **{"contact:website": "https://maine.example; https://autre.example"}),
    )
    assert {site: one.home for site, one in found.items()} == {
        "agence.example": "https://www.agence.example/",
        "loire.example": "https://loire.example/",
        "maine.example": "https://maine.example/",
    }
    assert len(found["agence.example"].offices) == 3


def test_an_office_drawn_as_a_building_has_its_centre(rebuilt):
    building = drawn("https://agence.example")
    building["center"] = {"lat": building.pop("lat"), "lon": building.pop("lon")}
    found, _ = rebuilt(building)
    assert found["agence.example"].offices == (tuple(round(x, 3) for x in centre(NANTES)),)


@pytest.mark.parametrize(
    ("reason", "office"),
    [
        ("réseau ou enseigne", drawn("https://century21-exemple.example")),
        ("réseau ou enseigne", drawn("https://agence.example", "Laforêt Nantes")),
        ("réseau ou enseigne", drawn("https://agence.example", brand="Orpi")),
        ("réseau déjà lu par Scout", drawn("https://nantes.safti.fr")),
        ("portail ou annuaire", drawn("https://agence.example", "Bien'ici")),
        ("notaire", drawn("https://immobilier.notaires.example")),
        ("bailleur social", drawn("https://agence.example", "Office public de l'habitat")),
        ("bailleur social", drawn("https://exemple-accession.example")),
        ("constructeur ou promoteur", drawn("https://agence.example", "Maisons Exemple")),
        ("constructeur ou promoteur", drawn("https://exemplepromotion.example")),
        ("réseau social ou hébergeur", drawn("https://www.facebook.com/agence")),
        (
            "page d'un autre site",
            drawn("https://annuaire-immobilier.example/exemple", "Exemple Immobilier"),
        ),
        (
            "hors de France et des départements d'outre-mer",
            drawn("https://agence.example") | {"lat": 48.86, "lon": -71.2},
        ),
        ("sans site", drawn("")),
        ("adresse illisible", drawn("http://0")),
        ("adresse illisible", drawn("http://[")),
        ("adresse illisible", drawn("agence")),
    ],
)
def test_what_is_no_agency_with_a_site_of_its_own_is_left_aside(rebuilt, capsys, reason, office):
    found, _ = rebuilt(office, drawn("https://loire.example"))
    assert list(found) == ["loire.example"]
    assert f" 1 {reason}\n" in capsys.readouterr().out


def test_none_that_keeps_robots_out_gets_in(rebuilt):
    """By their address whatever their name, and the agencies of a network by its name."""
    hosts = [drawn(f"https://{host}/") for host in (*PORTALS, *NETWORKS.values())]
    named = [
        drawn(f"https://agence-{n}.example", f"{name} Nantes") for n, name in enumerate(NETWORKS)
    ]
    found, _ = rebuilt(*hosts, *named, drawn("https://loire.example"))
    assert list(found) == ["loire.example"]


@pytest.mark.parametrize(
    ("website", "name"),
    [
        ("https://agencedelaforet.example", "Agence de la Forêt"),
        ("https://maisonsdumarais.example", "Maisons du Marais"),
        ("https://exemple-immobilier.example/agences/nantes", "Exemple Immobilier"),
        ("https://exemplenantes.example/agences/reze", "Exemple Immobilier"),
        ("https://immobilier.example", "L'Immobilier d'Exemple"),
    ],
)
def test_a_name_that_only_looks_like_theirs_stays(rebuilt, website, name):
    found, _ = rebuilt(drawn(website, name))
    (one,) = found.values()
    assert (one.name, one.home) == (name, f"https://{one.site}/")


def test_a_site_found_in_four_departements_waits_for_a_person(rebuilt, capsys):
    three = [NANTES, REZE, ANGERS, "72181"]
    four = [*three, "35238"]

    def left(address, towns):
        offices = (drawn(address.format(town), town=town) for town in towns)
        return list(rebuilt(*offices, drawn("https://loire.example"))[0])

    assert left("https://agence.example", three) == ["agence.example", "loire.example"]
    assert left("https://agence.example", four) == ["loire.example"]
    assert "conditions à lire d'abord : agence.example" in capsys.readouterr().out
    assert left("https://n{}.agence.example", four) == ["loire.example"]


def test_the_site_of_an_office_goes_with_that_of_the_agency(rebuilt):
    offices = [drawn("https://reze.agence.example", town=town) for town in (REZE, ANCENIS)]
    assert list(rebuilt(*offices)[0]) == ["reze.agence.example"]
    found, _ = rebuilt(*offices, drawn("https://www.agence.example"))
    assert [(one.home, len(one.offices)) for one in found.values()] == [
        ("https://www.agence.example/", 3)
    ]


def test_a_slip_of_the_pen_makes_no_other_agency(rebuilt):
    right = drawn("https://www.cabinet-dupont.example/", "Cabinet Dupont")
    for slip in ("cabinet-dupnot", "cabinetdupon", "cabinet-duppont", "cabinet-dumont"):
        found, _ = rebuilt(right, drawn(f"https://{slip}.example", "Dupont", REZE))
        assert [(one.home, len(one.offices)) for one in found.values()] == [
            (right["tags"]["website"], 2)
        ]


@pytest.mark.parametrize(
    ("website", "name"),
    [
        ("https://dupont-reze.example", "Cabinet Dupont"),  # each holds the whole name
        ("https://cabinet-dumont.example", "Cabinet Dumont"),
        ("https://reze-immobilier.example", "Cabinet Dupont"),  # one brand, two agencies
        ("https://cabinet-dupuis.example", "Cabinet Dupont"),
        ("https://cabinet-dumont.example", ""),
    ],
)
def test_two_agencies_that_look_alike_stay(rebuilt, website, name):
    found, _ = rebuilt(
        drawn("https://cabinet-dupont.example", "Cabinet Dupont"), drawn(website, name, REZE)
    )
    assert len(found) == 2


def test_what_someone_bought_may_have_three_parts():
    for host in ("agence.com.zz", "nantes.agence.com.zz"):  # as « com.fr » and « asso.fr »
        assert update_agencies.domain(host) == "agence.com.zz"
    assert update_agencies.domain("nantes.agence.example") == "agence.example"


def test_the_name_is_that_of_the_agency_and_of_nobody_in_it(rebuilt):
    found, text = rebuilt(
        drawn("https://maine.example", "", operator="Marie Martin"),
        drawn(
            "https://agence-exemple.example",
            "Exemple  Immobilier – Marie Martin",
            operator="Marie Martin",
            phone="+33 2 40 00 00 00",
            email="marie@agence.example",
            **{"addr:street": "rue de la Paix"},
        ),
        drawn("https://loire.example", "Loire Immobilier Rezé", REZE),
        drawn("https://loire.example", "Loire Immobilier", ANGERS),
        drawn("https://loire.example", "Loire Immobilier"),
        drawn("https://sarthe.example", "", REZE),
        drawn("https://sarthe.example", "Sarthe Immobilier"),
    )
    assert [one.name for one in found.values()] == [
        "Exemple Immobilier",
        "Loire Immobilier",
        "maine.example",
        "Sarthe Immobilier",
    ]
    for private in ("Martin", "marie", "40 00", "Paix"):
        assert private not in text


def test_a_part_of_an_answer_is_not_taken_for_the_whole(rebuilt):
    _, before = rebuilt(drawn("https://agence.example"))
    with pytest.raises(SystemExit, match="incomplète"):
        rebuilt(drawn("https://loire.example"), remark="runtime error: Query timed out")
    assert "agence.example" in before == directory.FILE.read_text(encoding="utf-8")
