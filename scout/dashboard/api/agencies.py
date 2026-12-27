"""The local agencies near the searches: which sites Scout reads, and why not the others."""

from fastapi import APIRouter

from scout.dashboard.api.sources import sent
from scout.dashboard.api.tools import Using
from scout.dashboard.schemas import AgenciesSent, AgencySent, SourceReceived

router = APIRouter()


@router.get("/agencies")
def agencies(tools: Using) -> AgenciesSent:
    """The nearest first. Each one is turned on or off like any site: ``PUT /sources/{key}``."""
    store = tools.store.agencies
    found = store.all()
    sites = sent(tools, [one.state for one in found])
    return AgenciesSent(
        enabled=store.are_wanted(),
        agencies=[
            AgencySent(
                site=site,
                town=one.town,
                standing=one.look.standing,
                looked_at=one.looked_at,
                notice=one.look.notice,
                clause=one.look.clause,
            )
            for one, site in zip(found, sites, strict=True)
        ],
    )


@router.put("/agencies")
def change(tools: Using, wanted: SourceReceived) -> AgenciesSent:
    """All of them at once. What was found on their sites stays in the lists."""
    tools.store.agencies.want(wanted.enabled)
    return agencies(tools)
