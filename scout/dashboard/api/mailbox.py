"""The mailbox kept for the alerts of the big sites. Only the loop ever opens it."""

import re
from collections.abc import Iterator, Sequence
from datetime import timedelta

from fastapi import APIRouter, Depends

from scout.core.errors import VaultError
from scout.core.mailbox import NOBODY, AlertSeen, MailboxState, mailbox_of
from scout.core.portals import ALERTING, PORTALS
from scout.core.state import ControlKind, TaskName
from scout.dashboard.api.tools import Tools, Unable, Using, in_turn
from scout.dashboard.schemas import AlertsSent, MailboxReceived, MailboxSaved, MailboxSent

router = APIRouter(dependencies=[Depends(in_turn)])

SINCE = timedelta(days=30)

_IN_FOURS = re.compile(r"[a-z]{4}(?:\s[a-z]{4}){3}", re.IGNORECASE)
"""How Google and Yahoo show a password made for a program. Its spaces are not part of it."""


@router.get("/mailbox")
def mailbox(tools: Using) -> MailboxSent | None:
    """``null`` when none is connected."""
    state = tools.store.mailbox.state()
    return None if state is None else _sent(tools, state)


@router.put("/mailbox")
def connect(tools: Using, wanted: MailboxReceived) -> MailboxSaved:
    """In place of the one before, if any. 400 when it can't be used: ``mailbox_of`` says why, and
    ``problems`` in which field. In none of them: the keychain does not take the password.

    The password goes to the keychain of the computer, and nowhere else. The loop, when it runs,
    is asked to try it at once: a keychain that won't forget the one before changes nothing to
    that, and is only told.
    """
    if tools.demo is not None:
        raise Unable(
            409,
            "Ceci est une démonstration : Scout n'y lit aucune boîte. Branchez la vôtre depuis"
            " votre vrai tableau de bord : tapez « scout dashboard » dans un terminal.",
        )
    store, now = tools.store, tools.clock.now()
    chosen, before = mailbox_of(wanted.address, wanted.server), store.mailbox.state()
    tools.vault.put(chosen.address, _without_its_spaces(wanted.password.get_secret_value()))
    store.mailbox.connect(chosen, now)
    runs = tools.loop_is_running()
    asked = store.controls.ask(ControlKind.TEST_MAILBOX, now) if runs else None
    is_another = before is not None and before.mailbox.address != chosen.address
    warning = _forget(tools, before, "l'ancienne boîte") if is_another else None
    sent = _sent(tools, store.mailbox.state())
    return MailboxSaved(mailbox=sent, control_id=asked, warning=warning)


@router.delete("/mailbox", status_code=204)
def disconnect(tools: Using) -> None:
    """What its alerts have brought stays. 400 when its password could not be forgotten."""
    before = tools.store.mailbox.state()
    if before is not None:
        tools.store.mailbox.disconnect()
        if (left := _forget(tools, before, "cette boîte")) is not None:
            raise VaultError(left)


def _forget(tools: Tools, state: MailboxState, called: str) -> str | None:
    """The password of a mailbox that Scout reads no more. French: why it is still there. Never
    with its address: what is said here is logged."""
    try:
        tools.vault.forget(state.mailbox.address)
    except VaultError as error:
        return (
            f"Scout ne lit plus {called}, mais n'a pas pu effacer son mot de passe du trousseau de"
            f" l'ordinateur. {error}"
        )
    return None


def _without_its_spaces(password: str) -> str:
    bare = password.strip()  # a copy often takes the blank around it too
    return re.sub(r"\s", "", bare) if _IN_FOURS.fullmatch(bare) else password


def _sent(tools: Tools, state: MailboxState) -> MailboxSent:
    seen = tools.store.mailbox.alerts(tools.clock.now() - SINCE)
    news = tools.loop().news
    return MailboxSent(
        address=state.mailbox.address,
        server=state.mailbox.server,
        status=state.status,
        problem=state.problem,
        connected_at=state.connected_at,
        read_at=state.read_at,
        reading=news is not None and TaskName.MAILBOX in news.working_on,
        alerts=list(_by_site(seen)),
        lost=sum(one.portal == NOBODY for one in seen),
    )


def _by_site(seen: Sequence[AlertSeen]) -> Iterator[AlertsSent]:
    for portal in PORTALS:
        alerts = [one for one in seen if one.portal == portal.key]
        if alerts or portal in ALERTING:
            yield AlertsSent(
                key=portal.key,
                label=portal.label,
                home=f"https://www.{portal.host}/",
                received=len(alerts),
                last_at=max((one.sent_at for one in alerts), default=None),
                found=sum(one.found for one in alerts),
                unread=sum(one.unread for one in alerts),
                waiting=sum(one.waiting for one in alerts),
                empty=sum(not (one.found or one.unread or one.waiting) for one in alerts),
            )
