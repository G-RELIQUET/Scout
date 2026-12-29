"""What sites write in ``robots.txt``, well or badly, and what Scout makes of it."""

import time

import pytest

from scout.core.state import Texts
from scout.search.robots import Robots
from tests.patience import in_time

HOME = "https://www.exemple.example"
FOR_ALL = "User-agent: *\n"


def closed(text: str, *paths: str) -> list[str]:
    """Those of these addresses that the file closes to Scout."""
    robots = Robots.read(text, "ScoutImmo")
    return [path for path in paths if not robots.allows(HOME + path)]


def delay(text: str) -> float | None:
    return Robots.read(text, "ScoutImmo").delay


def texts(text: str) -> Texts:
    return Robots.read(text, "ScoutImmo").texts


# Who the rules are for


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Sitemap: https://www.exemple.example/plan.xml",
        "Disallow: /",  # for nobody
        "User-agent: Autre\nDisallow: /",
        "User-agent: Scout\nDisallow: /",
        "User-agent: ScoutImmoPlus\nDisallow: /",
        "User-agent: *bot\nDisallow: /",
        "User-agent:\nDisallow: /",
    ],
)
def test_what_is_not_said_to_scout_nor_to_all_closes_nothing(text):
    assert closed(text, "/", "/annonces/1") == []


@pytest.mark.parametrize(
    "name", ["ScoutImmo", "scoutimmo", "SCOUTIMMO", "ScoutImmo/1.0", "ScoutImmo (agent)"]
)
def test_the_rules_for_scout_replace_those_for_all(name):
    text = f"{FOR_ALL}Disallow: /\n\nUser-agent: {name}\nDisallow: /prive"
    assert closed(text, "/annonces/1", "/prive/1") == ["/prive/1"]
    assert closed(text.replace(name, "Autre"), "/annonces/1", "/prive/1") == [
        "/annonces/1",
        "/prive/1",
    ]


def test_naming_scout_without_a_rule_opens_everything_to_it():
    assert closed(f"{FOR_ALL}Disallow: /\n\nUser-agent: ScoutImmo\n", "/annonces/1") == []


@pytest.mark.parametrize("name", ["*", "ScoutImmo"])
def test_several_groups_for_the_same_name_add_up(name):
    text = (
        f"User-agent: {name}\nDisallow: /a\n\n"
        "User-agent: Autre\nDisallow: /b\n\n"
        f"User-agent: {name}\nDisallow: /c"
    )
    assert closed(text, "/a", "/b", "/c") == ["/a", "/c"]


@pytest.mark.parametrize(
    "between",
    ["", "\n", "# rien\n", "Sitemap: https://www.exemple.example/x\n", "Crawl-delay: 9\n"],
)
def test_names_that_follow_each_other_share_their_rules(between):
    names = ["User-agent: Autre\n", "User-agent: ScoutImmo\n", "User-agent: Encore\n"]
    assert closed(between.join(names) + "Disallow: /a\nDisallow: /b", "/a", "/b") == ["/a", "/b"]


def test_a_name_after_a_rule_starts_another_group():
    text = "User-agent: ScoutImmo\nDisallow: /a\nUser-agent: Autre\nDisallow: /b"
    assert closed(text, "/a", "/b") == ["/a"]


# How they are written


@pytest.mark.parametrize(
    "text",
    [
        "User-agent: *\nDisallow: /prive",
        "User-agent : *\nDisallow : /prive",
        "user-agent:*\ndisallow:/prive",
        "USER-AGENT: *\nDISALLOW:\t/prive\t",
        "\ufeffUser-agent: *\nDisallow: /prive",
        "User-agent: *\r\nDisallow: /prive\r\n",
        "User-agent: *\rDisallow: /prive\r",
        "User-agent: * # tous\nDisallow: /prive # le reste est ouvert",
        "\n\n  User-agent: *\n\n  Disallow: /prive\n",
        "User-agent: *\n<html>\n:\nn'importe quoi\nNoindex: /annonces\nDisallow: /prive",
        "User-agent: *\nDisallow:\nDisallow: /prive",
    ],
)
def test_every_way_to_write_the_same_rule_counts(text):
    assert closed(text, "/", "/annonces/1", "/prive", "/prive/1") == ["/prive", "/prive/1"]


def test_only_the_first_500_kb_are_read():
    begin, filler = f"{FOR_ALL}Disallow: /a\n", "# " + "x" * 97 + "\n"
    assert closed(begin + filler * 4_000 + "Disallow: /b", "/a", "/b") == ["/a", "/b"]
    assert closed(begin + filler * 6_000 + "Disallow: /b", "/a", "/b") == ["/a"]


def test_a_rule_cut_by_that_limit_is_not_read_as_a_shorter_one():
    limit = 500 * 1024
    text = f"{FOR_ALL}#".ljust(limit - len("\nDisallow: /"), "x") + "\nDisallow: /prive"
    assert text[:limit].endswith("\nDisallow: /")
    assert closed(text, "/annonces/1") == []


@pytest.mark.parametrize("text", ["\x00\x01", "\ud800", ":", "User-agent", "Allow", "%", "*$" * 9])
def test_nothing_in_the_file_or_the_address_makes_it_fail(text):
    robots = Robots.read(f"{text}\nUser-agent: *\nDisallow: {text}\nCrawl-delay: {text}", "Scout")
    assert robots.allows(f"{HOME}/annonces/1")
    robots.allows(HOME + text)
    robots.allows(text)


# What a rule closes


@pytest.mark.parametrize(
    ("rules", "path", "is_open"),
    [
        # The longest wins, wherever it stands. « Allow » wins a tie.
        ("Disallow: /\nAllow: /annonces", "/annonces/1", True),
        ("Allow: /annonces\nDisallow: /", "/annonces/1", True),
        ("Allow: /\nDisallow: /annonces", "/annonces/1", False),
        ("Disallow: /page\nAllow: /page", "/page", True),
        ("Allow: /*.html\nDisallow: /annonces", "/annonces/1.html", False),
        ("Allow: /annonces/*\nDisallow: /annonces/", "/annonces/1", True),
        # The beginning of the path is enough, and capitals matter.
        ("Disallow: /fish", "/fish.html", False),
        ("Disallow: /fish", "/Fish", True),
        ("Disallow: /fish", "/annonces/fish", True),
        ("Disallow: /fish/", "/fish", True),
        # « * » is anything, even nothing. « $ » is the end, and only there.
        ("Disallow: /*.php", "/dossier/a.php?b=1", False),
        ("Disallow: /*.php", "/a.PHP", True),
        ("Disallow: /*.php$", "/a.php", False),
        ("Disallow: /*.php$", "/a.php?b=1", True),
        ("Disallow: /*.php$", "/a.php.php", False),
        ("Disallow: /fish*.php", "/fishheads/catfish.php?id=2", False),
        ("Disallow: /fish*.php", "/fish.php", False),
        ("Disallow: /a*b*c", "/axxbyyc", False),
        ("Disallow: /a*b*c", "/acb", True),
        ("Disallow: /ab*b", "/ab", True),
        ("Disallow: /*aa*aa", "/aaa", True),
        ("Disallow: /*aa*aa", "/aaaa", False),
        ("Disallow: /***a", "/xa", False),
        ("Disallow: *", "/annonces/1", False),
        ("Disallow: *1", "/annonces/1", False),
        ("Disallow: /$", "/", False),
        ("Disallow: /$", "/annonces", True),
        ("Disallow: /a$b", "/a$b", False),
        ("Disallow: /a$b", "/a", True),
        # The query counts.
        ("Disallow: /*?", "/annonces?page=2", False),
        ("Disallow: /*?", "/annonces?", False),
        ("Disallow: /*?", "/annonces", True),
        ("Disallow: /*page=", "/annonces?page=2", False),
        # The same letter may be written in several ways.
        ("Disallow: /~a", "/%7Ea", False),
        ("Disallow: /%7ea", "/~a", False),
        ("Disallow: /%7Ea", "/%7ea", False),
        ("Disallow: /maison-à", "/maison-%C3%A0", False),
        ("Disallow: /maison-%c3%a0", "/maison-à", False),
        ("Disallow: /a%2Fb", "/a/b", True),
        ("Disallow: /%2A", "/annonces", True),
        ("Disallow: /%2A", "/*", False),
        ("Disallow: /100%$", "/100%25", False),
        ("Disallow: /%7Ea\nAllow: /~a", "/~a", True),
    ],
)
def test_a_rule_closes_what_it_says(rules, path, is_open):
    assert closed(FOR_ALL + rules, path) == ([] if is_open else [path])


@pytest.mark.parametrize(
    ("address", "is_open"),
    [
        ("https://www.exemple.example", False),
        ("https://www.exemple.example/", False),
        ("https://www.exemple.example#haut", False),
        ("https://www.exemple.example/annonces", True),
        ("https://www.exemple.example?page=2", True),
    ],
)
def test_the_home_page_has_a_path_like_any_other(address, is_open):
    robots = Robots.read(f"{FOR_ALL}Disallow: /$", "ScoutImmo")
    assert robots.allows(address) is is_open


@pytest.mark.parametrize("end", ["", "$", "b", "b$"])
def test_no_rule_takes_more_than_a_moment(end):
    text = FOR_ALL + "\n".join(f"Disallow: /{'a*' * length}{end}" for length in range(1, 900))
    robots = Robots.read(text, "ScoutImmo")
    begin = time.process_time()
    robots.allows(f"{HOME}/{'a' * 5_000}")
    in_time(time.process_time() - begin, 1)


# How long to wait


@pytest.mark.parametrize(
    ("said", "seconds"),
    [
        ("10", 10),
        ("2.5", 2.5),
        ("", None),
        ("dix", None),
        ("-1", None),
        ("nan", None),
        ("inf", None),
    ],
)
def test_the_delay_asked_for_is_a_number_of_seconds(said, seconds):
    assert delay(f"{FOR_ALL}Crawl-delay: {said}") == seconds


def test_the_delay_follows_the_same_names_as_the_rules():
    text = f"{FOR_ALL}Crawl-delay: 20\nDisallow: /a\nCrawl-delay: 5\n\nUser-agent: Autre\n"
    assert delay(f"{text}Crawl-delay: 90") == 20
    assert delay(f"{text}Disallow: /\n\nUser-agent: ScoutImmo\nDisallow: /b") is None
    assert delay("") is None


# What may be done with the texts


@pytest.mark.parametrize(
    ("signals", "expected"),
    [
        ("search=yes, ai-train=no", Texts.FREE),
        ("search=yes, ai-input=yes, ai-train=no", Texts.FREE),
        ("search=yes,ai-train=no,use=full", Texts.FREE),
        ("ai-input=no", Texts.NOT_BY_AI),
        ("Search=Yes , AI-Input = No", Texts.NOT_BY_AI),
        ("search=yes,ai-train=no,use=reference", Texts.EXTRACT),
        ("use=something-new", Texts.EXTRACT),
        ("use=reference, ai-input=yes", Texts.EXTRACT),
        ("", Texts.FREE),
        ("n'importe quoi,=,", Texts.FREE),
    ],
)
def test_the_signals_say_what_may_be_done_with_the_texts(signals, expected):
    text = f"{FOR_ALL}Content-Signal: {signals}\nAllow: /"
    assert texts(text) == expected
    assert closed(text, "/annonces/1") == []


@pytest.mark.parametrize("signal", ["search=no", "use=immediate", "ai-train=no, search=no"])
def test_a_site_that_lets_nothing_be_kept_is_closed(signal):
    assert closed(f"{FOR_ALL}Content-Signal: {signal}\nAllow: /", "/", "/a") == ["/", "/a"]


def test_signals_belong_to_their_group():
    signals = "Content-Signal: ai-input=no, search=no\n"
    assert texts(f"User-agent: Autre\n{signals}\n{FOR_ALL}Allow: /") == Texts.FREE
    assert texts(f"{FOR_ALL}{signals}\nUser-agent: ScoutImmo\nAllow: /") == Texts.FREE
    assert closed(f"User-agent: Autre\n{signals}", "/annonces/1") == []


@pytest.mark.parametrize("name", ["Claude-User", "Claude-Web"])
def test_a_site_closed_to_claude_keeps_its_texts_from_it(name):
    text = f"{FOR_ALL}Allow: /\n\nUser-agent: {name}\nDisallow: "
    assert texts(text + "/") == Texts.NOT_BY_AI
    assert texts(text + "/admin") == Texts.FREE
    assert closed(text + "/", "/annonces/1") == []  # these rules are not for Scout


def test_a_site_closed_to_the_robots_that_train_an_ai_is_open_to_claude_who_reads():
    assert texts("User-agent: ClaudeBot\nUser-agent: anthropic-ai\nDisallow: /") == Texts.FREE
