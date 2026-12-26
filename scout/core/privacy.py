"""Phone numbers and e-mail addresses never reach the database (decision D15)."""

import re
from unicodedata import decimal

REMOVED = "[coordonnées retirées]"

_SIGNS = r"[ \t\n\u00a0\u2000-\u200d\u2010-\u2015\u202f\u205f.\-/_·•*()\ufe0f\u20e3]{1,4}"
_GAP = rf"(?:,|{_SIGNS})"
_YEAR = r"(?:19|20)[0-9]{2}(?![0-9])"
_CUTS = ((4, 3, 3), (2, 3, 3, 2), (2, 2, 3, 3), (1, 3, 3, 3), (1, 3, 2, 2, 2), (1, 1, 2, 2, 2, 2))
_NOT_IN_PAIRS = "|".join(_GAP.join(f"[0-9O]{{{size}}}" for size in cut) for cut in _CUTS)
_COUNTING = "|".join(
    _GAP.join(f"{number:02}" for number in range(first, first + 6)) for first in range(1, 10)
)
_AT = r"(?: \(a\) | \s{0,3} (?: @ | arobase | [(\[{] \s? (?:at|arobase|@) \s? [)\]}] ) \s{0,3} )"
_DOT = r"""
    \s{1,3} (?:point|dot) \s{1,3} | \s{0,3} [(\[{] \s? (?:point|dot|\.) \s? [)\]}] \s{0,3}
"""
_AT_HOST = rf"{_AT} (?: [\w-]+ (?: \. | {_DOT} ) )+ [a-z]{{2,}}"
_FIRST_NAMES = rf"(?: [\w+-]{{1,64}} (?: {_DOT} ) ){{0,3}}"  # « prenom point nom »
_PRICED = r"\s?(?:€|euros?\b)"

_CONTACT = re.compile(
    rf"""
    (?: (?<![\w.+-]) (?!I@D\b) {_FIRST_NAMES} [\w.+-]++ {_AT_HOST}  # « I@D »: a network

    # What would look like a phone number, alone or with the number after it
      | (?P<kept> (?<![0-9]) (?:
            (?:19|20)[0-9]{{2}}-[0-9]{{2}}-[0-9]{{2}}
          | [0-3]?[0-9]/[01]?[0-9]/[0-9]{{2}}(?:[0-9]{{2}})? (?![0-9/])
          | (?!0[1-9])[0-9]{{1,3}}[.,][0-9]{{4,}}  # a position: « 47.218371 »
          | (?:{_COUNTING}) (?:{_GAP}[0-9]{{2}})* (?![0-9])
        ))

    # A phone number: from France, as seen from abroad, then from anywhere else
      | (?:
            (?= (?<![0-9])0{_GAP}?[1-9] | O[1-9] ) (?:
                (?! [0-9O]{{8}}{_GAP} )  # « réf. 06123456 12 rue »
                [0-9O]{{2}} (?: (?:{_GAP}(?!{_YEAR}))? [0-9O]{{2}} ){{4}}
              | {_NOT_IN_PAIRS}
            )
          | (?: \+{_GAP}? | (?<![0-9])(?:00{_GAP}?)? )
            33 {_GAP}? (?:[0O]{_GAP}?)? [1-9] (?:{_GAP}?[0-9O]){{8}}
          | \+{_GAP}? [1-9] (?:{_GAP}?[0-9]){{7,14}}
        )
        (?: (?<=O) | (?![0-9]) ) (?! {_PRICED} )
    )
    # E-mails stuck to its end. Without a limit, a long word would be read again and again
    (?P<stuck> (?: [\w.+-]{{1,64}}+ {_AT_HOST} )* )
    """,
    re.I | re.X,
)

# What nobody writes by chance, looked for in what is left.
_DISGUISED = re.compile(
    rf"""
    # « 06:12:34:56:78 ». With spaces too, they would be opening hours
        (?<![0-9:|'’]) 0[1-9] (?P<sign>[:|'’]) [0-9]{{2}} (?: (?P=sign)[0-9]{{2}} ){{3}} (?![0-9])

    # « 0 6 1 2 3 4 5 6 7 8 », and not « 0 1 2 3 4 »
      | (?<![0-9]) (?! 0{_GAP}1{_GAP}2{_GAP}3 )
        0 (?P<gap>{_SIGNS}) [1-9] (?: (?P=gap)[0-9] ){{8}} (?![0-9])

    # « 06 12 34 56 78 € »: no price is written two figures at a time, nor begins with 0
      | (?<![0-9]) 0[1-9] (?: (?:{_GAP}[0-9]{{2}}){{4}} | [0-9]{{8}} ) (?= {_PRICED} )

    # « nom @ agence . fr », « nom at agence point fr », but not « Vue @ Nantes. Belle maison »
    # nor « at Nantes. Be quick »
      | (?<![\w.+-]) {_FIRST_NAMES} [\w.+-]++ (?: {_AT} | \s{{1,3}} at \s{{1,3}} )
        [\w-]{{1,64}} (?: (?: \s{{0,3}}\.\s{{0,3}} | {_DOT} ) [\w-]{{1,64}} )??
        (?: \s{{0,3}}\. (?! \s{{1,3}} (?-i:[A-Z][a-z]) ) \s{{0,3}} | {_DOT} )
        (?:fr|com|net|org|eu|immo|info|pro|be|ch|lu)\b
    """,
    re.I | re.X,
)
UNSEEN = re.compile(
    "[\0-\x08\x0e-\x1b\x7f-\x84\x86-\x9f\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    "\ufeff\ufff9-\ufffb\U000e0000-\U000e0fff]"
)
"""What no screen draws, or what turns the words around. « vi\u200bager » must read « viager »."""
_OTHER_FIGURES = re.compile(r"[^\D0-9]")  # « ０６ », and the bold ones of social networks
_OTHER_SIGNS = str.maketrans("＠﹫．", "@@.")


def scrub(text: str) -> str:
    """The same text, with ``REMOVED`` in place of each phone number and e-mail address.

    - French numbers however they are written: « 06 12 34 56 78 », « 06.12.34.56.78 »,
      « 0612345678 », « +33 (0)6 12 34 56 78 », « 0033 612345678 », « 06-12-34-56-78 »,
      with any space, and the letter O for a zero: « O6.12.34.56.78 ». Foreign ones when
      they start with « + ». The disguised ones too: « 06:12:34:56:78 », « 0 6 1 2 3 4 5 6 7 8 »,
      « ０６ １２ ３４ ５６ ７８ ». Figures come out as those of a keyboard, in all the text.
    - E-mails, the disguised ones too: « nom(at)agence.fr », « nom [at] agence [point] fr »,
      « nom @ agence . fr », « prenom point nom at agence point fr », « nom＠agence.fr ».
    - Prices, areas, dates, postcodes, references, and lists of numbers are left alone:
      « 1 250 000 € », « 0,50 », « 2026-04-21 », « réf. 0612345 », « 44000 ».
    - Signs that no one sees are gone: no word is cut by one, and none holds a hidden message.
    - Twice is the same as once, and a long text takes no more than a moment, even one
      written to slow it down.
    """
    text = UNSEEN.sub("", text)
    text = _OTHER_FIGURES.sub(lambda figure: str(decimal(figure[0])), text)
    text = text.translate(_OTHER_SIGNS)
    text = _CONTACT.sub(
        lambda found: (found["kept"] or REMOVED) + (REMOVED if found["stuck"] else ""), text
    )
    return _DISGUISED.sub(REMOVED, text)
