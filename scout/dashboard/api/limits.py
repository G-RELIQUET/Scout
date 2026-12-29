"""How far Scout may go into the Claude plan of the user: over five hours, and over the week."""

from fastapi import APIRouter

from scout.core.settings import ClaudeSettings
from scout.core.state import ControlKind, LoopSnapshot, LoopStatus, PauseReason, Window
from scout.dashboard.api.status import settings_in_use
from scout.dashboard.api.tools import LoopSeen, Using
from scout.dashboard.schemas import LimitsReceived, LimitsSent

router = APIRouter()


@router.put("/limits")
def change(tools: Using, wanted: LimitsReceived) -> LimitsSent:
    """The loop hears of it within ten seconds, and reads the gauge again: one that is paused
    may resume, and one that works may have to stop."""
    tools.store.limits.choose(**wanted.model_dump())
    loop = tools.loop()
    limits = tools.store.limits.applied(settings_in_use(tools, loop.last).claude)
    if tools.loop_is_running():
        tools.store.controls.ask(ControlKind.LIMITS_CHANGED, tools.clock.now())
    return LimitsSent(
        five_hour_max_percent=limits.five_hour_max_percent,
        weekly_max_percent=limits.weekly_max_percent,
        told=" ".join(filter(None, ["C'est enregistré.", _what_follows(loop, limits)])),
    )


def _what_follows(loop: LoopSeen, limits: ClaudeSettings) -> str | None:
    news = loop.news
    if not loop.runs:
        return "Scout en tiendra compte quand vous le relancerez."
    if news is None or news.pause_reason is PauseReason.USER:
        return None
    is_over = _is_over(news, limits, loop)
    if news.status is LoopStatus.PAUSED:
        if is_over:
            return "Votre consommation est encore au-dessus : Scout reste en pause."
        return "Scout relit votre consommation, puis reprend s'il le peut."
    return "Votre consommation est déjà au-dessus : Scout se met en pause." if is_over else None


def _is_over(news: LoopSnapshot, limits: ClaudeSettings, loop: LoopSeen) -> bool:
    def reached(window: Window, percent: int) -> bool:
        is_past = window.resets_at is not None and window.resets_at <= loop.now
        return window.percent >= percent and not is_past

    return news.gauge is not None and (
        reached(news.gauge.five_hour, limits.five_hour_max_percent)
        or reached(news.gauge.weekly, limits.weekly_max_percent)
    )
