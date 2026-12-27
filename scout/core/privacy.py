"""Phone numbers and e-mail addresses never reach the database (decision D15)."""

import re
from html import unescape
from unicodedata import decimal

REMOVED = "[coordonnées retirées]"

_SIGNS = r"[ \t\n\u00a0\u2000-\u200d\u2010-\u2015\u202f\u205f.\-/_·•*()\ufe0f\u20e3]{1,4}"
_GAP = rf"(?:,|{_SIGNS})"
_CELLS = rf"(?:{_GAP}|\s?\|\s?)"  # the same, or the next cell of a table: « 06 12 34 | 56 78 »
_YEAR = r"(?:19|20)[0-9]{2}(?![0-9])"
_CUTS = ((4, 3, 3), (2, 3, 3, 2), (2, 2, 3, 3), (1, 3, 3, 3), (1, 3, 2, 2, 2), (1, 1, 2, 2, 2, 2))
_NOT_IN_PAIRS = "|".join(_GAP.join(f"[0-9O]{{{size}}}" for size in cut) for cut in _CUTS)
_COUNTING = "|".join(
    _CELLS.join(f"{number:02}" for number in range(first, first + 6)) for first in range(1, 10)
)
_AT = r"""
    (?: \(a\)
      | [\s|]{0,3} (?: @ | %40 | arobase | [(\[{] \s? (?:at|arobase|@) \s? [)\]}] ) [\s|]{0,3}
    )
"""
_DOT = r"""
    \s{1,3} (?:point|dot) \s{1,3} | \s{0,3} [(\[{] \s? (?:point|dot|\.) \s? [)\]}] \s{0,3}
"""
_A_PICTURE = r"(?:jpe?g|png|webp|gif|avif|svg)\b"  # « facade@2x.jpg »
_AT_HOST = rf"{_AT} (?: [\w-]+ (?: \. | {_DOT} ) )+ (?!{_A_PICTURE}) [a-z]{{2,}}"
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
          | (?:{_COUNTING}) (?:{_CELLS}[0-9]{{2}})* (?![0-9])
        ))

    # A phone number: from France, as seen from abroad, then from anywhere else
      | (?:
            (?= (?<![0-9])0{_GAP}?[1-9] | O[1-9] ) (?:
                (?! [0-9O]{{8}}{_GAP} )  # « réf. 06123456 12 rue »
                [0-9O]{{2}} (?: (?:{_CELLS}(?!{_YEAR}))? [0-9O]{{2}} ){{4}}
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
    "[\0-\x08\x0e-\x1b\x7f-\x84\x86-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f"
    "\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufe00-\ufe0d\ufeff\ufff0-\ufffb"
    "\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
"""What no screen draws, or what turns the words around. « vi\u200bager » must read « viager »."""
_OUT_OF_PLACE = re.compile(
    r"(?<![\s\u00a9\u00ae\u203c\u2049\u2100-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff])"
    r"[\ufe0e\ufe0f](?!\u20e3)"
)
"""The unseen sign that gives « ☀️ » its colours, where nothing has any: it cuts a word, or follows
another one, and a row of them may hide a whole message."""
_BLANK = "\u2800\u3164\uffa0"  # signs that draw nothing, and take the room of a space
_IN_CODE = re.compile(
    r"&(?:#x[0-9a-f]{1,6};?|#[0-9]{1,7};?|(?:nbsp|shy);?"
    r"|(?:ensp|emsp|thinsp|zwnj|zwj|commat|period|plus|lpar|rpar);)",
    re.I,
)
"""A page may write any sign that way. « 06&nbsp;12&nbsp;34&nbsp;56&nbsp;78 » is a phone number."""
_OTHER_FIGURES = re.compile(r"[^\D0-9]")  # « ０６ », and the bold ones of social networks
_OTHER_SIGNS = str.maketrans(f"＠﹫．{_BLANK}", "@@.   ")


def _sign(code: re.Match[str]) -> str:
    """What it stands for, when a contact may hold it, or be cut by it. « &#60; » stays: it would
    open a tag."""
    sign = unescape(code[0])
    of_a_contact = sign.isalnum() or sign.isspace() or sign in f"@.+-_(){_BLANK}"
    return sign if of_a_contact or UNSEEN.match(sign) else code[0]


def drawn(text: str) -> str:
    """What a screen shows of it: nothing is left of the signs that no one sees."""
    return _OUT_OF_PLACE.sub("", UNSEEN.sub("", text))


def scrub(text: str) -> str:
    """The same text, with ``REMOVED`` in place of each phone number and e-mail address.

    - French numbers however they are written: « 06 12 34 56 78 », « 06.12.34.56.78 »,
      « 0612345678 », « +33 (0)6 12 34 56 78 », « 0033 612345678 », « 06-12-34-56-78 »,
      with any space, and the letter O for a zero: « O6.12.34.56.78 ». Foreign ones when
      they start with « + ». The disguised ones too: « 06:12:34:56:78 », « 0 6 1 2 3 4 5 6 7 8 »,
      « ０６ １２ ３４ ５６ ７８ ». Figures come out as those of a keyboard, in all the text.
    - E-mails, the disguised ones too: « nom(at)agence.fr », « nom [at] agence [point] fr »,
      « nom @ agence . fr », « prenom point nom at agence point fr », « nom＠agence.fr »,
      « nom%40agence.fr ».
    - Either one in the code of a page: « 06&nbsp;12&nbsp;… », « nom&#64;agence.fr ». Not when a
      tag cuts it: whoever takes the text out of the page gives that text here again.
    - Either one from one cell of a table to the next: « 06 | 12 | 34 | 56 | 78 ».
    - Prices, areas, dates, postcodes, references, and lists of numbers are left alone:
      « 1 250 000 € », « 0,50 », « 2026-04-21 », « réf. 0612345 », « 44000 ».
    - Signs that no one sees are gone: no word is cut by one, and none holds a hidden message.
      So is half of an emoji, which a cut may leave: no file takes it.
    - Twice is the same as once, and a long text takes no more than a moment, even one
      written to slow it down.
    """
    text = drawn(_IN_CODE.sub(_sign, text)).encode(errors="ignore").decode()
    text = _OTHER_FIGURES.sub(lambda figure: str(decimal(figure[0])), text)
    text = text.translate(_OTHER_SIGNS)
    text = _CONTACT.sub(
        lambda found: (found["kept"] or REMOVED) + (REMOVED if found["stuck"] else ""), text
    )
    return _DISGUISED.sub(REMOVED, text)
