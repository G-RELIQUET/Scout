"""Several listings shown as one home, and what the user says when Scout is wrong about them."""

from fastapi import APIRouter, Depends

from scout.core.state import ControlKind
from scout.dashboard.api.tools import Id, Tools, Unable, Using, in_turn
from scout.dashboard.schemas import HomeSent

router = APIRouter(dependencies=[Depends(in_turn)])


@router.delete("/estates/{estate_id}/listings/{listing_id}")
def separate(tools: Using, estate_id: Id, listing_id: Id) -> HomeSent:
    """This listing is about another home: it gets a page of its own, to be sorted.

    What the user decided stays with the others. 404 when it is not shown there with another
    one, or no longer: the page is out of date.
    """
    home = tools.store.homes.separate(listing_id, estate_id, tools.clock.now())
    if home is None:
        raise Unable(
            404, "Cette annonce n'est plus avec ce bien. Rechargez la page, puis réessayez."
        )
    _judge_again(tools, estate_id, home)
    return HomeSent(id=home)


@router.put("/estates/{estate_id}/listings/{listing_id}")
def put_back(tools: Using, estate_id: Id, listing_id: Id) -> HomeSent:
    """``separate`` taken back. 409 when the user has sorted both since: one of their choices
    would be lost.
    """
    home = tools.store.homes.put_back(listing_id, estate_id, tools.clock.now())
    if home is None:
        raise Unable(
            409,
            "Vous avez trié ces deux biens depuis. Pour réunir leurs annonces, remettez d'abord"
            " l'un des deux à trier.",
        )
    _judge_again(tools, home)
    return HomeSent(id=home)


def _judge_again(tools: Tools, *homes: int) -> None:
    """Left for the loop, that does it within ten seconds. Until then, the verdicts stay."""
    tools.store.controls.ask(ControlKind.HOMES_CHANGED, tools.clock.now(), {"homes": homes})
