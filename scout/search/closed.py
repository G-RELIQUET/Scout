"""The sites that Scout never opens, whoever leads to them: see docs/sources.md.

No source is written for them, and the directory of local agencies leaves them out. This is what
the door of every site looks at, for the day when one of the two is wrong.
"""

from scout.core.portals import WITHOUT_CONSENT, is_under, portal_of


def is_closed(host: str) -> bool:
    """« nantes.laforet.com » too: all that is under a big site, or under one whose conditions
    forbid robots or extraction."""
    return portal_of(host) is not None or any(is_under(host, name) for name in WITHOUT_CONSENT)
