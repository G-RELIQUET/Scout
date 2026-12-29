"""Whether the site of an agency may be read: its home page, its legal notice, then the readers."""

import asyncio
import json
from collections import Counter
from pathlib import Path
from time import process_time

import pytest
from bs4.builder import ParserRejectedMarkup

from scout.core.agency import Clues, Standing
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
)
from scout.core.listing import Kind
from scout.core.privacy import REMOVED, scrub
from scout.core.state import SourceInfo
from scout.search.local.admission import look_at
from scout.search.sources import structured
from scout.search.sources.base import Page
from tests.patience import in_time

HOME = "https://www.agence.example"
INFO = SourceInfo(key="agence.example", label="Agence", home=f"{HOME}/", kinds=frozenset(Kind))
WELCOME = "<h1>Agence Exemple</h1><p>Des maisons et des jardins près de Nantes</p>"
LINK = '<a href="/mentions-legales">Mentions légales</a>'
IDENTITY = (
    "<p>Site édité par Agence Exemple, SARL au capital de 1 000 €, RCS Nantes.</p>"
    "<p>Hébergement : Hébergeur Exemple, Angers.</p>"
)
NOTICE = f"<h1>Mentions légales</h1>{IDENTITY}"
TERMS = (
    "<h1>Conditions</h1><p>Le site présente les biens que l'agence vend. Les prix sont donnés à"
    " titre indicatif, et toute visite se demande par téléphone ou à l'agence.</p>"
)
NO_ROBOT = "Tout robot est interdit."
CLUES = Clues(lists=(f"{HOME}/vente",))

UNREADABLE = {
    "closed": PageClosedError("…"),
    "elsewhere": SiteChangedError("…"),
    "script": "<title>Agence</title><div id='app'></div><script>const say = 'capital'</script>",
    "pdf": f"%PDF-1.4 {IDENTITY}",
    "endless": NOTICE + "<p>Les maisons de Nantes</p>" * 10_000,
    "english": "<h1>Legal notice</h1><p>Capital: 1 000 €. RCS Nantes. The owner of the site is the"
    " agency, and the visitor accepts the law. The homes shown on the site are for sale.</p>",
}


class Site:
    """Stands for the door: a page or an error at each address, and what it was asked for."""

    def __init__(self, held):
        self.held = {f"{HOME}{path}": found for path, found in held.items()}
        self.asked = []

    async def results(self, url):
        self.asked.append(url.removeprefix(HOME))
        found = self.held.get(url, PageGoneError("Plus en ligne."))
        if isinstance(found, Exception):
            raise found
        return Page(url, found)


class Invented:
    """A reader that knows the site or not, and what it answers."""

    def __init__(self, key="invented", *, knows=True, finds=CLUES):
        self.key, self.known, self.finds, self.asked = key, knows, finds, 0

    def knows(self, home):
        assert home.url == f"{HOME}/"
        return self.known

    async def look(self, info, home, fetch):
        self.asked += 1
        assert (info, home.url) == (INFO, f"{HOME}/")
        if isinstance(self.finds, Exception):
            raise self.finds
        return self.finds


def visit(held, *readers):
    """What came of it, and the addresses that were opened."""
    site = Site(held)
    look = asyncio.run(look_at(INFO, site, readers or [Invented()]))
    return look, site.asked


def with_notice(*paragraphs):
    text = "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs)
    return {"/": WELCOME + LINK, "/mentions-legales": NOTICE + text}


# The home page.


def test_a_site_that_forbids_nothing_is_read():
    look, asked = visit(with_notice())
    assert look.standing is Standing.READ
    assert (look.reader, look.clues) == ("invented", CLUES)
    assert (look.notice, look.clause) == (f"{HOME}/mentions-legales", None)
    assert asked == ["/", "/mentions-legales"]


@pytest.mark.parametrize(
    ("error", "standing"),
    [
        (SiteRefusedError, Standing.REFUSED),
        (PageClosedError, Standing.REFUSED),
        (SiteUnreachableError, Standing.SILENT),
        (SiteBrokenError, Standing.SILENT),
        (PageGoneError, Standing.SILENT),
        (SiteChangedError, Standing.SILENT),
    ],
)
def test_a_home_page_that_does_not_open_ends_the_visit(error, standing):
    look, asked = visit({"/": error("…")})
    assert look.standing is standing
    assert (look.notice, look.clause) == (None, None)
    assert asked == ["/"]


def test_a_home_page_that_makes_no_sense_is_unreadable(monkeypatch):
    def reject(*_):  # which pages are rejected depends on the version of Python
        raise ParserRejectedMarkup("unknown status keyword")

    monkeypatch.setattr(structured, "_Soup", reject)
    reader = Invented()
    look, asked = visit({"/": WELCOME + LINK, "/mentions-legales": NOTICE}, reader)
    assert look.standing is Standing.UNREADABLE
    assert (asked, reader.asked) == (["/"], 0)


@pytest.mark.parametrize("error", [SiteUnreachableError, SiteBrokenError, DailyLimitError])
def test_nothing_is_known_of_a_site_that_fails_on_the_way(error):
    for held, reader in (
        ({"/": WELCOME + LINK, "/mentions-legales": error("…")}, Invented()),
        (with_notice(), Invented(finds=error("…"))),
    ):
        with pytest.raises(error):
            visit(held, reader)


def test_the_limit_of_the_day_comes_out_from_the_first_page():
    with pytest.raises(DailyLimitError):
        visit({"/": DailyLimitError("…")})


def test_a_refusal_ends_the_visit_at_any_moment():
    last = Invented("last")
    refuses = Invented(finds=SiteRefusedError("…"))
    look, _ = visit({"/": WELCOME + LINK, "/mentions-legales": SiteRefusedError("…")}, last)
    assert (look.standing, last.asked) == (Standing.REFUSED, 0)
    look, _ = visit(with_notice(), refuses, last)
    assert (look.standing, last.asked) == (Standing.REFUSED, 0)


# Where the legal notice is.


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/12">MENTIONS LEGALES</a>',
        '<a href="/12">Mentions l&eacute;gales / Bar&egrave;me</a>',
        '<a href="/12"><span>Nos informations</span> <b>légales</b></a>',
        '<a href="/12">Conditions générales d\'utilisation</a>',
        '<a href="/12">Conditions générales</a>',
        '<a href="/12">CGU</a>',
        '<a href="http://www.agence.example/12">Mentions légales</a>',
        '<button data-link="/12"><b>Mentions</b> légales</button>',
    ],
)
def test_the_notice_is_found_by_the_words_of_its_link(link):
    look, asked = visit({"/": WELCOME + link, "/12": NOTICE})
    assert (look.standing, look.notice) == (Standing.READ, f"{HOME}/12")
    assert asked == ["/", "/12"]


@pytest.mark.parametrize(
    "path", ["/infos/mentions-legales,12", "/mentions%2Dlégales", "/legal.html", "/mentions.php"]
)
def test_or_by_its_address_when_the_link_says_little(path):
    look, asked = visit({"/": f'{WELCOME}<a href="{path}">En savoir plus</a>', path: NOTICE})
    assert (look.standing, asked) == (Standing.READ, ["/", path])


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/12">Politique de confidentialité</a>',
        '<a href="/12">Nos honoraires</a>',
        '<a href="https://ailleurs.example/mentions-legales">Mentions légales</a>',
        '<a href="/#mentions">Mentions légales</a>',
        '<button data-link="https://ailleurs.example/12">Mentions légales</button>',
        "<button>Mentions légales</button>",
        '<a href="/12">Quelles sont les mentions légales à faire figurer dans une annonce'
        " de vente d'une maison ?</a>",
    ],
)
def test_any_other_link_is_left_alone(link):
    _, asked = visit({"/": WELCOME + link, "/12": NOTICE})
    assert asked == ["/", "/mentions-legales", "/mentions_legales/", "/mentions-legales.html"]


def test_without_a_link_the_usual_addresses_are_tried():
    look, asked = visit({"/": WELCOME, "/mentions_legales/": NOTICE})
    assert (look.standing, look.notice) == (Standing.READ, f"{HOME}/mentions_legales/")
    assert asked == ["/", "/mentions-legales", "/mentions_legales/"]


def test_they_begin_next_to_the_home_page():
    class Moved(Site):
        async def results(self, url):
            page = await super().results(url)
            return Page(f"{HOME}/fr/", page.text) if url == f"{HOME}/" else page

    site = Moved({"/": WELCOME})
    look = asyncio.run(look_at(INFO, site, []))
    assert look.standing is Standing.CONDITIONS
    assert site.asked[1:] == ["/fr/mentions-legales", "/mentions-legales", "/mentions_legales/"]


def test_the_plainest_link_comes_first():
    article = '<a href="/blog/3">Les mentions légales d\'une annonce</a>'
    look, asked = visit(with_notice() | {"/": article + LINK, "/blog/3": NOTICE})
    assert look.notice == f"{HOME}/mentions-legales"
    assert asked == ["/", "/mentions-legales", "/blog/3"]


def test_the_usual_addresses_are_not_tried_twice():
    look, asked = visit({"/": f'{WELCOME}<a href="/mentions-legales/">Mentions légales</a>'})
    assert look.standing is Standing.CONDITIONS
    assert asked[1:] == ["/mentions-legales/", "/mentions_legales/", "/mentions-legales.html"]


@pytest.mark.parametrize(
    "found",
    [
        *UNREADABLE.values(),
        PageGoneError("…"),
        "<h1>Page introuvable</h1><p>Agence Exemple, capital de 1 000 €, RCS Nantes</p>",
        "<h1>Mentions légales</h1><p>Hébergeur Exemple, Angers</p>",
    ],
    ids=[*UNREADABLE, "gone", "not found", "short"],
)
def test_a_notice_that_can_not_be_read_closes_the_site(found):
    signature = "<p>Agence Exemple, capital de 1 000 €, RCS Nantes</p>"
    reader = Invented()
    look, _ = visit({"/": WELCOME + LINK + signature, "/mentions-legales": found}, reader)
    assert (look.standing, look.notice, look.clause) == (Standing.CONDITIONS, None, None)
    assert reader.asked == 0


def test_a_notice_does_not_have_to_say_everything():
    short = "<h1>Mentions légales</h1><p>Agence Exemple, RCS Nantes. Hébergeur Exemple.</p>"
    look, _ = visit({"/": WELCOME + LINK, "/mentions-legales": short})
    assert look.standing is Standing.READ


def brief(title="Mentions légales", known_by="Siren : 000 000 000."):
    """A notice of an agency that says little of itself, and forbids nothing."""
    return (
        f"<title>{title} - Agence Exemple</title><p>Dénomination : Agence Exemple. {known_by}"
        " Adresse : 3 rue des Lilas, 44000 Nantes. Ouvert du lundi au vendredi, le matin et sur"
        " rendez-vous.</p>"
    )


def test_a_page_that_calls_itself_the_legal_notice_may_say_little():
    look, _ = visit({"/": WELCOME + LINK, "/mentions-legales": brief()})
    assert (look.standing, look.notice) == (Standing.READ, f"{HOME}/mentions-legales")
    in_its_heading = f"<h1>Mentions légales</h1>{brief('Agence')}"
    assert visit({"/": WELCOME + LINK, "/mentions-legales": in_its_heading})[0].notice
    closed = visit({"/": WELCOME + LINK, "/mentions-legales": brief() + NO_ROBOT})[0]
    assert (closed.standing, closed.clause) == (Standing.CONDITIONS, NO_ROBOT)


@pytest.mark.parametrize(
    "held",
    [
        {"/": LINK, "/mentions-legales": brief("Page introuvable")},
        {"/": LINK, "/mentions-legales": brief(known_by="Merci de votre visite.")},
        {"/": "", "/mentions-legales": brief()},  # many sites answer to any address
        {"/": '<a href="/cgu">CGU</a>', "/cgu": brief()},
    ],
    ids=["another title", "nothing that the law wants", "no link", "another link"],
)
def test_but_both_the_link_and_its_title_must_say_so(held):
    look, _ = visit(held)
    assert (look.standing, look.notice) == (Standing.CONDITIONS, None)


def test_the_terms_of_use_are_read_too():
    robots = "<p>Tout robot est interdit.</p>"
    pages = {
        "/": f'{WELCOME}{LINK}<a href="/cgu">Conditions générales</a>',
        "/mentions-legales": NOTICE,
        "/cgu": NOTICE + robots,
    }
    look, asked = visit(pages)
    assert (look.standing, look.notice) == (Standing.CONDITIONS, f"{HOME}/cgu")
    assert asked == ["/", "/mentions-legales", "/cgu"]
    # Nothing else of the site is opened once it is closed.
    look, asked = visit(pages | {"/mentions-legales": NOTICE + robots})
    assert (look.standing, asked) == (Standing.CONDITIONS, ["/", "/mentions-legales"])
    # And the notice is the first of the two.
    look, _ = visit(pages | {"/cgu": NOTICE})
    assert (look.standing, look.notice) == (Standing.READ, f"{HOME}/mentions-legales")


def test_a_clause_counts_wherever_the_home_page_leads():
    """Terms of use say what is forbidden, not always who the host is."""
    pages = {
        "/": f'{WELCOME}{LINK}<a href="/cgu">Conditions générales</a>',
        "/mentions-legales": NOTICE,
        "/cgu": "<h1>Conditions</h1><p>Tout robot est interdit.</p>",
    }
    look, _ = visit(pages)
    assert (look.standing, look.clause) == (Standing.CONDITIONS, "Tout robot est interdit.")
    # Without one, they are not enough to know the conditions of the site.
    look, _ = visit(pages | {"/mentions-legales": PageGoneError("…"), "/cgu": TERMS})
    assert (look.standing, look.notice, look.clause) == (Standing.CONDITIONS, None, None)


@pytest.mark.parametrize("found", UNREADABLE.values(), ids=UNREADABLE)
@pytest.mark.parametrize("words", ["CGU", "Conditions générales", "Mentions légales du site"])
def test_conditions_announced_and_not_read_close_the_site(words, found):
    home, reader = f'{WELCOME}{LINK}<a href="/12">{words}</a>', Invented()
    look, _ = visit({"/": home, "/mentions-legales": NOTICE, "/12": found}, reader)
    assert (look.standing, look.notice, look.clause) == (Standing.CONDITIONS, None, None)
    assert reader.asked == 0


def test_a_dead_link_announces_nothing():
    look, asked = visit(with_notice() | {"/": f'{WELCOME}{LINK}<a href="/cgu">CGU</a>'})
    assert (look.standing, asked) == (Standing.READ, ["/", "/mentions-legales", "/cgu"])


@pytest.mark.parametrize(
    "words",
    [
        "Politique de confidentialité",
        "Gestion des cookies",
        "Nos honoraires",
        "Barème 2026",
        "Plan du site",
    ],
)
def test_other_documents_are_no_conditions(words):
    home = f'{WELCOME}{LINK}<a href="/12.pdf">{words}</a>'
    look, asked = visit(with_notice() | {"/": home, "/12.pdf": UNREADABLE["pdf"]})
    assert (look.standing, asked) == (Standing.READ, ["/", "/mentions-legales"])


def test_all_the_conditions_are_read():
    names = ["/mentions-legales", "/cgv", "/cgu-blog", "/cgu"]
    home = WELCOME + "".join(f'<a href="{name}">{name}</a>' for name in names)
    held = {"/": home, **dict.fromkeys(names, TERMS), "/mentions-legales": NOTICE}
    look, asked = visit(held)
    assert (look.standing, look.notice) == (Standing.READ, f"{HOME}/mentions-legales")
    assert sorted(asked) == sorted(["/", *names])
    # The clause is told, even after a page that can't be read.
    for others in ({}, {"/cgv": UNREADABLE["pdf"], "/cgu-blog": UNREADABLE["pdf"]}):
        look, _ = visit(held | others | {"/cgu": f"<p>{NO_ROBOT}</p>"})
        assert (look.notice, look.clause) == (f"{HOME}/cgu", NO_ROBOT)


def test_a_site_that_announces_too_many_of_them_is_closed():
    def home(most):
        links = "".join(f'<a href="/{n}">Mentions légales</a>' for n in range(most))
        return {"/": WELCOME + links} | {f"/{n}": NOTICE for n in range(most)}

    look, asked = visit(home(5))
    assert (look.standing, len(asked)) == (Standing.READ, 6)
    look, asked = visit(home(6))
    assert (look.standing, look.notice, look.clause) == (Standing.CONDITIONS, None, None)
    assert asked == ["/"]


def test_a_home_page_may_hold_its_own_notice():
    title = "<h5 class='pied'><i class='icone'></i>Mentions l&eacute;gales</h5>"
    look, asked = visit({"/": WELCOME + title + IDENTITY})
    assert (look.standing, look.notice, asked) == (Standing.READ, f"{HOME}/", ["/"])
    robots = "<p>Tout robot est interdit.</p>"
    look, _ = visit({"/": WELCOME + title + IDENTITY + robots})
    assert (look.standing, look.notice) == (Standing.CONDITIONS, f"{HOME}/")
    assert look.clause == "Tout robot est interdit."
    # Its terms of use may have a page all the same.
    home = f'{WELCOME}<a href="/cgu">CGU</a>{title}{IDENTITY}'
    look, asked = visit({"/": home, "/cgu": TERMS})
    assert (look.standing, look.notice, asked) == (Standing.READ, f"{HOME}/", ["/", "/cgu"])
    look, _ = visit({"/": home, "/cgu": robots})
    assert (look.standing, look.notice) == (Standing.CONDITIONS, f"{HOME}/cgu")


def test_the_page_behind_the_link_is_the_one_that_counts():
    home = f"{WELCOME}{LINK}<h5>Mentions légales</h5>{IDENTITY}"
    page = "<p>Siret 000 000 000 00000. Directeur de la publication : l'agence.</p>"
    look, _ = visit({"/": home, "/mentions-legales": page})
    assert (look.standing, look.notice) == (Standing.READ, f"{HOME}/mentions-legales")
    # When it can't be read, a signature at the bottom of the home page says nothing of it.
    look, _ = visit({"/": home, "/mentions-legales": PageClosedError("…")})
    assert (look.standing, look.notice) == (Standing.CONDITIONS, None)


@pytest.mark.parametrize(
    "home",
    [
        # The notice is behind the link. What follows is only the signature of the page.
        f"<a onclick='voir()'><h5>Mentions légales</h5></a>{IDENTITY}",
        f"<h5><a onclick='voir()'>Mentions légales</a></h5>{IDENTITY}",
        f"<p>Mentions légales</p>{IDENTITY}",
        "<h5>Mentions légales</h5><p>Agence Exemple, Nantes</p>",
    ],
)
def test_a_signature_is_no_notice(home):
    look, asked = visit({"/": WELCOME + home})
    assert (look.standing, look.clause, len(asked)) == (Standing.CONDITIONS, None, 4)


# What closes a site. Every sentence is invented.


@pytest.mark.parametrize(
    "clause",
    [
        # Robots.
        "Aucun robot ne doit parcourir ces pages.",
        "Aucun robot ne doit relever les coordonnées de nos clients.",
        "Le scraping de nos annonces est interdit.",
        "Le webscraping, même ponctuel, est banni.",
        "Tout crawler est proscrit.",
        "Les bots et les spiders ne sont pas admis.",
        "Il est défendu de moissonner les fiches des biens.",
        "Tout aspirateur de site est prohibé.",
        "L'agence réserve ses droits en matière de TDM.",
        "Le data mining est interdit.",
        "L'agence s'oppose à la fouille de textes.",
        "L'exploration de données est interdite.",
        "L'agence exerce le droit d'opposition de l'article L. 122-5-3.",
        "Les logiciels de balayage sont interdits.",
        # The extraction of the content.
        "Aucune extraction n'est autorisée.",
        "Il est fait défense d'extraire nos annonces.",
        "Nos fiches ne peuvent être extraites.",
        "Quiconque extrait nos annonces encourt une sanction.",
        "Tout pillage du site est puni.",
        "Les textes extraits du site ne peuvent servir ailleurs.",
        "L'aspiration des pages, même partielle, est illicite.",
        "Le contenu ne peut être aspiré.",
        "L'extraction répétée des annonces engage la responsabilité du visiteur.",
        # What a machine does.
        "Tout accès automatisé est soumis à notre accord.",
        "Les visites automatiques sont refusées.",
        "L'exploration du site par des automates est défendue.",
        "Toute copie systématique des fiches est interdite.",
        "Il est interdit de copier systématiquement les fiches.",
        "Le téléchargement en masse des photos est prohibé.",
        "Toute requête massive sera bloquée.",
        "Aucun agrégateur ne peut reprendre nos annonces.",
        "Les comparateurs doivent demander une autorisation.",
        "Il est interdit d'indexer les pages du site.",
        "Tout référencement sans accord est interdit.",
        "Il est interdit d'accéder au site autrement que par un navigateur.",
        "Il est interdit de lire le site autrement qu'avec un navigateur.",
        "Nul accès par d'autres moyens que notre interface n'est permis.",
        "L'accès au site par des outils autres qu'un navigateur est interdit.",
        "L'usage de nos textes par des modèles de langage est interdit.",
        "Il est interdit d'entraîner une intelligence artificielle avec nos photos.",
        "Nos textes ne doivent pas nourrir une IA.",
        "Il est interdit d'entraîner un algorithme sur nos annonces.",
        "Il est interdit d'interroger le site de manière répétée.",
        "Aucun programme ne peut se connecter au site.",
        "Toute lecture du site par un programme est interdite.",
        "Il est interdit d'utiliser un logiciel destiné à copier les pages.",
        "Il est interdit d'employer un script pour lire les fiches.",
        "Tout procédé technique visant à recopier les fiches est interdit.",
        "Tout dispositif permettant de relever nos offres est interdit.",
        "Toute collecte des annonces est prohibée.",
        "Nos annonces ne peuvent être collectées par un tiers.",
        "Il est interdit de copier ou de collecter ces éléments.",
        "Il est interdit de relever les prix affichés.",
        "Toute récupération de données est interdite.",
        "Il est interdit de constituer un fichier à partir de nos annonces.",
        # The database.
        "Toute copie de la base de données est un délit.",
        "Toute reprise de la base d'annonces est une contrefaçon.",
        "La banque de données du site est protégée.",
        "La base de données bénéficie de la protection prévue par la loi.",
        "La base de données est la propriété de l'agence.",
        "La marque et la base de données sont à l'agence.",
        "L'agence est l'auteur de la base de données.",
        "La base de données appartient à l'agence.",
        "La base de données est réservée à nos clients.",
        "L'agence a des droits exclusifs sur la base de données.",
        "L'agence garde tous les droits sur la base de données.",
        "L'agence est propriétaire de la base de données.",
        "L'agence est titulaire des droits sur la base de données.",
        "Il en va de même de la base de données.",
        "Le site est protégé par les articles L. 341-1 et suivants.",
        "La loi du 1er juillet 1998 s'applique à vos données et aux nôtres.",
        "La loi n° 98-536 s'applique au site.",
        "Le site relève du droit sui generis.",
        # A mere consultation.
        "Le contenu est offert dans un but de consultation.",
        "Le visiteur reçoit un droit de simple consultation.",
        "L'usage du site est limité à la consultation.",
        "Le site est ouvert pour la seule consultation des acquéreurs.",
        "Le site est offert aux visiteurs pour leur seule information et consultation.",
        "Seul un usage de consultation est accordé.",
        "Seule est permise la consultation des pages.",
        "Tout usage autre que la consultation demande un accord.",
        "Aucun usage autre qu'une consultation n'est prévu.",
        "Tout usage du site à d'autres fins que sa consultation demande un accord.",
        "Nul autre usage que celui de consulter ces pages n'est prévu.",
        "Vous ne disposez que d'un droit de consultation.",
        "Le visiteur a un simple droit de consultation.",
        "Le site ne sert qu'à consulter les annonces.",
        "Le site ne peut faire l'objet que d'une consultation.",
        "Le site est en ligne pour consultation uniquement.",
        "Le site est ouvert à une consultation personnelle uniquement.",
        "La consultation des pages est le seul usage permis.",
        "Vous avez le droit de consulter le site, à l'exclusion de tout autre droit.",
        "Le site est fait pour être consulté, et tout autre usage demande un accord.",
        "Le site ne peut servir qu'à être consulté.",
        "Les pages ne peuvent être que consultées.",
        "Le visiteur a un accès en lecture seule.",
        "Le contenu est offert à des fins de visualisation.",
        # The other ways to forbid.
        "Vous vous abstenez de copier la base de données.",
        "Vous n'avez pas le droit de copier la base de données.",
        "La copie de la base de données est exclue.",
        "Le site est ouvert à tous, à l'exclusion des outils automatisés.",
        "Le visiteur n'utilisera aucun moyen automatisé.",
        "Nous n'autorisons pas les moyens automatisés.",
        "Les outils automatisés sont bannis.",
        "Les outils automatisés sont proscrits.",
        "L'agence s'oppose à tout moyen automatisé.",
        "Pas d'accès automatisé sans un accord écrit.",
        "Toute copie automatique est illicite.",
        "Toute copie automatique est punie.",
        "Toute copie automatique appelle une sanction.",
        "Les moyens automatisés sont subordonnés à un accord écrit.",
        "Toute visite automatique doit être autorisée.",
        "Toute visite automatique nécessite un accord écrit.",
        "Tout moyen automatisé est une infraction.",
        "Tout moyen automatisé expose à des poursuites.",
        "Vous ne pouvez copier la base de données sans engager votre responsabilité.",
    ],
)
def test_a_clause_closes_the_site(clause):
    reader = Invented()
    look, asked = visit(with_notice("Merci de votre visite.", clause, "Bonne lecture."), reader)
    assert (look.standing, look.clause) == (Standing.CONDITIONS, clause)
    assert look.notice == f"{HOME}/mentions-legales"
    assert (asked, reader.asked) == (["/", "/mentions-legales"], 0)


@pytest.mark.parametrize(
    "sentence",
    [
        # Scout publishes nothing again, and whoever reads its dashboard is alone.
        "Toute reproduction des textes est interdite sans accord écrit.",
        "Nos annonces ne peuvent être reprises sur un autre site.",
        "L'usage du site est réservé à un cadre privé.",
        "Toute utilisation des photos, hormis une copie privée, est interdite.",
        "Toute consultation à des fins autres que privées est interdite.",
        "Toute utilisation non autorisée fera systématiquement l'objet de poursuites.",
        "La simple consultation du site vaut acceptation de ces règles.",
        "Aucune inscription n'est demandée pour la simple consultation des annonces.",
        "Lors d'une simple consultation du site, aucun nom n'est demandé.",
        "Vous pouvez consulter le barème ou tout autre document à l'agence.",
        # Words that mean something else.
        "Chacun aspire à un logement confortable, et le site vous y aide.",
        "Vos aspirations guident notre travail.",
        "La cuisine a une hotte avec extraction.",
        "Un extrait K-bis est demandé aux sociétés.",
        "Les textes extraits de la loi ne peuvent être modifiés.",
        "Madame Bot vous reçoit sur rendez-vous.",
        "Les acquéreurs reçoivent les nouveautés de manière automatique.",
        "En tant qu'agrégateur de services, l'agence vous conseille.",
        # What protects a form, or counts visits.
        "Une case à cocher prouve que vous n'êtes pas un robot.",
        "Le formulaire écarte les robots.",
        "Un captcha écarte les robots.",
        "Un filtre antispam écarte les robots.",
        "Un test distingue un humain d'un robot.",
        "Des robots malveillants visitent parfois le site.",
        "Le site se défend contre les robots.",
        "Un cookie compte les visites automatiques et ne peut être refusé.",
        "Un traceur compte les visites automatiques et ne peut être refusé.",
        # What keeps the names of people.
        "Vous pouvez demander l'extraction de vos données.",
        "Vous ne pouvez faire l'objet d'une décision prise de façon automatisée.",
        "Entraver un système de traitement automatisé est puni.",
        "Tout système automatisé de traitement est interdit par la loi.",
        "Les données sont supprimées automatiquement et ne peuvent être retrouvées.",
        "Selon la CNIL, notre base de données est protégée.",
        "Selon le RGPD, notre base de données est protégée.",
        "Selon la loi du 6 janvier 1978, notre base de données est protégée.",
        "Selon la loi Informatique et Libertés, la base de données est protégée.",
        "La base de données est protégée au nom de la vie privée.",
        "Les informations nominatives de la base de données sont protégées.",
        "Vos coordonnées sont dans une base de données et ne peuvent être vendues.",
        "Les textes vous concernant sont dans une base de données protégée.",
        "Sans votre accord, rien n'entre dans la base de données.",
        "La base de données est sécurisée et protégée.",
        "La base de données est protégée par un mot de passe.",
        "L'agence se réserve le droit de revoir sa base de données.",
        "La collecte de ces éléments est décrite plus bas.",
        # What the agency doesn't answer for.
        "L'agence ne peut garantir que sa base de données est à jour.",
        "L'agence ne peut être tenue responsable de sa base de données.",
        "Une erreur de la base de données ne peut engager l'agence.",
        "L'agence décline toute erreur de sa base de données, qui ne peut être parfaite.",
        "Des images faites par une IA ne peuvent être contractuelles.",
        "Une estimation automatique ne peut remplacer une visite.",
        "Notre base de données ne cesse de grandir.",
        "Le démarchage est interdit par l'article L. 341-1 du Code monétaire.",
    ],
)
def test_its_false_friends_do_not(sentence):
    look, _ = visit(with_notice("Merci de votre visite.", sentence, "Bonne lecture."))
    assert (look.standing, look.clause) == (Standing.READ, None)


@pytest.mark.parametrize(
    ("notice", "clause"),
    [
        # The sentence that forbids comes after the one that names what it is about.
        (
            "<p>Le site réunit des photos, des plans et une base de données. Leur usage sans"
            " accord est interdit. Bonne lecture.</p>",
            "Le site réunit des photos, des plans et une base de données. Leur usage sans accord"
            " est interdit.",
        ),
        # Or before a list, whatever its lines look like.
        (
            "<p>Il est interdit :</p><ul><li>de nuire au site ;</li><li>d'utiliser un robot ;"
            "</li></ul>",
            "Il est interdit : d'utiliser un robot",
        ),
        (
            "<p>Est interdit</p><p>- De nuire au site.</p><p>- Un logiciel d'aspiration.</p>",
            "Est interdit Un logiciel d'aspiration.",
        ),
        (
            "<p>Sont interdits la revente ; la copie automatique ; le dénigrement.</p>",
            "Sont interdits la revente ; la copie automatique",
        ),
        (
            "<p>Sont protégés :</p><ul><li>Les textes</li><li>La base de données</li></ul>",
            "Sont protégés : La base de données",
        ),
        (
            "<p>Il est interdit :</p><ul><li>- de nuire au site.</li></ul>"
            "<p>L'extraction du contenu est réservée aux partenaires.</p>",
            "L'extraction du contenu est réservée aux partenaires.",
        ),
        # The plainest one is kept, wherever it is.
        (
            "<p>Toute copie automatique est interdite.</p><p>Tout robot est interdit.</p>",
            "Tout robot est interdit.",
        ),
        (
            "<p>La base de données est protégée.</p><p>Toute copie automatique est interdite.</p>",
            "Toute copie automatique est interdite.",
        ),
        # A line that ends in the middle of a sentence, a point that doesn't end one, and a
        # sentence that begins without a space.
        ("La base de données<br>est protégée.", "La base de données est protégée."),
        (
            "<p>Selon l'art. L. 342-1 et sans l'avis de M. Exemple, l'extraction est punie.</p>",
            "Selon l'art. L. 342-1 et sans l'avis de M. Exemple, l'extraction est punie.",
        ),
        (
            "<p>Vos données sont protégées.La base de données est à l'agence, son auteur.</p>",
            "La base de données est à l'agence, son auteur.",
        ),
        # Without the ways to reach someone.
        (
            "<p>Pas de robot sans l'accord de contact@agence.example ou du 02 40 00 00 00.</p>",
            f"Pas de robot sans l'accord de {REMOVED} ou du {REMOVED}.",
        ),
    ],
    ids=[
        "two sentences",
        "list",
        "dashes",
        "semicolons",
        "list of what is owned",
        "after a list",
        "robots first",
        "prohibition first",
        "broken line",
        "article",
        "no space",
        "contact",
    ],
)
def test_what_is_kept_is_clear_on_its_own(notice, clause):
    look, _ = visit({"/": WELCOME + LINK, "/mentions-legales": NOTICE + notice})
    assert (look.standing, look.clause) == (Standing.CONDITIONS, clause)


def test_only_what_names_the_database_is_read_with_the_next_sentence():
    look, _ = visit(with_notice("Les photos sont triées automatiquement.", "La revente est punie."))
    assert look.standing is Standing.READ


def test_a_long_one_is_cut_around_what_matters():
    before, after = "les textes, les photos, " * 40, " et les plans du site" * 40
    look, _ = visit(with_notice(f"Sont interdits {before}tout robot,{after}."))
    assert len(look.clause) <= 400
    assert "tout robot," in look.clause
    assert look.clause.startswith("… ")
    assert look.clause.endswith(" …")
    assert look.clause.strip("… ") in f"{before}tout robot,{after}"
    look, _ = visit(with_notice(f"Tout robot est interdit sur{after}."))
    assert look.clause.startswith("Tout robot est interdit")


# Then the readers.


def test_the_first_reader_that_knows_the_site_then_the_last_one():
    stranger, first, second, last = (
        Invented("stranger", knows=False),
        Invented("first", finds=None),
        Invented("second"),
        Invented("last"),
    )
    look, _ = visit(with_notice(), stranger, first, second, last)
    assert (look.standing, look.reader) == (Standing.READ, "last")
    assert [reader.asked for reader in (stranger, first, second, last)] == [0, 1, 0, 1]


def test_the_last_one_is_not_needed_when_the_first_finds():
    first, last = Invented("first", finds=Clues()), Invented("last")
    look, _ = visit(with_notice(), first, last)
    assert (look.reader, look.clues, last.asked) == ("first", Clues(), 0)


def test_a_site_where_nobody_finds_a_home_is_unreadable():
    last = Invented("last", finds=None)
    look, _ = visit(with_notice(), Invented(knows=False), last)
    assert (look.standing, look.reader, look.clause) == (Standing.UNREADABLE, None, None)
    assert look.notice == f"{HOME}/mentions-legales"
    assert last.asked == 1


# Pages made to keep Scout busy, and real ones.


@pytest.mark.parametrize(
    "piece",
    ["sans a b c d e ", "Interdit :\na;\n", "les bases de données ", "a@", ": ", "06 12 34 56 7 "],
)
def test_a_notice_written_to_be_slow_takes_a_moment(piece):
    text = piece * (140_000 // len(piece))
    began = process_time()
    visit(with_notice(text, "Tout robot est interdit."))
    visit(with_notice(text * 10))
    in_time(process_time() - began, 8)  # less than one on a recent computer


SAVED = Path(__file__).parents[2] / "fixtures" / "private" / "agences"


class Saved:
    """Stands for the door: the pages of a real site, kept on the computer of a contributor."""

    def __init__(self, folder):
        kept = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        self.home = kept["home"]
        self.files = {url.rstrip("/"): folder / name for url, name in kept["files"].items()}

    async def results(self, url):
        url = (self.home if url == INFO.home else url).rstrip("/")
        if url not in self.files:
            raise PageGoneError("Pas enregistrée.")
        code = self.files[url].read_bytes()
        try:
            return Page(url, code.decode("utf-8"))
        except UnicodeDecodeError:
            return Page(url, code.decode("cp1252", errors="replace"))


@pytest.mark.skipif(not SAVED.exists(), reason="no saved page on this computer")
def test_real_sites_are_judged_as_a_person_did():
    judged = Counter()
    by_hand = json.loads((SAVED / "reference.json").read_text(encoding="utf-8"))
    for name, said in by_hand.items():
        look = asyncio.run(look_at(INFO, Saved(SAVED / "mentions" / name), []))
        # Without any reader, a site that may be read ends up unreadable.
        judged[said, look.standing is Standing.UNREADABLE] += 1
        if look.clause:
            assert len(look.clause) <= 400
            assert scrub(look.clause) == look.clause
            assert REMOVED not in look.clause
    assert judged["conditions", True] == 0
    # Two that hold a clause the person had missed, and one whose notice is made by a script.
    assert judged["ouvrable", False] <= 3
