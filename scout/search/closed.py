"""The sites that Scout never opens, whoever leads to them: see docs/sources.md.

No source is written for them, and the directory of local agencies leaves them out. This list is
what the door of every site looks at, for the day when one of the two is wrong.
"""

PORTALS = frozenset(
    {
        "bienici.com",
        "leboncoin.fr",
        "lefigaro.fr",
        "logic-immo.com",
        "ouestfrance-immo.com",
        "pap.fr",
        "paruvendu.fr",
        "seloger.com",
    }
)
"""Their listings come by the alerts that they send, by the extension, or by hand."""

WITHOUT_CONSENT = frozenset(
    {
        "fnaim.fr",
        "guy-hoquet.com",
        "human-immobilier.fr",
        "laforet.com",
        "lesiteimmo.com",
        "procivis.fr",
        "sextantfrance.fr",
        "squarehabitat.fr",
        "superimmo.com",
    }
)
"""Their conditions forbid robots or extraction. One that agrees leaves this list."""


def is_closed(host: str) -> bool:
    """« nantes.laforet.com » too: all that is under a site of the list."""
    parts = host.lower().rstrip(".").split(".")
    return any(".".join(parts[first:]) in PORTALS | WITHOUT_CONSENT for first in range(len(parts)))
