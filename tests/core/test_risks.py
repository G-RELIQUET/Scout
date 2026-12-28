"""Where Géorisques is asked about: the home, or its whole town."""

import pytest

from scout.core.geo import Towns, load_towns
from scout.core.listing import Facts
from scout.core.risks import place_of


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


@pytest.mark.parametrize(
    ("known", "place"),
    [
        # A hundred metres around: enough for a risk, too little to say which home it is.
        ({"latitude": 47.218371, "longitude": -1.553621}, "47.218 -1.554"),
        ({"latitude": 47.2, "longitude": -1.553621, "city": "Nantes"}, "47.200 -1.554"),
        # Its site blurs the position: a kilometre away, the ground is another one.
        ({"latitude": 47.22, "longitude": -1.55, "city": "Nantes", "postcode": "44000"}, "44109"),
        ({"latitude": 47.22, "longitude": -1.55}, None),
        ({"city": "Nantes", "postcode": "44000"}, "44109"),
        ({"latitude": 47.218371}, None),
        ({"postcode": "44150"}, None),  # several towns
        ({"city": "Cordieux"}, "01262"),  # a former town: the State only knows today's
        ({"city": "L'Estaque", "postcode": "13016"}, "13216"),
        ({"city": "Lyon", "postcode": "69003"}, "69383"),
        ({}, None),
    ],
)
def test_a_place_or_a_town_or_nothing(towns, known, place):
    assert place_of(Facts(**known), towns) == place
