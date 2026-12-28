"""What the user decides about a property."""

from fastapi import APIRouter, Depends

from scout.core.decision import CHOICE_LABELS, REFUSAL_LABELS, Choice, Decision, Refusal
from scout.dashboard.api.tools import Id, Unable, Using, in_turn
from scout.dashboard.schemas import DecisionReceived, DecisionSaved, DecisionSent

router = APIRouter(dependencies=[Depends(in_turn)])


@router.put("/estates/{estate_id}/decision")
def decide(tools: Using, estate_id: Id, wanted: DecisionReceived) -> DecisionSaved:
    """Replaces the one before, whose note stays unless a new one comes.

    ``decided_at`` moves with the choice: writing a note does not reorder the list. And when a
    home is found too dear, even once more: from then on it has to cost less than on that day.
    A reason only goes with ``discarded``, else 422. 404 when there is no such property. 409
    when it was put with another one, that the user has sorted: that choice stays.
    """
    if wanted.reason and wanted.choice is not Choice.DISCARDED:
        raise Unable(
            422, "Un motif ne va qu'avec un bien écarté. Écartez ce bien, ou ôtez le motif."
        )
    before = tools.store.decisions.get(estate_id)
    note, decided_at = wanted.note, tools.clock.now()
    if before and note is None:
        note = before.note
    is_too_dear = wanted.reason is Refusal.PRICE and (
        wanted.note is None or before is None or before.reason is not Refusal.PRICE
    )
    if before and before.choice is wanted.choice and not is_too_dear:
        decided_at = before.decided_at
    decision = Decision(
        choice=wanted.choice, reason=wanted.reason, note=note or "", decided_at=decided_at
    )
    home = tools.store.decisions.save(estate_id, decision)
    if home is None:
        raise Unable(404, "Ce bien n'existe plus. Revenez à la liste pour en choisir un autre.")
    return DecisionSaved(id=home, **describe(decision).model_dump())


@router.delete("/estates/{estate_id}/decision", status_code=204)
def undo(tools: Using, estate_id: Id) -> None:
    """Back among those to sort. Nothing to undo is a success. 409 as for ``decide``."""
    tools.store.decisions.delete(estate_id)


def describe(decision: Decision) -> DecisionSent:
    return DecisionSent(
        choice=decision.choice,
        label=CHOICE_LABELS[decision.choice],
        reason=decision.reason,
        reason_label=REFUSAL_LABELS.get(decision.reason),
        note=decision.note,
        decided_at=decision.decided_at,
    )
