from pathlib import Path

import pytest

from tests.search.steps.world import Site, World


@pytest.fixture
def site() -> Site:
    return Site()


@pytest.fixture
def world(tmp_path: Path, site: Site) -> World:
    """This site alone, and one search: a house in Nantes, 350 000 € at most."""
    return World.open(tmp_path / "scout.db", site)
