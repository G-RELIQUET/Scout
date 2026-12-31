"""What people install: the same line everywhere, and the file that a published version holds."""

import json
import re
from pathlib import Path

import pytest
import yaml

from scout import __version__

ROOT = Path(__file__).parents[1]
REPOSITORY = "https://github.com/G-RELIQUET/Scout"
INSTALL = re.compile(r"uv tool install .*")


@pytest.mark.parametrize("guide", ["AGENTS.md", "docs/installation.md"])
def test_everybody_installs_the_last_published_version(guide):
    (line,) = [
        one
        for one in INSTALL.findall((ROOT / guide).read_text(encoding="utf-8"))
        if "github.com" in one
    ]
    address = f"{REPOSITORY}/releases/latest/download/scout.zip"
    assert line == (
        f'uv tool install --reinstall --managed-python --python 3.13 "scout-immo @ {address}"'
    )


def test_a_failed_update_does_not_leave_scout_stopped():
    """One did, for a whole day: the file was missing, and nothing started Scout again."""
    guide = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    update = guide.split("\n### Mettre à jour\n")[1].split("\n### ")[0]
    file = f"{REPOSITORY}/releases/latest/download/scout.zip"
    order = ["curl -fsSL -o /dev/null " + file, "lancez `scout stop`", "[étape 3]", "`scout start`"]
    places = [update.index(step) for step in order]
    assert places == sorted(places)
    assert "`scout start`, que l'installation ait réussi ou non" in update


def test_a_published_version_gets_the_file_that_people_install():
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "types: [published]" in workflow
    assert "--output=scout.zip" in workflow
    assert 'gh release upload "$TAG" scout.zip' in workflow


def test_a_version_without_its_file_is_not_the_one_that_people_install():
    """Its number was not the one of the code, or the file did not go through. As the latest
    version, it would leave everybody with a link that leads nowhere."""
    text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    *before, last = yaml.safe_load(text)["jobs"]["package"]["steps"]
    assert "gh release upload" in before[-1]["run"]
    assert last["if"] == "failure() || cancelled()"
    assert 'gh release edit "$TAG" --prerelease' in last["run"]
    assert last["env"] == before[-1]["env"]


def test_its_number_is_read_where_the_code_writes_it():
    """The workflow reads it with ``sed``, on a line of this very shape."""
    code = (ROOT / "scout/__init__.py").read_text(encoding="utf-8")
    assert len(re.findall(r'^__version__ = "\d+(?:\.\d+)+"$', code, re.MULTILINE)) == 1


def test_the_extension_carries_the_number_of_scout():
    manifest = json.loads((ROOT / "scout/extension/manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == __version__
