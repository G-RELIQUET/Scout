"""Towns and addresses, for the places of a search."""

import logging
from typing import Annotated

import httpx2
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from scout.core.geo import Town, Towns
from scout.dashboard.api.tools import Unable, Using
from scout.dashboard.schemas import AddressSent, TownSent

log = logging.getLogger(__name__)
router = APIRouter()
SERVICE = "https://data.geopf.fr/geocodage/search"
"""Of the IGN, public and without a key. The only place that an address is sent to."""
_AT_MOST = 5
_LONGEST_ANSWER = 100_000  # bytes, when five addresses take a few thousand
_SECONDS = 10


@router.get("/towns")
def towns(tools: Using, text: Annotated[str, Query(max_length=100)] = "") -> list[TownSent]:
    """Eight at most, at each letter typed. From the file of Scout: nothing leaves.

    A former town has no postcode of its own: it shows the one of the town it joined.
    """
    return [_town(town, tools.towns) for town in tools.towns.suggest(text, limit=8)]


@router.get("/addresses")
def addresses(
    tools: Using, text: Annotated[str, Query(min_length=3, max_length=200)]
) -> list[AddressSent]:
    """Five at most, asked of the IGN when the user clicks, never while typing.

    Nothing of the text goes to the log. No answer, or one that makes no sense: 502,
    with a sentence that offers to choose a town instead.
    """
    text = " ".join(text.split())
    if len(text) < 3:  # the service would refuse it
        return []
    try:
        answer = _Answer.model_validate_json(_ask(tools.web, text))
    except (httpx2.HTTPError, ValueError) as error:
        # Its kind and no more: its message may hold the address that was asked for.
        log.warning("no address from the IGN: %s", type(error).__name__)
        raise Unable(
            502,
            "Le service public qui trouve les adresses ne répond pas. Vérifiez votre connexion"
            " à Internet, ou réessayez plus tard. Vous pouvez aussi choisir une ville à la place.",
        ) from None
    return [
        AddressSent(
            label=found.properties.label,
            latitude=found.geometry.coordinates[1],
            longitude=found.geometry.coordinates[0],
            insee=found.properties.citycode,
        )
        for found in answer.features[:_AT_MOST]
    ]


def _town(town: Town, towns: Towns) -> TownSent:
    whole = towns.get(town.part_of) if town.part_of else None
    postcodes = town.postcodes or (whole.postcodes if whole else ())
    return TownSent(
        insee=town.insee,
        name=town.name,
        postcode=postcodes[0] if postcodes else "",
        label=f"{town.name} ({postcodes[0]})" if postcodes else town.name,
        latitude=town.latitude,
        longitude=town.longitude,
    )


class _Properties(BaseModel):
    label: str = Field(min_length=1)
    citycode: str | None = None  # the INSEE code of the town


class _Geometry(BaseModel):
    coordinates: tuple[
        Annotated[float, Field(ge=-180, le=180)],  # longitude first
        Annotated[float, Field(ge=-90, le=90)],
    ]


class _Found(BaseModel):
    properties: _Properties
    geometry: _Geometry


class _Answer(BaseModel):
    """What Scout reads of the GeoJSON of the IGN."""

    features: list[_Found]


def _ask(web: httpx2.Client, text: str) -> bytes:
    """The answer as it came. ``ValueError`` when it is far too long."""
    answer = b""
    with web.stream(
        "GET",
        SERVICE,
        params={"q": text, "limit": _AT_MOST},
        follow_redirects=False,  # the address would go to someone else
        timeout=_SECONDS,
    ) as response:
        response.raise_for_status()
        for piece in response.iter_bytes():
            answer += piece
            if len(answer) > _LONGEST_ANSWER:
                raise ValueError("too long")
    return answer
