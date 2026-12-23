"""Rules for every test: no network, no ``claude``, never the user's own data.

The first two are set once for the whole run, before any test is collected.
``pytest.fail`` is not an ``Exception``: no ``except Exception`` can hide it.
"""

import os
import re
import socket
import subprocess
import tempfile
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import pytest

_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_getaddrinfo = socket.getaddrinfo
_start_process = subprocess.Popen.__init__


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


def _checked_getaddrinfo(host: Any, *args: Any, **options: Any) -> Any:
    _stay_local(host)
    return _getaddrinfo(host, *args, **options)


def _checked_process(self: subprocess.Popen, args: Any, *rest: Any, **options: Any) -> None:
    if isinstance(args, str | bytes | os.PathLike):
        line = os.fsdecode(args)
        program = line if options.get("shell") else line.split()[0]
    else:
        line = " ".join(os.fsdecode(word) for word in args)
        program = os.fsdecode(options.get("executable") or args[0])
    if options.get("shell"):
        forbidden = re.search(r"\bclaude\b", line) is not None
    else:
        # A stand-in written by a test lives in the temporary folder.
        temporary = Path(tempfile.gettempdir()).resolve()
        forbidden = Path(program).stem.lower() == "claude" and not (
            Path(program).is_absolute() and Path(program).resolve().is_relative_to(temporary)
        )
    if forbidden:
        pytest.fail("a test tried to run the real claude command")
    _start_process(self, args, *rest, **options)


socket.socket.connect = _checked_connect
socket.socket.connect_ex = _checked_connect_ex
socket.getaddrinfo = _checked_getaddrinfo
subprocess.Popen.__init__ = _checked_process


@pytest.fixture(autouse=True)
def private_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Scout's folder for this test only, not created yet. ``claude`` can't be found."""
    home = tmp_path / "scout-home"
    monkeypatch.setenv("SCOUT_HOME", str(home))
    monkeypatch.setenv("SCOUT_CLAUDE_PATH", str(tmp_path / "no-claude-here"))
    return home
