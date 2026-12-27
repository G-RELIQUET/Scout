import ssl
from collections.abc import Iterator
from pathlib import Path

import pytest

from scout.search.mail import imap
from tests.search.mail.server import HARMLESS, Server


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    """Whatever a test does with it, it is asked for no change, and nothing stays open."""
    with Server(tmp_path) as server:
        monkeypatch.setattr(
            imap, "_trust", lambda: ssl.create_default_context(cafile=server.certificate)
        )
        yield server
    assert [one for one in server.received if not HARMLESS.fullmatch(one)] == []
    assert server.left_open == 0
