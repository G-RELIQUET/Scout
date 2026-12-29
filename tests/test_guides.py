"""The documents: their links lead somewhere, and the guides use the words that the screen shows."""

import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
GUIDES = sorted((ROOT / "docs" / "guides").glob("*.md"))
DOCUMENTS = [ROOT / name for name in ("README.md", "AGENTS.md", "CONTRIBUTING.md")]
DOCUMENTS += sorted((ROOT / "docs").rglob("*.md"))
SCREENS = [
    file
    for folder in ("scout/dashboard/static", "scout/extension")
    for file in sorted((ROOT / folder).iterdir())
    if file.suffix in (".html", ".js")
]
SCREENS.append(ROOT / "scout/search/steps/mailbox.py")  # what the loop answers of a mailbox
ELSEWHERE = {
    "Extraire tout",  # Windows
    "Fichier manifeste absent ou illisible",  # Chrome, and the three that follow
    "Détails",
    "Supprimer",
    "potentiellement dangereuse",
    "Python",  # the keychain, about who wants in, and the two that follow
    "Toujours autoriser",
    "session",
    # What a mailbox shows, or says in its own help: Google, Yahoo, Apple, Orange, GMX, La Poste
    "Impossible de valider votre identité",
    "Ajouter un compte",
    "Connexion et sécurité",
    "Connexions externes",
    "E-mail",
    "Fonctions POP3/IMAP",
    "Gérer les mots de passe spécifiques aux applications",
    "Générer",
    "Mots de passe pour applications",
    "Non-spam",
    "Options de sécurité",
    "Paramètres",
    "Promotions",
    "Protocoles POP ou IMAP",
    "Spam",
    "Sécurité",
    "ne sont pas recommandés",
    "redirige",
    "temporaire",
    "transférer",
}
"""Words that a guide quotes from the screen of another program."""


def named(files):
    return pytest.mark.parametrize("file", files, ids=lambda file: file.name)


def words_of(file: Path) -> str:
    """Its text, whatever its spaces, its ends of lines and its apostrophes."""
    return " ".join(file.read_text(encoding="utf-8").split()).replace("’", "'")


def quoted_in(guide: Path) -> set[str]:
    return set(re.findall(r"« ([^»]+) »", words_of(guide)))


def headings_of(file: Path) -> set[str]:
    """The names under which GitHub knows them."""
    seen: Counter[str] = Counter()
    names = set()
    for title in re.findall(r"^#{1,6} (.+)$", without_code(file), re.MULTILINE):
        bare = re.sub(r"\[([^]]*)\]\([^)]*\)|[`*]", r"\1", title).strip().lower()
        name = "".join(c for c in bare if c.isalnum() or c in " -_").replace(" ", "-")
        names.add(f"{name}-{seen[name]}" if seen[name] else name)
        seen[name] += 1
    return names


def without_code(file: Path) -> str:
    return re.sub(r"```.*?```", "", file.read_text(encoding="utf-8"), flags=re.DOTALL)


@named(DOCUMENTS)
def test_a_link_leads_to_a_file_and_a_heading_that_exist(file):
    lost = []
    for link in re.findall(r"\]\(([^)\s]+)\)", without_code(file)):
        if re.match(r"[a-z]+:", link):  # another site
            continue
        path, _, heading = link.partition("#")
        there = file.parent / path if path else file
        if not there.exists() or (heading and heading not in headings_of(there)):
            lost.append(link)
    assert lost == []


@named(GUIDES)
def test_a_guide_uses_the_words_that_the_screen_shows(file):
    """Whoever follows it looks for these very words."""
    shown = " ".join(map(words_of, SCREENS))
    assert {words for words in quoted_in(file) - ELSEWHERE if words not in shown} == set()


def test_what_another_program_shows_is_still_quoted():
    assert set().union(*map(quoted_in, GUIDES)) >= ELSEWHERE
