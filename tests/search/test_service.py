"""The rest of ``service`` is tried with the real program, in ``tests/test_foundation.py``."""

import asyncio

from scout.search import service


def test_a_failure_nobody_waits_for_goes_to_the_log_of_scout(caplog):
    async def work() -> None:
        asyncio.get_running_loop().call_soon(lambda: 1 / 0)
        await asyncio.sleep(0)

    service._run(work())
    (record,) = caplog.records
    assert record.name == "scout.search.service"
    assert record.exc_info[0] is ZeroDivisionError
