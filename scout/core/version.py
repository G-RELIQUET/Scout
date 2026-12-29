"""Which version of Scout comes after another."""

import re

_VERSION = re.compile(r"v?(\d{1,6}(?:\.\d{1,6}){0,3})", re.ASCII)


def read_version(text: str) -> str | None:
    """« v1.2.0 » gives « 1.2.0 ». None for anything else, trial versions included (« 1.2rc1 »):
    nobody is told about those."""
    found = _VERSION.fullmatch(text.strip())
    return found and found[1]


def is_newer(version: str, than: str) -> bool:
    """1.10 comes after 1.9, and 1.2.0 is 1.2. In doubt, no."""
    one, other = read_version(version), read_version(than)
    return bool(one and other) and _parts(one) > _parts(other)


def _parts(version: str) -> tuple[int, ...]:
    parts = [int(part) for part in version.split(".")]
    return tuple(parts + [0] * (4 - len(parts)))
