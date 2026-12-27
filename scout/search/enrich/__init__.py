"""What the public services say around the homes that are looked at. See ``base``."""

from scout.search.enrich.base import Enricher
from scout.search.enrich.market import PastSales
from scout.search.enrich.risks import RiskReports
from scout.search.enrich.travel import Trips

SERVICES: tuple[Enricher, ...] = (Trips(), PastSales(), RiskReports())
"""Those that this version of Scout asks. Each one on its own, all of them at once."""

__all__ = ["SERVICES", "Enricher"]
