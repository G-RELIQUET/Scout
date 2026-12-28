"""The sites of local agencies: hundreds of them, that no file of Scout names.

- ``base``: what a reader of such sites is, and the source that it makes of one of them.
- ``directory``: the agencies near a search, from a list that comes with Scout.
- ``admission``: whether a site may be read, and by which reader.
- One file per software that agencies have their sites made with, then ``generic``.

Rules: docs/sources.md, « Agences locales ».
"""

from scout.search.local.base import Reader
from scout.search.local.ecomouest import Ecomouest
from scout.search.local.generic import Generic
from scout.search.local.la_boite_immo import LaBoiteImmo
from scout.search.local.netty import Netty

READERS: tuple[Reader, ...] = (Netty(), LaBoiteImmo(), Ecomouest(), Generic())
"""``Generic`` knows every site: it comes last."""
