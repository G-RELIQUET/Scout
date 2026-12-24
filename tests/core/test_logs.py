import logging
import re
from datetime import UTC, datetime

import pytest

from scout.core.logs import start_logging, stop_logging
from scout.core.paths import Home, prepare

log = logging.getLogger("scout.search.exemple")


@pytest.fixture
def home(private_home):
    home = Home(private_home)
    prepare(home)
    yield home
    stop_logging()
    logging.getLogger("scout").setLevel(logging.NOTSET)


def lines(home: Home) -> list[str]:
    return (home.logs / "scout.log").read_text(encoding="utf-8").splitlines()


def test_a_line_says_when_how_serious_and_where(home):
    start_logging(home)
    record = log.makeRecord(log.name, logging.WARNING, "", 0, "Relevé fini en %d s", (12,), None)
    record.created = datetime(2026, 12, 23, 9, 15, tzinfo=UTC).timestamp()
    log.handle(record)
    assert lines(home) == ["2026-12-23T09:15:00Z WARNING scout.search.exemple: Relevé fini en 12 s"]


def test_any_text_can_be_logged(home):
    start_logging(home)
    log.info("dossier « %s »", "\udce9t\udce9")
    assert lines(home)[0].endswith("dossier « \\udce9t\\udce9 »")


def test_an_error_that_quotes_a_page_gives_nobody_away(home):
    start_logging(home)
    try:
        int("06 39 98 12 34")
    except ValueError:
        log.exception("page de camille@agence.example")
    text = "\n".join(lines(home))
    assert "ValueError: invalid literal" in text
    assert "39 98" not in text
    assert "camille" not in text


def test_only_scout_writes_there(home):
    start_logging(home, verbose=True)
    logging.getLogger("httpx2").error("GET https://site.example")
    logging.getLogger().error("quelqu'un d'autre")
    log.info("nous")
    assert [line.partition(": ")[2] for line in lines(home)] == ["nous"]


def test_details_are_only_kept_when_asked_for(home):
    start_logging(home)
    log.debug("détail")
    log.info("essentiel")
    start_logging(home, verbose=True)
    log.debug("détail demandé")
    assert [line.partition(": ")[2] for line in lines(home)] == ["essentiel", "détail demandé"]


def test_a_log_that_is_stopped_lets_go_of_its_file(home, capsys):
    start_logging(home)
    log.info("nous")
    stop_logging()
    (home.logs / "scout.log").unlink()  # refused on Windows as long as it is open
    log.info("trop tard")
    stop_logging()
    assert list(home.logs.iterdir()) == []
    assert capsys.readouterr() == ("", "")


def test_the_log_never_takes_more_than_five_megabytes(home):
    start_logging(home)
    for _ in range(600):
        log.info("x" * 10_000)
    sizes = [file.stat().st_size for file in home.logs.iterdir()]
    assert len(sizes) == 5
    assert max(sizes) <= 1_000_000


def test_without_a_log_scout_goes_on_and_says_it_once(home, capsys):
    home.logs.rmdir()
    home.logs.touch()  # a file where the folder should be
    start_logging(home)
    log.error("perdu")
    log.error("perdu aussi")
    said = capsys.readouterr().err
    assert re.fullmatch(r"Scout ne peut pas écrire dans son journal « .*scout\.log ».*\n", said)


def test_a_disk_that_fails_later_does_not_flood_the_screen(home, capsys):
    (home.logs / "scout.log").write_text("x" * 1_000_000, encoding="utf-8")
    (home.logs / "scout.log.3").touch()
    (home.logs / "scout.log.4").mkdir()  # the oldest file can't be deleted
    start_logging(home)
    log.error("perdu")
    log.error("perdu aussi")
    said = capsys.readouterr().err
    assert re.fullmatch(r"Scout ne peut pas écrire dans son journal « .*scout\.log ».*\n", said)


def test_before_the_log_starts_nothing_falls_on_the_screen(capsys, monkeypatch):
    monkeypatch.setattr(logging.getLogger(), "handlers", [])  # those of pytest
    log.error("technical words")
    assert capsys.readouterr() == ("", "")
