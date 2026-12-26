"""The rules of conftest.py really hold."""

import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

BLOCKED = pytest.fail.Exception


@pytest.mark.parametrize("host", ["example.org", "192.0.2.1", "2001:db8::1"])
def test_no_test_reaches_the_network(host):
    with pytest.raises(BLOCKED):
        socket.create_connection((host, 443), timeout=1)


def test_nor_without_a_connection():
    with pytest.raises(BLOCKED):
        socket.gethostbyname("example.org")
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender,
        pytest.raises(BLOCKED),
    ):
        sender.sendto(b"?", ("192.0.2.1", 53))


def test_nor_through_asyncio():
    with pytest.raises(BLOCKED):
        asyncio.run(asyncio.open_connection("example.org", 443))


def test_this_computer_is_allowed():
    with socket.create_server(("127.0.0.1", 0)) as server:
        socket.create_connection(server.getsockname(), timeout=1).close()


@pytest.mark.parametrize(
    "command",
    [
        ["claude", "-p"],
        ["/usr/local/bin/claude"],
        ["claude.exe"],
        ["env", "claude", "-p"],
        ["sh", "-c", "cd / && claude -p"],
    ],
)
def test_no_test_runs_claude(command):
    with pytest.raises(BLOCKED):
        subprocess.run(command, check=False)
    with pytest.raises(BLOCKED):
        subprocess.run(" ".join(command), shell=True, check=False)
    with pytest.raises(BLOCKED):
        asyncio.run(asyncio.create_subprocess_exec(*command))


def test_other_programs_are_allowed():
    done = subprocess.run([sys.executable, "-c", "print('ok')"], capture_output=True, check=True)
    assert done.stdout.split() == [b"ok"]


@pytest.mark.skipif(sys.platform == "win32", reason="a script needs another form there")
def test_a_stand_in_for_claude_is_allowed(tmp_path):
    stand_in = tmp_path / "claude"
    stand_in.write_text("#!/bin/sh\necho stand-in\n", encoding="utf-8")
    stand_in.chmod(0o755)
    assert subprocess.run([stand_in], capture_output=True, check=True).stdout == b"stand-in\n"


def test_the_folder_of_the_user_is_out_of_reach(private_home, tmp_path):
    assert os.environ["SCOUT_HOME"] == str(private_home)
    assert private_home.is_relative_to(tmp_path)


@pytest.mark.parametrize("on_github", [True, False])
def test_github_is_told_which_tests_fail(tmp_path, on_github):
    (tmp_path / "test_wrong.py").write_text(
        "def test_sum():\n    assert 1 + 1 == 3, '100 %\\nfaux'\n\n\n"
        "def test_other(missing):\n    pass\n\n\n"
        "def test_both():\n"
        "    raise ExceptionGroup('two', [ValueError('one'), OSError('the other')])\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.conftest", tmp_path],
        cwd=Path(__file__).parents[1],
        env={**os.environ, "GITHUB_ACTIONS": str(on_github).lower()},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 1, done.stderr
    told = [line for line in done.stdout.splitlines() if line.startswith("::error::")]
    if on_github:
        wrong, both, other = told
        assert "test_wrong.py::test_sum%0AAssertionError: 100 %25%0A" in wrong
        assert "test_wrong.py::test_both%0AExceptionGroup: two (2 sub-exceptions)" in both
        assert both.endswith("%0AValueError: one%0AOSError: the other")
        assert "test_wrong.py::test_other%0A" in other
        assert "fixture 'missing' not found" in other
    else:
        assert told == []
