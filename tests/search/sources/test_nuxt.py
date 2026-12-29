"""Tests for scout/search/sources/nuxt.py: what pages hand to their own scripts, read, never run."""

import json
import time

import pytest

from scout.search.sources.nuxt import NuxtScript, nuxt_data, unflatten
from scout.search.sources.structured import read_html
from tests.patience import in_time

HOME = (
    '<div>…</div><script>window.__NUXT__=(function(a,b,c,d,e){c.id="7001";'
    'c.title="Longère }(rénovée)";c.price=b;c.photos=e;'
    'c.place={town:"Angers",at:[47.47,-.55],"code postal":"49000"};'
    r'e[0]="https:\u002F\u002Fphotos.example\u002F1.jpg";c.place.zone=d;'
    'return {data:{"/annonces/7001undefined":{ok:a,data:c}},state:{},'
    "when:new Date(1766600000000),none:void 0,rest:[null,undefined,1.5e2]}}"
    '(true,245000,{},"Loire }(Atlantique",Array(2)));</script><script src="x.js"></script>'
)


def script(body: str, arguments: str = "true,4", names: str = "a,b") -> NuxtScript:
    return NuxtScript(
        f"<script>window.__NUXT__=(function({names}){{{body}}}({arguments}));</script>"
    )


def test_a_program_that_builds_data_is_read():
    state = NuxtScript(HOME).state()
    home = state["data"]["/annonces/7001undefined"]
    assert home["ok"] is True
    assert home["data"] == {
        "id": "7001",
        "title": "Longère }(rénovée)",
        "price": 245_000,
        "photos": ["https://photos.example/1.jpg", None],
        "place": {
            "town": "Angers",
            "at": [47.47, -0.55],
            "code postal": "49000",
            "zone": "Loire }(Atlantique",
        },
    }
    assert state["when"] == 1766600000000
    assert state["none"] is None
    assert state["rest"] == [None, None, 150.0]


def test_a_piece_of_a_long_list_is_read_alone():
    pins = script("x.type=a;return {pins:[{price:b,sold:a},{price:.5}]}", "true,4,{}", "a,b,x")
    assert pins.value("{price:b,sold:a}") == {"price": 4, "sold": True}
    assert pins.value(' [ b , "b" ] ') == [4, "b"]
    assert "{price:b,sold:a}" in pins.body


@pytest.mark.parametrize(
    "page",
    [
        "",
        "<script>window.__NUXT__={}</script>",
        "<script>window.__NUXT__=(function(a,b){return {a:a}}(1));</script>",  # a name too many
        "<script>window.__NUXT__=(function(a){return {a:a}}(1",  # cut short
        "<script>window.__NUXT__=(function(a){return {a:a}}(steal()));</script>",
    ],
)
def test_another_script_is_refused(page):
    with pytest.raises(ValueError):
        NuxtScript(page)


@pytest.mark.parametrize(
    "body",
    [
        "",
        "return",
        "return {a:a",
        "return {a:a}}",
        "return {:a}",
        "return {a a}",
        "return c",  # a name that stands for nothing
        "return a+b",
        "return `a`",
        "return fetch(b)",
        "return Array(99999999999)",
        "fetch(b);return a",
        "a=b;return a",
        "a.x=1;return a",  # nothing there to be filled in: « a » is true
        "c.x.y=1;return c",
        "for(;;){}return a",
        'return "never closed',
        "return " + "[" * 100_000,
    ],
)
def test_whatever_is_not_data_is_refused(body):
    with pytest.raises(ValueError):
        script(body).state()


def test_a_page_written_to_waste_time_does_not():
    """Fifty false starts at most, and each character is looked at once from each of them."""
    start = time.process_time()
    with pytest.raises(ValueError):
        script('return "' + "}(" * 200_000, "steal()")
    with pytest.raises(ValueError):
        script("return " + '"\\' * 200_000).state()
    in_time(time.process_time() - start, 5)


def test_items_are_found_by_their_rank():
    values = [["ShallowReactive", 1], {"a": 2, "b": 4}, [3, 3], "x", ["Ref", 3]]
    assert unflatten(values) == {"a": ["x", "x"], "b": "x"}
    page = f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(values)}</script>'
    assert nuxt_data(read_html(page)) == {"a": ["x", "x"], "b": "x"}


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], None),
        ({"a": 1}, None),
        ([{"a": 9, "b": -1, "c": "0", "d": True}], {"a": None, "b": None, "c": None, "d": None}),
        ([{"a": 0}], {"a": None}),  # a loop
        ([[1], [0]], [[None]]),
        ([["Date", "2026-01-01"]], None),
        ([["Reactive"]], None),
    ],
)
def test_what_leads_nowhere_is_nothing(values, expected):
    assert unflatten(values) == expected


def test_data_nested_without_end_is_no_data():
    deep = json.dumps([[rank + 1] for rank in range(100_000)] + [1])
    page = f'<script type="application/json" id="__NUXT_DATA__">{deep}</script>'
    assert nuxt_data(read_html(page)) is None
    assert nuxt_data(read_html("<p>nothing</p>")) is None
