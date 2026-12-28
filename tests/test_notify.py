"""A notice on the screen. No test shows a real one: ``tests/conftest.py`` refuses it."""

import base64
import json
import sys

import pytest

from scout import notify
from scout.core.errors import NoticeError

TRAP = "« 2 biens » \"; $(whoami) `whoami` ' -- & do shell script\nfin"


def test_the_words_reach_the_program_as_they_are(monkeypatch, tmp_path):
    seen = tmp_path / "seen.json"
    code = (
        "import json, os, pathlib, sys;"
        " said = [sys.argv[2], os.environ['SCOUT_NOTICE']];"
        " pathlib.Path(sys.argv[1]).write_text(json.dumps(said))"
    )
    monkeypatch.setattr(
        notify, "_command", lambda words: [sys.executable, "-c", code, str(seen), words]
    )
    notify.show(TRAP)
    assert json.loads(seen.read_text()) == [TRAP, TRAP]


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_the_words_are_never_part_of_the_instructions(monkeypatch, platform):
    monkeypatch.setattr(notify.shutil, "which", lambda name: f"/usr/bin/{name}")
    command = notify._command(TRAP, platform)
    if platform == "win32":  # it reads them from its environment
        assert command == notify._command("autre chose", platform)
        assert "SCOUT_NOTICE" in base64.b64decode(command[-1]).decode("utf-16-le")
    else:
        assert command[-1] == TRAP
        assert not any("whoami" in word for word in command[:-1])
    if platform == "linux":  # what starts with a dash is no option
        assert command[-3] == "--"


def test_a_computer_without_the_program_says_which(monkeypatch):
    monkeypatch.setattr(notify.shutil, "which", lambda name: None)
    with pytest.raises(NoticeError, match="notify-send"):
        notify._command("Bonjour.", "linux")


@pytest.mark.parametrize(
    "command",
    [
        ["/nulle/part"],
        [sys.executable, "-c", "raise SystemExit(1)"],
        [sys.executable, "-c", "import time; time.sleep(60)"],
    ],
    ids=["absent", "refused", "stuck"],
)
def test_a_computer_that_refuses_is_heard(monkeypatch, command):
    monkeypatch.setattr(notify, "PATIENCE", 1)
    monkeypatch.setattr(notify, "_command", lambda words: command)
    with pytest.raises(NoticeError, match="n'a pas laissé Scout"):
        notify.show("Bonjour.")


def test_why_the_computer_refused_is_in_the_log(monkeypatch, caplog):
    code = "import sys; sys.exit('Not authorised. ' * 100)"
    monkeypatch.setattr(notify, "_command", lambda words: [sys.executable, "-c", code])
    with pytest.raises(NoticeError):
        notify.show("Bonjour.")
    (line,) = caplog.messages
    assert "CalledProcessError 1 Not authorised." in line
    assert len(line) < 600
    assert code not in line  # on Windows, the command alone fills a page


def test_no_test_shows_a_real_notice(monkeypatch):
    monkeypatch.setattr(notify, "_command", lambda words: ["/usr/bin/osascript", words])
    with pytest.raises(pytest.fail.Exception, match="real notice"):
        notify.show("Bonjour.")
