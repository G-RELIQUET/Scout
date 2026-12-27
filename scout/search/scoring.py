"""The free wishes among the judgments, and the score. Without Claude: only from what it said."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from enum import StrEnum

from scout.core.criteria import Level
from scout.core.listing import Origin
from scout.core.verdict import Finding, Judgment, Opinion, Outcome, Verdict, wish_key

_POINTS = {Finding.MET: 1.0, Finding.UNKNOWN: 0.5, Finding.NOT_MET: 0.0}
_REASONS = {
    Finding.MET: "« {} » : oui, d'après l'annonce",
    Finding.NOT_MET: "« {} » : non, d'après l'annonce",
    Finding.UNKNOWN: "« {} » : rien trouvé dans son texte",
}


class Silence(StrEnum):
    """Why Claude has said nothing of a wish. In French, around the wish."""

    NOT_YET = "« {} » : Claude ne s'est pas encore prononcé"
    IN_VAIN = "« {} » : Claude n'a pas réussi à se prononcer"
    NO_TEXT = "« {} » : cette annonce n'a pas de description"
    NO_PAGE = "« {} » : Scout n'a pas pu lire cette annonce"
    ONLY_AN_ALERT = "« {} » : une alerte n'en dit rien"
    NOT_BY_AI = "« {} » : à vous de voir, ce site ne veut pas que Claude lise ses textes"
    NO_NEED = "« {} » : pas examiné, car vos critères écartent ce bien"


def scored(
    verdict: Verdict,
    wishes: Sequence[str],
    opinions: Mapping[str, Opinion],
    silence: Silence = Silence.NOT_YET,
    *,
    page_read: bool = True,
) -> Verdict:
    """The same verdict with a judgment for each free wish, after the criteria, and its score.

    ``opinions`` are those that Claude has on this listing, by wish. ``silence`` tells why the
    others are missing. A wish never discards.

    No score for what is discarded, nor before its page is read: an address says too little of
    a home for it to come ahead of another, or behind.
    """
    if verdict.outcome is Outcome.DISCARDED:  # Claude is not asked about it any more
        silence = Silence.NO_NEED
    judgments = (*verdict.judgments, *(_on(one, opinions.get(one), silence) for one in wishes))
    has_one = page_read and verdict.outcome is not Outcome.DISCARDED
    return replace(verdict, judgments=judgments, score=score_of(judgments) if has_one else None)


def score_of(judgments: Iterable[Judgment]) -> float:
    """How much of what is asked a listing meets, from 0 to 100.

    Each criterion and each wish counts for one: whole when it is met, half when the listing
    doesn't say, nothing when it isn't met. A required one still to check weighs as much as
    a wished one: the list puts « à vérifier » apart already. Nothing asked: 100.
    """
    points = [_POINTS[judgment.finding] for judgment in judgments]
    return round(100 * sum(points) / len(points), 1) if points else 100.0


def _on(wish: str, opinion: Opinion | None, silence: Silence) -> Judgment:
    if opinion is None:
        reason = silence.format(wish)
        return Judgment(wish_key(wish), Level.WISHED, Finding.UNKNOWN, reason)
    return Judgment(
        key=wish_key(wish),
        level=Level.WISHED,
        finding=opinion.finding,
        reason=_REASONS[opinion.finding].format(wish),
        origin=Origin.TEXT if opinion.quote else None,
        quote=opinion.quote,
    )
