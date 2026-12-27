"""Nothing private goes into the repository, on the computer of whoever has written it down.

``tests/fixtures/private/never_publish.txt`` holds one name, town or amount a line, those of a
real search for instance. Git ignores it, and the message of this test never repeats them.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
WRITTEN_DOWN = ROOT / "tests" / "fixtures" / "private" / "never_publish.txt"
ALL_OF_FRANCE = {  # a list of the whole country says nothing of anyone
    ROOT / "scout" / "core" / "communes.csv",
    ROOT / "scout" / "search" / "local" / "agencies.csv",
}
NOT_TEXT = {".png", ".woff2"}


def private_words(lines: str) -> re.Pattern[str]:
    """« 250 000 » is also found in 250000 and in 250_000. Never inside a longer word."""
    words = [r"[\s_]*".join(map(re.escape, line.split())) for line in lines.splitlines()]
    return re.compile(rf"(?<!\w)(?:{'|'.join(filter(None, words))})(?!\w)", re.IGNORECASE)


def public_files() -> list[Path]:
    """What a commit could take: all that git doesn't ignore."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        encoding="utf-8",
    )
    files = [ROOT / name for name in listed.stdout.split("\0") if name]
    return [file for file in files if file.is_file() and file.suffix not in NOT_TEXT]


@pytest.mark.skipif(
    not (WRITTEN_DOWN.exists() and (ROOT / ".git").exists()),
    reason="nothing private is written down here",
)
def test_nothing_private_is_in_a_public_file():
    private = private_words(WRITTEN_DOWN.read_text(encoding="utf-8"))
    found = [
        f"{file.relative_to(ROOT)}:{number}"
        for file in public_files()
        if file not in ALL_OF_FRANCE
        for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1)
        if private.search(line)
    ]
    assert found == []


def test_an_amount_is_found_however_it_is_written():
    private = private_words("Angers\n\n250 000\n")
    for told in ("à Angers.", "ANGERS", "250000 €", "250_000", "250\N{NARROW NO-BREAK SPACE}000 €"):
        assert private.search(told), told
    for other in ("Rangers", "1250000", "250 0001", ""):
        assert not private.search(other), other
