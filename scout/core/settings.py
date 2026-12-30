"""Technical settings. ``scout.yaml`` is optional: the defaults suit everyone.

The search itself never lives here: it is set in the dashboard (decision D7).
"""

from collections.abc import Collection
from dataclasses import dataclass, field, fields
from difflib import get_close_matches
from pathlib import Path
from typing import Any, get_type_hints

import yaml

from scout.core.errors import SettingsError

LEAST_PERCENT, MOST_PERCENT = 10, 95
"""Where the user may have Scout stop. Beyond, one question could use up the rest of the plan."""


@dataclass(frozen=True, slots=True)
class ClaudeSettings:
    # What the user sets in « État » comes before these two: see ``Store.limits``.
    five_hour_max_percent: int = 80  # 10 to 95
    weekly_max_percent: int = 80  # 10 to 95
    reading_model: str = "haiku"  # short names follow Claude's updates
    scoring_model: str = "haiku"
    sentence_model: str = "sonnet"  # quicker, for someone who waits in front of the page


@dataclass(frozen=True, slots=True)
class SearchSettings:
    interval_minutes: int = 120  # 30 to 1440
    mailbox_minutes: int = 10  # 5 to 1440
    seconds_between_requests: int = 3  # 3 to 60, per site: may be slowed, never sped up
    max_pages_per_source_per_day: int = 300  # 1 to 300: may be lowered, never raised


@dataclass(frozen=True, slots=True)
class DashboardSettings:
    port: int = 5757  # 1024 to 65535


@dataclass(frozen=True, slots=True)
class Settings:
    claude: ClaudeSettings = field(default_factory=ClaudeSettings)
    search: SearchSettings = field(default_factory=SearchSettings)
    dashboard: DashboardSettings = field(default_factory=DashboardSettings)


_RANGES = {
    "five_hour_max_percent": (LEAST_PERCENT, MOST_PERCENT),
    "weekly_max_percent": (LEAST_PERCENT, MOST_PERCENT),
    "interval_minutes": (30, 1440),
    "mailbox_minutes": (5, 1440),
    "seconds_between_requests": (3, 60),
    "max_pages_per_source_per_day": (1, 300),
    "port": (1024, 65535),
}
_SECTIONS = get_type_hints(Settings)
_SECTION_OF = {f.name: section for section, kind in _SECTIONS.items() for f in fields(kind)}
_LAYOUT = (
    "Scout ne comprend pas ce passage. Écrivez le nom d'une section, comme « dashboard: », "
    "puis sur la ligne suivante deux espaces et un réglage, comme « port: 5757 »."
)


def load_settings(file: Path) -> Settings:
    """Read ``scout.yaml``. No file, or an empty one: the defaults.

    Read with ``yaml.safe_load``. ``SettingsError`` names the line to fix, its
    allowed values and nothing technical, for: broken YAML, an unknown section
    or name (with the closest known one), a wrong type (``true`` is not a
    number), a value outside the ranges written above.
    """
    try:
        # Accents are only found in comments: whatever the encoding, they do no harm.
        text = file.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return Settings()
    except OSError as error:
        raise SettingsError(
            f"Scout ne peut pas lire « {file} ». Vérifiez que vous avez le droit d'ouvrir ce "
            "fichier, ou supprimez-le : il est facultatif."
        ) from error
    try:
        content = yaml.safe_load(text)
        tree = yaml.compose(text, yaml.SafeLoader)  # the same, with the line of each name
    except (yaml.YAMLError, ValueError) as error:
        mark = getattr(error, "problem_mark", None)
        place = f", vers la ligne {mark.line + 1}" if mark else ""
        raise SettingsError(f"Dans « {file} »{place} : {_LAYOUT}") from error
    try:
        return _read(content, tree)
    except _EntryError as error:
        raise SettingsError(f"Dans « {file} », ligne {error.line} : {error}") from error


class _EntryError(Exception):
    """What to put right, in French, and on which line."""

    def __init__(self, node: yaml.Node, advice: str) -> None:
        super().__init__(advice)
        self.line = node.start_mark.line + 1


def _read(content: Any, tree: yaml.Node | None) -> Settings:
    sections = {}
    for section, node in _entries(tree, _SECTIONS):
        kind = _SECTIONS[section.value]
        values = {}
        for name, _ in _entries(node, [f.name for f in fields(kind)]):
            values[name.value] = content[section.value][name.value]
            _check(name, values[name.value])
        sections[section.value] = kind(**values)
    return Settings(**sections)


def _entries(node: yaml.Node | None, known: Collection[str]) -> list[tuple[yaml.Node, yaml.Node]]:
    """Each name written at this level, with what it holds. Nodes know their line."""
    if node is None or node.tag == "tag:yaml.org,2002:null":  # nothing but comments
        return []
    if not isinstance(node, yaml.MappingNode):
        raise _EntryError(node, _LAYOUT)
    seen = set()
    for name, _ in node.value:
        if name.value not in known:
            raise _EntryError(name, _unknown(name.value, known))
        if name.value in seen:  # YAML would keep the last one without a word
            raise _EntryError(
                name, f"« {name.value} » est déjà écrit plus haut. Gardez l'un des deux."
            )
        seen.add(name.value)
    return node.value


def _unknown(name: str, known: Collection[str]) -> str:
    if name in _SECTION_OF:
        return f"« {name} » se range dans la section « {_SECTION_OF[name]} »."
    if close := get_close_matches(name, known, n=1):
        return f"« {name} » n'existe pas. Vouliez-vous écrire « {close[0]} » ?"
    return f"« {name} » n'existe pas. Noms possibles à cet endroit : {', '.join(known)}."


def _check(name: yaml.Node, value: Any) -> None:
    if name.value in _RANGES:
        low, high = _RANGES[name.value]
        fits = type(value) is int and low <= value <= high  # for ``isinstance``, true is an int
        accepted = f"un nombre entier de {low} à {high}, sans unité"
    else:
        fits = isinstance(value, str) and value.split() == [value]
        accepted = "le nom d'un modèle de Claude en un mot, comme « haiku » ou « sonnet »"
    if not fits:
        raise _EntryError(name, f"« {name.value} » accepte {accepted}.")
