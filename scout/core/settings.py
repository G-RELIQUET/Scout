"""Technical settings. ``scout.yaml`` is optional: the defaults suit everyone.

The search itself never lives here: it is set in the dashboard (decision D7).
"""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ClaudeSettings:
    five_hour_max_percent: int = 80  # 10 to 95
    weekly_max_percent: int = 80  # 10 to 95
    reading_model: str = "haiku"  # short names follow Claude's updates
    scoring_model: str = "sonnet"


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


def load_settings(file: Path) -> Settings:
    """Read ``scout.yaml``. No file, or an empty one: the defaults.

    Read with ``yaml.safe_load``. ``SettingsError`` names the line to fix, its
    allowed values and nothing technical, for: broken YAML, an unknown section
    or name (with the closest known one), a wrong type (``true`` is not a
    number), a value outside the ranges written above.
    """
    raise NotImplementedError
