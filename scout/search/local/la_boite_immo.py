"""La Boîte Immo, the program behind the sites of many agencies, and behind that of Le Tuc.

It dresses them in a dozen ways, and each has its own addresses and its own pages. Only the pages
of one dress are known so far, that of Le Tuc. In another one, the reader finds nothing that it
counts on, and leaves the site to the next reader.
"""

import re
from dataclasses import replace
from urllib.parse import urljoin

from scout.core.agency import Clues
from scout.core.listing import ListingDraft
from scout.core.state import SourceInfo
from scout.search.local.base import AgencySource, is_readable, own_path
from scout.search.sources.base import Fetch, Page
from scout.search.sources.letuc import HOME, LeTuc

SIGN = re.compile(r'<meta property="generator" content="bObcat"')
# On top of what Le Tuc leaves aside: garages, cellars.
_NO_HOME = "bureaux?|commerces?|entrepots?|fonds|local|locaux|murs"
# « vente/44-loire-atlantique/7-nantes/1-maison/t4/99-titre/ », « ventes/7-nantes/maison/99-titre »
ADDRESS = re.compile(
    r"ventes?/(?:(?P<department>[^/-]*)-[^/]*/)?\d*-(?P<town>[^/]*)/(?:\d+-)?"
    rf"(?!(?:{_NO_HOME})[-/])(?P<type>[a-z][^/]*)/(?:t(?P<rooms>\d*)/)?(?P<listing>\d+-[^/?#]*)/?"
)


class LaBoiteImmo:
    key = "la_boite_immo"

    def knows(self, home: Page) -> bool:
        """By the name that the program gives itself. Its editor signs other sites too."""
        return SIGN.search(home.text) is not None

    async def look(self, info: SourceInfo, home: Page, fetch: Fetch) -> Clues | None:
        clues = Clues(maps=(urljoin(home.url, "/sitemap.xml"),))
        return clues if await is_readable(self.source(info, clues), fetch) else None

    def source(self, info: SourceInfo, clues: Clues) -> "LaBoiteImmoSite":
        return LaBoiteImmoSite(info, clues)


class LaBoiteImmoSite(AgencySource, LeTuc):
    """An agency, read as Le Tuc is."""

    def read_address(self, url: str) -> ListingDraft | None:
        found = ADDRESS.fullmatch(own_path(url, self.info) or "")
        if found is None:
            return None
        said = found.groupdict("")
        lead = super().read_address(
            f"{HOME}/vente/{said['department']}-/1-{said['town']}/1-{said['type']}"
            f"/t{said['rooms']}/{said['listing']}/"
        )
        return lead and replace(lead, url=url)
