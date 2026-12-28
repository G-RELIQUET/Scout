"""The files of the extension, read as text: what it asks of a browser, and what it never does.

Its promise is to do nothing without a click, to read the page on the screen and no other, and to
send it nowhere but to Scout. Whoever installs it can check that here. What it does in a real
browser is in ``tests/dashboard/test_extension.py``.
"""

import json
import re
import struct

import pytest
from bs4 import BeautifulSoup

import scout
from scout.dashboard.app import EXTENSION, STATIC
from scout.dashboard.schemas import PageReceived

FILES = sorted(file for file in EXTENSION.iterdir() if not file.name.startswith("."))
WRITTEN = [file for file in FILES if file.suffix != ".png"]
MANIFEST = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))
CODE = (EXTENSION / "popup.js").read_text(encoding="utf-8")
PAGE = BeautifulSoup((EXTENSION / "popup.html").read_text(encoding="utf-8"), "html.parser")

OPENS = re.compile(
    r"\bopen\(|\blocation\b|\bhistory\b|\bscroll\w*|\breload\b|\bnavigat(?:e|ion)\b|\.click\("
    r"|\.submit\(|\bcreateElement\(|<(?:a|area|form|button|iframe|meta http-equiv)\b",
    re.I,
)
"""How a page is opened, left, moved or loaded again."""
ASKS = re.compile(
    r"XMLHttpRequest|WebSocket|WebTransport|EventSource|sendBeacon|import\(|\bImage\b"
)
"""Every other way to ask something of a computer than ``fetch``."""
RAW_HTML = re.compile(
    r"(?:inner|outer)HTML\s*\+?=|insertAdjacentHTML|document\.write|setHTML|parseFromString"
    r"|createContextualFragment|srcdoc|\beval\(|new Function"
)


def test_it_asks_for_the_page_on_the_screen_and_no_other():
    assert MANIFEST["manifest_version"] == 3
    assert MANIFEST["permissions"] == ["activeTab", "scripting", "storage"]
    assert MANIFEST["host_permissions"] == ["http://127.0.0.1/*"]
    known = {
        *("manifest_version", "name", "version", "description", "minimum_chrome_version", "icons"),
        *("permissions", "host_permissions", "content_security_policy", "action"),
    }
    # Neither ``content_scripts`` nor ``background``, nor a right that it would ask for later.
    assert MANIFEST.keys() == known


def test_the_browser_lets_it_speak_to_scout_alone():
    policy = MANIFEST["content_security_policy"]
    rules = dict(rule.split(" ", 1) for rule in policy["extension_pages"].split("; "))
    assert policy.keys() == {"extension_pages"}
    assert rules == {
        "default-src": "'none'",
        "script-src": "'self'",
        "style-src": "'self'",
        "connect-src": "http://127.0.0.1:*",
        "require-trusted-types-for": "'script'",
        "trusted-types": "'none'",
    }


def test_it_has_the_version_of_scout():
    assert MANIFEST["version"] == scout.__version__


def test_its_files_are_those_that_it_names():
    named = {"manifest.json", MANIFEST["action"]["default_popup"], *MANIFEST["icons"].values()}
    named |= {PAGE.script["src"], PAGE.find("link", rel="stylesheet")["href"]}
    assert named == {file.name for file in FILES}
    assert sum(file.stat().st_size for file in FILES) <= 60_000


@pytest.mark.parametrize("size", [16, 32, 48, 128])
def test_each_icon_has_its_size_and_nothing_behind_it(size):
    drawn = (EXTENSION / MANIFEST["icons"][str(size)]).read_bytes()
    width, height, _, colours = struct.unpack(">IIBB", drawn[16:26])
    assert (drawn[:8], width, height) == (b"\x89PNG\r\n\x1a\n", size, size)
    assert colours == 6  # with their transparency


def test_all_that_it_asks_of_the_browser():
    """An order that is not here would need a good reason."""
    assert set(re.findall(r"\bbrowser\.([\w.]+)", CODE)) == {
        "tabs.query",
        "scripting.executeScript",
        "storage.local.get",
        "storage.session.get",
        "storage.session.set",
    }
    assert re.findall(r"\bchrome\b.*", CODE) == [
        "chrome; // Firefox, then the others",
        "chrome).storage;",
    ]


def test_it_opens_no_page_and_sends_to_scout_alone():
    for file in WRITTEN:
        text = file.read_text(encoding="utf-8")
        assert OPENS.findall(text) == [], file.name
        assert ASKS.findall(text) == [], file.name
        outside = re.findall(r"\b\w+://[^\s;\"'`]*|url\(|@import", text)
        assert set(outside) <= {"http://127.0.0.1/*", "http://127.0.0.1:*"}, file.name
    assert re.findall(r"\bfetch\(([^,]*),", CODE) == ["`${server}/api/${what}`"]
    assert re.findall(r"\bask\(server, ([^,]*),", CODE) == ['"proofs"', '"pages"', "what"]


def test_no_text_becomes_html():
    """A page is written by strangers, and so may be the answer of whoever took Scout's place."""
    assert RAW_HTML.findall(CODE) == []


def test_the_popup_is_an_empty_frame():
    assert (PAGE.html["lang"], PAGE.title.string) == ("fr", "Scout")
    assert PAGE.find(role="status").h1.string == "Un instant…"
    assert (PAGE.script["type"], PAGE.script.string) == ("module", None)
    assert PAGE.find_all("style") == []
    for tag in PAGE.find_all(True):
        assert [name for name in tag.attrs if name == "style" or name.startswith("on")] == []


@pytest.mark.parametrize("file", WRITTEN, ids=lambda file: file.name)
def test_lines_end_the_same_way_everywhere(file):
    assert b"\r" not in file.read_bytes()


def test_it_knows_how_much_scout_takes():
    """Written on both sides: longer, a page would be refused as a whole."""
    title, html = (PageReceived.model_fields[name].metadata for name in ("title", "html"))
    most = {rule.max_length for rule in (*title, *html) if hasattr(rule, "max_length")}
    assert most == {300, 2_000_000}
    assert "tab.title.slice(0, 300)" in CODE
    assert "html.length <= 2_000_000" in CODE


def test_it_prints_french_as_the_dashboard_does():
    """Spaces and apostrophes. An extension can't take a file of the dashboard."""
    base = (STATIC / "base.js").read_text(encoding="utf-8")
    rules = base.partition("const printed = ")[2].partition(";\n")[0].splitlines()[2:]
    assert len(rules) == 3
    assert [rule for rule in rules if rule.strip() not in CODE] == []


def test_the_guide_explains_what_the_popup_says():
    """Whoever reads « À relier de nouveau » looks for these words there."""
    guide = (EXTENSION.parents[1] / "docs" / "guides" / "extension.md").read_text(encoding="utf-8")
    told = re.findall(r"^\| « ([^»]+) »", guide, re.MULTILINE)
    assert len(told) == 7
    assert [title for title in told if f'"{title}"' not in CODE] == []
