"""Several listings shown as one home, and what the user says when Scout is wrong about them."""

from fastapi import APIRouter, Depends

from scout.core.home import lowered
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
    # At once, for the page of the drops may have asked. The loop does the same later.
    estate = tools.store.board.estate(home)
    if estate is not None:
        ids = tuple(one.id for one in estate.listings)
        tools.store.drops.note({ids: lowered(estate.listings)}, tools.clock.now())
    _judge_again(tools, home)
    return HomeSent(id=home)


@router.post("/estates/{estate_id}/others/{other_id}", status_code=204)
def tell_apart(tools: Using, estate_id: Id, other_id: Id) -> None:
    """They look alike, and they are two homes: Scout never asks again. ``put_back`` undoes it.

    404 when one of them is not there, or when they are together by now.
    """
    if not tools.store.homes.tell_apart(estate_id, other_id, tools.clock.now()):
        raise Unable(404, "Ces annonces ont changé depuis. Rechargez la page, puis réessayez.")


def _judge_again(tools: Tools, *homes: int) -> None:
    """Left for the loop, that does it within ten seconds. Until then, the verdicts stay."""
    tools.store.controls.ask(ControlKind.HOMES_CHANGED, tools.clock.now(), {"homes": homes})
