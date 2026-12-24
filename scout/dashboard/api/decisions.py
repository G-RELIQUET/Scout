"""What the user decides about a property."""

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends

from scout.core.decision import CHOICE_LABELS, REFUSAL_LABELS, Choice, Decision
from scout.dashboard.api.tools import Id, Unable, Using
from scout.dashboard.schemas import DecisionReceived, DecisionSent


async def _in_turn(tools: Using) -> AsyncIterator[None]:
    """In the order they come. Side by side, waiting for the loop to stop writing, the last
    wish could be written first, and the one before would win.
    """
    async with tools.turn:
        yield


router = APIRouter(dependencies=[Depends(_in_turn)])


@router.put("/estates/{estate_id}/decision")
def decide(tools: Using, estate_id: Id, wanted: DecisionReceived) -> DecisionSent:
    """Replaces the one before, whose note stays unless a new one comes.

    ``decided_at`` moves only with the choice: writing a note does not reorder the list.
    A reason only goes with ``discarded``, else 422. 404 when there is no such property.
    """
    if wanted.reason and wanted.choice is not Choice.DISCARDED:
        raise Unable(
            422, "Un motif ne va qu'avec un bien écarté. Écartez ce bien, ou ôtez le motif."
        )
    before = tools.store.decisions.get(estate_id)
    note, decided_at = wanted.note, tools.clock.now()
    if before and note is None:
        note = before.note
    if before and before.choice is wanted.choice:
        decided_at = before.decided_at
    decision = Decision(
        choice=wanted.choice, reason=wanted.reason, note=note or "", decided_at=decided_at
    )
    if not tools.store.decisions.save(estate_id, decision):
        raise Unable(404, "Ce bien n'existe plus. Revenez à la liste pour en choisir un autre.")
    return describe(decision)


@router.delete("/estates/{estate_id}/decision", status_code=204)
def undo(tools: Using, estate_id: Id) -> None:
    """Back among those to sort. Nothing to undo is a success."""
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
