"""One listing source per file.

A source says where its listings are and how to read their fields. Request
pacing, robots.txt and the database are handled for it by the loop. Contract
and admission rules: docs/sources.md.
"""

from scout.search.sources.arthurimmo import Arthurimmo
from scout.search.sources.base import Source
from scout.search.sources.century21 import Century21
from scout.search.sources.cimm import Cimm
from scout.search.sources.city_page import TownSource
from scout.search.sources.citya import Citya
from scout.search.sources.espaces_atypiques import EspacesAtypiques
from scout.search.sources.expertimo import Expertimo
from scout.search.sources.foncia import Foncia
from scout.search.sources.giboire import Giboire
from scout.search.sources.iad import Iad
from scout.search.sources.immonot import Immonot
from scout.search.sources.kwfrance import KwFrance
from scout.search.sources.letuc import LeTuc
from scout.search.sources.megagence import Megagence
from scout.search.sources.noovimo import Noovimo
from scout.search.sources.orpi import Orpi
from scout.search.sources.proprietes_privees import ProprietesPrivees
from scout.search.sources.safti import Safti

SOURCES: tuple[Source | TownSource, ...] = (
    Iad(),
    Safti(),
    Orpi(),
    Century21(),
    Immonot(),
    ProprietesPrivees(),
    Foncia(),
    Citya(),
    Expertimo(),
    Megagence(),
    Arthurimmo(),
    EspacesAtypiques(),
    Cimm(),
    LeTuc(),
    Noovimo(),
    KwFrance(),
    Giboire(),
)
"""Every site that this version of Scout reads. A new one is a file, and a name here."""
