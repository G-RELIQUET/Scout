import pytest

from scout.core.criteria import Level
from scout.core.verdict import Finding, Judgment, Outcome, decide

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
