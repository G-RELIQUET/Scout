"""Scout starts with the computer. Every file goes to a folder of the test."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

from scout.core import autostart
from scout.core.autostart import Autostart, watcher
from scout.core.errors import StoreError
from scout.core.paths import Home

SYSTEMS = ("darwin", "linux", "win32")


@pytest.fixture(autouse=True)
def registry(monkeypatch) -> dict[str, str]:
    """What Windows would hold."""
    lines: dict[str, str] = {}

    def write(line: str | None) -> None:
        lines.pop("scout", None)
        if line is not None:
            lines["scout"] = line

    monkeypatch.setattr(autostart, "_read_registry", lambda: lines.get("scout"))
    monkeypatch.setattr(autostart, "_write_registry", write)
    return lines


@pytest.fixture
def at_start(tmp_path):
    def of(system: str, root: str = "scout") -> Autostart:
        return Autostart(Home(tmp_path / root), system, tmp_path / "user")

    return of


@pytest.mark.parametrize("system", SYSTEMS)
def test_on_then_off(at_start, system):
    scout = at_start(system)
    assert not scout.is_on()
    scout.turn_on()
    scout.turn_on()  # a second click changes nothing
    assert scout.is_on()
    scout.turn_off()
    assert not scout.is_on()
    scout.turn_off()  # nothing left to take away


@pytest.mark.parametrize("system", SYSTEMS)
def test_another_scout_is_not_this_one(at_start, system):
    """One that was moved since would start nothing: the page has to offer it again."""
    at_start(system, "ancien").turn_on()
    assert not at_start(system).is_on()
    at_start(system).turn_on()
    assert at_start(system).is_on()


def test_what_a_mac_reads(at_start, tmp_path):
    at_start("darwin", "où l'on « range » & <garde>").turn_on()
    [file] = (tmp_path / "user/Library/LaunchAgents").iterdir()
    written = plistlib.loads(file.read_bytes())
    home = Home(tmp_path / "où l'on « range » & <garde>")
    assert written["ProgramArguments"] == list(watcher(home))
    assert written["RunAtLoad"] is True
    assert "KeepAlive" not in written  # or « scout stop » would start it again


def test_what_a_linux_desktop_reads(at_start, tmp_path):
    root = r'50 % "neuf" $HOME `ls` a\b'
    at_start("linux", root).turn_on()
    [file] = (tmp_path / "user/.config/autostart").iterdir()
    [line] = [one for one in file.read_text("utf-8").splitlines() if one.startswith("Exec=")]
    assert _as_a_desktop_reads(line.removeprefix("Exec=")) == list(watcher(Home(tmp_path / root)))


def _as_a_desktop_reads(line: str) -> list[str]:
    """The « Desktop Entry » standard: the escapes of any text, then those of a quoted word."""
    line = line.replace("\\\\", "\\")
    words, word, inside, signs = [], "", False, iter(line)
    for sign in signs:
        if sign == '"':
            inside = not inside
            if not inside:
                words.append(word.replace("%%", "%"))
                word = ""
        elif inside:
            word += next(signs) if sign == "\\" else sign
    return words


def test_what_windows_reads(at_start, registry):
    at_start("win32").turn_on()
    assert registry["scout"].endswith('scout"')
    assert registry["scout"].startswith('"')
    assert ' "--watch" "--home" "' in registry["scout"]


@pytest.mark.parametrize(
    ("word", "written"),
    [("C:\\Mes documents", '"C:\\Mes documents"'), ("D:\\", '"D:\\\\"')],
)
def test_a_folder_of_windows_does_not_swallow_the_quote(word, written):
    assert autostart._in_windows(word) == written


@pytest.mark.skipif(sys.platform == "win32", reason="there, it only looks like a missing folder")
@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_a_computer_that_refuses(at_start, tmp_path, system):
    (tmp_path / "user").write_text("un fichier, là où il faut un dossier", "utf-8")
    for ask in (at_start(system).turn_on, at_start(system).is_on, at_start(system).turn_off):
        with pytest.raises(StoreError, match="scout start"):
            ask()


def test_a_windows_that_refuses(at_start, monkeypatch):
    def refuse(*_: object) -> None:
        raise PermissionError(5, "Accès refusé")

    monkeypatch.setattr(autostart, "_read_registry", refuse)
    monkeypatch.setattr(autostart, "_write_registry", refuse)
    for ask in (at_start("win32").turn_on, at_start("win32").is_on, at_start("win32").turn_off):
        with pytest.raises(StoreError, match="scout start"):
            ask()


def test_the_watcher_is_this_scout_on_this_folder():
    home = Home(Path("données").absolute())
    python, *rest = watcher(home)
    assert Path(python).exists()
    assert rest[-4:] == ["start", "--watch", "--home", str(home.root)]


def test_a_checkout_finds_its_own_code(tmp_path):
    """The computer starts it from anywhere, and Scout is not installed there."""
    command = [*watcher(Home(tmp_path)), "--help"]
    done = subprocess.run(command, cwd=tmp_path, env=_bare(), capture_output=True, timeout=60)
    assert (done.returncode, done.stderr) == (0, b"")
    assert b"scout start" in done.stdout


def _bare() -> dict[str, str]:
    """What a computer gives to what it starts: nothing of the terminal."""
    return {name: os.environ[name] for name in ("HOME", "SYSTEMROOT") if name in os.environ}


def test_the_settings_of_a_linux_desktop_may_be_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "conf"))
    Autostart(Home(tmp_path / "scout"), "linux").turn_on()
    assert [file.name for file in (tmp_path / "conf" / "autostart").iterdir()] == [
        "scout-immo.desktop"
    ]
