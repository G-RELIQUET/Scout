"""The only door to Claude for the rest of Scout."""

import asyncio
import logging
import threading
import time
from collections.abc import Mapping
from typing import Any, Protocol

from scout.brain.guard import Guard, Permission
from scout.brain.runtime import Claude, Reply, WastedCallError
from scout.core.clock import Clock
from scout.core.errors import BudgetReachedError, NotNowError, StoreError
from scout.core.state import BrainCall
from scout.store.brain_calls import BrainCalls

log = logging.getLogger(__name__)


class Asks(Protocol):
    """What a task needs of ``Brain``. A test and the demonstration have their own."""

    async def ask(
        self,
        task: str,
        prompt: str,
        *,
        system: str,
        schema: Mapping[str, Any],
        model: str,
        effort: str = "low",
        seconds: float = 120.0,
    ) -> Any: ...


class Brain:
    """Guard, then call, then record. No other module calls ``Claude.ask``."""

    def __init__(self, claude: Claude, guard: Guard, calls: BrainCalls, clock: Clock) -> None:
        self._claude = claude
        self._guard = guard
        self._calls = calls
        self._clock = clock

    async def ask(
        self,
        task: str,
        prompt: str,
        *,
        system: str,
        schema: Mapping[str, Any],
        model: str,
        effort: str = "low",
        seconds: float = 120.0,
    ) -> Any:
        """Claude's answer, in the format of ``schema``: see ``Claude.ask``.

        The gauge is read first. ``BudgetReachedError`` when the guard says
        ``STOP``, ``NotNowError`` with its problem when it says ``NO_CLAUDE``: in
        both cases nothing is sent. A call that reached Claude is recorded with
        its tokens, failed or cut short too, and never with its text.
        """
        ruling = await self._guard.check()
        if ruling.permission is Permission.STOP:
            raise BudgetReachedError(
                "Votre consommation Claude a atteint la limite fixée pour Scout, qui vous laisse"
                " le reste. Il reprendra tout seul après la remise à zéro."
            )
        if ruling.permission is not Permission.GO:
            raise NotNowError(ruling.problem)
        start = time.monotonic()
        try:
            reply = await self._claude.ask(
                prompt,
                system=system,
                schema=schema,
                model=model,
                effort=effort,
                seconds=seconds,
            )
        except WastedCallError as error:
            self._record(task, error.reply, succeeded=False)
            raise
        except asyncio.CancelledError:  # a pause or a stop: Claude had started all the same
            unfinished = Reply(None, model, None, None, round((time.monotonic() - start) * 1000))
            self._record(task, unfinished, succeeded=False)
            raise
        self._record(task, reply, succeeded=True)
        return reply.data

    def _record(self, task: str, reply: Reply, *, succeeded: bool) -> None:
        """Left out of the usage page when the store fails: the answer is worth more."""
        call = BrainCall(
            task=task,
            model=reply.model,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
            duration_ms=reply.duration_ms,
            succeeded=succeeded,
        )
        try:
            self._calls.record(call, self._clock.now())
        except StoreError:
            log.exception("a call to Claude could not be recorded")


class OnItsOwnLoop:
    """A brain for who runs on a loop that can't start a program: on Windows, the dashboard."""

    def __init__(self, brain: Asks) -> None:
        self._brain = brain
        self._asking: set[asyncio.Task[Any]] = set()
        ready = threading.Event()

        async def until_closed() -> None:
            self._loop, self._closed = asyncio.get_running_loop(), asyncio.Event()
            ready.set()
            await self._closed.wait()
            for one in self._asking:
                if not one.cancelling():  # a second time would cut short the end of its program
                    one.cancel()
            await asyncio.gather(*self._asking, return_exceptions=True)

        self._thread = threading.Thread(target=lambda: asyncio.run(until_closed()), daemon=True)
        self._thread.start()
        ready.wait()

    async def ask(self, *question: Any, **options: Any) -> Any:
        """See ``Brain.ask``. Who gives up here gives up there."""

        async def asking() -> Any:
            task = asyncio.current_task()
            self._asking.add(task)
            try:
                return await self._brain.ask(*question, **options)
            finally:
                self._asking.discard(task)

        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(asking(), self._loop))

    def close(self) -> None:
        """A question under way is given up, and the program it started is stopped."""
        self._loop.call_soon_threadsafe(self._closed.set)
        self._thread.join(8)
