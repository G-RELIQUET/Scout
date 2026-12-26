import time

import pytest

from scout.core.privacy import REMOVED, scrub

FRENCH = [
    "06 12 34 56 78",
    "06.12.34.56.78",
    "0612345678",
    "06-12-34-56-78",
    "06/12/34/56/78",
    "06/12/345678",
    "06,12,34,56,78",
    "06 - 12 - 34 - 56 - 78",
    "0612 34 56 78",
    "06 12345678",
    "06.12345678",
    "06 20123456",
    "061234 56 78",
    "06 12 34 5678",
    "06 123 456 78",
    "06 12 345 678",
    "0612.345.678",
    "0 612 345 678",
    "0 892 70 12 39",
    "0 6 12 34 56 78",
    "02/40.12.34.56",
    "O6.12.34.56.78",
    "o612345678",
    "06 12 34 5O OO",
    "+33 (0)6 12 34 56 78",
    "+33 6 12 34 56 78",
    "+33612345678",
    "+33(0)612345678",
    "+33.06.12.34.56.78",
    "0033 612345678",
    "0033 (0)6 12 34 56 78",
    "33 6 12 34 56 78",
    "33612345678",
    "01 02 03 04 05",
    "06 12 34\n56 78",
    "06:12:34:56:78",
    "06|12|34|56|78",
    "06'12'34'56'78",
    "06’12’34’56’78",
    "0 6 1 2 3 4 5 6 7 8",
    "0.6.1.2.3.4.5.6.7.8",
    "0-6-1-2-3-4-5-6-7-8",
    "0\ufe0f\u20e36\ufe0f\u20e31\ufe0f\u20e32\ufe0f\u20e33\ufe0f\u20e34\ufe0f\u20e35\ufe0f\u20e36"
    "\ufe0f\u20e37\ufe0f\u20e38",
    "０６ １２ ３４ ５６ ７８",
    "𝟎𝟔 𝟏𝟐 𝟑𝟒 𝟓𝟔 𝟕𝟖",
]
FOREIGN = [
    "+32 475 12 34 56",
    "+44 (0)20 7946 0958",
    "+1 (555) 123-4567",
    "+352621123456",
]
MAILS = [
    "nom@agence.example",
    "jean-marie.nom+maison@mon-agence.co.example",
    "NOM@AGENCE.EXAMPLE",
    "rené.durand@agence-été.example",
    "nom @ agence.example",
    "nom(at)agence.example",
    "nom(a)agence.example",
    "nom [at] agence [point] example",
    "nom ( at ) agence ( point ) example",
    "nom {arobase} agence (dot) example",
    "nom[@]agence[.]example",
    "nom arobase agence point example",
    "nom@agence point example",
    "nom@agence dot example",
    "nom @ agence . fr",
    "nom@agence .fr",
    "nom @ mon . agence . com",
    "nom at agence point fr",
    "nom at agence.fr",
    "NOM AT AGENCE DOT COM",
    "nom arobase agence . immo",
    "nom＠agence.example",
    "nom ﹫ agence．fr",
    "prenom point nom arobase agence point fr",
    "prenom point nom at agence point fr",
    "prenom point nom@agence.example",
    "prenom (point) nom (at) agence (point) example",
]
CONTACTS = [*FRENCH, *FOREIGN, *MAILS]
LEFT_ALONE = [
    "350 000 €",
    "1 250 000 €",
    "Lot 01 45 120 000 €",
    "Lot 01 45 120 000 euros",
    "02 40 000 €",
    "12 34 56 €",
    "+ 120 000 € de travaux",
    "+12 000 000 €",
    "+ 1 200 000 de travaux",
    "R+3 1 250 000 €",
    "0,50",
    "92,5 m² et 1 200 m²",
    "1995 à 2026",
    "2026-04-21",
    "2026-04-21 14 30 00",
    "21/04/2026",
    "01/02/2026 10 h 30",
    "01/02/26 - 05/03/26",
    "03/2025 - 2026",
    "09h00 12h00 14h00 18h00",
    "44000",
    "44000 44100 44200 44300",
    "06000 06100 06200",
    "réf. 0612345",
    "réf. 06123456 12 rue des Lilas",
    "réf. AB12-0612345",
    "SIREN 012 345 678",
    "SIRET 012 345 678 00012",
    "SIRET 01234567800012",
    "SIRET 81230612345678",
    "SIRET 81233612345678",
    "CPI 0601 2018 000 012 345",
    "47.218371, -1.553621",
    "2.0612345678",
    "lots 01, 02, 03, 04, 05",
    "lots 01 02 03 04 05 06",
    "lots 01 02 03 04 05 06 07 08 09 10 11",
    "lots 05 06 07 08 09 10",
    "01 ..... 12 ..... 14 ..... 16 ..... 18",
    "10 12 14 16 18 20",
    "1 2 3 4 5 6 7 8 9 10",
    "studio 12 34 56 78 90",
    "numéro 612 345 678",
    "un conseiller I@D.Les visites commencent",
    "I@D France",
    "2 chambres @ 250.000 €",
    "maison @ Nantes.A visiter",
    "@agence.example",
    "ouvert 09:00 12:00 14:00 18:00",
    "le 01/02 de 09:00:00 à 12:30:00",
    "0 1 2 3 4 5 6 7 8 9",
    "0 6 12 4 5",
    "note 0.5 / 1.0 / 2.0",
    "Vue @ Nantes. Belle maison",
    "Vue @ Nantes. Comme neuve",
    "Vue @ Nantes. Pro des travaux bienvenu",
    "located at Nantes. Be quick",
    "Lot 01\n45 120 000 €",
    "0 612 345 €",
]


@pytest.mark.parametrize("contact", CONTACTS)
def test_a_contact_is_removed_wherever_it_is_and_nothing_else(contact):
    for text in (
        "{}",
        "Tél. : {}.",
        "({})",
        "Belle maison\n{}\nJardin de 120 m²",
        "Libre le 21/04/2026 {}, merci",
        "Note de 4.9 /5 {} après 18 h",
        "Référence 2026-04-21 {} à toute heure",
    ):
        assert scrub(text.format(contact)) == text.format(REMOVED)


@pytest.mark.parametrize("gap", [*"\u00a0\u202f\u2009\u205f\u200b\t–•·*_", "  ", ") ("])
def test_any_space_or_sign_may_part_the_figures(gap):
    assert scrub(gap.join(["06", "12", "34", "56", "78"])) == REMOVED


@pytest.mark.parametrize("text", LEFT_ALONE)
def test_what_is_not_a_contact_is_left_alone(text):
    assert scrub(text) == text
    assert scrub(f"Maison, {text}, jardin") == f"Maison, {text}, jardin"


@pytest.mark.parametrize("contact", FRENCH)
def test_the_number_that_follows_a_french_one_stays(contact):
    for rest in ("12 rue des Lilas", "120 m²", "44000 Nantes"):
        assert scrub(f"{contact} {rest}") == f"{REMOVED} {rest}"


@pytest.mark.parametrize("price", ["€", " €", " euros", " Euro"])
@pytest.mark.parametrize("number", ["06 12 34 56 78", "06.12.34.56.78", "0612345678"])
def test_a_number_followed_by_a_currency_is_no_price(number, price):
    assert scrub(f"Tél. {number}{price} net") == f"Tél. {REMOVED}{price} net"


def test_the_figures_of_other_keyboards_come_out_readable():
    assert scrub("Maison de １２０ m², 𝟓 pièces") == "Maison de 120 m², 5 pièces"


def test_a_contact_stuck_to_what_precedes_is_removed():
    assert scrub("Tel0612345678Julie") == f"Tel{REMOVED}Julie"
    assert scrub("TélO612345678") == f"Tél{REMOVED}"
    assert scrub("Lot 2.06 12 34 56 78") == f"Lot 2.{REMOVED}"
    assert scrub("Lot 02.0612345678") == f"Lot 02.{REMOVED}"
    assert scrub("Mail:nom@agence.example") == f"Mail:{REMOVED}"


def test_contacts_that_follow_each_other_are_all_removed():
    assert scrub("06 12 34 56 78/02 40 12 34 56") == f"{REMOVED}/{REMOVED}"
    assert scrub("06 12 34 56 78 02 40 12 34 56") == f"{REMOVED} {REMOVED}"
    assert scrub("01 02 03 04 05 0612345678") == f"{REMOVED} {REMOVED}"
    assert scrub("06 12 34 56 78nom@agence.example") == REMOVED * 2
    assert scrub("06 12 34 56 78" + "nom2@agence.example" * 3) == REMOVED * 2
    assert scrub("nom@agence.example0612345678") == REMOVED * 2
    assert scrub("06 12 34 56 OO02 40 12 34 56") == REMOVED * 2


def test_a_date_stuck_to_an_address_stays():
    assert scrub("01/02/26nom@agence.example") == f"01/02/26{REMOVED}"


def test_a_text_without_contact_is_the_same():
    text = "Maison de 5 pièces, 92,5 m², 399 000 €.\n\nLibre le 01/02/2026 à Nantes (44000)."
    assert scrub(text) == text
    assert scrub("") == ""


@pytest.mark.parametrize("text", [*CONTACTS, *LEFT_ALONE])
def test_twice_is_the_same_as_once(text):
    for one in (text, f"{text} {text}", f"{text}nom@agence.example{text}", f"5 {text}/{text}."):
        assert scrub(scrub(one)) == scrub(one)


@pytest.mark.parametrize(
    "piece",
    [
        "0 1 ",
        "0.6.",
        "01 ",
        "33 1 ",
        "+1 ",
        "O",
        "a",
        "a@",
        "a@a.",
        "a@a point ",
        "a(at)",
        "  (",
        "arobase",  # one long word that may begin in many places
        "0612345678a",
        "0612345678a@a.",
        "06:12:",
        "0 6 1 ",
        "0 6 1 2 3 4 5 6 7 ",
        "a at a . ",
        "a at ",
        "a @ a . a ",
        " . ",
        "a@a" + "-" * 60,
        "０",
        "\n",
        "0\n",
    ],
)
def test_a_text_written_to_slow_the_reading_down_does_not(piece):
    text = piece * (500_000 // len(piece))
    start = time.process_time()
    scrub(text)
    assert time.process_time() - start < 3
