"""How far Scout may go into the plan: chosen on the page, saved, told to the loop, explained."""

from datetime import timedelta

import pytest

from scout.core.state import (
    ControlKind,
    Gauge,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    Window,
)
from tests.fakes import START

HOUR = timedelta(hours=1)
SAVED = "C'est enregistré."
STAYS = f"{SAVED} Votre consommation est encore au-dessus : Scout reste en pause."
STOPS = f"{SAVED} Votre consommation est déjà au-dessus : Scout se met en pause."
RESUMES = f"{SAVED} Scout relit votre consommation, puis reprend s'il le peut."
PAUSED = {"status": LoopStatus.PAUSED, "pause_reason": PauseReason.FIVE_HOUR_LIMIT}


@pytest.fixture
def loop(store, outside):
    def said(five_hours: int, week: int, *, runs: bool = True, resets_at=START + HOUR, **news):
        outside.loop_runs = runs
        gauge = Gauge(Window(five_hours, resets_at), Window(week, START + 48 * HOUR), START)
        basis = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
        store.loop.save(LoopSnapshot(**basis | {"gauge": gauge} | news))

    return said


def asked(store) -> list[ControlKind]:
    return [control.kind for control in store.controls.waiting()]


def test_each_limit_is_set_by_itself(client, store, loop):
    """The other one stays the one of ``scout.yaml``."""
    loop(10, 10)
    answer = client.put("/api/limits", json={"five_hour_max_percent": 90})
    assert answer.status_code == 200
    assert answer.json() == {"five_hour_max_percent": 90, "weekly_max_percent": 60, "told": SAVED}
    assert asked(store) == [ControlKind.LIMITS_CHANGED]
    client.put("/api/limits", json={"weekly_max_percent": 25})
    shown = client.get("/api/status").json()
    assert (shown["five_hour_max_percent"], shown["weekly_max_percent"]) == (90, 25)


@pytest.mark.parametrize(
    "body",
    [
        {"five_hour_max_percent": 9},
        {"weekly_max_percent": 96},
        {"weekly_max_percent": 100},
        {"weekly_max_percent": "beaucoup"},
        {"monthly_max_percent": 50},
    ],
)
def test_what_is_out_of_bounds_changes_nothing(client, store, loop, body):
    loop(10, 10)
    assert client.put("/api/limits", json=body).status_code == 422
    assert (store.limits.chosen(), asked(store)) == ({}, [])


@pytest.mark.parametrize(
    ("used", "news", "wanted", "told"),
    [
        ((50, 10), {}, {"five_hour_max_percent": 50}, STOPS),
        ((10, 30), {}, {"weekly_max_percent": 20}, STOPS),
        ((50, 10), {}, {"five_hour_max_percent": 55}, SAVED),
        ((72, 10), PAUSED, {"five_hour_max_percent": 90}, RESUMES),
        ((72, 10), PAUSED, {"five_hour_max_percent": 50}, STAYS),
        ((72, 65), PAUSED, {"five_hour_max_percent": 90}, STAYS),  # the week holds it back
        ((72, 10), PAUSED | {"pause_reason": PauseReason.USER}, {"weekly_max_percent": 90}, SAVED),
    ],
)
def test_it_says_what_scout_will_do(client, loop, used, news, wanted, told):
    loop(*used, **news)
    assert client.put("/api/limits", json=wanted).json()["told"] == told


def test_a_figure_that_was_reset_since_is_not_held_against_the_user(client, loop):
    loop(50, 10, resets_at=START - HOUR)
    assert client.put("/api/limits", json={"five_hour_max_percent": 30}).json()["told"] == SAVED


def test_a_scout_that_is_stopped_is_asked_nothing(client, store, loop):
    loop(90, 10, runs=False)
    told = client.put("/api/limits", json={"five_hour_max_percent": 85}).json()["told"]
    assert told == f"{SAVED} Scout en tiendra compte quand vous le relancerez."
    assert (store.limits.chosen(), asked(store)) == ({"five_hour_max_percent": 85}, [])
