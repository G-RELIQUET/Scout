"""The free wishes among the judgments, and the score."""

import pytest

from scout.core.criteria import Level
from scout.core.listing import Origin
from scout.core.verdict import Finding, Judgment, Opinion, Outcome, Verdict, decide, wish_key
from scout.search.scoring import Silence, score_of, scored

MET, NOT_MET, UNKNOWN = Finding.MET, Finding.NOT_MET, Finding.UNKNOWN
QUIET, BRIGHT = "au calme", "très lumineux"


def judged(*findings: Finding, level: Level = Level.WISHED) -> tuple[Judgment, ...]:
    return tuple(
        Judgment(f"criterion_{place}", level, finding, "Raison inventée")
        for place, finding in enumerate(findings)
    )


def verdict(*findings: Finding, level: Level = Level.WISHED) -> Verdict:
    judgments = judged(*findings, level=level)
    return Verdict(decide(judgments), judgments)


@pytest.mark.parametrize(
    ("findings", "score"),
    [
        ([], 100),
        ([MET], 100),
        ([UNKNOWN], 50),
        ([NOT_MET], 0),
        ([MET, NOT_MET, UNKNOWN], 50),
        ([MET, MET, UNKNOWN], 83.3),
    ],
)
def test_the_score_is_the_share_of_what_is_met(findings, score):
    assert score_of(judged(*findings)) == score


def test_a_required_criterion_to_check_weighs_as_much_as_a_wished_one():
    met = judged(MET)
    assert score_of(met + judged(UNKNOWN, level=Level.REQUIRED)) == 75
    assert score_of(met + judged(UNKNOWN)) == 75


def test_a_discarded_home_has_no_score():
    discarded = verdict(MET, NOT_MET, level=Level.REQUIRED)
    assert discarded.outcome is Outcome.DISCARDED
    assert scored(discarded, [QUIET], {}).score is None


def test_an_address_alone_has_no_score():
    """Most of what is asked is not in it: the score would only tell the user to look elsewhere."""
    said = scored(verdict(MET, UNKNOWN), [QUIET], {}, page_read=False)
    assert (said.outcome, said.score, len(said.judgments)) == (Outcome.KEPT, None, 3)


def test_each_wish_has_its_judgment_after_the_criteria():
    opinions = {
        QUIET: Opinion(QUIET, MET, "impasse tranquille"),
        "sans vis-à-vis": Opinion("sans vis-à-vis", NOT_MET, "donne sur l'immeuble voisin"),
        BRIGHT: Opinion(BRIGHT, UNKNOWN),
        "près d'un parc": Opinion("près d'un parc", MET, "à deux pas du parc"),  # another search
    }
    wishes = [BRIGHT, "sans vis-à-vis", QUIET, "cheminée"]
    said = scored(verdict(MET), wishes, opinions)
    assert said.judgments[0] == judged(MET)[0]
    assert [
        (one.key, one.finding, one.reason, one.origin, one.quote) for one in said.judgments[1:]
    ] == [
        (wish_key(BRIGHT), UNKNOWN, f"« {BRIGHT} » : rien trouvé dans l'annonce", None, None),
        (
            wish_key("sans vis-à-vis"),
            NOT_MET,
            "« sans vis-à-vis » : non, d'après l'annonce",
            Origin.TEXT,
            "donne sur l'immeuble voisin",
        ),
        (
            wish_key(QUIET),
            MET,
            f"« {QUIET} » : oui, d'après l'annonce",
            Origin.TEXT,
            "impasse tranquille",
        ),
        (
            wish_key("cheminée"),
            UNKNOWN,
            "« cheminée » : Claude ne s'est pas encore prononcé",
            None,
            None,
        ),
    ]
    assert said.score == 60  # one criterion and one wish met, two unknown, one not met


@pytest.mark.parametrize("silence", Silence)
def test_the_page_says_why_claude_has_no_opinion(silence):
    opinions = {QUIET: Opinion(QUIET, MET, "impasse tranquille")}
    *_, quiet, bright = scored(verdict(MET), [QUIET, BRIGHT], opinions, silence).judgments
    assert quiet.reason == f"« {QUIET} » : oui, d'après l'annonce"
    assert bright.reason == silence.format(BRIGHT)
    assert bright.reason.startswith(f"« {BRIGHT} » : ")


def test_a_discarded_home_is_not_waiting_for_claude():
    discarded = scored(verdict(NOT_MET, level=Level.REQUIRED), [QUIET], {})
    assert discarded.judgments[-1].reason == (
        f"« {QUIET} » : pas examiné, car vos critères écartent ce bien"
    )


def test_a_wish_never_discards_nor_asks_for_a_check():
    against = {QUIET: Opinion(QUIET, NOT_MET, "au bord de la rocade")}
    said = scored(verdict(MET, level=Level.REQUIRED), [QUIET, BRIGHT], against)
    assert said.outcome is Outcome.KEPT
    assert decide(said.judgments) is Outcome.KEPT
    assert not any(one.strict for one in said.judgments)


def test_a_search_without_a_wish_only_gets_a_score():
    bare = verdict(MET, UNKNOWN)
    assert scored(bare, [], {}) == Verdict(bare.outcome, bare.judgments, 75.0)
