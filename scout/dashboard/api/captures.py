"""What the user sends: the page on their screen, by the extension, or a text pasted by hand.

Nothing is read here. It waits for the loop, which says what came of it.
"""

import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Request

from scout.core.addresses import page_address
from scout.core.capture import Browser, Capture
from scout.core.listing import Channel
from scout.core.portals import portal_of, why_not
from scout.core.state import LoopStatus
from scout.dashboard.api.tools import Id, Tools, Unable, Using
from scout.dashboard.schemas import (
    Accepted,
    BrowserPaired,
    BrowserReceived,
    BrowserSent,
    CaptureSent,
    PageReceived,
    ProofReceived,
    ProofSent,
    TextReceived,
)

router = APIRouter()

SHOWN = 50  # a refusal is only told there
SHORTEST, LONGEST = 40, 20_000  # letters of a pasted text. Claude is given no more of it

_NOT_AN_ADDRESS = (
    "Cette adresse n'est pas complète. Copiez-la dans la barre d'adresse de votre navigateur, ou"
    " laissez ce champ vide."
)
_WHERE_TO_LOOK = "Dans votre tableau de bord, « Ajouter une annonce » dira ce qu'elle devient."
_NOT_A_SITE = "Scout ne lit que les pages d'un site public. Ouvrez l'annonce d'un bien à vendre."
_TOO_SHORT = "Collez toute l'annonce : son prix, sa surface, sa ville et sa description."
_TOO_LONG = "Ce texte est trop long pour une seule annonce. Ne collez que celle qui vous intéresse."


@router.get("/captures")
def captures(tools: Using) -> list[CaptureSent]:
    """The last ones, the latest ahead."""
    return [_sent(tools, capture) for capture in tools.store.captures.latest(SHOWN)]


@router.post("/captures", status_code=202)
def paste(tools: Using, pasted: TextReceived) -> Accepted:
    """422 when it can't be a listing, 409 when the conditions of its site forbid to copy it."""
    address = _address(pasted.url, _NOT_AN_ADDRESS) if pasted.url else None
    if not SHORTEST <= len(pasted.text) <= LONGEST:
        raise Unable(422, _TOO_SHORT if len(pasted.text) < SHORTEST else _TOO_LONG)
    return _keep(tools, Channel.PASTE, pasted.text, address)


@router.post("/pages", status_code=202)
def page(tools: Using, request: Request, seen: PageReceived) -> Accepted:
    """From the extension of a browser, which ``Gate`` has recognised. Same refusals."""
    browser: int = request.state.browser
    kept = _keep(tools, Channel.EXTENSION, seen.html, _address(seen.url, _NOT_A_SITE), seen.title)
    tools.store.browsers.has_sent(browser, tools.clock.now())
    # The window of the extension closes on these words, and will say no more of it.
    return Accepted(id=kept.id, message=f"{kept.message} {_WHERE_TO_LOOK}")


@router.post("/proofs")
def proofs(tools: Using, request: Request, wanted: ProofReceived) -> ProofSent:
    """Asked by an extension, without its token. ``Gate`` has checked where « Host » leads."""
    asked = f"{request.headers['host']} {wanted.asked}"
    return ProofSent(proofs=tools.store.browsers.proofs(asked))


@router.get("/browsers")
def browsers(tools: Using) -> list[BrowserSent]:
    """Those whose extension may send pages."""
    return [_browser(one) for one in tools.store.browsers.all()]


@router.post("/browsers", status_code=201)
def pair(tools: Using, wanted: BrowserReceived) -> BrowserPaired:
    """Asked by a page of Scout, for the extension that the user has just clicked there."""
    if tools.demo is not None:
        raise Unable(
            409,
            "Ceci est une démonstration, qui s'efface à la fin. Reliez votre navigateur depuis"
            " votre vrai tableau de bord : tapez « scout dashboard » dans un terminal.",
        )
    token, now = secrets.token_urlsafe(32), tools.clock.now()
    paired = tools.store.browsers.pair(wanted.name, wanted.extension, token, now)
    return BrowserPaired(token=token, **_browser(paired).model_dump())


@router.delete("/browsers/{browser_id}", status_code=204)
def unpair(tools: Using, browser_id: Id) -> None:
    """Its extension can send nothing more, from this moment. Unknown: nothing to do."""
    tools.store.browsers.unpair(browser_id)


def _address(text: str, problem: str) -> str:
    address = page_address(text)
    if address is None:
        raise Unable(422, problem)
    return address


def _keep(
    tools: Tools, channel: Channel, content: str, address: str | None, title: str = ""
) -> Accepted:
    if address:
        host = urlsplit(address).hostname or ""
        if refusal := why_not(host, tools.store.agencies.closed()):
            raise Unable(409, refusal)
    now = tools.clock.now()
    capture = tools.store.captures.add(channel, content, now, url=address, title=title)
    return Accepted(id=capture, message=f"Annonce reçue. {_when_read(tools)}")


def _when_read(tools: Tools) -> str:
    loop = tools.loop()
    if not loop.runs:
        return "Scout est arrêté : il la lira quand vous le relancerez."
    if loop.is_silent:
        return "Mais Scout ne donne plus de nouvelles : la page « État » vous dira quoi faire."
    if loop.status is LoopStatus.PAUSED:
        return "Scout est en pause : il la lira quand il reprendra."
    if loop.news and loop.news.brain_problem:
        return (
            "Scout la lit : une minute environ. S'il n'y arrive pas seul, elle attendra Claude."
            f" {loop.news.brain_problem}"
        )
    return "Scout la lit : une minute environ."


def _sent(tools: Tools, capture: Capture) -> CaptureSent:
    came = tools.store.listings.get(capture.listing_id) if capture.listing_id else None
    return CaptureSent(
        id=capture.id,
        channel=capture.channel,
        site=_site(capture.url),
        url=capture.url,
        title=(came.title if came else None) or capture.title,
        sent_at=capture.sent_at,
        status=capture.status,
        for_claude=capture.for_claude,
        estate_id=came.property_id if came else None,
        problem=capture.problem,
    )


def _site(address: str | None) -> str | None:
    if address is None:
        return None
    host = urlsplit(address).hostname or ""
    portal = portal_of(host)
    return portal.label if portal else host.removeprefix("www.")


def _browser(browser: Browser) -> BrowserSent:
    return BrowserSent.model_validate(browser, from_attributes=True)
