"""Which version of Scout comes after another."""

import pytest

from scout.core.version import is_newer, read_version


@pytest.mark.parametrize(
    ("text", "version"),
    [
        ("v1.2.0", "1.2.0"),
        ("1.2", "1.2"),
        (" v10 ", "10"),
        ("1.2rc1", None),
        ("v1.2-beta", None),
        ("", None),
        ("1.2 <b>", None),
        ("١.٢", None),
        ("1." * 9 + "1", None),
        ("9" * 5000, None),
    ],
)
def test_reading(text, version):
    assert read_version(text) == version


@pytest.mark.parametrize(
    ("version", "than", "newer"),
    [
        ("1.0.0", "0.9.9", True),
        ("1.10", "1.9", True),
        ("1.2.1", "1.2", True),
        ("1.2.0", "1.2", False),
        ("1.2", "1.2.0", False),
        ("0.9", "1.0", False),
        ("2.0", "1.0.dev3", False),
        ("nothing", "1.0", False),
    ],
)
def test_order(version, than, newer):
    assert is_newer(version, than) is newer
