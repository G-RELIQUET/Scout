"""Netty, the program behind the sites of many agencies, and behind that of KW France.

However different they look, the page of a home holds the same record on all of them. Only the
addresses change: most say as much as those of KW France, some a type and a town
(« /vente/vente-maison-oudon,VM99001 »), and others nothing but the reference.
"""

from dataclasses import replace
from urllib.parse import urljoin

from scout.core.agency import Clues
from scout.core.listing import ListingDraft
from scout.core.state import SourceInfo
from scout.search.local.base import AgencySource, is_readable, own_path
from scout.search.sources.base import Fetch, Page
from scout.search.sources.kwfrance import DATA, HOME, KwFrance


class Netty:
    key = "netty"

    def knows(self, home: Page) -> bool:
        """By what every page hands to the scripts of the program, this one included."""
        return DATA.search(home.text) is not None

    async def look(self, info: SourceInfo, home: Page, fetch: Fetch) -> Clues | None:
        clues = Clues(maps=(urljoin(home.url, "/sitemap.xml"),))
        return clues if await is_readable(self.source(info, clues), fetch) else None

    def source(self, info: SourceInfo, clues: Clues) -> "NettySite":
        return NettySite(info, clues)


class NettySite(AgencySource, KwFrance):
    """An agency, read as KW France is."""

    def read_address(self, url: str) -> ListingDraft | None:
        path = own_path(url, self.info)
        lead = None if path is None else super().read_address(f"{HOME}/{path}")
        if lead is None:
            return None
        if lead.known.postcode is None:  # « loire-atlantique-44 » stands there for a town
            lead = replace(lead, facts=tuple(f for f in lead.facts if f.name != "city"))
        return replace(lead, url=url)
