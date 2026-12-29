import pytest

from scout.core.errors import StoreError
from scout.core.settings import LEAST_PERCENT, MOST_PERCENT, ClaudeSettings
from scout.store import Store

WRITTEN = ClaudeSettings(five_hour_max_percent=60, weekly_max_percent=70, reading_model="sonnet")


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.open(tmp_path / "scout.db")


def test_nothing_chosen_leaves_the_settings_alone(store):
    assert store.limits.chosen() == {}
    assert store.limits.applied(WRITTEN) == WRITTEN


def test_each_limit_is_chosen_apart(store):
    """Two tabs may each change one."""
    store.limits.choose(five_hour_max_percent=90)
    assert store.limits.applied(WRITTEN) == ClaudeSettings(90, 70, reading_model="sonnet")
    store.limits.choose(weekly_max_percent=20)
    store.limits.choose()
    assert store.limits.chosen() == {"five_hour_max_percent": 90, "weekly_max_percent": 20}
    store.limits.choose(five_hour_max_percent=30, weekly_max_percent=40)
    assert store.limits.applied(WRITTEN) == ClaudeSettings(30, 40, reading_model="sonnet")


@pytest.mark.parametrize("name", ["five_hour_max_percent", "weekly_max_percent"])
def test_the_table_keeps_to_the_same_bounds(store, name):
    for percent in (LEAST_PERCENT, MOST_PERCENT):
        store.limits.choose(**{name: percent})
        assert store.limits.chosen() == {name: percent}
    for percent in (LEAST_PERCENT - 1, MOST_PERCENT + 1):
        with pytest.raises(StoreError):
            store.limits.choose(**{name: percent})
    assert store.limits.chosen() == {name: MOST_PERCENT}
