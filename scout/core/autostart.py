"""Scout starts with the computer: one small file, or one line of the Windows registry.

Nothing is launched from here, and nothing asks for an administrator. Taking the file away is
enough for Scout to stay quiet the next time.
"""

import os
import plistlib
import sys
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from scout.core.errors import StoreError
from scout.core.paths import Home

NAME = "scout-immo"
_FROM_A_CHECKOUT = (
    "import sys; sys.path.insert(0, sys.argv.pop(1)); from scout.cli import main; sys.exit(main())"
)
"""Scout is not installed there: whoever starts it has to be told where its code is."""
_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


class Autostart:
    """For the user of this session only. ``platform`` and ``user`` are for the tests."""

    def __init__(self, home: Home, platform: str | None = None, user: Path | None = None) -> None:
        self._command = watcher(home)
        self._platform = platform or sys.platform
        self._user = user

    def is_on(self) -> bool:
        """For this very Scout: one that was installed elsewhere, or moved since, is not it."""
        try:
            return self._written() == self._wanted()
        except OSError as error:
            raise _refused() from error

    def turn_on(self) -> None:
        """From the next session on. ``StoreError`` when the computer refuses."""
        try:
            if self._platform == "win32":
                _write_registry(self._wanted().decode())
                return
            file = self._file
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(self._wanted())
        except OSError as error:
            raise _refused() from error

    def turn_off(self) -> None:
        """Nothing to take away is a success. Scout goes on until it is stopped."""
        try:
            if self._platform == "win32":
                _write_registry(None)
            else:
                self._file.unlink(missing_ok=True)
        except OSError as error:
            raise _refused() from error

    @property
    def _file(self) -> Path:
        user = self._user or Path.home()
        if self._platform == "darwin":
            return user / "Library" / "LaunchAgents" / f"{NAME}.plist"
        moved = "" if self._user else os.environ.get("XDG_CONFIG_HOME", "")
        settings = Path(moved) if Path(moved).is_absolute() else user / ".config"
        return settings / "autostart" / f"{NAME}.desktop"

    def _written(self) -> bytes | None:
        if self._platform == "win32":
            line = _read_registry()
            return None if line is None else line.encode()
        with suppress(FileNotFoundError):
            return self._file.read_bytes()
        return None

    def _wanted(self) -> bytes:
        if self._platform == "win32":
            return " ".join(map(_in_windows, self._command)).encode()
        if self._platform == "darwin":
            return plistlib.dumps(
                {"Label": NAME, "ProgramArguments": list(self._command), "RunAtLoad": True}
            )
        words = " ".join(map(_quoted, self._command))
        return (
            "[Desktop Entry]\nType=Application\nName=Scout\n"
            f"Comment=Cherche votre logement\nExec={words}\nTerminal=false\n"
        ).encode()


def watcher(home: Home) -> Sequence[str]:
    """What starts Scout in the background, on this data folder, whatever the current one is."""
    python = Path(sys.executable)
    if sys.platform == "win32":  # the other one opens a black window
        silent = python.with_name("pythonw.exe")
        python = silent if silent.exists() else python
    code = Path(__file__).resolve().parents[2]
    is_installed = code.name in ("site-packages", "dist-packages")
    scout = ("-m", "scout") if is_installed else ("-c", _FROM_A_CHECKOUT, str(code))
    return (str(python), "-P", *scout, "start", "--watch", "--home", str(home.root))


def _in_windows(word: str) -> str:
    """No path holds a quote there, but one may end with « \\ », which would swallow ours."""
    kept = word.rstrip("\\")
    return f'"{word}{word[len(kept) :]}"'


def _quoted(word: str) -> str:
    """As the « Desktop Entry » standard wants it: twice escaped, and « % » doubled."""
    for sign in ("\\", '"', "`", "$"):
        word = word.replace(sign, "\\" + sign)
    return '"' + word.replace("\\", "\\\\").replace("%", "%%") + '"'


def _read_registry() -> str | None:
    import winreg

    with (
        suppress(FileNotFoundError),
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN) as key,
    ):
        return str(winreg.QueryValueEx(key, NAME)[0])
    return None


def _write_registry(line: str | None) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
        if line is not None:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, line)
            return
        with suppress(FileNotFoundError):
            winreg.DeleteValue(key, NAME)


def _refused() -> StoreError:
    return StoreError(
        "Cet ordinateur n'a pas laissé Scout changer ce qui démarre avec lui. Scout marche quand"
        " même : pour le lancer, tapez « scout start »."
    )
