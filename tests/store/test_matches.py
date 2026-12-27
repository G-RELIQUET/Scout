"""What Claude still has to weigh, and the sentence it gives."""

from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.criteria import Level
from scout.core.decision import Choice, Decision
from scout.core.listing import Channel, Listing, ListingDraft
from scout.core.verdict import Finding, Judgment, Opinion, Outcome, Verdict, wish_key
from scout.store import Store
from tests.fakes import START, a_search

LATER = START + timedelta(hours=1)
PRICE = Judgment("price", Level.REQUIRED, Finding.MET, "320 000 €")
GARDEN = Judgment("garden", Level.REQUIRED, Finding.UNKNOWN, "Jardin non précisé")
CALM = Judgment(wish_key("calme"), Level.WISHED, Finding.UNKNOWN, "Pas encore examiné")
LIFT = Judgment("lift", Level.WISHED, Finding.NOT_MET, "3e étage sans ascenseur")
TO_CHECK = Verdict(Outcome.TO_CHECK, (PRICE, GARDEN, LIFT, CALM), score=66.7)
SENTENCE = "Au calme, mais au 3e étage sans ascenseur."


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.open(tmp_path / "scout.db")


@pytest.fixture
def search(store) -> int:
    return store.searches.save(a_search(), START).id


@pytest.fixture
def add(store, search):
    """A listing that Claude has read, with its verdict. Returns the id of its property."""
    names = iter(range(1000))

    def write(verdict: Verdict = TO_CHECK, moment=START, *, stock=False, read=True) -> int:
        draft = ListingDraft(
            source="exemple",
            external_id=str(next(names)),
            channel=Channel.SITE,
            description="Maison au calme.",
        )
        listing = store.listings.save(draft, moment, starting_stock=stock, whole_page=True).listing
        if read:
            store.listings.read(listing, (), moment)
        store.matches.save(search, {listing.property_id: verdict}, moment)
        return listing.property_id

    return write


def changed(verdict: Verdict, *judgments: Judgment) -> Verdict:
    """The same, with these judgments in place of those with the same key."""
    others = {judgment.key: judgment for judgment in (*verdict.judgments, *judgments)}
    return replace(verdict, judgments=tuple(others.values()))


def without(verdict: Verdict, key: str) -> Verdict:
    return replace(verdict, judgments=tuple(j for j in verdict.judgments if j.key != key))


def summary(store: Store, home: int, search: int) -> str | None:
    return store.matches.of(home)[search].summary


def the_listing(store: Store, home: int) -> Listing:
    return store.board.estate(home).listings[0]


def weigh(store: Store, search: int, home: int, *, sentence: str | None = SENTENCE) -> bool:
    """Claude finds it quiet, and gives this sentence on what ``TO_CHECK`` holds."""
    listing = the_listing(store, home)
    store.opinions.save(listing, [Opinion("calme", Finding.MET, "au calme")], LATER)
    return store.matches.weighed(search, [listing], TO_CHECK.judgments, sentence, LATER)


def test_what_was_read_is_weighed_the_news_first(store, search, add):
    stock = add(stock=True)
    old, recent = add(), add(moment=LATER)
    add(read=False)
    add(replace(TO_CHECK, outcome=Outcome.DISCARDED))
    withdrawn = add()
    store.listings.withdraw([the_listing(store, withdrawn).id], LATER)
    assert store.matches.unweighed(search, 100) == [recent, old, stock]
    assert store.matches.unweighed(search, 1) == [recent]
    assert store.matches.unweighed(search + 1, 100) == []


@pytest.mark.parametrize("choice", list(Choice))
def test_what_the_user_no_longer_wants_is_not_weighed(store, search, add, choice):
    home = add()
    store.decisions.save(home, Decision(choice=choice, decided_at=LATER))
    wanted = choice in (Choice.TO_CONTACT, Choice.VISIT_PLANNED, Choice.VISITED)
    assert store.matches.unweighed(search, 100) == ([home] if wanted else [])


@pytest.mark.parametrize("sentence", [SENTENCE, None])
def test_a_home_is_weighed_once(store, search, add, sentence):
    home = add()
    assert weigh(store, search, home, sentence=sentence)
    assert summary(store, home, search) == sentence
    assert store.matches.unweighed(search, 100) == []


def test_an_answer_without_a_sentence_leaves_the_one_before(store, search, add):
    """Claude is asked again for a new wish, and Scout refuses its sentence. The first one is
    still true: any other change would have erased it."""
    home = add()
    weigh(store, search, home)
    bright = replace(CALM, key=wish_key("lumineux"))
    store.matches.save(search, {home: changed(TO_CHECK, bright)}, LATER)
    assert store.matches.unweighed(search, 100) == [home]
    assert weigh(store, search, home, sentence=None)
    assert summary(store, home, search) == SENTENCE


PRICE_PER_M2 = Judgment("price_per_m2", Level.WISHED, Finding.NOT_MET, "3 200 €/m²")


@pytest.mark.parametrize(
    "judgment",
    [
        replace(PRICE, reason="310 000 €"),
        replace(PRICE, finding=Finding.NOT_MET),  # discarded for now
        replace(CALM, finding=Finding.MET, reason="Oui, d'après l'annonce", quote="au calme"),
        replace(GARDEN, level=Level.WISHED),
        replace(GARDEN, finding=Finding.MET, reason="500 m²"),
        Judgment("pool", Level.WISHED, Finding.UNKNOWN, "Piscine non précisée"),
        Judgment("rooms", Level.WISHED, Finding.MET, "5 pièces pour 4 demandées"),
        Judgment("age", Level.WISHED, Finding.NOT_MET, "En ligne depuis 12 jours"),
    ],
)
def test_a_sentence_stays_while_it_is_still_true(store, search, add, judgment):
    """What it speaks of is the listing, and what the home lacks."""
    home = add()
    weigh(store, search, home)
    after = replace(changed(TO_CHECK, judgment), score=70.0)
    assert store.matches.save(search, {home: after}, LATER) == 1
    assert store.matches.of(home)[search] == replace(after, summary=SENTENCE)
    assert store.matches.unweighed(search, 100) == []


@pytest.mark.parametrize(
    "after",
    [
        changed(TO_CHECK, Judgment("pool", Level.WISHED, Finding.NOT_MET, "Pas de piscine")),
        changed(TO_CHECK, replace(LIFT, reason="4e étage sans ascenseur")),
        changed(TO_CHECK, replace(LIFT, finding=Finding.MET)),
        changed(TO_CHECK, PRICE_PER_M2),
        without(TO_CHECK, "lift"),
    ],
)
def test_a_home_that_lacks_something_else_is_weighed_again(store, search, add, after):
    home = add()
    weigh(store, search, home)
    store.matches.save(search, {home: after}, LATER)
    assert summary(store, home, search) is None
    assert store.matches.unweighed(search, 100) == [home]


def test_a_price_that_moves_changes_nothing_to_the_sentence(store, search, add):
    """Claude is not told its price per square metre, only that it's too high."""
    dear = changed(TO_CHECK, PRICE_PER_M2)
    home = add(dear)
    listing = the_listing(store, home)
    store.opinions.save(listing, [Opinion("calme", Finding.UNKNOWN)], LATER)
    store.matches.weighed(search, [listing], dear.judgments, SENTENCE, LATER)
    after = changed(dear, replace(PRICE_PER_M2, reason="3 100 €/m²"))
    assert store.matches.save(search, {home: after}, LATER) == 1
    assert store.matches.unweighed(search, 100) == []


def test_a_wish_is_only_asked_about_when_claude_has_not_answered_yet(store, search, add):
    home = add()
    weigh(store, search, home)
    store.matches.save(search, {home: without(TO_CHECK, CALM.key)}, LATER)
    assert store.matches.unweighed(search, 100) == [], "one wish less"
    store.matches.save(search, {home: TO_CHECK}, LATER)
    assert store.matches.unweighed(search, 100) == [], "the same one again"

    bright = replace(CALM, key=wish_key("lumineux"))
    store.matches.save(search, {home: changed(TO_CHECK, bright)}, LATER)
    assert store.matches.unweighed(search, 100) == [home]
    assert summary(store, home, search) == SENTENCE, "still true, and shown meanwhile"
    store.matches.save(search, {home: TO_CHECK}, LATER)
    assert store.matches.unweighed(search, 100) == [], "taken back before it was asked about"


def test_an_opinion_given_for_another_search_is_not_asked_for_again(store, search, add):
    home, other = add(), store.searches.save(a_search(), START).id
    weigh(store, search, home)
    both = changed(TO_CHECK, replace(CALM, key=wish_key("lumineux")))
    store.matches.save(other, {home: both}, LATER)
    assert store.matches.unweighed(other, 100) == [home]
    listing = the_listing(store, home)
    store.opinions.save(listing, [Opinion("lumineux", Finding.UNKNOWN)], LATER)
    assert store.matches.weighed(other, [listing], both.judgments, SENTENCE, LATER)
    assert store.matches.unweighed(other, 100) == []


def test_a_sentence_on_what_has_changed_meanwhile_is_not_kept(store, search, add):
    """The user changed their search, or the page did, while Claude was answering."""
    home = add()
    store.matches.save(search, {home: without(TO_CHECK, "lift")}, LATER)
    assert not weigh(store, search, home)
    assert summary(store, home, search) is None
    assert store.matches.unweighed(search, 100) == [home]
    store.matches.save(search, {home: None}, LATER)
    assert not weigh(store, search, home)


def test_a_sentence_on_another_text_is_not_kept(store, search, add):
    """The page is opened again just after the opinions of Claude were saved."""
    home = add()
    shown = the_listing(store, home)
    store.opinions.save(shown, [Opinion("calme", Finding.MET, "au calme")], LATER)
    write_again(store, shown, "Maison sur une route passante.")
    assert not store.matches.weighed(search, [shown], TO_CHECK.judgments, SENTENCE, LATER)
    assert summary(store, home, search) is None


def test_a_wish_added_meanwhile_is_still_to_be_asked_about(store, search, add):
    home = add()
    bright = replace(CALM, key=wish_key("lumineux"))
    store.matches.save(search, {home: changed(TO_CHECK, bright)}, LATER)
    assert weigh(store, search, home), "the sentence is true all the same"
    assert summary(store, home, search) == SENTENCE
    assert store.matches.unweighed(search, 100) == [home]


def write_again(store: Store, listing: Listing, description: str) -> Listing:
    draft = ListingDraft(source="exemple", external_id=listing.external_id, channel=Channel.SITE)
    return store.listings.save(replace(draft, description=description), LATER).listing


def test_another_text_is_weighed_again_once_it_is_read(store, search, add):
    home = add()
    weigh(store, search, home)
    after = write_again(store, the_listing(store, home), "Maison sur une route passante.")
    assert summary(store, home, search) is None
    assert store.matches.unweighed(search, 100) == [], "Claude has yet to read it"
    store.listings.read(after, (), LATER)
    assert store.matches.unweighed(search, 100) == [home]


def test_what_claude_leaves_without_an_answer_is_left_alone(store, search, add):
    home, other = add(), add()
    for _ in range(3):
        assert home in store.matches.unweighed(search, 100)
        store.matches.not_weighed(search, [home])
    assert store.matches.unweighed(search, 100) == [other]
    assert store.matches.given_up(search, [home, other]) == {home}
    assert store.matches.given_up(search, [other]) == set()
    store.matches.save(
        search, {home: changed(TO_CHECK, replace(GARDEN, finding=Finding.MET))}, LATER
    )
    assert store.matches.unweighed(search, 100) == [other], "nothing new to say"


@pytest.mark.parametrize(
    "after",
    [without(TO_CHECK, "lift"), changed(TO_CHECK, replace(CALM, key=wish_key("lumineux")))],
)
def test_something_new_to_say_is_worth_another_try(store, search, add, after):
    home = add()
    for _ in range(3):
        store.matches.not_weighed(search, [home])
    assert store.matches.unweighed(search, 100) == []
    store.matches.save(search, {home: after}, LATER)
    assert store.matches.unweighed(search, 100) == [home]
    assert store.matches.given_up(search, [home]) == set()


def test_what_got_no_answer_does_not_hold_the_others_up(store, search, add):
    stock, recent = add(stock=True), add(moment=LATER)
    store.matches.not_weighed(search, [recent])
    assert store.matches.unweighed(search, 100) == [stock, recent]


def test_what_was_given_up_gets_one_more_try(store, search, add):
    """At each start of Scout, which may have been updated. One only: it may fail again."""
    weighed, read = add(), add(read=False)
    listing = the_listing(store, read).id
    for _ in range(3):
        store.matches.not_weighed(search, [weighed])
        store.listings.not_read([listing])
    homes = [weighed, read]
    assert store.matches.given_up(search, homes) == set(homes)
    assert (store.matches.unweighed(search, 9), store.listings.unread(9)) == ([], [])

    store.matches.one_more_try()
    assert store.matches.given_up(search, homes) == set()
    assert store.matches.unweighed(search, 9) == [weighed]
    assert [one.id for one in store.listings.unread(9)] == [listing]
    store.matches.not_weighed(search, [weighed])
    store.listings.not_read([listing])
    assert store.matches.given_up(search, homes) == set(homes)
