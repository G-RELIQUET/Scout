"""Where Scout keeps its files."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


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
    def empty(self) -> Path:
        """Stays empty: ``claude`` runs from here, with nothing around to read."""
        return self.data / "empty"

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
    raise NotImplementedError


def prepare(home: Home) -> None:
    """Create the folders. Only the user can open them (0700, not on Windows).

    ``StoreError`` with a clear sentence when the disk refuses.
    """
    raise NotImplementedError
