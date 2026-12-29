"""An alert, cut into the listings that it shows. Every message here is invented."""

import json
import time
from base64 import urlsafe_b64encode
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import product
from pathlib import Path
from urllib.parse import quote

import pytest

from scout.core.errors import SiteChangedError
from scout.core.mailbox import Card
from scout.core.portals import BY_KEY
from scout.search.mail.base import Envelope, Message
from scout.search.mail.cards import MOST, cards_of, lost_in
from tests.patience import in_time

ALERTS = Path(__file__).parents[2] / "fixtures" / "alertes"
EXPECTED = json.loads((ALERTS / "expected.json").read_text(encoding="utf-8"))
HOUSE = ["Maison 5 pièces 112 m²", "Nantes 44300", "279 500 €"]
FLAT = ["Appartement 3 pièces 64 m²", "Rezé 44400", "189 000 €"]
PLOT = ["Terrain 620 m²", "Vertou 44120", "96 000 €"]
HOMES = [HOUSE, FLAT, PLOT]
AD = "https://www.leboncoin.fr/ad/ventes_immobilieres/"
PAGE = f"{AD}2900000001"
HIDDEN = "https://click.leboncoin.fr/?qs="  # which listing it leads to, nobody can tell


def message(html: str = "", text: str = "") -> Message:
    envelope = Envelope(uid=1, sender="", sent_at=datetime.now(UTC), size=len(html) + len(text))
    return Message(envelope=envelope, html=html, text=text)


def cards(html: str = "", text: str = "", portal: str = "leboncoin") -> tuple[Card, ...]:
    return cards_of(message(html, text), BY_KEY[portal])


def lost(html: str = "", text: str = "", portal: str = "leboncoin") -> int:
    """How many of its listings are in no card."""
    return lost_in(message(html, text), BY_KEY[portal], cards(html, text, portal))


def seen(html: str = "", text: str = "") -> list[list[str]]:
    """The lines of each listing."""
    return [card.text.splitlines() for card in cards(html, text)]


def joined(lines: list[str], tag: str = "p") -> str:
    return "".join(f"<{tag}>{line}</{tag}>" for line in lines)


def box(lines: list[str], more: str = "") -> str:
    return f"<table><tr><td>{joined(lines)}{more}</td></tr></table>"


def table(*rows: list[str]) -> str:
    return f"<table>{joined([joined(row, 'td') for row in rows], 'tr')}</table>"


def photo(name: str, more: str = 'width="300"') -> str:
    return f'<img src="https://photos.example/{name}.jpg" {more}>'


def link(address: str, words: str = "Voir l'annonce") -> str:
    return f'<a href="{address}">{words}</a>'


# ---- Whole messages ----


@pytest.mark.parametrize("alert", EXPECTED, ids=lambda alert: alert["file"])
def test_an_invented_alert_is_cut_into_its_listings(alert):
    portal, written = BY_KEY[alert["portal"]], (ALERTS / alert["file"]).read_text(encoding="utf-8")
    both = ("", written) if alert["file"].endswith(".txt") else (written, "")
    found = cards(*both, portal.key)
    for card, expected in zip(found, alert["cards"], strict=True):
        assert list(card.photos) == expected["photos"]
        if "number" in expected:
            assert portal.number(card.url) == expected["number"]
        else:
            urls = expected["url"]
            assert card.url in (urls if isinstance(urls, list) else [urls])
    everything = "\n".join(card.text for card in found)
    assert [words for words in alert["never_shown"] if words in everything] == []
    assert lost(*both, portal.key) == 0


# ---- Where one ends and the next begins ----


def side_by_side(homes: list[list[str]]) -> str:
    return f"<table><tr>{''.join(f'<td>{joined(home)}</td>' for home in homes)}</tr></table>"


def by_columns(homes: list[list[str]]) -> str:
    """A row of titles, then one of towns, then one of prices."""
    rows = "".join(f"<tr>{joined(row, 'td')}</tr>" for row in zip(*homes, strict=True))
    return f"<table>{rows}</table>"


def grid(homes: list[list[str]], wide: int, *above: list[str]) -> str:
    """The same, for that many homes at a time."""
    rows = [*above]
    for at in range(0, len(homes), wide):
        some = homes[at : at + wide]
        rows += [[*row, *[""] * (wide - len(some))] for row in zip(*some, strict=True)]
    return table(*rows)


def in_one_table(homes: list[list[str]]) -> str:
    rows = "".join(f"<tr><td>{line}</td></tr>" for home in homes for line in home)
    return f"<table>{rows}</table>"


SHAPES = {
    "a table for each": lambda homes: "".join(map(box, homes)),
    "a list": lambda homes: f"<ul>{joined(['<br>'.join(home) for home in homes], 'li')}</ul>",
    "a list left open": lambda homes: "<ul>" + "".join(f"<li>{'<br>'.join(h)}" for h in homes),
    "a table left open": lambda homes: (
        "<table>" + "".join(f"<tr><td>{'<br>'.join(home)}" for home in homes)
    ),
    "cells left open": lambda homes: (
        "<table><tr>" + "".join(f"<td>{'<br>'.join(home)}" for home in homes)
    ),
    "columns left open": lambda homes: (
        "<table>"
        + "".join("<tr><td>" + "<td>".join(row) for row in zip(*homes, strict=True))
        + "</table>"
    ),
    "paragraphs left open": lambda homes: "<hr>".join("<p>" + "<p>".join(h) for h in homes),
    "nothing around them": lambda homes: "".join(map(joined, homes)),
    "the lines of one table": in_one_table,
    "side by side": side_by_side,
    "by columns": by_columns,
    "an empty line between": lambda homes: "<br><br>".join("<br>".join(home) for home in homes),
    "a rule between": lambda homes: "<hr>".join("<br>".join(home) for home in homes),
    "a dot between": lambda homes: "<br><br>·<br>".join("<br>".join(home) for home in homes),
    "cells full of empty lines": lambda homes: (
        "<table>"
        + "".join(f"<tr><td><br>{(5 * '<br>').join(h)}</td></tr>" for h in homes)
        + "</table>"
    ),
    "a box for the title": lambda homes: "".join(
        f"<div>{home[0]}</div>{'<br>'.join(home[1:])}<br>" for home in homes
    ),
    "one in each cell": lambda homes: (
        f"<table>{joined([joined(h, 'td') for h in homes], 'tr')}</table>"
    ),
}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (1, 2, 0)])
def test_the_shape_of_a_message_does_not_matter(shape, order):
    homes = [[home[at] for at in order] for home in HOMES]
    found = seen(SHAPES[shape](homes))
    assert [" | ".join(lines).split(" | ") for lines in found] == homes


@pytest.mark.parametrize(
    "shape",
    [
        "a table for each",
        "a list",
        "a list left open",
        "a table left open",
        "cells left open",
        "side by side",
        "by columns",
        "an empty line between",
        "a rule between",
        "a dot between",
        "cells full of empty lines",
    ],
)
def test_what_a_card_says_besides_stays_in_it(shape):
    homes = [
        ["Nouveau", *HOUSE, "Proche des écoles", "Hier, 21:33"],
        ["Exclusivité", *FLAT, "Vue dégagée", "Il y a 3 heures"],
    ]
    assert seen(SHAPES[shape](homes)) == homes


@pytest.mark.parametrize(
    "html",
    [
        "<table><tr><td>{0}<table><tr><td>{1}</table><td>{2}</table>",
        "<table><tr><td>{0}</td></p></li><td>{1}<td>{2}</table>",
        "<table><tr><th>{0}<th>{1}<tr><th>{2}<th></table>",
        "<table><TR><TD><P>{0}<TD><P>{1}<TR><TD><P>{2}</table>",
        "<ol><li>{0}<ul><li>Calme<li>Rare</ul><li>{1}<li>{2}</ol>",
        "<p>Le journal<div>{0}</div><div>{1}</div><div>{2}</div>",
        "<table><tr><th>{0}<td>{1}<th>{2}</table>",
        "<ul><li><p>{0}<li><p>{1}<li><p>{2}</ul>",
        "<table><tr><td><p>{0}<td><p>{1}<td><p>{2}</table>",
        "<table><tr><th><p>{0}<th><p>{1}<th><p>{2}</table>",
        "<table><tr><th><p>{0}<tr><th><p>{1}<tr><th><p>{2}</table>",
    ],
)
@pytest.mark.parametrize("line", ["<br>", "<p>"])
def test_a_tag_that_nobody_closed_ends_where_the_next_begins(html, line):
    found = seen(html.format(*map(line.join, HOMES)))
    assert [lines[:3] for lines in found] == HOMES


@pytest.mark.parametrize("cells", [("td", "td", "td"), ("th", "td", "th"), ("th", "th", "th")])
def test_cells_that_nobody_closed_are_read_by_columns(cells):
    rows = (zip(cells, row, strict=True) for row in zip(*HOMES, strict=True))
    html = "<tr>".join("".join(f"<{cell}>{line}" for cell, line in row) for row in rows)
    assert seen(f"<table><tr>{html}</table>") == HOMES


WITHOUT_AN_END = "img br hr meta link input wbr col area base source"


@pytest.mark.parametrize("tag", WITHOUT_AN_END.split())
def test_a_tag_that_never_has_an_end_holds_nothing(tag):
    rows = ("".join(f"<td>{line}<{tag}>" for line in row) for row in zip(*HOMES, strict=True))
    assert seen(f"<table><tr>{'<tr>'.join(rows)}</table>") == HOMES


def test_tables_one_after_the_other():
    several = by_columns(HOMES[:2]) + by_columns([PLOT, [*HOUSE[:2], "259 500 €"]])
    assert [" | ".join(lines).split(" | ") for lines in seen(several)] == [
        *HOMES,
        [*HOUSE[:2], "259 500 €"],
    ]
    assert seen(joined(HOUSE) + by_columns([FLAT, PLOT])) == HOMES


def test_an_empty_cell_changes_nothing():
    first, *others = zip(*HOMES, strict=True)
    apart = [[one, "", two, "", three] for one, two, three in others]
    assert seen(table([*first], *apart)) == HOMES
    assert seen(table([first[0], "", first[1], "", first[2]], *map(list, others))) == HOMES
    rows = ["Surface", "", "Étage"], ["112 m²", "", "4e"]
    assert seen(box(["Maison", *HOUSE[1:]], table(*rows))) == [
        ["Maison", *HOUSE[1:], "Surface | 112 m² | Étage | 4e"]
    ]


@pytest.mark.parametrize("missing", [(at, line) for at in range(3) for line in (1, 2)])
@pytest.mark.parametrize("space", [[], [""]])
def test_a_home_of_which_a_cell_is_empty_does_not_mix_those_beside_it(missing, space):
    """Without a price, and with no photo nor link, it is not known to be for sale."""
    homes = [
        ["" if (at, number) == missing else line for number, line in enumerate(home)]
        for at, home in enumerate(HOMES)
    ]
    rows = [
        [first, *space, second, *space, third] for first, second, third in zip(*homes, strict=True)
    ]
    assert seen(table(*rows)) == [[*filter(None, home)] for home in homes if home[2]]


MORE_HOMES = [
    *HOMES,
    ["Studio 22 m²", "Trélazé 49800", "82 000 €"],
    ["Terrain 480 m²", "Angers 49000", "118 000 €"],
    ["Maison 91 m²", "Couëron 44220", "231 000 €"],
    ["Appartement 77 m²", "Orvault 44700", "203 000 €"],
]


@pytest.mark.parametrize("wide", [2, 3, 4])
@pytest.mark.parametrize("missing", [(), (0,), (1,), (2,), (5,), (6,), (0, 1), (2, 3)])
@pytest.mark.parametrize("word", ["Vendu", ""])
def test_a_grid_is_read_one_home_after_the_other(wide, missing, word):
    """The last one is alone in its row, or nearly."""
    homes = [
        [*home[:2], word if at in missing else home[2], link(f"{AD}290000000{at}", "Voir")]
        for at, home in enumerate(MORE_HOMES)
    ]
    expected = [[*filter(None, home[:3]), "Voir"] for home in homes]
    assert seen(grid(homes, wide)) == expected
    assert seen(grid(homes, wide, ["Vos nouvelles annonces"])) == expected
    pictured = [[photo(str(at)), *home] for at, home in enumerate(homes)]
    found = cards(grid(pictured, wide))
    assert [card.text.splitlines() for card in found] == expected
    assert [one[-5] for card in found for one in card.photos] == [*"0123456"]
    assert seen(grid([*pictured, *[[""] * 5] * 2 * wide], wide)) == expected  # and empty places


@pytest.mark.parametrize("empty", [[""], ["", ""]])
@pytest.mark.parametrize("after", [(2,), (0, 1, 2, 3, 4), (0, 2, 3), (2, 5)])
def test_an_empty_row_changes_nothing_in_a_grid(empty, after):
    """One cell over all the columns, or as many as there are: it only leaves some space."""
    homes = [*HOMES, MORE_HOMES[3]]
    rows = [[*row] for two in (homes[:2], homes[2:]) for row in zip(*two, strict=True)]
    spaced = [one for at, row in enumerate(rows) for one in (row, *[empty] * (at in after))]
    assert seen(table(*spaced)) == homes


def test_a_column_may_say_a_word_of_its_home_in_each_row():
    homes = [
        ["Maison", "5 pièces", "112 m²", "279 500 €"],
        ["Studio", "1 pièce", "22 m²", "82 000 €"],
    ]
    assert seen(by_columns(homes)) == homes


@pytest.mark.parametrize("home", [[FLAT[0], HOUSE[1]], PLOT[:2]])
@pytest.mark.parametrize("word", ["Vendu", ""])
def test_one_of_two_homes_side_by_side_may_have_no_price(home, word):
    house, other = [*HOUSE, link(PAGE, "Voir")], [*home, word, link(OTHER, "Voir")]
    expected = [[*HOUSE, "Voir"], [*home, *filter(None, [word]), "Voir"]]
    for order in (1, -1):
        assert seen(by_columns([house, other][::order])) == expected[::order]


def test_a_cell_may_hold_a_home_on_one_line():
    house, flat, plot = (" · ".join(home) for home in HOMES)
    sold = " · ".join([FLAT[0], HOUSE[1], "Vendu"])
    assert seen(table([house, flat], [plot, sold])) == [[house], [flat], [plot]]
    assert seen(table([house, sold])) == [[house]]


def test_plots_side_by_side_keep_their_photos():
    """« Terrain » is the name of a figure too, and stands above one, below a price or a photo."""
    plots = [["Terrain", f"{n}20 m²", "Vertou 44120", f"{n}6 000 €"] for n in (4, 5, 6, 7)]
    expected = [["Terrain | " + size, *lines] for _, size, *lines in plots]
    assert seen(grid(plots, 2)) == expected
    pictured = [[photo(str(at)), *home] for at, home in enumerate(plots)]
    found = cards(grid(pictured, 2))
    assert [card.text.splitlines() for card in found] == expected
    assert [one[-5] for card in found for one in card.photos] == [*"0123"]
    homes = [["Maison", "112 m²", *HOUSE[1:]], ["Studio", "22 m²", *FLAT[1:]]]
    assert seen(grid([*homes, *plots], 2)) == [*homes, *expected]


def test_a_row_may_say_two_prices_of_a_home():
    house, flat = ["Maison 112 m²", "299 000 €", "279 500 €"], ["Studio 22 m²", "82 000 €", ""]
    assert seen(table(house, flat)) == [house, [" | ".join(flat[:2])]]
    flat[2] = "79 000 €"
    assert seen(table(["Bien", "Avant", "Prix"], house, flat)) == [house, flat]


@pytest.mark.parametrize(
    "last", [("Ville", "Rezé 44400", "Trélazé 49800"), ("État", "Bon", "Neuf")]
)
def test_two_homes_may_be_compared_line_by_line(last):
    rows = [
        ["Type", "Appartement", "Studio"],
        ["Prix", "189 000 €", "82 000 €"],
        ["Surface", "64 m²", "22 m²"],
        [*last],
    ]
    for count in (3, 4):
        homes = [list(home) for home in zip(*rows[:count], strict=True)]
        assert seen(table(*rows[:count])) == homes[1:]


@pytest.mark.parametrize("between", [" ", " - ", " | ", ", ", "", " et ", "<span> </span>"])
def test_homes_may_follow_each_other_on_one_line(between):
    """Some short messages have no line at all: each link is that of the words after it."""
    pages = [f"{HIDDEN}{n}" for n in range(3)]
    whole = [link(page, " ".join(home)) for page, home in zip(pages, HOMES, strict=True)]
    title = [
        link(page, h[0]) + " ".join(["", *h[1:]]) for page, h in zip(pages, HOMES, strict=True)
    ]
    halves = [
        f"{link(page, h[0])} {link(page, ' '.join(h[1:]))}"
        for page, h in zip(pages, HOMES, strict=True)
    ]
    for written, count in product((whole, title, halves), (2, 3)):
        found = cards(f"<div><p>{between.join(written[:count])}</p><p>À très vite</p></div>")
        for card, page, home in zip(found, pages[:count], HOMES, strict=False):
            assert (card.url, card.alone, card.text.count("\n")) == (page, True, 0)
            assert card.text.startswith(" ".join(home))
            assert not any(line in card.text for other in HOMES if other != home for line in other)


def test_a_line_before_homes_on_one_line_is_not_about_them():
    pages = [link(f"{HIDDEN}{n}", " ".join(home)) for n, home in enumerate(HOMES)]
    html = f"<h1>Trois annonces</h1><p>{' '.join(pages)}</p><p>{link(HIDDEN, 'Mes alertes')}</p>"
    assert seen(html) == [[" ".join(home)] for home in HOMES]


@pytest.mark.parametrize("wrap", ["{}", link("https://click.leboncoin.fr/?qs=a", "{}")])
def test_several_homes_on_a_line_that_nothing_cuts_are_said_to_be_several(wrap):
    line = wrap.format(" ".join(line for home in HOMES[:2] for line in home))
    [card] = cards(f"<p>{line}</p>")
    assert not card.alone
    [one, other] = cards(f"<p>{line}</p>{box(PLOT)}")
    assert (one.alone, other.alone) == (False, True)


@pytest.mark.parametrize(
    "more",
    [
        ["299 000 €"],
        ["soit 1 250 €/mois"],
        ["2 495 €/m²"],
        ["honoraires 12 500 €"],
        ["299 000 €", "soit 1 250 €/mois"],
        ["112 m² habitables", "terrain 450 m²"],
    ],
)
def test_the_amounts_of_one_home_are_not_those_of_several(more):
    """Each in a link of its own."""
    words = [" ".join(HOUSE[:2]), *more, HOUSE[2]]
    line = " ".join(link(f"{HIDDEN}{n}", one) for n, one in enumerate(words))
    for written in (line, " ".join(words)):
        [card] = cards(f"<p>{written}</p>")
        assert card.alone
        assert card.text.split() == " ".join(words).split()


def test_the_words_of_a_line_with_one_price_stay_together():
    line = " ".join(
        link(f"{HIDDEN}{n}", one) for n, one in enumerate(["Maison 5", "pièces", *HOUSE])
    )
    assert seen(f"<p>{line}</p>") == [[" ".join(["Maison 5 pièces", *HOUSE])]]


@pytest.mark.parametrize("between", ["\n\n", "\n----------\n", "\n"])
def test_a_message_without_any_tag_is_cut_the_same_way(between):
    text = between.join("\n".join([*home, f"{AD}290000000{n}"]) for n, home in enumerate(HOMES))
    assert [card.text.splitlines() for card in cards(text=text)] == HOMES
    assert [card.url for card in cards(text=text)] == [f"{AD}290000000{n}" for n in range(3)]


def test_the_links_of_a_text_may_all_be_at_its_end():
    homes = [[*home, f"Voir l'annonce [{n}]"] for n, home in enumerate(HOMES, 1)]
    at_the_end = [f"[{n}] {AD}290000000{n}" for n in range(1, 4)]
    found = cards(text="\n".join([*("\n".join([*one, ""]) for one in homes), *at_the_end]))
    assert [card.text.splitlines() for card in found] == [
        [*home, "Voir l'annonce"] for home in HOMES
    ]
    assert [card.url for card in found] == [f"{AD}290000000{n}" for n in range(1, 4)]


def test_a_line_that_was_cut_is_read_whole():
    """Many senders cut the lines of a text at each seventieth letter or so."""
    cut = [
        "Maison 5 pièces 112 m² avec une belle cuisine ouverte sur le jardin,",
        "3 chambres et un bureau, dans une impasse au calme et sans vis-à-vis",
        "proche des écoles",
    ]
    assert seen(text="\n".join([*cut, *HOUSE[1:], "", *FLAT])) == [
        [" ".join(cut), *HOUSE[1:]],
        FLAT,
    ]
    whole = "Appartement 3 pièces de 64 m² au dernier étage avec une belle vue."
    for lines in (
        [whole, "3 chambres"],
        [whole, "calme et lumineux"],
        [f"{whole[:-1]} dégagée", "Calme"],
        ["Studio", "calme"],
    ):
        assert seen(text="\n".join([*lines, *HOUSE[1:]])) == [[*lines, *HOUSE[1:]]]
    page = f"{AD}2900000001?utm_source=alerte&utm_medium=courriel"
    assert seen(text="\n".join([*HOUSE, f"Voir : {page}", "calme"])) == [[*HOUSE, "Voir", "calme"]]


OPEN = ", de et à avec sur du des le les la un une en pour par dont environ"


@pytest.mark.parametrize("word", OPEN.split())
def test_a_line_that_ends_with_such_a_word_goes_on(word):
    above = f"Maison de 5 pièces au calme, cuisine ouverte et grand jardin {word}"
    for below in ("112 m²", "Loire"):
        assert seen(text="\n".join([above, below, *HOUSE[1:]])) == [
            [f"{above} {below}", *HOUSE[1:]]
        ]


@pytest.mark.parametrize("around", ["({})", "[{}]", "<{}>", "( {} )", "{}"])
def test_an_address_goes_with_what_is_around_it(around):
    [card] = cards(text="\n".join([*HOUSE, f"Voir l'annonce {around.format(PAGE)}"]))
    assert (card.text.splitlines(), card.url) == ([*HOUSE, "Voir l'annonce"], PAGE)


@pytest.mark.parametrize("sign", "-–—|:·•*<>=_~")
def test_the_signs_around_a_line_are_not_read(sign):
    assert seen(text="\n".join(f"{sign} {line} {sign}" for line in HOUSE)) == [HOUSE]


def test_the_text_of_a_message_is_read_when_its_html_shows_nothing():
    assert seen("<p>Votre messagerie n'affiche pas ce message.</p>", "\n".join(HOUSE)) == [HOUSE]


def test_a_rule_parts_more_than_an_empty_line():
    homes = [["Nouveau", *HOUSE, "Calme"], ["Exclusivité", *FLAT, "Lumineux"]]
    assert seen(text="\n-----\n".join("\n\n".join(home) for home in homes)) == homes
    assert seen("<hr>".join("<br><br>".join(home) for home in homes)) == homes
    # « -- » is hardly one.
    assert seen(text="\n\n\n".join("\n--\n".join(home) for home in homes)) == homes


def test_an_empty_word_is_no_empty_line():
    html = f"<p>{HOUSE[0]}</p><span></span>{joined(HOUSE[1:])}{joined(FLAT)}{joined(PLOT)}"
    assert seen(html) == HOMES


def test_a_listing_of_one_line_has_the_lines_beside_it():
    lines = ["Nouveau", " ".join(HOUSE), "Calme"]
    assert seen(box(lines)) == [lines]
    homes = [[" ".join(home)] for home in HOMES]
    assert seen(joined(["Exclusivités", *(home[0] for home in homes), "Des envies ?"])) == homes


def test_a_description_at_the_end_is_that_of_the_last_listing():
    about = "Une maison de 1930 à deux pas du marché, avec une belle pièce de vie sur le jardin."
    assert seen(box(HOUSE) + box([*FLAT, about])) == [HOUSE, [*FLAT, about]]
    assert seen(joined([*HOUSE, about])) == [[*HOUSE, about]]
    assert seen(f"{photo('a')}{joined(HOUSE)}<div>{joined([about, 'Voir'])}</div>") == [
        [*HOUSE, about, "Voir"]
    ]


def test_a_listing_ends_with_what_is_not_about_it():
    line = "Rubrique"
    assert seen("<br>".join([line, "Bonjour,", *HOUSE, "Se désabonner", line])) == [HOUSE]


def test_no_listing_goes_over_what_the_user_looks_for():
    search = "<p>Maison de la semaine</p><p>Votre recherche : Nantes</p>"
    assert seen(search + joined(HOUSE) + joined(FLAT)) == [HOUSE, FLAT]
    assert seen(search + joined(HOUSE)) == [HOUSE]
    assert seen("<p>Vos critères</p>" + search + joined(HOUSE)) == [HOUSE]


def test_a_line_about_another_home_is_a_heading():
    assert seen(joined([HOUSE[0], *FLAT])) == [FLAT]


@pytest.mark.parametrize("page", [f"{AD}290000000", "https://clic.example/?qs=a"])
def test_a_button_ends_a_listing_that_has_nothing_around_it(page):
    """Without it, « Terrain 450 m² » could be the end of the listing above."""
    homes = [
        ["Terrain 450 m²", *reversed(HOUSE), "Voir"],
        [*reversed(FLAT), "Voir"],
        ["Terrain 900 m²", "259 500 €", *HOUSE[:2], "Voir"],
        ["84 000 €", "Studio 22 m²", "Angers 49000", "Voir"],
    ]
    linked = [[*lines, link(f"{page}{n}", end)] for n, (*lines, end) in enumerate(homes)]
    assert seen("".join(map(joined, linked))) == homes


@pytest.mark.parametrize(
    "ends",
    [
        ("5 pièces", "3 pièces"),
        ("3 chambres", "2 chambres"),
        ("112 m²", "64 m²"),
        ("112 m² habitables", "64 m² habitables"),
        ("1,2 ha", "2,4 ha"),
        ("Nantes 44000", "Nantes 44300"),
        ("Avrillé (49)", "Avrillé (85)"),
        ("Paris 15e", "Paris 11e"),
    ],
)
def test_what_is_said_twice_is_said_of_two_listings(ends):
    """« 5 pièces » could be the first line of the second one, that says « 3 pièces » too."""
    homes = [["Maison", "279 500 €", ends[0]], ["Maison", "189 000 €", ends[1]]]
    assert seen("".join(map(joined, homes))) == homes
    assert seen(photo("a") + "".join(map(joined, homes))) == homes


@pytest.mark.parametrize("page", [f"{AD}290000000", "https://clic.example/?qs=a"])
def test_two_links_are_those_of_two_listings(page):
    homes = [["Maison", "279 500 €"], ["Maison", "189 000 €"]]
    linked = [[*home, link(f"{page}{n}", photo(f"home{n}"))] for n, home in enumerate(homes)]
    html = "".join(joined([link(f"{page}{n}", one[0]), *one[1:]]) for n, one in enumerate(linked))
    assert seen(html) == homes
    assert photos(html) == [(f"https://photos.example/home{n}.jpg",) for n in range(2)]


@pytest.mark.parametrize("town", FLAT[1:2] + HOUSE[1:2])
@pytest.mark.parametrize("word", ["Vendu", "Prix sur demande"])
def test_two_listings_of_the_site_are_two_cards_even_without_a_price(town, word):
    """A plot and a flat say nothing that the other denies."""
    homes = [[*PLOT[::2], HOUSE[1], "Voir"], [FLAT[0], word, town, "Voir"]]
    for order in (1, -1):
        linked = [
            [link(f"{AD}290000000{n}", home[0]), *home[1:-1], link(f"{AD}290000000{n}", home[-1])]
            for n, home in enumerate(homes[::order])
        ]
        pictured = [[photo(str(n)), *home] for n, home in enumerate(linked)]
        for shown in (joined, box):
            assert seen("".join(map(shown, pictured))) == homes[::order]


def test_each_link_to_a_listing_may_have_a_number_of_its_own():
    def to(home: int, at: int) -> str:
        return f"https://clic.example/r?id={home}{at}&u={quote(f'{AD}290000000{home}', safe='')}"

    for order in ((1, 2, 3, 3), (1, 1, 2, 2)):
        homes = [
            [link(to(n, at), line) for at, line in zip(order, (photo("a"), *home), strict=True)]
            for n, home in enumerate(HOMES)
        ]
        assert seen("".join(map(joined, homes))) == HOMES
    # Two addresses, for a home that says two areas already: nothing says that it is two homes.
    homes = [["Maison 112 m²", "450 m²", *HOUSE[1:]], ["Appartement 64 m²", "12 m²", *FLAT[1:]]]
    linked = [
        [
            link(to(n, 1), title),
            link(to(n, 1), photo("a")),
            *lines,
            link(to(n, 2), "Voir"),
            link(to(n, 2), "Contacter"),
        ]
        for n, (title, *lines) in enumerate(homes)
    ]
    assert seen("".join(map(joined, linked))) == [[*home, "Voir", "Contacter"] for home in homes]


def test_the_name_of_a_town_may_be_shortened_elsewhere_in_a_listing():
    names = "Sainte-Luce-sur-Loire 44980", "Sainte-Luce"
    for one, other in (names, names[::-1]):
        homes = [
            ["Maison 112 m²", one, "450 m²", "279 500 €", other],
            ["Maison 91 m²", one, "380 m²", "231 000 €", other],
        ]
        assert seen("".join(map(box, homes))) == homes


def test_an_area_may_be_rounded_elsewhere_in_a_listing():
    homes = [
        ["Maison 87 m²", "279 500 €", "Surface : 87,5 m²"],
        ["Appartement 64 m²", "189 000 €", "Surface : 64,2 m²"],
    ]
    assert seen("".join(map(joined, homes))) == homes


@pytest.mark.parametrize("count", [2, 3])
def test_the_last_listing_ends_with_the_button_that_ends_the_others(count):
    """What follows would hold more than the title of its own, that a line cuts from the rest."""
    homes = [
        ["-" * 9, f"{title}, {town}", "-" * 9, price, "Voir", f"{AD}290000000{at}"]
        for at, (title, town, price) in enumerate(HOMES[:count])
    ]
    more = [
        "-" * 9,
        "Clisson",
        "Un appartement ancien",
        "Une maison ancienne",
        "Tout",
        "https://a.example/b",
    ]
    found = cards(text="\n".join(line for lines in (*homes, more) for line in lines))
    assert [card.text.splitlines() for card in found] == [
        [f"{title}, {town}", price, "Voir"] for title, town, price in HOMES[:count]
    ]
    assert [card.url for card in found] == [f"{AD}290000000{at}" for at in range(count)]


def test_a_button_that_a_listing_has_twice_does_not_end_it():
    homes = [
        [link(f"{AD}290000000{at}", "Voir"), *home, link(f"{AD}290000000{at}", "Voir")]
        for at, home in enumerate(HOMES)
    ]
    assert seen("".join(map(box, homes))) == [["Voir", *home, "Voir"] for home in HOMES]
    assert seen(box(homes[0])) == [["Voir", *HOUSE, "Voir"]]
    homes = [[title, button, *lines] for button, title, *lines in homes]
    assert seen("".join(map(joined, homes))) == [
        [title, "Voir", *lines, "Voir"] for title, *lines in HOMES
    ]


def test_listings_do_not_all_end_with_the_same_button():
    buttons = [["Voir"], ["Contacter"], ["Voir", "Contacter"]]
    homes = [[*home, *names] for home, names in zip(HOMES, buttons, strict=True)]
    linked = [
        [*home, *(link(f"{AD}290000000{n}", name) for name in names)]
        for n, (home, names) in enumerate(zip(HOMES, buttons, strict=True))
    ]
    assert seen("".join(map(box, linked))) == homes


def test_the_last_listing_ends_before_the_name_of_another_town():
    boxes = [[*home, link(f"{PAGE}{at}", "Voir")] for at, home in enumerate(HOMES)]
    boxes[-1].append("Clisson")
    html = "".join(f"<div>{joined(home)}</div><div>Proche écoles</div>" for home in boxes)
    assert seen(html)[-1] == [*PLOT, "Voir"]


def test_what_follows_the_address_of_the_only_listing_is_about_it():
    for home in (HOUSE, HOUSE[1:]):  # a town, a price and a link make a listing
        [card] = cards(text="\n".join([*home, "https://clic.example/?qs=a", "Agence du Port"]))
        assert card.text.splitlines() == [*home, "Agence du Port"]


def test_a_listing_may_have_more_lines_than_the_others_at_its_end():
    homes = [[*HOUSE, "Calme"], [*FLAT, "Lumineux", "Rare"]]
    assert seen("".join(map(box, homes))) == homes
    pictured = [link(PAGE, photo("a")), *HOUSE, link(PAGE, "Voir"), "Calme"]
    assert seen(box(pictured)) == [[*HOUSE, "Voir", "Calme"]]


@pytest.mark.parametrize("after", [[], ["Annonce suivie"], ["Annonce suivie", "Prix ferme"]])
def test_after_its_button_the_last_listing_has_no_more_lines_than_the_others(after):
    homes = [[*home, link(f"{AD}290000000{at}", "Voir"), *after] for at, home in enumerate(HOMES)]
    more = ["Des envies d'ailleurs ?", "La vie au bord de l'eau", "Un jardin en ville"]
    assert seen(joined([line for home in homes for line in home] + more)) == [
        [*home, "Voir", *after] for home in HOMES
    ]
    texts = [
        "\n".join([home[0], "", *home[1:], "", "Voir", f"{AD}290000000{at}", *after])
        for at, home in enumerate(HOMES)
    ]
    assert seen(text="\n\n".join(["\n-----\n".join(texts), *more])) == [
        [*home, "Voir", *after] for home in HOMES
    ]


@pytest.mark.parametrize("wrap", ["{}", link(PAGE, "{}"), link("https://a.fr", "{}")])
def test_the_old_price_of_a_home_and_the_new_one_are_those_of_one_listing(wrap):
    prices = ["299 000 €", "279 500 €"]
    for linked in ([*map(wrap.format, prices)], [prices[0], wrap.format(prices[1])]):
        home = ["Maison 5 pièces 112 m²", *linked, "Nantes 44300"]
        assert seen(joined(home) + joined(FLAT)) == [[home[0], *prices, home[-1]], FLAT]


@pytest.mark.parametrize("shape", ["a table for each", "nothing around them"])
def test_a_price_beside_a_title_is_not_the_new_one_of_the_listing_above(shape):
    homes = [
        ["Maison ancienne", "Vertou 44120", "250 000 €"],
        ["310 000 € · Maison récente", "Vertou 44120"],
    ]
    assert seen(SHAPES[shape](homes)) == homes


def test_the_homes_of_a_new_building_are_one_listing():
    building = [
        "Programme neuf Les Tilleuls",
        "Angers 49000",
        "T2 dès 214 000 €",
        "T3 dès 289 000 €",
    ]
    assert seen(box(building) + box(HOUSE)) == [building, HOUSE]


def test_a_description_with_a_price_is_that_of_the_listing_above():
    about = "Cette maison de 1930 a été rénovée pour 48 000 €. Elle garde tout son charme."
    assert seen(joined([*HOUSE, about]) + joined(FLAT)) == [[*HOUSE, about], FLAT]


def test_a_description_above_a_title_is_not_that_of_the_listing_before():
    abouts = [
        "Une maison de 1930 à deux pas du marché, avec une belle pièce de vie de 42 m².",
        "Un appartement au dernier étage, avec un balcon de 6 m² et une vue sur les toits.",
    ]
    html = "".join(
        joined([about, *home]) for about, home in zip(abouts, (HOUSE, FLAT), strict=True)
    )
    assert seen(html) == [[abouts[0], *HOUSE], FLAT]


def test_what_stands_between_two_links_to_a_listing_is_about_it():
    page = f"{AD}2900000001"
    home = [link(page, HOUSE[0]), *HOUSE[1:], "Le Port, Vertou", link(page, "Voir")]
    [first, second] = seen(joined(home) + joined([*FLAT, link(f"{AD}2900000002", "Voir")]))
    assert first == [*HOUSE, "Le Port, Vertou", "Voir"]
    assert second == [*FLAT, "Voir"]
    home = [link(PAGE, HOUSE[0]), HOUSE[2], "Garage 15 000 €", HOUSE[1], link(PAGE, "Voir")]
    [first, second] = seen(joined(home) + joined([link(OTHER, FLAT[0]), *FLAT[1:]]))
    assert first == [HOUSE[0], HOUSE[2], "Garage 15 000 €", HOUSE[1], "Voir"]
    assert second == FLAT


def test_a_town_is_told_from_the_next_even_when_two_have_its_name():
    homes = [["Avrillé", *FLAT[::2]], ["Clisson", *HOUSE[::2]], ["Avrillé", *PLOT[::2]]]
    assert seen("".join(map(joined, homes))) == homes


@pytest.mark.parametrize(
    "names",
    [
        ["Sainte-Luce", "Sainte-Luce-sur-Loire (44980)"],
        ["Saint-Denis", "Saint-Denis-en-Val 45560"],  # the name of large towns too
        ["AVRILLÉ", "Avrillé (49)"],
    ],
)
def test_a_short_name_of_a_town_is_not_another_town(names):
    for both in (names, names[::-1]):
        home = [*both, "Maison 112 m²", "279 500 €"]
        assert seen(joined(home) + joined(FLAT)) == [home, FLAT]


@pytest.mark.parametrize("title", ["49 - ANGERS", "ANGERS", "Angers (49)"])
def test_the_name_of_a_large_town_nearby_does_not_cut_a_listing(title):
    homes = [
        [FLAT[0], "189 000 € · Rezé 44400"],
        [title, "279 500 € · Trélazé 49800"],
        [PLOT[0], "96 000 € · Vertou 44120"],
    ]
    linked = [[link(f"{AD}290000000{n}", one), two] for n, (one, two) in enumerate(homes)]
    assert seen("".join(map(box, linked))) == homes


STREETS = (
    "rue avenue av boulevard bd place quai allée chemin impasse cours square route passage"
    " esplanade faubourg"
)


@pytest.mark.parametrize(
    "street", [*(f"12 {one}" for one in STREETS.split()), "3 bis rue", "4ter, rue"]
)
def test_the_address_of_an_agency_is_not_the_town_of_the_home(street):
    homes = [home[::2] for home in HOMES]
    text = "\n\n".join(map("\n".join, [*homes, [f"Le journal, {street} des Lilas, 44400 Rezé"]]))
    assert seen(text=text) == homes
    home = [*HOUSE, f"{street} des Lilas, 44400 Rezé"]
    assert seen(box(home)) == [home]


def test_a_logo_in_a_row_of_its_own_does_not_cut_a_listing():
    logo = '<img src="https://photos.example/agences/12.png" width="90" height="40">'
    rows = [[photo(f"home{n}"), logo, *home] for n, home in enumerate(HOMES)]
    found = cards(in_one_table(rows))
    assert [card.text.splitlines() for card in found] == HOMES
    assert [card.photos for card in found] == [
        (f"https://photos.example/home{n}.jpg",) for n in range(3)
    ]


@pytest.mark.parametrize(
    "picture",
    [
        'src="https://photos.example/pixel" height="20"',
        'src="https://photos.example/spacer" height="20"',
        'src="https://photos.example/separateur" height="20"',
        'src="https://photos.example/blank" height="20"',
        'src="https://photos.example/transparent" height="20"',
        'src="https://photos.example/line" height="20"',
        'src="https://photos.example/ligne" height="20"',
        'src="https://photos.example/vide.gif" height="20"',
        'src="https://photos.example/1.png" width="2" height="20"',
        'height="20"',
    ],
)
def test_a_picture_made_to_leave_space_is_an_empty_line(picture):
    space = f"<img {picture}>"
    homes = [[*HOUSE, "Calme"], ["Lumineux", *FLAT], [*PLOT, "Viabilisé"]]
    assert seen(in_one_table([[*home, space] for home in homes])) == homes


def test_a_heading_belongs_to_no_listing():
    html = f"<p>Baisses de prix</p>{box(HOUSE)}{box(FLAT)}<p>Exclusivités</p>{box(PLOT)}"
    assert seen(html) == HOMES
    for html in (joined(HOUSE) + joined(FLAT), box(HOUSE) + box(FLAT)):
        assert seen(f"<p>En vedette</p>{html}<p>En vedette</p>") == [HOUSE, FLAT]


def test_a_listing_in_two_boxes_is_not_lost():
    """Even when all the others have one."""
    home = ["Maison 90 m²", "Clisson 44190", "240 000 €"]
    html = "".join(map(box, [HOUSE, FLAT[:1], FLAT[1:], PLOT, home]))
    assert seen(html) == [HOUSE, FLAT, PLOT, home]


@pytest.mark.parametrize(
    "advert",
    [
        ["Extension de 40 m²", "62 000 €"],
        ["T3 dès 264 000 €"],
        ["Avrillé, dès 264 000 €"],
        ["Votre T3 à partir de 264 000 €"],
        ["Une maison de 90 m² se vend 264 000 € à Angers"],
        [photo("a"), "Véranda sur mesure", "12 900 €"],
        [photo("a"), "12 900 €", photo("b")],
    ],
)
def test_an_advert_with_a_price_is_no_listing(advert):
    assert seen("".join(map(box, [HOUSE, advert, *HOMES[1:]]))) == HOMES


def test_a_home_of_a_new_building_may_be_alone():
    for home in (["Appartement neuf", "Dès 264 000 €"], ["Avrillé, T3", "Dès 264 000 €"]):
        assert seen(box(HOUSE) + box(home)) == [HOUSE, home]


@pytest.mark.parametrize("price", ["Prix : nous consulter", "Voir l'annonce"])
def test_a_home_without_a_price_is_a_listing_too(price):
    homes = [[line, link(f"{AD}290000000{n}")] for n, line in enumerate(["Maison 90 m²"] * 3)]
    html = box(HOUSE) + box([*homes[0], price]) + box(FLAT)
    assert [lines[0] for lines in seen(html)] == [HOUSE[0], "Maison 90 m²", FLAT[0]]


@pytest.mark.parametrize("amount", ["Prix : nous consulter", "850 €/mois", "Bouquet 45 000 €"])
def test_an_amount_that_is_no_price_makes_a_listing_too(amount):
    homes = [[f"Maison {area} m²", "Vertou 44120", amount] for area in (90, 95)]
    assert seen(box(homes[0]) + box(homes[1])) == homes
    assert seen(joined(homes[0]) + joined(homes[1])) == homes


def test_two_homes_without_a_price_are_two_listings():
    homes = [[f"Maison {name}", "Vertou 44120", "Prix sur demande"] for name in ("A", "B")]
    assert seen("".join(map(box, homes))) == homes


def test_a_price_and_a_link_to_a_listing_are_enough():
    home, hidden = ["Coup de cœur à saisir", "319 000 €", "Voir"], "https://clic.example/?qs=a"
    pictured = [link(hidden, photo("a")), *home[:2], link(hidden, "Voir")]
    for lines in ([*home[:2], link(PAGE, "Voir")], pictured):
        assert seen(box(HOUSE) + box(lines) + box(FLAT)) == [HOUSE, home, FLAT]


@pytest.mark.parametrize(
    "words",
    [
        "Maison",
        "Terrain",
        "Garage",
        "Propriété",
        "5 pièces",
        "3 chambres",
        "112 m²",
        "112 m² habitables",
        "450 m² de terrain",
        "1,2 ha",
        "Au calme d'une impasse, cette maison de 1998 offre une belle pièce de vie.",
    ],
)
def test_a_word_of_a_home_a_town_and_a_price_make_a_listing(words):
    home = [words, "Vertou 44120", "96 000 €"]
    assert seen(box(HOUSE) + box(home)) == [HOUSE, home]


def test_a_home_with_a_photo_and_no_price_is_a_listing_too():
    for home in (["Maison 90 m²"], ["90 m²", "Vertou 44120"], ["Maison", "3 chambres"]):
        assert seen(box(HOUSE) + box([photo("a"), *home]) + box(FLAT)) == [HOUSE, home, FLAT]
        assert seen(box(HOUSE) + box(home) + box(FLAT)) == [HOUSE, FLAT]
    for words in ("Une maison connectée", "Nos bureaux à Vertou", "20 m² de plus"):
        assert seen(box(HOUSE) + box([photo("a"), words]) + box(FLAT)) == [HOUSE, FLAT]


def test_searches_that_the_site_proposes_are_no_listings():
    searches = ["Achat maison Nantes", "Vente appartement Rezé", "Terrain à vendre Vertou"]
    assert seen("".join(map(box, HOMES)) + joined(searches)) == HOMES
    assert seen("".join(map(joined, HOMES)) + box(searches)) == HOMES


@pytest.mark.parametrize(
    "search",
    [
        "Votre recherche : maison, Nantes, 100 m² min, 300 000 € max",
        "Maison, Nantes, 100 m² min, 300 000 € max",
        "Vous cherchez une maison à Nantes, 279 500 €",
        "Vos critères : maison, Nantes, 279 500 €",
        "Mon alerte : maison, Nantes, 279 500 €",
        "Alerte « Maison Nantes 279 500 € » : votre alerte du jour",
    ],
)
@pytest.mark.parametrize("shape", ["a table for each", "nothing around them"])
def test_what_the_user_looks_for_is_no_listing(search, shape):
    assert seen(f"<p>{search}</p>{SHAPES[shape](HOMES)}") == HOMES


def test_a_search_of_the_site_leads_elsewhere_than_the_listings():
    page = "https://www.leboncoin.fr/recherche?ville=Vertou"
    search = ["Maisons à Vertou", "Maison 4 pièces à 240 000 €", link(page, "Voir")]
    homes = [[*home, link(f"{AD}290000000{n}", "Voir")] for n, home in enumerate(HOMES)]
    assert seen("".join(map(box, [*homes, search]))) == [[*home, "Voir"] for home in HOMES]
    hidden = [[*home, link(f"https://clic.example/{n}", "Voir")] for n, home in enumerate(HOMES)]
    assert len(seen("".join(map(box, [*hidden, search])))) == 4  # where are the listings?


def test_a_search_of_the_site_is_known_by_its_address():
    """« 49000 » is a postcode, and « 123456 » the number of a listing."""
    names = {
        "immobilier-vente-maison-angers-49000": 0,
        "maison-angers-123456": 1,
        "maison-angers-49000-123456": 1,
        "maison-123456-angers-49000": 1,
    }
    for name, count in names.items():
        page = f"https://immobilier.lefigaro.fr/annonces/{name}"
        assert len(cards(f"<p>{link(page, 'Achat maison Angers')}</p>", portal="figaro")) == count


def test_what_the_user_looks_for_leads_nowhere():
    search = "<p><a name='haut'></a>Maison à Nantes, 250 000 €</p>"
    homes = [[*home, link(f"{AD}290000000{n}", "Voir")] for n, home in enumerate(HOMES)]
    assert len(seen(search + "".join(map(box, homes)))) == 3
    assert len(seen(search + "".join(map(box, HOMES)))) == 4  # or is it a listing?
    pictured = box(["Maison à Nantes, 250 000 €"], photo("a"))
    assert len(seen(pictured + "".join(map(box, homes)))) == 4


def test_listings_that_can_not_be_told_apart_are_one_card():
    text = "Une maison à Nantes à 279 500 €, un appartement à Rezé à 189 000 €, un terrain."
    assert seen(f"<p>{text}</p>") == [[text]]
    several = ["Maison 112 m²", "Appartement 64 m²", "Terrain 620 m²", "Maison 90 m²", "279 500 €"]
    assert seen(joined(several)) == [several]
    assert [card.alone for card in cards(joined(several))] == [False]
    assert [card.alone for card in cards("".join(map(box, HOMES)))] == [True] * 3
    grid = [
        ["Maison", "Studio"],
        ["Nantes", "Rezé"],
        ["279 500 €", "99 000 €"],
        ["112 m²", "18 m²"],
    ]
    copied = ["\n".join(column) for column in grid]
    assert cards(text="\n\n".join(copied))[0].text == "\n".join(copied)


def test_sentences_with_a_price_are_listings_when_there_is_nothing_else():
    homes = [
        ["Une maison de 5 pièces à Nantes, à 279 500 €. Elle a un jardin."],
        ["Un appartement de 3 pièces à Rezé, à 189 000 €. Il a un balcon."],
    ]
    assert seen("".join(map(joined, homes))) == homes


# ---- In their order, once ----


def test_the_same_listing_twice_is_one_card():
    first, second = [*HOUSE, link(f"{AD}2900000001")], [*FLAT, link(f"{AD}2900000002")]
    again = ["Encore disponible", *first]
    assert [lines[0] for lines in seen("".join(map(box, [first, second, again])))] == [
        HOUSE[0],
        FLAT[0],
    ]
    assert seen("".join(map(box, [HOUSE, FLAT, HOUSE]))) == [HOUSE, FLAT]
    twice = f"<div>{photo('a')}{joined(first)}</div>" * 2
    assert photos(twice + box(FLAT)) == [("https://photos.example/a.jpg",), ()]


def test_no_more_listings_than_any_site_sends():
    homes = [[f"Maison 5 pièces {90 + n} m²", *HOUSE[1:]] for n in range(MOST + 20)]
    assert seen("".join(map(box, homes))) == homes[:MOST]


@pytest.mark.parametrize(
    "html",
    [
        "",
        "Bienvenue !",
        "<p>Bienvenue ! Vos alertes vous attendent.</p>",
        "<p>Confirmez votre alerte « Maison, Nantes, 300 000 € max »</p>",
        "<p>Votre crédit dès 1 245 €/mois</p><p>Assurez votre maison à Nantes</p>",
        "<p>Passer à 250 000 €</p>",
    ],
)
def test_a_message_without_a_listing_has_no_card(html):
    assert cards(html) == ()


# ---- What a reader sees ----


@pytest.mark.parametrize(
    "hidden",
    [
        '<p style="display:none">{}</p>',
        '<p style="DISPLAY : NONE !important">{}</p>',
        '<div style="mso-hide:all"><p>{}</p></div>',
        '<div style="max-height:0;overflow:hidden"><p>{}</p></div>',
        '<div style="height:0px;overflow:hidden"><p>{}</p></div>',
        '<p style="visibility:hidden">{}</p>',
        '<p style="opacity:0">{}</p>',
        '<p style="font-size:0">{}</p>',
        '<p style="font-size:1px;color:#fff">{}</p>',
        '<p style="font:0/0 a">{}</p>',
        "<p hidden>{}</p>",
        "<!-- <p>{}</p> -->",
        "<!--[if mso]><p>{}</p><![endif]-->",
        '<style>.mobile {{ display: none }}</style><p class="mobile">{}</p>',
        '<style>p.a, td#b {{ display: none }}</style><p id="b">{}</p>',
        '<style>p.a, td#b {{ display: none }}</style><p class="a">{}</p>',
        '<style>/* small */ .m {{ display: none }}</style><p class="m">{}</p>',
        '<p style="font-size:0.1px">{}</p>',
        '<p style="max-height:0.0%">{}</p>',
        "<style>{}</style>",
        "<script>{}</script>",
        "<template><p>{}</p></template>",
        "<title>{}</title>",
        "<select><option>{}</option></select>",
        "<textarea>{}</textarea>",
    ],
)
def test_what_is_hidden_is_not_read(hidden):
    words = hidden.format("Loyer : 999 €")
    assert seen(box([HOUSE[0], words, *HOUSE[1:]]) + box(FLAT)) == [HOUSE, FLAT]


@pytest.mark.parametrize(
    "shown",
    [
        '<p style="display:block">{}</p>',
        '<p style="max-height:20px">{}</p>',
        '<p style="height:0">{}</p>',
        '<p style="font-size:14px">{}</p>',
        '<p style="font:bold 14px Arial">{}</p>',
        '<style>@media (max-width: 600px) {{ .b {{ display: none }} }}</style><p class="b">{}</p>',
        '<style>.c .b {{ display: none }}</style><p class="b">{}</p>',
        '<style>.c .b {{ display: none }}</style><p class="c">{}</p>',
        '<style>.b {{ display: none }}</style><p class="b" style="display:block">{}</p>',
        "<!--[if !mso]><!--><p>{}</p><!--<![endif]-->",
        '<span style="mso-hide:all">{}</span>',
    ],
)
def test_what_is_shown_is_read(shown):
    words = shown.format("Vue dégagée")
    assert seen(box([HOUSE[0], words, *HOUSE[1:]]) + box(FLAT)) == [
        [HOUSE[0], "Vue dégagée", *HOUSE[1:]],
        FLAT,
    ]


def test_a_head_that_never_closes_hides_nothing():
    assert seen(f"<html><head><title>Alerte</title><body>{box(HOUSE)}</body></html>") == [HOUSE]


def test_what_only_outlook_hides_is_read_when_there_is_nothing_else():
    assert seen(f'<div style="mso-hide:all">{joined(HOUSE)}</div>') == [HOUSE]


@pytest.mark.parametrize(
    "struck",
    [
        "<s>299 000 €</s>",
        "<del>299 000 €</del>",
        "<strike>299 000 €</strike>",
        '<span style="text-decoration:line-through">299 000 €</span>',
        '<span style="text-decoration-line: line-through">299 000 €</span>',
    ],
)
def test_a_price_that_is_struck_out_is_not_read(struck):
    assert seen(box([*HOUSE[:2], f"{struck} 279 500 €"])) == [HOUSE]


@pytest.mark.parametrize(
    "old", ["<s>299 000 €</s>", '<b style="text-decoration:line-through">9</b>']
)
@pytest.mark.parametrize("between", ["<br>{}", "<p>{}</p>", "<table><tr><td>{}</td></tr></table>"])
def test_the_line_of_an_old_price_is_no_empty_one(old, between):
    """Else it would part the photo and the title of a home from its price."""
    homes = [
        [photo(str(n)), title, *[old] * (n < 2), price, town]
        for n, (title, town, price) in enumerate(HOMES)
    ]
    html = "".join(between.format(line) for home in homes for line in home)
    assert seen(html) == [[title, price, town] for title, town, price in HOMES]
    assert photos(html) == [(f"https://photos.example/{n}.jpg",) for n in range(3)]


@pytest.mark.parametrize(
    ("html", "line"),
    [
        ("<b>Maison</b> 5&nbsp;pièces\n  112 m<sup>2</sup>", "Maison 5 pièces 112 m2"),
        ("Maison <span>5</span><span>pièces</span>", "Maison 5 pièces"),
        ("Maison <a>5</a><a>pièces</a>", "Maison 5 pièces"),
        ("Maison <font>5</font><font>pièces</font>", "Maison 5 pièces"),
        ("Mai<b>son</b>", "Maison"),
        ("Maison\u200b\u200c 5&zwnj; pièces", "Maison 5 pièces"),
        ("Maison < 300 m²", "Maison < 300 m²"),
        ("<div><div><p>Maison</p></div></div>", "Maison"),
        ("Maison <span>112</span><span>,5 m²</span>", "Maison 112,5 m²"),
        ("Maison <span>112,</span><span>5 m²</span>", "Maison 112,5 m²"),
        ("Maison <img> 5 pièces 112 m²", "Maison | 5 pièces 112 m²"),
        ('Maison <span style="font-size:14px">5</span> pièces', "Maison 5 pièces"),
        ('<span title="Maison < 300 000 €">Maison</span> 112 m²', "Maison 112 m²"),
    ],
)
def test_a_line_of_the_screen_is_a_line(html, line):
    assert seen(box([f"{html}", *FLAT[1:]]))[0][0] == line


@pytest.mark.parametrize(
    "html",
    [
        "<pre>{}</pre>",
        "<pre><font>{}</font></pre>",
        '<div style="white-space: pre-wrap">{}</div>',
        '<style>.t {{ white-space: pre-line }}</style><div class="t"><b>{}</b></div>',
    ],
)
def test_some_words_are_shown_as_they_were_typed(html):
    typed = "\n\n".join(map("\n".join, HOMES))
    assert seen(html.format(typed)) == HOMES
    assert len(seen(f'<div style="white-space: nowrap">{typed}</div>')) == 1


@pytest.mark.parametrize(("others", "is_read"), [(19, False), (20, True)])
def test_only_the_first_names_of_a_tag_are_looked_at(others, is_read):
    """Each may stand for a thousand letters, and there may be thousands of them."""
    style, names = "<style>.last {display: none}</style>", " ".join(["a"] * others + ["last"])
    [lines] = seen(style + box([HOUSE[0], f'<b class="{names}">Calme</b>', *HOUSE[1:]]))
    assert ("Calme" in lines) == is_read


BOXES = (
    "address article aside blockquote center dd div dt figcaption figure footer form h1 h6 header"
    " li main nav p pre section table td th tr"
)


@pytest.mark.parametrize("tag", BOXES.split())
def test_a_box_is_a_line_of_its_own(tag):
    html = f"Calme<{tag}>{HOUSE[0]}</{tag}>{HOUSE[1]}<{tag}>{HOUSE[2]}</{tag}>Rare"
    assert seen(html) == [["Calme", *HOUSE, "Rare"]]
    assert seen(joined([*HOUSE, "Calme"]).replace("p>", "span style='display:block'>")) == [
        [*HOUSE, "Calme"]
    ]


def test_a_row_of_figures_above_a_row_of_names():
    rows = [["112 m²", "5"], ["Surface", "Pièces"], ["Nantes", "279 500 €"]]
    html = joined([joined(row, "td") for row in rows], "tr")
    assert seen(box(["Maison"], f"<table>{html}</table>")) == [
        ["Maison", "112 m² Surface | 5 Pièces", "Nantes | 279 500 €"]
    ]
    several = table(
        ["Surface", "Pièces", "Étage"], ["112 m²", "5", "4e"], ["Rare", "Calme", "Neuf"]
    )
    assert seen(box([*HOUSE[1:], "Maison"], several)) == [
        [*HOUSE[1:], "Maison", "Surface | 112 m² | Pièces | 5 | Étage | 4e", "Rare | Calme | Neuf"]
    ]
    pictured = table([photo("a"), photo("b")], ["Surface", "Pièces"], ["112 m²", "5"])
    [card] = cards(box([*HOUSE[1:], "Maison"], pictured))
    assert card.text.splitlines()[-1] == "Surface | 112 m² | Pièces | 5"
    assert len(card.photos) == 2


def test_the_cells_of_a_row_are_one_line():
    rows = [["Type", "Maison"], ["Surface", "112 m²"], ["Ville", "Nantes"], ["Prix", "279 500 €"]]
    assert seen(table(*rows)) == [[" | ".join(row) for row in rows]]
    rows = [["Maison", "5 pièces", "112 m²"], ["Ville", "", "Nantes"], ["Prix", "", "279 500 €"]]
    assert seen(table(*rows)) == [[" | ".join(filter(None, row)) for row in rows]]


def test_the_cells_of_a_row_are_not_always_one_line():
    rows = ["Nouveau", joined(HOUSE)], ["Exclusivité", joined(FLAT)]
    assert seen(table(*rows)) == [["Nouveau", *HOUSE], ["Exclusivité", *FLAT]]
    one, two = " ".join(HOUSE), " ".join(FLAT)
    assert seen(table([one, two])) == [[one], [two]]
    assert photos(table([photo("a"), one])) == [("https://photos.example/a.jpg",)]
    rows = ["112 m²<br>Calme", "5<br>Rare"], ["Surface", "Pièces"]
    assert {"Calme", "Rare"} < set(seen(box(HOUSE, table(*rows)))[0])


def test_a_grid_with_a_row_too_many_never_fails():
    rows = [list(row) for row in zip(HOUSE, FLAT, strict=True)]
    assert cards(table(*rows, *rows, ["Voir", "Voir"]))


@pytest.mark.parametrize("room", ["padding:2px 8px", "margin-right:6px", "PADDING-LEFT: 1em"])
def test_what_has_a_small_frame_stands_apart(room):
    pills = "".join(f'<span style="{room}">{word}</span>' for word in ("Balcon", "Cave"))
    assert seen(box([f"Calme {pills}", *HOUSE])) == [["Calme | Balcon | Cave", *HOUSE]]
    assert seen(box([pills.replace(room, "padding:0;margin:0"), *HOUSE])) == [
        ["Balcon Cave", *HOUSE]
    ]


def test_a_figure_goes_with_its_name():
    assert seen(box(["Maison", "5", "pièces", "112", "m²", HOUSE[1], "279 500", "€"])) == [
        ["Maison", "5 pièces", "112 m²", *HOUSE[1:]]
    ]


def test_the_break_after_a_photo_only_ends_its_line():
    lines = "<br>".join([*HOUSE, photo("a"), "Agence du Port"])
    assert seen(f"<table><tr><td>{lines}</td></tr></table>") == [[*HOUSE, "Agence du Port"]]


def test_a_large_logo_is_not_read():
    logo = '<img src="https://photos.example/logo.png" width="200" alt="Agence Nantes Sud">'
    assert seen(box([logo, *HOUSE])) == [HOUSE]


def test_a_small_icon_is_read_by_its_words():
    icon = '<img src="https://photos.example/{0}.png" width="16" alt="{0}">'
    line = f"{icon.format('pièces')} 5 {icon.format('chambres')} 3 {icon.format('étoile')} Rare"
    assert seen(box(["Maison 112 m²", line, *HOUSE[1:]])) == [
        ["Maison 112 m²", "pièces | 5 | chambres | 3 | Rare", *HOUSE[1:]]
    ]


# ---- What surrounds the listings ----


@pytest.mark.parametrize(
    "line",
    """
Votre recherche à Nantes
Vos critères
Mon alerte
Mes recherches
Ma recherche
Cette alerte
Ces critères
Une nouvelle recherche
L'alerte Nantes
Plus d’alertes
Vous recherchez une maison
Maison à Nantes, par exemple
Bonjour Camille,
Bonsoir,
Hello Camille
Salut Camille
Cher Camille,
Chère Camille,
Merci
Cordialement
À bientôt
À très bientôt
L'équipe Exemple
Bienvenue
Besoin d'aide ?
Votre sélection
Vos favoris
Mon profil
Mes préférences
Ce compte
Cette demande
Ces sélections
Votre inscription
Nouveaux biens
Nouvelles annonces
Autres offres
Derniers biens
Dernières annonces
12 résultats
Tous les logements
Toutes les fiches
Nos nouvelles annonces
Vos nouveautés
Se désabonner
Désinscription
Ne plus recevoir de courrier
Ne plus recevoir les biens sous compromis
Ne plus suivre
Ne pas répondre
Vous recevez ce courrier
Ce message
Cet e-mail
Gérer
Modifier
Supprimer
Désactiver
Suspendre
Arrêter
© Exemple
Copyright Exemple
Tous droits réservés
Mentions légales
Conditions générales
Confidentialité
Données personnelles
Cookies
Suivez-nous
Retrouvez-nous
Contactez-nous
Facebook
Instagram
Twitter
LinkedIn
YouTube
Pinterest
TikTok
Notre application
App Store
Google Play
Newsletter
Un crédit dès 1 245 €/mois
Un prêt pour vous
Le meilleur taux
TAEG fixe
Un courtier
Empruntez malin
Financement
Vos mensualités
Assurance habitation
Estimer
Estimez
Estimation
Déménagement
Simulation
Trois devis
Les conseils de la rédaction
Louez
Vendez
Confiez
Comparez
Calculez
Téléchargez
Parrainez
Exemple SAS
Exemple SARL
RCS Nantes
SIRET
Siège social
Cedex
Votre projet
Vos projets
Mon appartement
Mes biens
Votre logement
Votre maison
Notre sélection de la semaine
Nos favoris
« Notre maison est partie en trois semaines, au prix de 241 000 €. »
"J'ai vendu en un mois"
Appartement : 2 180 € en moyenne
Prix moyen d'une maison
Prix médian : 3 200 €/m²
Le prix du m² à Nantes
Le prix du m² au Mans
Le prix du m² en Anjou
Le prix du m² dans votre rue
« Nous avons vendu en trois semaines »
« On a tout aimé »
« Je recommande »
« Mon bien est parti en un mois »
« Mon agence a tout géré »
« Ma maison est partie en un mois »
« Mes parents ont vendu en un mois »
Nos biens
Exemple, 12 rue de Paris, 75010 Paris, tous droits réservés
""".strip().splitlines(),
)
def test_what_surrounds_the_listings_is_in_no_card(line):
    """Even beside them, in the same cell."""
    everything = "<br>".join([line, *HOUSE, line, *FLAT, line])
    assert seen(everything) == [HOUSE, FLAT]


@pytest.mark.parametrize(
    "line",
    """
Secteur très recherché
Vous cherchez le calme ?
Vous cherchez le calme !
Vous recherchez un pied-à-terre.
Vous cherchez de l'espace…
Idéal premier achat ou investissement
Construite en 1998, offre de beaux volumes
Vendu en viager, idéal pour votre projet
Prêt à emménager
Dans un immeuble de 3 logements
5 pièces, devis des travaux fourni
112 m², estimation des travaux fournie
279 500 €, financement possible
Appartement neuf, dernières opportunités
Une maison au calme, idéale pour votre projet de vie, avec un séjour lumineux et un jardin.
""".strip().splitlines(),
)
def test_words_that_only_look_like_an_advert_stay(line):
    assert seen(box([*HOUSE, line]) + box(FLAT)) == [[*HOUSE, line], FLAT]


@pytest.mark.parametrize(
    "line",
    [
        "Cette annonce n'est plus disponible",
        "Cette annonce a expiré",
        "Oups ! Cette annonce n'est plus en ligne",
        "Votre favori a été vendu",
    ],
)
def test_a_line_above_a_listing_may_say_that_it_is_gone(line):
    """Its box still shows its price, and says nothing of it."""
    gone, one, two = f"<p>{line}</p>", [*HOUSE, link(PAGE, "Voir")], [*FLAT, link(OTHER, "Voir")]
    house, flat = [*HOUSE, "Voir"], [*FLAT, "Voir"]
    for between in ("", photo("a"), photo("a") + photo("b")):
        assert seen(gone + between + box(one) + box(two)) == [[line, *house], flat]
        assert seen(box(two) + gone + between + box(one)) == [flat, [line, *house]]
    assert seen(box(two) + gone + "<p>Le journal</p>" + box(one)) == [flat, house]
    assert seen(box([line, *two]) + box(one)) == [[line, *flat], house]
    assert seen(box([*two, line]) + box(one)) == [[*flat, line], house]
    mine, saved = (f"https://click.email.leboncoin.fr/?qs={name}" for name in ("voir", "favoris"))
    html = f"<p>{link(saved, line)}</p>{box([*HOUSE, link(mine, 'Voir')])}"
    assert urls(box(two) + html) == [OTHER, mine]


@pytest.mark.parametrize(
    "line",
    [
        "Votre favori n'est plus disponible, mais il y en a d'autres",
        "Cette annonce a expiré : un bien similaire vous attend",
        "Votre favori est vendu. Voici de quoi vous consoler",
        "Cette annonce n'est plus en ligne, découvrez le même quartier",
        "Ce bien est vendu, mais ces maisons lui ressemblent",
        "Votre favori est vendu, ceux-ci lui ressemblent",
        "Cette offre a expiré, celles-ci lui ressemblent",
    ],
)
def test_a_line_above_the_listings_may_be_about_another(line):
    for shape in (box, joined):
        assert seen(f"<p>{line}</p>{shape(HOUSE)}{shape(FLAT)}") == [HOUSE, FLAT]
    assert seen(box([line, *HOUSE]) + box(FLAT)) == [[line, *HOUSE], FLAT]


@pytest.mark.parametrize(
    "line",
    [
        "Cette annonce n'est plus en ligne. Voici nos autres annonces",
        "Vendu ! Découvrez nos autres annonces",
        "Oups ! Ce bien est vendu, voici nos autres annonces",
    ],
)
def test_that_a_listing_is_gone_stays_in_its_box_whatever_comes_with_it(line):
    assert seen(box([*HOUSE, line]) + box(FLAT)) == [[*HOUSE, line], FLAT]
    maybe = "L'annonce peut ne plus être en ligne quand vous recevez ce message"
    assert seen(box([*HOUSE, maybe]) + box(FLAT)) == [HOUSE, FLAT]


def test_a_sentence_that_the_site_writes_in_each_listing_is_not_about_it():
    line = "Contactez le vendeur sans attendre pour organiser une visite de ce logement."

    def written_in(count: int, line: str) -> bool:
        homes = [[*home, *[line] * (n < count)] for n, home in enumerate([*HOMES, *others])]
        found = seen("".join(map(box, homes)))
        assert found in (homes, [*HOMES, *others])
        return found == homes

    others: list[list[str]] = []
    assert (written_in(2, line), written_in(3, line)) == (True, False)
    assert written_in(3, "Nouveau")
    others = [["Studio 22 m²", "Angers 49000", f"{price} 000 €"] for price in (81, 82, 83)]
    assert (written_in(3, line), written_in(4, line)) == (True, False)


@pytest.mark.parametrize(
    "line",
    [
        "Vente en viager occupé, avec une rente versée chaque mois jusqu'au décès du vendeur.",
        "Cette annonce n'est plus disponible sur notre site.",
        "Bonne nouvelle : ce logement a été vendu par notre agence la semaine dernière.",
    ],
)
def test_a_sentence_that_changes_what_is_for_sale_stays_in_each_listing(line):
    homes = [[*home, line] for home in HOMES]
    assert seen("".join(map(box, homes))) == homes


@pytest.mark.parametrize(
    "end",
    [
        "Lire l'article",
        "Lire le dossier",
        "Lire la chronique",
        "Lire les avis",
        "Lire notre enquête",
        "Lire nos conseils",
        "4 minutes de lecture",
    ],
)
def test_an_article_is_no_listing(end):
    article = [photo("a"), "Maison de 1930 à Angers : 148 000 €", "Une rénovation", end]
    html = f"{box(HOUSE)}<div>{joined(article)}</div>{box(FLAT)}"
    assert seen(html) == [HOUSE, FLAT]
    assert photos(html) == [(), ()]
    assert seen(html.removesuffix(box(FLAT))) == [HOUSE]
    assert seen(f"<div>{html.removesuffix(box(FLAT))}</div>À demain") == [HOUSE]
    assert seen(joined([*HOUSE, *FLAT, end])) == [HOUSE, FLAT]
    assert seen(joined([*HOUSE, "Lire l'article"]) + joined(FLAT)) == [HOUSE, FLAT]


@pytest.mark.parametrize(
    "button",
    ["Lire la suite", "Lire l'annonce", "Lire la fiche", "Lire le descriptif", "Lire les détails"],
)
def test_a_listing_may_be_read_too(button):
    assert seen(joined([*HOUSE, button, *FLAT, button])) == [[*HOUSE, button], [*FLAT, button]]


def test_a_link_of_another_box_is_not_that_of_the_listing():
    more = ["Vous avez demandé ce courrier.", link("https://clic.example/?qs=v", "Nos véhicules")]
    for page in (PAGE, "https://clic.example/?qs=a"):
        assert seen(box([*HOUSE, link(page)]) + box(more)) == [[*HOUSE, "Voir l'annonce"]]


def test_the_articles_that_follow_a_listing_are_not_about_it():
    home = photo("a") + joined(HOUSE)
    articles = [
        f"<div>{photo(name)}<div>{joined([title, 'Voir'])}</div></div>"
        for name, title in (("b", "Refaire sa cuisine"), ("c", "Un balcon fleuri à 900 €"))
    ]
    html = home + "".join(articles)
    assert (seen(html), photos(html)) == ([HOUSE], [("https://photos.example/a.jpg",)])
    town = html.replace("Refaire sa cuisine", "Vivre à Nantes")
    assert (seen(town), photos(town)) == (seen(html), photos(html))
    # Its own photo may come last, and so may others, or a word about the home.
    for more in (joined(HOUSE) + articles[0], home + photo("b") + "<p>Voir</p>"):
        assert photos(more)[0][-1:] == ("https://photos.example/b.jpg",)
    more = home + articles[0].replace("Refaire sa cuisine", "Terrain 450 m²")
    assert seen(more) == [[*HOUSE, "Terrain 450 m²", "Voir"]]
    led = f"{home}<p>{link(PAGE)}</p>{articles[0].replace('Voir', link('https://a.example/b'))}"
    assert photos(led) == [("https://photos.example/a.jpg",)]
    near = ["Nantes", "Proche des écoles"]  # without a picture, it is no article
    assert seen(home + box(near)) == [[*HOUSE, *near]]
    about = "Au troisième étage d'un immeuble de 1965, il donne sur un parc et sur les toits."
    assert seen(f"{home}<div>{joined([about, 'Calme'])}</div>") == [[*HOUSE, about, "Calme"]]
    more = f"{home}<div>{photo('b')}{photo('c')}</div>"
    assert photos(more) == [tuple(f"https://photos.example/{name}.jpg" for name in "abc")]
    assert urls(f"{home}<div>{photo('coeur')}<p>{link(PAGE)}</p></div>") == [PAGE]


def alone(*after: str, page: str = PAGE, home: Sequence[str] = HOUSE) -> str:
    """The message of a site that sends one listing at a time: two links to it, then ``after``."""
    title = link(page, home[0])
    return f"{joined([title, *home[1:], link(page)])}{''.join(after)}"


OFFER = joined(["Pass Priorité", "Voyez les annonces avant les autres", "39 € par mois"])


@pytest.mark.parametrize("page", [PAGE, "https://click.leboncoin.fr/?qs=a1b2c3"])
@pytest.mark.parametrize(
    "advert",
    [
        f"<div>{OFFER}{link('https://click.leboncoin.fr/?qs=pass', 'Je prends mon pass')}</div>",
        f"<div>{link('https://click.leboncoin.fr/?qs=pass', '39 € par mois')}</div>",
        f"<div>{link(f'{HIDDEN}b', 'Je découvre 2 salles de bains tendance')}</div>",
        f"<div><p>Webinaire</p>{link('https://click.leboncoin.fr/?qs=w', 'Je participe')}</div>",
    ],
)
def test_an_advert_below_the_only_listing_is_not_about_it(page, advert):
    """Nor is its link that of the listing."""
    for after in ([advert], [advert, advert.replace("qs=", "qs=2")]):
        [card] = cards(alone(*after, page=page))
        assert card.text.splitlines() == [*HOUSE, "Voir l'annonce"]
        assert card.url == page


@pytest.mark.parametrize(
    "words",
    [
        "Maison vendue en viager",
        "Ce bien est vendu",
        "Terrain de 450 m²",
        "4 chambres",
        "Classe énergie : D",
        "Avec ascenseur",
        "Nantes 44300",
    ],
)
def test_what_is_said_of_the_only_listing_below_its_button_stays(words):
    more = link("https://click.leboncoin.fr/?qs=plus", "En savoir plus")
    [card] = cards(alone(f"<div><p>{words}</p>{more}</div>"))
    assert card.text.splitlines() == [*HOUSE, "Voir l'annonce", words, "En savoir plus"]


def test_what_leads_nowhere_below_the_button_of_the_only_listing_stays():
    """It may be a word of the seller."""
    [card] = cards(alone("<div><p>Visites le samedi</p><p>Calme</p></div>"))
    assert card.text.splitlines() == [*HOUSE, "Voir l'annonce", "Visites le samedi", "Calme"]


def test_only_what_leads_elsewhere_goes_when_no_box_tells_it_apart():
    lines = [link(PAGE, HOUSE[0]), *HOUSE[1:], link(PAGE), "Calme et lumineux"]
    html = joined([*lines, link("https://a.example/", "Partager"), "Avec vos amis"])
    assert seen(html) == [[*HOUSE, "Voir l'annonce", "Calme et lumineux"]]


def test_the_adverts_below_each_listing_are_not_about_it():
    advert = (
        f"<div>{OFFER}{link('https://click.leboncoin.fr/?qs=pass', 'Je prends mon pass')}</div>"
    )
    homes = [
        f"<div>{alone(advert, page=f'{HIDDEN}{n}', home=h)}</div>" for n, h in enumerate(HOMES)
    ]
    found = cards("".join(homes))
    assert [card.text.splitlines() for card in found] == [[*h, "Voir l'annonce"] for h in HOMES]
    assert [card.url for card in found] == [f"{HIDDEN}{n}" for n in range(3)]


def test_the_photos_below_the_button_stay():
    """Each of them leads somewhere of its own."""
    more = "".join(f"<div>{link(f'{HIDDEN}{name}', photo(name))}</div>" for name in "ab")
    assert photos(alone(more)) == [tuple(f"https://photos.example/{name}.jpg" for name in "ab")]


def test_a_sentence_that_names_no_home_is_about_no_listing():
    about = "Donation, démembrement, assurance-vie : on vous reçoit à Paris, ou à domicile."
    advert = f"<div>{joined(['Transmettre son patrimoine', about, 'Prendre rendez-vous'])}</div>"
    assert seen("".join(map(box, HOMES)) + advert) == HOMES
    about = "Il a fallu 90 000 € de travaux. Voyez comme il est beau aujourd'hui, avec sa vue."
    assert seen(joined([about, *HOUSE]) + joined(FLAT)) == [HOUSE, FLAT]


def test_an_advert_is_not_a_listing_for_the_icons_in_its_link():
    inside = f"<span></span><span></span>{photo('pool')}"
    advert = f"<div>{link('https://pub.example/', inside)}<p>Votre piscine : 26 900 €</p></div>"
    assert seen(box(HOUSE) + advert + box(FLAT)) == [HOUSE, FLAT]


@pytest.mark.parametrize("linked", [(), (0, 1), (1, 2)])
def test_what_stands_in_the_middle_of_an_advert_is_part_of_it(linked):
    space = '<div style="height:20px"></div>'
    lines = ["Déménagez l'esprit léger", "À partir de 490 €", "Comparez cinq devis"]
    for at in linked:
        lines[at] = link("https://pub.example/", lines[at])
    advert = joined(lines)
    homes = [box(HOUSE), space, f"<div>{advert}</div>", box(FLAT), space, box(PLOT)]
    assert seen("".join(homes)) == HOMES


def test_a_button_between_two_adverts_is_that_of_the_listing():
    advert = "<p>Estimez votre bien</p>"
    html = f"{joined(HOUSE)}{advert}<p>{link(PAGE)}</p>{advert}"
    assert urls(html) == [PAGE]


# ---- Photos ----


def photos(html: str) -> list[tuple[str, ...]]:
    return [card.photos for card in cards(html)]


def test_each_listing_has_its_own_photos():
    html = "".join(photo(f"home{n}") + box(home) for n, home in enumerate(HOMES))
    assert photos(html) == [(f"https://photos.example/home{n}.jpg",) for n in range(3)]
    html = "".join(box([*home, photo(f"home{n}")]) for n, home in enumerate(HOMES))
    assert photos(html) == [(f"https://photos.example/home{n}.jpg",) for n in range(3)]


def test_a_photo_behind_a_cell_is_a_photo():
    at = "https://photos.example"
    for cell in (
        f'<td background="{at}/a.jpg">',
        f"<td style=\"background-image: url('{at}/a.jpg')\">",
        f'<td style="background:#fff url({at}/a.jpg) center">',
    ):
        assert photos(f"<table><tr>{cell}{joined(HOUSE)}</td></tr></table>") == [(f"{at}/a.jpg",)]
        large = cell.replace("a.jpg", "A.JPG")
        assert photos(f"<table><tr>{large}{joined(HOUSE)}</td></tr></table>") == [(f"{at}/A.JPG",)]


@pytest.mark.parametrize(
    "picture",
    [
        '<img src="https://t.example/open?id=12" width="1" height="1">',
        '<img src="https://t.example/12.jpg" style="width:1px;height:1px">',
        '<img src="https://photos.example/pixel.png">',
        '<img src="https://photos.example/12.jpg" width="90" height="40">',
        '<img src="https://photos.example/logo-agence.png">',
        '<img src="https://photos.example/logos/12.png">',
        '<img src="https://photos.example/12.jpg" alt="Logo de l\'agence">',
        '<img src="https://photos.example/12.jpg" alt="Aucune photo">',
        '<img src="https://photos.example/12.jpg" alt="Pas encore de photo">',
        '<img src="https://photos.example/12.jpg" alt="Plan du quartier">',
        '<img src="https://photos.example/12.jpg" alt="Pictogramme lit">',
        '<img src="https://photos.example/12.jpg" width="48" style="width:100%">',
        '<img src="https://photos.example/12.jpg" width="50" height="50">',
        '<img src="https://photos.example/12.jpg" width="600" height="150">',
        '<img src="https://photos.example/anime.gif" width="600">',
        '<img src="https://photos.example/pub-credit.jpg" width="600">',
        '<img src="http://photos.example/12.jpg">',
        '<img src="cid:12">',
        '<img src="data:image/png;base64,AAAA">',
        '<img src="https://192.168.1.1/12.jpg">',
        '<img src="">',
        "<img>",
    ],
)
def test_a_picture_that_is_not_a_photo_of_the_home(picture):
    assert photos(box([picture, photo("home"), *HOUSE, picture])) == [
        ("https://photos.example/home.jpg",)
    ]


NO_PHOTOS = """
logo-agence icon-lit icone-lit icones ico-lit ico_lit picto-lit pixel spacer separateur badge-exclu
avatar banner banniere bandeau bouton-voir button social facebook twitter instagram linkedin
youtube header entete footer placeholder open map-nantes no-photo pas-de-photo sans-image
aucun-visuel aucune-photo without-image app-store google-play beacon tracking estimation pub
publicite promo sponsor lit.svg fleche.gif logos/12 icons/12 pictos/12 sprites/12 hero hero_12
carte-nantes carte_12 plan-du-quartier cartes/12 maps/12 staticmap/12 nantes-map
"""


@pytest.mark.parametrize("name", NO_PHOTOS.split())
def test_a_picture_that_is_no_photo_by_its_name(name):
    assert photos(box([photo(name).replace(".jpg", "" if "." in name else ".jpg"), *HOUSE])) == [()]


@pytest.mark.parametrize(
    "name",
    ["panorama-photo", "casino-photo", "nord-image", "iconique", "terrasse", "heron", "cartels/12"],
)
def test_a_word_inside_another_does_not_tell_a_photo(name):
    assert photos(box([photo(name), *HOUSE])) == [(f"https://photos.example/{name}.jpg",)]


def test_the_same_picture_in_several_listings_is_of_none():
    twice = [photo("nouveau"), photo("home1")], [photo("nouveau"), photo("home2")]
    assert photos("".join(box([*two, *home]) for two, home in zip(twice, HOMES, strict=False))) == [
        ("https://photos.example/home1.jpg",),
        ("https://photos.example/home2.jpg",),
    ]


def test_the_picture_of_an_advert_is_of_no_listing():
    advert = photo("credit") + "<p>Votre crédit dès 1 245 €/mois</p>"
    html = photo("a") + joined(HOUSE) + advert + photo("b") + joined(FLAT)
    assert photos(html) == [
        ("https://photos.example/a.jpg",),
        ("https://photos.example/b.jpg",),
    ]
    html = f"<div>{advert}</div>".join([photo("a") + box(HOUSE), photo("b") + box(FLAT)])
    assert photos(html) == [
        ("https://photos.example/a.jpg",),
        ("https://photos.example/b.jpg",),
    ]


def test_the_pictures_of_an_advert_are_of_no_listing():
    pictures, words = photo("credit1") + photo("credit2"), "<p>Votre crédit dès 1 245 €/mois</p>"
    page = "https://pub.example/"
    linked = link(page, photo("credit1")) + f"<p>{link(page, 'Votre crédit dès 1 245 €/mois')}</p>"
    for advert in (pictures + words, words + pictures, linked):
        html = f"{photo('a')}{joined(HOUSE)}<div>{advert}</div>{photo('b')}{joined(FLAT)}"
        assert photos(html) == [
            ("https://photos.example/a.jpg",),
            ("https://photos.example/b.jpg",),
        ]
    assert photos(f"{photo('a')}{joined(HOUSE)}{pictures}{words}") == [
        ("https://photos.example/a.jpg",)
    ]


def test_the_picture_of_an_advert_that_begins_with_a_word_of_its_own():
    inside = "<p>Partenaire</p><div><p>Empruntez jusqu'à 245 000 €</p></div>"
    advert = f"<div>{photo('credit')}<div>{inside}</div></div>"
    homes = [
        f"<div>{photo(name)}{joined(home)}</div>" for name, home in zip("ab", HOMES, strict=False)
    ]
    assert photos(advert.join(homes)) == [
        ("https://photos.example/a.jpg",),
        ("https://photos.example/b.jpg",),
    ]


def test_a_photo_above_the_name_of_the_agency_is_that_of_the_home():
    """Even at the end of the last listing, just before what is not about it."""
    html = f"{joined(HOUSE)}{photo('a')}<p>Agence du Port</p><p>Se désabonner</p>"
    assert photos(html) == [("https://photos.example/a.jpg",)]


def test_a_picture_that_is_everywhere_does_not_move_the_photos():
    homes = [
        f"<div>{photo('ruban')}{photo(f'home{n}')}{joined(home)}</div>"
        for n, home in enumerate(HOMES)
    ]
    assert photos("".join(homes)) == [(f"https://photos.example/home{n}.jpg",) for n in range(3)]


def test_a_photo_that_leads_to_a_listing_is_its_own():
    home, page = joined(HOUSE), f"{AD}2900000001"
    html = f"{home}<p>{link(page)}</p>{link(page, photo('a'))}<p>À bientôt</p>"
    assert photos(html) == [("https://photos.example/a.jpg",)]
    first, second = "https://clic.example/?qs=a", "https://clic.example/?qs=b"
    house = [link(first, HOUSE[0]), HOUSE[1], link(first, HOUSE[2])]
    flat = [link(second, photo("b")), link(second, FLAT[0]), FLAT[1], link(second, FLAT[2])]
    assert photos(joined(house) + joined(flat)) == [(), ("https://photos.example/b.jpg",)]


def test_a_listing_without_a_photo_does_not_take_that_of_the_next():
    html = joined([photo("a"), *HOUSE]) + joined(FLAT) + joined([photo("c"), *PLOT])
    assert photos(html) == [
        ("https://photos.example/a.jpg",),
        (),
        ("https://photos.example/c.jpg",),
    ]


def test_some_photos_lead_to_their_listing_and_others_nowhere():
    pages = [f"{AD}290000000{n}" for n in range(3)]
    homes = [
        [photo(str(n)), link(page, title), *lines, link(page)]
        for n, (page, (title, *lines)) in enumerate(zip(pages, HOMES, strict=True))
    ]
    for linked in ((0, 1), (0, 2), (1, 2), (1,)):
        html = "".join(
            joined([link(page, home[0]) if n in linked else home[0], *home[1:]])
            for n, (page, home) in enumerate(zip(pages, homes, strict=True))
        )
        assert photos(html) == [(f"https://photos.example/{n}.jpg",) for n in range(3)]


@pytest.mark.parametrize("address", [PAGE, f"{AD}2900000009"])
def test_a_large_photo_above_the_first_listing_is_its_own_when_it_leads_there(address):
    """« À la une »: this one is built unlike the others."""
    kind, *others = HOUSE
    words = joined([link(PAGE, kind), *others])
    first = table([link(address, photo("large"))], [words])
    rows = "".join(
        f"<tr><td>{photo(f'home{n}')}{joined([link(f'{AD}290000000{n}', home[0]), *home[1:]])}</td>"
        "</tr>"
        for n, home in enumerate((FLAT, PLOT, FLAT), 2)
    )
    found = photos(f"<p>À la une</p>{first}<p>De la semaine</p><table>{rows}</table>")
    mine = ("https://photos.example/large.jpg",) if address == PAGE else ()
    assert found == [mine, *((f"https://photos.example/home{n}.jpg",) for n in (2, 3, 4))]


@pytest.mark.parametrize("size", [(64, 48), (60, 50), (80, 45), (60, 40)])
def test_a_small_photo_is_known_by_its_shape(size):
    small = photo("a", 'width="{}" height="{}"'.format(*size))
    assert photos(box([small, *HOUSE])) == [("https://photos.example/a.jpg",)]


@pytest.mark.parametrize("size", [(50, 40), (59, 45), (60, 30), (55, 50), (40, 60), (90, 49)])
def test_an_icon_and_a_logo_have_other_shapes(size):
    small = photo("a", 'width="{}" height="{}"'.format(*size))
    assert photos(box([small, *HOUSE])) == [()]


# ---- Where a listing leads ----

OTHER = f"{AD}2900000009"
TRACKER = "https://clic.example/r?id=123456789&u="
IN_JSON = json.dumps({"p": json.dumps({"url": PAGE}).replace("/", r"\/")})


def urls(html: str, portal: str = "leboncoin") -> list[str | None]:
    return [card.url for card in cards(html, portal=portal)]


@pytest.mark.parametrize(
    "address",
    [
        PAGE,
        f"{PAGE}?utm_source=alerte#photos",
        f"{TRACKER}{quote(PAGE, safe='')}",
        f"{TRACKER}{quote(quote(PAGE, safe=''), safe='')}",
        f"https://clic.example/L0/{quote(PAGE, safe='')}/1/abc",
        f"https://clic.example/x/{urlsafe_b64encode(PAGE.encode()).decode().rstrip('=')}",
        f"https://click.email.leboncoin.fr/?p={urlsafe_b64encode(f'a|{PAGE}|b'.encode()).decode()}",
        f"{TRACKER}{quote(TRACKER + quote(PAGE, safe=''), safe='')}",
        f"https://safelinks.example/?url={quote(PAGE, safe='')}&data=05%7C01&sdata=x",
        f"https://clic.example/3s/{quote(PAGE.removeprefix('https://'), safe='')}/AbC/1",
        f"https://clic.example/?p={urlsafe_b64encode(IN_JSON.encode()).decode()}",
    ],
)
def test_the_address_of_a_listing_is_found_inside_its_link(address):
    [found] = urls(box([*HOUSE, link(address)]))
    assert BY_KEY["leboncoin"].number(found) == "2900000001"


def test_the_address_inside_a_link_is_whole():
    page = "https://immobilier.lefigaro.fr/annonces/maison-angers-123456"
    html = box([*HOUSE, link(f"https://clic.example/?u={quote(page, safe='')}")])
    assert urls(html, "figaro") == [page]


def test_a_link_that_hides_its_address_is_kept_as_it_is():
    hidden = "https://click.email.leboncoin.fr/?qs=a1b2c3"
    assert urls(box([*HOUSE, link(hidden)])) == [hidden]


@pytest.mark.parametrize(
    "address",
    [
        "https://clic.example/?qs=a1b2c3",
        "https://leboncoin.fr.example/ad/ventes_immobilieres/2900000001",
        "https://notleboncoin.fr/ad/ventes_immobilieres/2900000001",
        f"https://click.email.leboncoin.fr/?u={quote('https://voisin.example/a', safe='')}",
        f"https://click.email.leboncoin.fr/?u={quote('https://www.leboncoin.fr/', safe='')}",
        f"https://clic.example/?u={quote('https://www.leboncoin.fr/visites', safe='')}",
        "https://www.leboncoin.fr/",
        "javascript:alert(1)",
        "mailto:vendeur@agence.example",
        "tel:0200000000",
        "//www.leboncoin.fr",
        "http://[",
        "",
    ],
)
def test_no_other_link_is_the_address_of_a_listing(address):
    assert urls(box([*HOUSE, link(address)])) == [None]


def test_a_link_that_goes_through_the_site_ends_there():
    pages = ["https://www.leboncoin.fr/visites", "https://voisin.example/a"]
    hidden = "https://click.email.leboncoin.fr/?u={}&v={}"
    inside = hidden.format(*(quote(page, safe="") for page in (pages[0], pages[0])))
    away = hidden.format(*(quote(page, safe="") for page in pages))
    assert urls(box([*HOUSE, link(inside)]) + box([*FLAT, link(away)])) == [inside, None]


def test_the_link_that_names_the_listing_is_the_one():
    page = "https://www.leboncoin.fr/recherche?ville=Nantes"
    several = [link(page, "Voir la ville"), link(PAGE, "Photo"), link(PAGE, "Voir")]
    assert urls(box([several[0], *HOUSE, *several[1:]])) == [PAGE]
    assert urls(link(PAGE, box(HOUSE))) == [PAGE]
    another = link(f"{AD}2900000002", "Le même en plus grand")
    assert urls(box([another, *HOUSE, *several[1:]])) == [PAGE]
    assert urls(box([*HOUSE, f"{another} {several[1]}", several[2]])) == [PAGE]


def test_a_listing_may_begin_with_its_link():
    pages = [f"https://click.email.leboncoin.fr/?qs={n}" for n in range(3)]
    homes = list(zip(pages, HOMES, strict=True))
    assert urls("".join(joined([link(page, "Voir"), *home]) for page, home in homes)) == pages
    text = "\n".join("\n".join([page, *home]) for page, home in homes)
    assert [card.url for card in cards(text=text)] == pages


def test_the_button_that_outlook_does_not_show_has_a_link():
    button = f'<a href="{PAGE}" style="mso-hide:all">Voir</a>'
    assert urls(box([*HOUSE, button])) == [PAGE]


def test_a_link_may_be_laid_over_a_whole_card():
    homes = [
        f'<div><a href="{AD}290000000{n}"></a>{joined(home)}</div>' for n, home in enumerate(HOMES)
    ]
    assert urls("".join(homes)) == [f"{AD}290000000{n}" for n in range(3)]


def test_the_link_of_the_title_comes_before_the_others():
    named, other = (f"https://click.email.leboncoin.fr/?qs={name}" for name in ("titre", "autre"))
    html = box([link(other, "Nouveau"), link(named, HOUSE[0]), *HOUSE[1:]])
    assert urls(html) == [named]


def test_each_line_of_a_listing_may_have_a_link_of_its_own():
    """All of them hidden. Those of its facts first, then of its photo, of its sentences, and of
    its buttons: these may lead to its seller, or to other homes."""
    about = "Au calme d'une impasse, elle ouvre sur un jardin plein sud et sur ses arbres."
    lines = ["Voir le vendeur", about, photo("a"), HOUSE[2], *HOUSE[:2]]
    for left_out, first in (((), HOUSE[2]), (HOUSE, photo("a")), ((*HOUSE, photo("a")), about)):
        html = "".join(
            f"<p>{line if line in left_out else link(f'{HIDDEN}{at}', line)}</p>"
            for at, line in enumerate(lines)
        )
        assert urls(f"<div>{html}</div>") == [f"{HIDDEN}{lines.index(first)}"]


def test_the_link_that_a_listing_follows_twice_comes_before_the_others():
    title, button = link(f"{HIDDEN}prix", HOUSE[2]), link(f"{HIDDEN}fiche")
    assert urls(box([title, *HOUSE[:2], button])) == [f"{HIDDEN}prix"]
    assert urls(box([title, link(f"{HIDDEN}fiche", photo("a")), *HOUSE[:2], button])) == [
        f"{HIDDEN}fiche"
    ]


# ---- What was left out ----


@pytest.mark.parametrize(
    ("more", "count"),
    [
        ("", 0),
        (link("https://www.leboncoin.fr/", "Accueil"), 0),
        (link(OTHER, "Voir aussi"), 1),
        (link(OTHER, "Voir aussi") + link(f"{OTHER}?utm_source=alerte", "Voir"), 1),
        (link(OTHER, "Voir aussi") + link(f"{OTHER}8", "Voir"), 2),
        (link(f"{PAGE}?utm_source=alerte", "Voir"), 0),
        (link(TRACKER + quote(OTHER, safe=""), "Voir"), 1),
        (link(f"https://clic.example/?u&#61;{quote(OTHER, safe='')}", "Voir"), 1),
        (f"<a href='{OTHER}'>Voir</a>", 1),
        (f"<a href={OTHER}>Voir</a>", 1),
        (f'<A HREF = "{OTHER}">Voir</A>', 1),
        (f"<!-- {OTHER} -->", 1),
    ],
)
def test_a_listing_that_no_card_is_about_is_counted(more, count):
    assert lost(f"{box([*HOUSE, link(PAGE)])}<p>{more}</p>") == count


@pytest.mark.parametrize("words", ["{}", "Voir : {}, ou la suite", "Voir ({}).", "Voir [{}] !"])
def test_a_listing_of_which_only_the_text_speaks_is_counted(words):
    assert lost(box([*HOUSE, link(PAGE)]), words.format(OTHER)) == 1
    page = "https://www.bienici.com/annonce/vente/nantes/maison/ag44-123"
    assert lost(text="\n".join([*HOUSE, words.format(page)]), portal="bienici") == 0


def test_only_the_sites_whose_addresses_are_known_have_lost_listings():
    page = "https://immobilier.lefigaro.fr/annonces/maison-angers-123456"
    assert BY_KEY["figaro"].number(page)
    assert lost(f"<p>{link(page)}</p>", portal="figaro") == 0
    page = "https://www.pap.fr/annonces/maison-angers-49000-r123456789"
    assert lost(f"<p>{link(page, 'Voir')}</p>", portal="pap") == 1


def test_the_links_of_a_message_are_not_all_looked_at():
    html = "".join(link(f"{AD}{2_900_000_000 + n}") for n in range(1_100))
    assert lost_in(message(html), BY_KEY["leboncoin"], ()) == 1_000


@pytest.mark.parametrize(
    "piece",
    [
        "href=",
        'href="',
        "href         ",
        "https://",
        "https://a.example/{} ",
        "https://a.example/{}" + "%25" * 1_200 + " ",
        "https://a.example/{}?" + "u=https://b.example/&" * 180 + " ",
        "https://a.example/{}/" + "aHR0cHM6Ly9hLmV4YW1wbGU/" * 160 + " ",
    ],
)
def test_links_made_to_be_slow_are_counted_at_once(piece):
    hostile = "".join(piece.format(n) for n in range(500_000 // len(piece)))
    start = time.process_time()
    assert lost_in(message(hostile, hostile), BY_KEY["leboncoin"], ()) == 0
    in_time(time.process_time() - start, 3)


# ---- What was made to be slow, or broken ----


def test_a_comment_that_never_closes_hides_what_follows():
    assert seen(f"{box(HOUSE)}<!-- {box(FLAT)}") == [HOUSE]


def test_a_message_that_is_cut_short_gives_what_is_left_of_it():
    whole = "".join(map(box, HOMES))
    assert seen(whole[: whole.index("Vertou")]) == [HOUSE, FLAT]
    assert seen(whole[: whole.index("96 000 €") + 8] + '<a href="https://www.lebon') == HOMES


@pytest.mark.parametrize(
    "broken",
    ["\x00", "<a b='", "<!-- ", "<![", "&#99999999;", "</td></table>", "<style>}</style>"],
)
def test_a_broken_message_never_fails(broken):
    assert seen(box(HOUSE) + broken * 3 + box(FLAT))[:1] in ([HOUSE], [])
    cards(broken * 1_000)


def test_an_address_instead_of_a_message_is_no_listing():
    assert cards("https://www.leboncoin.fr/") == ()


TOO_LONG = {
    "letters": f"<p>{'x' * 500_000}</p>",
    "tags": "<b></b>" * 20_001,
    "lines": "<p>Calme</p>" * 2_100,
    "3 MB of listings": "".join(map(box, HOMES)) * 7_000,
    "photos": photo("a") * 2_100,
    "links around nothing": '<a href="https://a.example/1"></a>' * 2_100,
    "lines as they were typed": "<pre>" + "Calme\n" * 2_100,
}


@pytest.mark.parametrize("html", TOO_LONG.values(), ids=TOO_LONG.keys())
def test_too_long_a_message_is_an_error(html):
    """() would say that it was read, and that nothing was in it."""
    start = time.process_time()
    with pytest.raises(SiteChangedError):
        cards(html)
    in_time(time.process_time() - start, 6)
    assert seen(html, "\n".join(HOUSE)) == [HOUSE]


@pytest.mark.parametrize(
    "text",
    [
        "x" * 500_001,
        "\n" * 4_001,
        "\r" * 4_001,
        "[1] " * 500 + "\n[1] https://a.example/" + "x" * 1_000,  # an address, as many times
    ],
)
def test_too_long_a_text_is_an_error(text):
    with pytest.raises(SiteChangedError):
        cards(text=text)
    assert seen(box(HOUSE), text) == [HOUSE]


def test_too_broken_a_message_is_an_error(monkeypatch):
    def fails(html: str) -> None:
        raise SiteChangedError("Une page de ce site est illisible.")

    monkeypatch.setattr("scout.search.mail.cards.read_html", fails)
    for text in ("", "Bienvenue"):
        with pytest.raises(SiteChangedError):
            cards(box(HOUSE), text)
    assert seen(box(HOUSE), "\n".join(FLAT)) == [FLAT]


SLOW = {
    "listings": "".join(map(box, HOMES)) * 220,
    "tags in tags": "<div>" * 39_000 + "Maison",
    "tables in tables": "<table><tr><td>" * 13_000,
    "tags that never close": "<a " * 39_000,
    "quotes that never close": '<a b="' * 39_000,
    "comments that never close": "<!--" * 120_000,
    "a style for each tag": "<style>" + ".a{display:none}" * 30_000 + "</style><p class=a>x",
    "a style on each tag": f"<style>.a{{{';' * 3_990}}}</style>" + "<i class=a>x</i>" * 19_900,
    "links on a line": "<p>" + "".join(link(f"{HIDDEN}{n}", "279 500 € ") for n in range(1_990)),
    "prices": "<p>279 500 €</p>" * 1_990,
    "homes on a line": f"<p>{' '.join(HOUSE)}</p>" * 1_990,
    "areas": "".join(
        f"<p>{' '.join(f'{10 + n % 31 + 31 * at} m²' for at in range(110))}</p>" for n in range(270)
    ),
    "photos": "".join(photo(str(n)) + "<p>Maison</p>" for n in range(990)),
    "links": "".join(link(f"{AD}{2_900_000_000 + n}", "Maison") + "<br>" for n in range(1_990)),
    "links in links": link(
        "https://clic.example/?u=" + "https%3A%2F%2Fa.example%2F%3Fu%3D" * 5_000
    ),
    "coded links": link("https://clic.example/" + "aHR0cHM6Ly9hLmV4YW1wbGU/" * 20_000),
    "cells": f"<table>{'<tr>' + '<td>279 500 €</td>' * 300 + '</tr>'}" * 6,
    "rows": "<table>" + "<tr><td>Maison<td>Studio<tr><td>279 500 €<td>82 000 €" * 490,
    "a home beside each table": "<table><tr><td>279 500 €<td>" * 250 + joined(HOUSE) * 550,
    "icons": '<img width="10" alt="pièces">5' * 15_000,
    "one long line": "<p>" + "Maison 5 pièces 112 m² à Nantes, 279 500 € " * 11_000,
    "spaces": "<p>" + " " * 499_000 + "x",
}


@pytest.mark.parametrize("html", SLOW.values(), ids=SLOW.keys())
def test_a_message_made_to_be_slow_is_over_soon(html):
    """As long as they can be."""
    start = time.process_time()
    assert len(cards(html)) <= MOST
    in_time(time.process_time() - start, 10)  # a second on a recent computer


@pytest.mark.parametrize(
    "text",
    [
        "\n" * 4_000,
        "=" * 499_000,
        "( " * 249_000,
        "https://a.example/ " * 26_000,
        "Maison à Nantes 279 500 €\n" * 4_000,
    ],
)
def test_a_text_made_to_be_slow_is_over_soon(text):
    start = time.process_time()
    assert len(cards(text=text)) <= MOST
    in_time(time.process_time() - start, 10)
