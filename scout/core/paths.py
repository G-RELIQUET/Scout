"""Where Scout keeps its files."""

import os
import sys
import tomllib
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from scout.core.errors import StoreError


@dataclass(frozen=True, slots=True)
class Home:
    """The one folder that holds everything Scout writes."""

    root: Path

    @property
    def settings_file(self) -> Path:
        return self.root / "scout.yaml"

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def database(self) -> Path:
        return self.data / "scout.db"

    @property
    def lock(self) -> Path:
        return self.data / "scout.lock"

    @property
    def watch_lock(self) -> Path:
        """Held by what keeps both halves running in the background."""
        return self.data / "start.lock"

    @property
    def go_on(self) -> Path:
        """As long as this file is there, Scout has to run. See ``scout.start``."""
        return self.data / "start.on"

    @property
    def dashboard_lock(self) -> Path:
        return self.data / "dashboard.lock"

    @property
    def dashboard_key(self) -> Path:
        """What opens the dashboard. Whoever reads it sees everything."""
        return self.data / "dashboard.json"

    @property
    def empty(self) -> Path:
        """Stays empty: ``claude`` runs from here, with nothing around to read."""
        return self.data / "empty"

    @property
    def claude(self) -> Path:
        """Where the ``claude`` command was last found. See ``scout.brain.runtime.locate``."""
        return self.data / "claude.txt"

    @property
    def cache(self) -> Path:
        return self.data / "cache"

    @property
    def logs(self) -> Path:
        return self.data / "logs"


def find_home(
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    package: Path | None = None,
    user: Path | None = None,
) -> Home:
    """Choose the folder. First match wins, nothing is created here.

    1. ``SCOUT_HOME``, when set and not blank. ``~`` is expanded.
    2. A checkout: the folder above the package, when it holds a
       ``pyproject.toml`` whose project name is ``scout-immo``.
    3. The user's data folder: ``~/Library/Application Support/Scout`` on
       macOS, ``%LOCALAPPDATA%\\Scout`` on Windows, ``$XDG_DATA_HOME/scout`` or
       ``~/.local/share/scout`` elsewhere.

    The arguments replace ``os.environ``, ``sys.platform``, the folder of the
    ``scout`` package and the user's home folder. Only tests pass them.
    """
    environ = os.environ if environ is None else environ
    platform = platform or sys.platform
    package = package or Path(__file__).parents[1]
    user = user or Path.home()

    if chosen := environ.get("SCOUT_HOME", "").strip():
        folder = Path(chosen)
        if folder.parts[:1] == ("~",):
            folder = user.joinpath(*folder.parts[1:])
        return Home(folder.absolute())
    if _is_checkout(package.parent):
        return Home(package.parent)
    if platform == "darwin":
        return Home(user / "Library" / "Application Support" / "Scout")
    if platform == "win32":
        return Home(Path(environ.get("LOCALAPPDATA") or user / "AppData" / "Local") / "Scout")
    shared = Path(environ.get("XDG_DATA_HOME", ""))
    if not shared.is_absolute():  # not set, or to be ignored, says the XDG standard
        shared = user / ".local" / "share"
    return Home(shared / "scout")


def prepare(home: Home) -> None:
    """Create the folders. Only the user can open them (0700, not on Windows).

    ``StoreError`` with a clear sentence when the disk refuses, except for the
    logs: Scout runs without them.
    """
    try:
        if not home.root.exists():  # else it is the user's own, and keeps its rights
            _make_private(home.root)
        for folder in (home.data, home.empty, home.cache):
            _make_private(folder)
    except OSError as error:
        raise StoreError(
            f"Scout ne peut pas préparer son dossier « {error.filename or home.root} ». Vérifiez "
            "que vous avez le droit d'y écrire et que le disque n'est pas plein, puis réessayez."
        ) from error
    with suppress(OSError):  # Scout runs without a log, and ``start_logging`` says so
        _make_private(home.logs)


def _is_checkout(folder: Path) -> bool:
    try:
        project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
        return project["project"]["name"] == "scout-immo"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _make_private(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        folder.chmod(0o700)
