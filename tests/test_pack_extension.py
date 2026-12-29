"""What goes to the shops of Chrome and Firefox: the extension of Scout, and nothing more."""

import json
import re
import runpy
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest

import scout
from scout.dashboard.app import EXTENSION

ROOT = Path(__file__).parents[1]
TOOL = runpy.run_path(str(ROOT / "tools" / "pack_extension.py"))
OURS = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))
GUIDE = (ROOT / "docs" / "boutiques.md").read_text(encoding="utf-8")


@pytest.fixture
def packed(tmp_path) -> dict[str, Path]:
    files = TOOL["pack"](tmp_path / "new")
    return {file.name.split("-")[1]: file for file in files}


def manifest_in(file: Path) -> dict[str, Any]:
    with ZipFile(file) as archive:
        return json.loads(archive.read("manifest.json"))


@pytest.mark.parametrize("shop", ["chrome", "firefox"])
def test_a_shop_gets_the_code_that_scout_gives(packed, shop):
    """At the root of the file: in a folder, Chrome would not find the manifest."""
    given = {file.name: file.read_bytes() for file in EXTENSION.iterdir() if file.name[0] != "."}
    with ZipFile(packed[shop]) as archive:
        assert set(archive.namelist()) == given.keys()
        for name in given.keys() - {"manifest.json"}:
            assert archive.read(name) == given[name], name


@pytest.mark.parametrize("shop", ["chrome", "firefox"])
def test_a_shop_gives_it_no_other_right(packed, shop):
    manifest = manifest_in(packed[shop])
    for key in ("permissions", "host_permissions", "content_security_policy", "description"):
        assert manifest[key] == OURS[key]
    more = {"short_name"} | ({"browser_specific_settings"} if shop == "firefox" else set())
    assert manifest.keys() - OURS.keys() == more
    assert (manifest["version"], manifest["short_name"]) == (scout.__version__, "Scout")
    # As long as Chrome takes them.
    assert len(manifest["name"]) <= 75
    assert len(manifest["description"]) <= 132


def test_firefox_is_told_what_leaves_the_browser(packed):
    manifest = manifest_in(packed["firefox"])
    gecko = manifest["browser_specific_settings"]["gecko"]
    assert gecko["id"] == "@scout-immo.g-reliquet"  # another one would be another extension
    sent = gecko["data_collection_permissions"]["required"]
    assert sent == ["websiteContent", "browsingActivity"]
    assert int(gecko["strict_min_version"].split(".")[0]) >= 140  # older ones ask for nothing
    assert manifest["action"] == OURS["action"] | {"default_area": "navbar"}
    assert "minimum_chrome_version" not in manifest


def test_the_same_extension_makes_the_same_files(packed, tmp_path):
    again = TOOL["pack"](tmp_path / "again")
    assert [file.read_bytes() for file in again] == [file.read_bytes() for file in packed.values()]


def test_the_shops_are_told_why_for_each_right():
    """A right without its reason has the extension refused."""
    for right in (*OURS["permissions"], *OURS["host_permissions"]):
        assert re.search(rf"^\| `{re.escape(right)}` \| .{{40,}} \|$", GUIDE, re.MULTILINE), right
    assert TOOL["NAME"] in GUIDE
    assert OURS["description"] in GUIDE
