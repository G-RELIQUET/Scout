"""What Géorisques is asked about a place, and how its report is read. All invented, in the shape
of a real one."""

import asyncio
import json
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

import pytest

from scout.core.codec import from_plain
from scout.core.errors import PageGoneError, SiteChangedError
from scout.core.geo import Towns, load_towns
from scout.core.listing import Facts, Risk
from scout.core.public import Service
from scout.core.risks import Danger, Dangers
from scout.search.enrich.base import ServiceClosedError
from scout.search.enrich.risks import RiskReports
from scout.search.sources.base import Page

TOWNS = Towns(())
HERE, NANTES = "47.218 -1.554", "44109"
PAGE = "https://www.georisques.gouv.fr/mes-risques/rapport2?typeForm=adresse&codeInsee=44109"
NATURAL = (
    "inondation risqueCotier remonteeNappe seisme mouvementTerrain reculTraitCote"
    " retraitGonflementArgile avalanche feuForet eruptionVolcanique cyclone radon"
)
TECHNOLOGICAL = (
    "icpe nucleaire canalisationsMatieresDangereuses pollutionSols ruptureBarrage risqueMinier"
)
ABSENT = {"present": False, "libelleStatutCommune": None, "libelleStatutAdresse": None}


def status(at_address: str | None, in_town: str | None = "Risque Existant") -> dict:
    return {"present": True, "libelleStatutCommune": in_town, "libelleStatutAdresse": at_address}


def report(**risks) -> dict:
    """One of a place where nothing is known, but for these. None: it leaves this one out."""
    groups = {"risquesNaturels": NATURAL, "risquesTechnologiques": TECHNOLOGICAL}
    said = {
        group: {
            name: {"libelle": name, "specifique": None} | (risks.get(name) or ABSENT)
            for name in names.split()
            if risks.get(name, ABSENT) is not None
        }
        for group, names in groups.items()
    }
    return {"adresse": {"libelle": "Ici"}, "commune": {"codeInsee": NANTES}, "url": PAGE} | said


class Site:
    """The door of the service: always the same answer."""

    def __init__(self, answer) -> None:
        self.answer = answer
        self.asked: list[str] = []

    async def page(self, url: str) -> Page:
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return Page(url, self.answer if isinstance(self.answer, str) else json.dumps(self.answer))


def said(answer, place: str = HERE) -> Dangers:
    found = asyncio.run(RiskReports().answer([place], lambda info: Site(answer), TOWNS))
    assert found.keys() == {place}
    return from_plain(Dangers, json.loads(json.dumps(found[place].answer)))


def asked(risk: Risk, place: str = HERE, **risks) -> Danger:
    return said(report(**risks), place).asked[risk]


# --- The question -----------------------------------------------------------------


def test_each_place_is_asked_about_once_and_never_the_trips():
    homes = [
        Facts(latitude=47.21812, longitude=-1.55379, city="Nantes"),
        Facts(city="Nantes", postcode="44000"),
        Facts(),
    ]
    questions = [*RiskReports().questions(homes, [], load_towns())]
    assert questions == [HERE, NANTES]
    assert [*RiskReports().together(questions, TOWNS)] == [[HERE], [NANTES]]


@pytest.mark.parametrize(
    ("place", "words"),
    [(HERE, {"latlon": ["-1.554,47.218"]}), (NANTES, {"code_insee": ["44109"]})],
)
def test_the_service_is_told_where_and_nothing_else(place, words):
    site = Site(report())
    asyncio.run(RiskReports().answer([place], lambda info: site, TOWNS))
    (url,) = site.asked
    address = urlsplit(url)
    assert f"{address.scheme}://{address.netloc}" == RiskReports.sites[0].home
    assert address.path == "/api/v1/resultats_rapport_risque"
    assert parse_qs(address.query) == words


# --- The answer -------------------------------------------------------------------


def test_a_place_without_any_risk():
    found = said(report())
    assert found.asked == {
        Risk.FLOOD: Danger("inondation", "", False),
        Risk.CLAY: Danger("sols argileux", "", False),
        Risk.POLLUTION: Danger("pollution des sols", "", False),
    }
    assert (found.others, found.whole_town, found.page) == ((), False, PAGE)


@pytest.mark.parametrize(
    ("at_address", "in_town", "level", "here"),
    [
        ("Risque Existant", "Risque Existant", "risque connu ici", True),
        ("Risque Existant - important", "Risque Existant", "risque important", True),
        ("Risque Existant - Modéré", "Risque Existant", "risque modéré", True),
        ("Risque Concerné", None, "risque connu ici", True),
        ("Risque non Existant", "Risque Existant - important", "", False),
        ("Risque non Concerne", "Risque Concerne", "", False),
        ("Risque Inexistant", "Risque Existant", "", False),
        # It is somewhere in the town, and the report can't say where.
        (
            "Risque non Connu",
            "Risque Existant - important",
            "risque important dans la commune",
            None,
        ),
        ("Risque Inconnu", "Risque Existant", "dans la commune", None),
        (None, "Risque Concerne", "dans la commune", None),
        ("Risque Inconnu", "Risque non Concerne", "", False),
        ("Risque Inconnu", "Risque Inconnu", "", None),
        ("Des mots que Scout n'a jamais vus", None, "", None),
        # A low risk is no reason to set a home aside, nor to say that there is none.
        ("Risque Existant - faible", "Risque Existant", "risque faible", None),
        ("Risque Existant - très faible", "Risque Existant", "risque très faible", None),
    ],
)
def test_a_flood_is_that_of_the_address_before_that_of_its_town(at_address, in_town, level, here):
    found = asked(Risk.FLOOD, inondation=status(at_address, in_town))
    assert found == Danger("inondation", level, here)


@pytest.mark.parametrize(
    ("river", "sea", "expected"),
    [
        (ABSENT, "Risque Existant", Danger("submersion marine", "risque connu ici", True)),
        (
            "Risque Inconnu",
            "Risque Existant",
            Danger("submersion marine", "risque connu ici", True),
        ),
        (ABSENT, "Risque Inconnu", Danger("submersion marine", "dans la commune", None)),
        ("Risque Existant", "Risque Existant", Danger("inondation", "risque connu ici", True)),
        ("Risque Existant", ABSENT, Danger("inondation", "risque connu ici", True)),
        ("Risque Existant", None, Danger("inondation", "risque connu ici", True)),
        # Nobody has said that there is no flood here: half of the answer is missing.
        (None, ABSENT, Danger("inondation", "", None)),
        (ABSENT, None, Danger("submersion marine", "", None)),
        (None, "Risque Existant", Danger("submersion marine", "risque connu ici", True)),
    ],
)
def test_the_sea_floods_too(river, sea, expected):
    """The worst of the two. None: the report leaves this one out."""
    risks = {
        name: status(one) if isinstance(one, str) else one
        for name, one in {"inondation": river, "risqueCotier": sea}.items()
    }
    assert asked(Risk.FLOOD, **risks) == expected


@pytest.mark.parametrize(
    ("at_address", "level", "here"),
    [
        ("Risque Existant - important", "risque important", True),
        ("Risque Existant - modéré", "risque modéré", True),
        ("Risque Existant - faible", "risque faible", False),
    ],
)
def test_clay_is_a_danger_from_the_middle_level_on(at_address, level, here):
    """That is where the law asks for a study of the ground."""
    found = asked(Risk.CLAY, retraitGonflementArgile=status(at_address))
    assert found == Danger("sols argileux", level, here)


def test_a_level_is_a_word_or_two():
    found = asked(Risk.FLOOD, inondation=status(f"Risque Existant - {'très ' * 40}fort"))
    assert found.here
    assert len(found.level) < 60


def test_a_town_where_clay_is_low_everywhere():
    low = status("Risque non Connu", "Risque Existant - faible")
    found = asked(Risk.CLAY, retraitGonflementArgile=low)
    assert found == Danger("sols argileux", "risque faible dans la commune", False)


@pytest.mark.parametrize(
    ("at_address", "level", "here"),
    [
        ("Risque Concerne", "au moins un site recensé aux alentours", None),
        ("Risque non Concerne", "", False),
        ("Risque Inconnu", "dans la commune", None),
    ],
)
def test_a_site_around_does_not_make_the_ground_of_the_home_polluted(at_address, level, here):
    found = asked(Risk.POLLUTION, pollutionSols=status(at_address, "Risque Concerne"))
    assert found == Danger("pollution des sols", level, here)


def test_what_the_report_leaves_out_is_unknown():
    found = said(report(pollutionSols=None, inondation=None, risqueCotier=None))
    assert found.asked.keys() == {Risk.CLAY}


def test_the_other_risks_that_are_there():
    found = said(
        report(
            seisme=status("Risque Existant - important"),
            radon=status("Risque Existant - faible"),
            remonteeNappe=status("Risque Existant"),
            mouvementTerrain=status("Risque Inconnu"),
            icpe=status("Risque non Concerne", "Risque Concerne"),
            nucleaire=status("Risque Concerne", "Risque Concerne"),
        )
    )
    assert found.others == (
        Danger("séisme", "risque important", True),
        Danger("remontée de nappe", "risque connu ici", True),
        Danger("installation nucléaire", "à proximité", True),
    )


def test_a_whole_town_says_little_of_one_home():
    """Whatever the report gives for the address: it has none. But an earthquake and radon are
    mapped town by town."""
    found = said(
        report(
            inondation=status("Risque Existant", "Risque Existant"),
            retraitGonflementArgile=status(None, "Risque Existant - important"),
            pollutionSols=status(None, "Risque Concerne"),
            seisme=status(None, "Risque Existant - modéré"),
            nucleaire=status(None, "Risque Concerne"),
        ),
        NANTES,
    )
    assert found.whole_town
    assert found.asked == {
        Risk.FLOOD: Danger("inondation", "dans la commune", None),
        Risk.CLAY: Danger("sols argileux", "risque important dans la commune", None),
        Risk.POLLUTION: Danger("pollution des sols", "dans la commune", None),
    }
    assert found.others == (Danger("séisme", "risque modéré", True),)


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        12,
        "http://www.georisques.gouv.fr/rapport",
        "https://www.georisques.gouv.fr.voleur.example/rapport",
        "https://voleur.example/https://www.georisques.gouv.fr/",
        "https://www.georisques.gouv.fr@voleur.example/rapport",
        "https://[",
        "javascript:alert(1)",
    ],
)
def test_the_page_for_a_person_is_only_that_of_the_service(url):
    assert said(report() | {"url": url}).page is None


def _without(group: str) -> dict:
    return {name: value for name, value in report().items() if name != group}


def _odd(**changes) -> dict:
    answer = deepcopy(report())
    answer["risquesNaturels"]["retraitGonflementArgile"] |= changes
    return answer


@pytest.mark.parametrize(
    "answer",
    [
        {},
        [],
        None,
        _without("risquesNaturels"),
        _without("risquesTechnologiques"),
        report() | {"risquesNaturels": []},
        {"risquesNaturels": {}, "risquesTechnologiques": {}},
        {"risquesNaturels": {"radon": ABSENT}, "risquesTechnologiques": {}},
        _odd(present="oui"),
        _odd(present=None),
        _odd(libelleStatutAdresse=3),
        _odd(libelleStatutCommune=["Risque Existant"]),
        report() | {"risquesNaturels": {"inondation": None}},
    ],
)
def test_an_answer_of_another_shape_is_a_changed_service(answer):
    with pytest.raises(SiteChangedError, match="mettez Scout à jour"):
        said(answer)


@pytest.mark.parametrize(
    "answer", ["<!doctype html><title>Maintenance</title>", "", PageGoneError("Ailleurs.")]
)
def test_a_page_for_people_in_its_place_is_a_closed_service(answer):
    """That is what it answers while it is being repaired."""
    with pytest.raises(ServiceClosedError, match="fermé pour le moment"):
        said(answer)


def test_its_first_site_bears_the_name_of_the_service():
    """That is where the user turns it off."""
    assert RiskReports.service is Service.RISKS
    assert RiskReports.sites[0].key == Service.RISKS
    assert not RiskReports.sites[0].kinds
