from enum import StrEnum

import pytest

from scout.core import listing
from scout.core.listing import (
    FACT_NAMES,
    LABELS,
    Channel,
    Fact,
    Facts,
    Heating,
    Kind,
    ListingDraft,
    Origin,
    merge,
)


def test_every_choice_has_a_french_name():
    choices = {
        member
        for kind in vars(listing).values()
        if isinstance(kind, type) and issubclass(kind, StrEnum) and kind not in (Origin, Channel)
        for member in kind
    }
    assert choices, "no choice found: this test would prove nothing"
    assert choices == set(LABELS)


def test_a_fact_takes_the_type_of_its_field():
    assert Fact("heating", ["gas", "wood"], Origin.FIELD).value == {Heating.GAS, Heating.WOOD}
    assert Fact("kind", "house", Origin.FIELD).value is Kind.HOUSE
    assert Fact("sale_forms", [], Origin.FIELD).value == frozenset()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("price", "350 000 €"),
        ("price", True),
        ("price", 0),
        ("rooms", 4.5),
        ("garden", "oui"),
        ("kind", "castle"),
        ("colour", "red"),
        ("garden", None),
    ],
)
def test_a_fact_of_the_wrong_kind_is_refused(name, value):
    with pytest.raises(ValueError):
        Fact(name, value, Origin.FIELD)


@pytest.mark.parametrize("origin", [Origin.TEXT, Origin.WORDS])
@pytest.mark.parametrize("quote", [None, "", "  "])
def test_a_fact_read_in_a_text_needs_its_quote(origin, quote):
    with pytest.raises(ValueError):
        Fact("garden", True, origin, quote)


def test_the_most_trusted_origin_wins_whatever_the_order():
    facts = [
        Fact("bedrooms", 2, Origin.ADDRESS),
        Fact("bedrooms", 4, Origin.FIELD),
        Fact("bedrooms", 3, Origin.TEXT, "trois chambres"),
        Fact("garden", True, Origin.TEXT, "beau jardin"),
        Fact("garden", False, Origin.WORDS, "sans jardin"),
    ]
    assert merge(facts) == merge(reversed(facts)) == Facts(bedrooms=4, garden=True)


def test_a_listing_that_says_nothing_is_all_unknown():
    draft = ListingDraft(source="exemple", external_id="1", channel=Channel.SITE)
    assert all(getattr(draft.known, name) is None for name in FACT_NAMES)


@pytest.mark.parametrize(
    "fields",
    [
        {"url": "javascript:alert(1)"},
        {"url": "//agence.example/a"},
        {"url": "file:///etc/passwd"},
        {"photos": ("https://agence.example/1.jpg", "javascript:alert(1)")},
        {"photos": ("http://agence.example/1.jpg",)},
        {"photos": ("data:image/svg+xml,<svg/>",)},
    ],
)
def test_a_listing_only_brings_web_addresses(fields):
    """They become links and images in the dashboard."""
    with pytest.raises(ValueError, match="address"):
        ListingDraft(source="exemple", external_id="1", channel=Channel.SITE, **fields)
