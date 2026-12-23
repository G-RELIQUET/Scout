import re
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

import pytest
import yaml

from scout.core import settings
from scout.core.errors import SettingsError
from scout.core.settings import ClaudeSettings, SearchSettings, Settings, load_settings

DEFAULTS = asdict(Settings())
SECTION_OF = {name: section for section, names in DEFAULTS.items() for name in names}
# The comments of settings.py are the reference: the tests read them.
RANGES = [
    (name, int(low), int(high))
    for name, low, high in re.findall(
        r"^    (\w+): int = \d+  # (\d+) to (\d+)",
        Path(settings.__file__).read_text(encoding="utf-8"),
        re.MULTILINE,
    )
]


@pytest.fixture
def file(tmp_path) -> Path:
    return tmp_path / "scout.yaml"


def load_one(file: Path, name: str, value: Any) -> Any:
    section = SECTION_OF[name]
    file.write_text(yaml.safe_dump({section: {name: value}}), encoding="utf-8")
    return getattr(getattr(load_settings(file), section), name)


def test_the_file_is_optional(file):
    assert load_settings(file) == Settings()


@pytest.mark.parametrize("text", ["", "\n", "# tout est en commentaire\n", "claude:\nsearch:\n"])
def test_so_is_everything_inside(file, text):
    file.write_text(text, encoding="utf-8")
    assert load_settings(file) == Settings()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
def test_what_is_written_wins_and_the_rest_keeps_its_default(file, encoding):
    file.write_text(
        "# Réglages de Léa\n"
        "claude:\n"
        "  five_hour_max_percent: 60  # plus prudent\n"
        "  scoring_model: opus\n"
        "search: {interval_minutes: 240}\n",
        encoding=encoding,
    )
    assert load_settings(file) == Settings(
        claude=ClaudeSettings(five_hour_max_percent=60, scoring_model="opus"),
        search=SearchSettings(interval_minutes=240),
    )


def test_the_example_of_the_docs_holds_the_defaults(file):
    docs = Path(__file__).parents[2] / "docs" / "architecture.md"
    (example,) = re.findall(r"```yaml\n(.*?)```", docs.read_text(encoding="utf-8"), re.DOTALL)
    file.write_text(example, encoding="utf-8")
    assert yaml.safe_load(example) == DEFAULTS
    assert load_settings(file) == Settings()


def test_every_number_has_its_range_written_beside_it():
    numbers = {f.name for s in fields(Settings) for f in fields(s.default_factory) if f.type is int}
    assert {name for name, *_ in RANGES} == numbers


@pytest.mark.parametrize(("name", "low", "high"), RANGES)
def test_a_number_stays_within_its_range(file, name, low, high):
    assert load_one(file, name, low) == low
    assert load_one(file, name, high) == high
    for value in (low - 1, high + 1):
        with pytest.raises(SettingsError, match=rf"ligne 2 .*« {name} ».* de {low} à {high}\b"):
            load_one(file, name, value)


@pytest.mark.parametrize("value", [True, "80", "80 %", 80.5, None, [80]])
def test_a_number_is_nothing_but_a_whole_number(file, value):
    with pytest.raises(SettingsError, match=r"ligne 2 .*un nombre entier de 1 à 300"):
        load_one(file, "max_pages_per_source_per_day", value)  # where true could pass for 1


@pytest.mark.parametrize("value", [True, 4, "", "Claude Haiku", " haiku", None])
def test_a_model_is_a_name(file, value):
    with pytest.raises(SettingsError, match=r"ligne 2 .*le nom d'un modèle"):
        load_one(file, "reading_model", value)


@pytest.mark.parametrize(
    ("text", "place", "advice"),
    [
        ("claude:\n  five_hour_max_percents: 60", "ligne 2", "écrire « five_hour_max_percent »"),
        ("Claude:\n  five_hour_max_percent: 60", "ligne 1", "écrire « claude »"),
        ("search:\n  budget: 350000", "ligne 2", ": interval_minutes, mailbox_minutes,"),
        ("achat:\n  budget: 350000", "ligne 1", ": claude, search, dashboard."),
        ("port: 5757", "ligne 1", "dans la section « dashboard »"),
        ("search:\n  port: 5757", "ligne 2", "dans la section « dashboard »"),
        ("claude:\n  weekly_max_percent: 60\nclaude:", "ligne 3", "déjà écrit"),
        ("dashboard:\n  port: 5757\n  port: 5758", "ligne 3", "déjà écrit"),
        ("dashboard:\n  port:5757", "ligne 2", "« port: 5757 »"),
        ("dashboard:\n  - port: 5757", "ligne 2", "« port: 5757 »"),
        ("5757", "ligne 1", "« port: 5757 »"),
        ("dashboard:\n\tport: 5757", "vers la ligne 2", "« port: 5757 »"),
        ("dashboard: [", "vers la ligne 1", "« port: 5757 »"),
        ("dashboard:\n  port: 2026-99-99", "", "« port: 5757 »"),
        ("\0", "", "« port: 5757 »"),
    ],
)
def test_a_mistake_is_located_and_explained(file, text, place, advice):
    file.write_text(text, encoding="utf-8")
    with pytest.raises(SettingsError) as raised:
        load_settings(file)
    assert str(raised.value).startswith(f"Dans « {file} »{place and ', ' + place} : ")
    assert advice in str(raised.value)


def test_a_file_that_cannot_be_opened_is_not_taken_for_a_missing_one(file):
    file.mkdir()
    with pytest.raises(SettingsError, match="ne peut pas lire"):
        load_settings(file)
