"""Rules for every test: no network, no ``claude``, no keychain, nothing on the screen, never the
user's own data.

The first four are set once for the whole run, before any test is collected.
``pytest.fail`` is not an ``Exception``: no ``except Exception`` can hide it.
"""

import os
import re
import signal
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import pytest

_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_sendto = socket.socket.sendto
_getaddrinfo = socket.getaddrinfo
_gethostbyname = socket.gethostbyname
_start_process = subprocess.Popen.__init__

RUNNERS = {"sh", "bash", "zsh", "dash", "cmd", "powershell", "env", "nohup", "time", "xargs"}
"""Programs that start the one they are given."""

SHOWS = {"osascript", "notify-send", "powershell"}
"""What puts a notice of Scout on the screen: see scout/notify.py."""

STOPS = {
    signal.Signals[name]: signal.default_int_handler if name == "SIGINT" else signal.SIG_DFL
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")
    if hasattr(signal, name)
}
"""What ends a program, and what it does by default."""

IN_A_GROUP = re.compile(r"^ {4,}\| (\w[\w.]*: .+)", re.M)
"""The errors that another one holds together: its own message only counts them."""


def _stay_local(host: Any) -> None:
    name = host.decode() if isinstance(host, bytes) else host
    if name in (None, "", "localhost"):
        return
    try:
        if ip_address(str(name).partition("%")[0]).is_loopback:
            return
    except ValueError:
        pass
    pytest.fail(f"a test tried to reach {name}")


def _checked_connect(self: socket.socket, address: Any) -> None:
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _stay_local(address[0])
    _connect(self, address)


def _checked_connect_ex(self: socket.socket, address: Any) -> int:
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _stay_local(address[0])
    return _connect_ex(self, address)


def _checked_sendto(self: socket.socket, data: Any, *rest: Any) -> int:
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _stay_local(rest[-1][0])
    return _sendto(self, data, *rest)


def _checked_getaddrinfo(host: Any, *args: Any, **options: Any) -> Any:
    _stay_local(host)
    return _getaddrinfo(host, *args, **options)


def _checked_gethostbyname(host: Any) -> str:
    _stay_local(host)
    return _gethostbyname(host)


def _checked_process(self: subprocess.Popen, args: Any, *rest: Any, **options: Any) -> None:
    if isinstance(args, str | bytes | os.PathLike):
        line = os.fsdecode(args)
        program = line if options.get("shell") else line.split()[0]
    else:
        line = " ".join(os.fsdecode(word) for word in args)
        program = os.fsdecode(options.get("executable") or args[0])
    if options.get("shell") or Path(program).stem.lower() in RUNNERS:
        forbidden = re.search(r"\bclaude\b", line) is not None
    else:
        # A stand-in written by a test lives in the temporary folder.
        temporary = Path(tempfile.gettempdir()).resolve()
        forbidden = Path(program).stem.lower() == "claude" and not (
            Path(program).is_absolute() and Path(program).resolve().is_relative_to(temporary)
        )
    if forbidden:
        pytest.fail("a test tried to run the real claude command")
    if Path(program).stem.lower() in SHOWS and "SCOUT_NOTICE" in (options.get("env") or {}):
        pytest.fail("a test tried to show a real notice")
    _start_process(self, args, *rest, **options)


# Read by ``keyring`` when it is first used, in the programs that a test starts too: the real
# keychain would keep an invented password, or put a question on the screen.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.fail.Keyring"

socket.socket.connect = _checked_connect
socket.socket.connect_ex = _checked_connect_ex
socket.socket.sendto = _checked_sendto
socket.getaddrinfo = _checked_getaddrinfo
socket.gethostbyname = _checked_gethostbyname
subprocess.Popen.__init__ = _checked_process


def pytest_terminal_summary(terminalreporter: Any) -> None:
    """On GitHub, name the tests that failed among the « Annotations », at the top of the run.
    Its log says more, but further away."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    stats = terminalreporter.stats
    for report in (*stats.get("failed", []), *stats.get("error", [])):
        crash = getattr(report.longrepr, "reprcrash", None)
        reason = crash.message if crash else report.longreprtext
        reason = "\n".join([reason, *IN_A_GROUP.findall(report.longreprtext)])
        words = f"{report.nodeid}\n{reason[:1000]}".replace("%", "%25").replace("\r", "%0D")
        terminalreporter.write_line("::error::" + words.replace("\n", "%0A"))


@pytest.fixture(autouse=True)
def private_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Scout's folder for this test only, not created yet. ``claude`` can't be found."""
    home = tmp_path / "scout-home"
    monkeypatch.setenv("SCOUT_HOME", str(home))
    monkeypatch.setenv("SCOUT_CLAUDE_PATH", str(tmp_path / "no-claude-here"))
    return home


@pytest.fixture(autouse=True)
def usual_signals() -> Iterator[None]:
    """In the background or under ``nohup``, a program ignores some of them, and so does all that
    it starts: a test would wait for an end that never comes. Some tests change them too."""
    before = {number: signal.signal(number, usual) for number, usual in STOPS.items()}
    yield
    for number, handler in before.items():
        signal.signal(number, handler)
