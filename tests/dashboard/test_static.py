"""The files of the pages, read as text: what a browser would refuse, or miss, in silence.

``Gate`` forbids inline scripts and styles, ``innerHTML`` and anything from elsewhere. A
page that breaks one of these rules is not an error for Python: it is just blank.
"""

import re

import pytest
from bs4 import BeautifulSoup

from scout.core.decision import CHOICE_LABELS, REFUSAL_LABELS, Choice
from scout.dashboard.app import PAGES, STATIC

HTML = sorted(STATIC.glob("*.html"))
SCRIPTS = sorted(STATIC.glob("*.js"))
STYLES = sorted(STATIC.glob("*.css"))
EVERYTHING = [*HTML, *SCRIPTS, *STYLES, *sorted(STATIC.glob("*.svg"))]

SVG = "http://www.w3.org/2000/svg"  # a name, not an address that is opened
LINKS = (
    "https://www.openstreetmap.org/copyright",  # the licence of the list of agencies
    "https://accounts.google.com/signup",  # where one makes the address for the alerts
    "https://myaccount.google.com/apppasswords",  # where Gmail makes a password for a program
    "https://myaccount.google.com/signinoptions/two-step-verification",  # what it asks for first
)
"""Opened by a click of the user alone, in another tab. Any other address comes from the API."""

RAW_HTML = re.compile(
    r"\b(?:inner|outer)HTML\s*\+?=|insertAdjacentHTML\(|\bdocument\.write|setHTMLUnsafe\("
    r"|parseFromString\(|createContextualFragment\(|\bsrcdoc\b|\beval\(|new Function\("
)
EXPORTED = re.compile(r"^export (?:async )?(?:function|const|class) (\w+)", re.MULTILINE)
IMPORTED = re.compile(r'^import \{([^}]*)\} from "([^"]+)";', re.MULTILINE)


def named(files):
    return pytest.mark.parametrize("file", files, ids=lambda file: file.name)


def test_every_page_and_what_they_share_are_there():
    wanted = {*PAGES.values(), "base.js", "base.css", "estate.js", "icon.svg"}
    assert wanted <= {file.name for file in EVERYTHING}


@named(EVERYTHING)
def test_nothing_comes_from_elsewhere(file):
    text = file.read_text(encoding="utf-8").replace(SVG, "")
    for link in LINKS:
        text = text.replace(f'"{link}"', "")
    assert re.findall(r"(?:https?:)?//[\w.-]+\.[a-z]{2,}[^\s\"']*", text) == []


@named(EVERYTHING)
def test_lines_end_the_same_way_everywhere(file):
    assert b"\r" not in file.read_bytes()


@named(SCRIPTS)
def test_no_text_becomes_html(file):
    """The words of a listing are written by strangers."""
    assert RAW_HTML.findall(file.read_text(encoding="utf-8")) == []


@named(SCRIPTS)
def test_what_is_imported_exists(file):
    """A wrong name stops the whole module: the page stays blank."""
    text = file.read_text(encoding="utf-8")
    assert len(re.findall(r"^import\b", text, re.MULTILINE)) == len(IMPORTED.findall(text))
    for names, address in IMPORTED.findall(text):
        assert address.startswith("/static/")
        source = STATIC / address.removeprefix("/static/")
        exported = EXPORTED.findall(source.read_text(encoding="utf-8"))
        wanted = [name.split(" as ")[0].strip() for name in names.split(",") if name.strip()]
        assert [name for name in wanted if name not in exported] == []


def test_the_pages_use_the_words_of_the_decisions():
    """Those are written twice, in Python and for the browser."""
    text = (STATIC / "estate.js").read_text(encoding="utf-8")

    def words(name):
        (body,) = re.findall(rf"^export const {name} = {{(.*?)^}};", text, re.MULTILINE | re.DOTALL)
        return re.findall(r'(\w+): "([^"]*)"', body)

    kept = [one for one in CHOICE_LABELS.items() if one[0] is not Choice.DISCARDED]
    assert words("STEPS") == [(choice, label.capitalize()) for choice, label in kept]
    assert words("REFUSALS") == list(REFUSAL_LABELS.items())


@named(HTML)
def test_a_page_is_an_empty_frame(file):
    page = BeautifulSoup(file.read_text(encoding="utf-8"), "html.parser")

    assert page.html["lang"] == "fr"
    assert page.find("meta", charset="utf-8")
    assert page.find("meta", attrs={"name": "viewport"})["content"].startswith("width=device-width")
    assert "maximum-scale" not in str(page) and "user-scalable" not in str(page)
    assert page.title.string.endswith("Scout") and len(page.title.string) > len("Scout")
    assert page.find("link", rel="icon")["href"] == "/static/icon.svg"
    assert page.find("main", id="main")["class"][0] == "page"
    assert page.noscript.get_text(strip=True)  # else a browser without scripts shows nothing


@named(HTML)
def test_a_page_has_nothing_inline_and_no_missing_file(file):
    page = BeautifulSoup(file.read_text(encoding="utf-8"), "html.parser")

    assert page.find_all("style") == []
    assert [tag for tag in page.find_all("script") if tag.get_text(strip=True)] == []
    assert [tag["type"] for tag in page.find_all("script")] == ["module"]
    for tag in page.find_all(True):
        assert [name for name in tag.attrs if name == "style" or name.startswith("on")] == []
        for address in (tag.get("src"), tag.get("href")):
            assert address is None or (STATIC / address.removeprefix("/static/")).is_file()
    styles = [link["href"] for link in page.find_all("link", rel="stylesheet")]
    assert styles[0] == "/static/base.css"  # the layers of the others come after it


@named(STYLES)
def test_styles_stay_in_the_folder(file):
    text = file.read_text(encoding="utf-8")
    assert "@import" not in text
    addresses = [found.strip("\"'") for found in re.findall(r"url\(([^)]*)\)", text)]
    assert [address for address in addresses if not address.startswith("/static/")] == []
    assert all((STATIC / address.removeprefix("/static/")).is_file() for address in addresses)
    assert text.count("{") == text.count("}")


def test_a_font_goes_with_its_licence():
    """That is what its authors ask of whoever hands it on."""
    fonts = sorted(STATIC.glob("*.woff2"))
    assert fonts
    for font in fonts:
        assert font.read_bytes()[:4] == b"wOF2"
        licence = font.with_suffix(".txt").read_text(encoding="utf-8")
        assert licence.startswith("Copyright ") and "SIL OPEN FONT LICENSE Version 1.1" in licence
