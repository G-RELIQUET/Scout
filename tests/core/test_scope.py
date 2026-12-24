from scout.core.listing import Kind
from scout.core.scope import Scope, Zone

HOUSES_IN_NANTES = Zone(frozenset({Kind.HOUSE}), frozenset({"44109"}))
FLATS_IN_RENNES = Zone(frozenset({Kind.APARTMENT}), frozenset({"35238"}))
SCOPE = Scope((HOUSES_IN_NANTES, FLATS_IN_RENNES))


def test_two_searches_do_not_mix():
    assert SCOPE.may_hold(Kind.HOUSE, ["44109"])
    assert not SCOPE.may_hold(Kind.APARTMENT, ["44109"])
    assert not SCOPE.may_hold(Kind.HOUSE, ["35238"])


def test_a_doubt_counts_as_a_yes():
    assert SCOPE.may_hold(None, ["44109"])
    assert SCOPE.may_hold(Kind.HOUSE, ["17300", "44109"])


def test_an_unknown_place_is_nowhere():
    assert not SCOPE.may_hold(Kind.HOUSE, [])
    assert not Scope().may_hold(Kind.HOUSE, ["44109"])


def test_whoever_looked_wider_has_nothing_left_to_look_for():
    wider = Scope((Zone(frozenset({Kind.HOUSE, Kind.LAND}), frozenset({"44109", "44143"})),))
    assert wider.covers(Scope((HOUSES_IN_NANTES,)))
    assert SCOPE.covers(SCOPE)
    assert SCOPE.covers(Scope())


def test_another_town_or_another_kind_has_to_be_looked_for():
    assert not Scope((HOUSES_IN_NANTES,)).covers(SCOPE)
    assert not SCOPE.covers(Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"35238"})),)))
    assert not Scope().covers(Scope((HOUSES_IN_NANTES,)))


def test_two_searches_together_may_cover_a_third():
    both = Zone(frozenset({Kind.HOUSE}), frozenset({"44109", "35238"}))
    halves = (HOUSES_IN_NANTES, Zone(frozenset({Kind.HOUSE}), frozenset({"35238"})))
    assert Scope(halves).covers(Scope((both,)))
