import pytest

from scout.core.criteria import Level
from scout.core.verdict import (
    Finding,
    Judgment,
    Opinion,
    Outcome,
    decide,
    shortcomings,
    wish_key,
    wish_of,
)

MET, NOT_MET, UNKNOWN = Finding.MET, Finding.NOT_MET, Finding.UNKNOWN
REQUIRED, WISHED = Level.REQUIRED, Level.WISHED


def judgment(level: Level, finding: Finding, strict: bool = False) -> Judgment:
    return Judgment("garden", level, finding, "raison inventée", strict)


@pytest.mark.parametrize(
    ("judgments", "outcome"),
    [
        ([], Outcome.KEPT),
        ([judgment(REQUIRED, MET)], Outcome.KEPT),
        ([judgment(REQUIRED, NOT_MET)], Outcome.DISCARDED),
        ([judgment(REQUIRED, UNKNOWN)], Outcome.TO_CHECK),
        ([judgment(REQUIRED, UNKNOWN, strict=True)], Outcome.DISCARDED),
        ([judgment(WISHED, NOT_MET), judgment(WISHED, UNKNOWN, strict=True)], Outcome.KEPT),
        ([judgment(REQUIRED, UNKNOWN), judgment(REQUIRED, NOT_MET)], Outcome.DISCARDED),
        ([judgment(REQUIRED, MET), judgment(REQUIRED, UNKNOWN)], Outcome.TO_CHECK),
    ],
)
def test_only_what_is_required_can_discard(judgments, outcome):
    assert decide(judgments) is outcome


@pytest.mark.parametrize("wish", ["calme et lumineux", "wish:", "garden", ""])
def test_a_judgment_on_a_wish_carries_the_wish(wish):
    assert wish_of(wish_key(wish)) == wish


def test_a_criterion_is_not_a_wish():
    assert wish_of("garden") is None


def test_a_home_falls_short_of_what_is_wished_and_not_met():
    lift = Judgment("lift", WISHED, NOT_MET, "3e étage sans ascenseur")
    others = [
        Judgment("garden", REQUIRED, NOT_MET, "300 m² pour 400 m² demandés"),  # discards it
        Judgment("pool", WISHED, UNKNOWN, "Piscine non précisée"),
        Judgment("parking", WISHED, MET, "1 place"),
        Judgment(wish_key("calme"), WISHED, NOT_MET, "Non, d'après l'annonce"),
        Judgment("a criterion of another Scout", WISHED, NOT_MET, "Raison perdue"),
    ]
    assert shortcomings([*others, lift]) == {"lift": "3e étage sans ascenseur"}


def test_neither_the_place_nor_the_budget_says_why():
    failed = [
        Judgment(key, WISHED, NOT_MET, "350 000 €, 12 rue des Lilas")
        for key in ("radius", "travel_time", "price_per_m2", "condo_fees")
    ]
    assert set(shortcomings(failed).values()) == {""}
    assert len(shortcomings(failed)) == 4


@pytest.mark.parametrize("key", ["age", "price_drop"])
def test_what_changes_from_day_to_day_is_no_shortcoming(key):
    assert shortcomings([Judgment(key, WISHED, NOT_MET, "En ligne depuis 12 jours")]) == {}


@pytest.mark.parametrize("quote", [None, "", "  "])
def test_an_opinion_shows_the_words_that_prove_it(quote):
    for finding in (MET, NOT_MET):
        with pytest.raises(ValueError, match="calme"):
            Opinion("calme", finding, quote)
    assert Opinion("calme", UNKNOWN, quote).finding is UNKNOWN
