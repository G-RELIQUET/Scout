"""Tell the user, on the screen of their computer, that something is worth a look."""

from collections.abc import Callable, Sequence
from datetime import timedelta, tzinfo

from scout.core.clock import is_within
from scout.core.errors import NoticeError
from scout.core.state import RunReport
from scout.search.steps.kit import Kit, aside
from scout.store.notices import News

APART = timedelta(minutes=30)
"""Between two notices. What comes meanwhile is told together."""

MORNING, NIGHT = 8, 22  # by the clock of this computer: nothing is told before nor after

READ_FIRST = timedelta(hours=1)
"""A home waits that long for its page to be opened, then for Claude: either may discard it, and
the notice with it."""


class TellingPass:
    """A task of the loop. ``show`` puts words on the screen: ``scout.notify.show``."""

    def __init__(self, kit: Kit, show: Callable[[str], None], zone: tzinfo | None = None) -> None:
        self._kit = kit
        self._show = show
        self._zone = zone  # for the tests. None: the one of this computer

    def wanted(self) -> bool:
        store, now = self._kit.store, self._kit.clock.now()
        if not MORNING <= now.astimezone(self._zone).hour < NIGHT:
            return False
        return not is_within(store.notices.last(), APART, now) and bool(self._ready())

    def _ready(self) -> list[News]:
        """Each home waits for itself: the last one to come does not go with the others."""
        store, now = self._kit.store, self._kit.clock.now()
        news = store.notices.news()
        is_read = bool(news) and not store.waits_for_claude()
        return [
            one
            for one in news
            if (is_read and one.is_known) or not is_within(one.came_at, READ_FIRST, now)
        ]

    async def run(self) -> RunReport:
        news = await aside(self._ready)
        return await aside(self._tell, news) if news else RunReport()

    def _tell(self, news: list[News]) -> RunReport:
        """In one piece: once a notice is on the screen, it was told, even if Scout stops there."""
        store, now = self._kit.store, self._kit.clock.now()
        try:
            self._show(sentence(news))
        except NoticeError as error:
            store.notices.refused(now)
            return RunReport(errors=(str(error),))
        store.notices.told(news, now)
        return RunReport()


def sentence(news: Sequence[News]) -> str:
    """« 3 nouveaux biens à trier, 1 baisse de prix. » Anybody may read it over a shoulder."""
    drops = sum(one.is_drop for one in news)
    homes = len(news) - drops
    parts = []
    if homes:
        parts.append(f"{homes} nouveaux biens à trier" if homes > 1 else "1 nouveau bien à trier")
    if drops:
        parts.append(f"{drops} baisses de prix" if drops > 1 else "1 baisse de prix")
    return f"{', '.join(parts)}."
