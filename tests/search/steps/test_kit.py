"""Work done beside the loop."""

import asyncio
import logging
import threading

import pytest

from scout.core.errors import StoreError
from scout.search.steps.kit import aside


def test_work_done_aside_gives_its_result_or_its_error():
    def work(number, *, to):
        return number / to

    assert asyncio.run(aside(work, 6, to=3)) == 2
    with pytest.raises(ZeroDivisionError):
        asyncio.run(aside(work, 6, to=0))


@pytest.mark.parametrize("failure", [None, StoreError("Le disque est plein.")])
def test_work_begun_goes_to_its_end_even_when_the_pass_is_cut(caplog, failure):
    begun, go_on, ended = threading.Event(), threading.Event(), threading.Event()

    def work():
        begun.set()
        go_on.wait(5)
        ended.set()
        if failure:
            raise failure

    async def cut_in_the_middle():
        going_on = asyncio.create_task(aside(work))
        await asyncio.to_thread(begun.wait, 5)
        going_on.cancel()
        await asyncio.sleep(0.01)
        assert not going_on.done()  # it waits: nothing is written behind the next pass
        go_on.set()
        with pytest.raises(asyncio.CancelledError):
            await going_on
        assert ended.is_set()

    asyncio.run(cut_in_the_middle())
    errors = [one.exc_info[1] for one in caplog.records if one.levelno == logging.ERROR]
    assert errors == ([failure] if failure else [])
