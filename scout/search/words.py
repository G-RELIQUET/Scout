"""What a listing says in so many words, found without Claude.

Only what a fixed expression settles: « maison semi-individuelle ». The rest of a description
has to be understood, and that is Claude's work. Claude is trusted more: when both answer,
its answer wins.
"""

import re
from dataclasses import replace

from scout.core.listing import Fact, Kind, ListingDraft, Origin

_SPACE = r"[ \u00a0\u202f]++"
_HOUSE = r"""
    \b (?<!aucune[ ]) (?<!pas[ ]de[ ]) (?<!sans[ ]) (?<!proche[ ])
    (?: maison | villa | pavillon | habitation | construction | demeure | b[âa]tisse
      | long[èe]re | fermette )
"""
# What may come in between and still speak of the house. A closed list: « maison T4 chauffage
# individuel » or « maison nullement mitoyenne » must not be read the wrong way round.
_STILL_THE_HOUSE = rf"""
    (?: ,? {_SPACE}
        (?: de {_SPACE} (?: ville | village | bourg | ma[îi]tre | famille | caract[èe]re )
          | (?: de {_SPACE} )? plain[ -]pied
          | (?: de {_SPACE} | des {_SPACE} ann[ée]es {_SPACE} )? \d{{1,4}}
            (?: (?:{_SPACE})? (?: m² | m2 | pi[èe]ces? ) )?
          | [tf] \d{{1,2}}
          | d['’] (?: architecte | habitation | [ée]poque )
          | en {_SPACE} (?: briques? | pierres? | bois )
          | [àa] {_SPACE} r[ée]nover
          | familiale? | r[ée]cente? | neu(?:ve|f) | ancien(?:ne)? | traditionnel(?:le)?
          | contemporaine? | moderne | bourgeoise? | spacieu(?:se|x) | lumineu(?:se|x)
          | r[ée]nov[ée]e? | typique | flamande?
          | enti[èe]rement | totalement | compl[èe]tement | parfaitement | int[ée]gralement
          | est
        ) \b
    ){{0,4}}? ,? {_SPACE}
"""
_DETACHED = re.compile(
    rf"""
    (?P<shares_a_wall>
        \b (?: semi | mi ) [ \u00a0-]{{0,3}} (?: individuel(?:le)? | mitoyen(?:ne)? ) \b
      | {_HOUSE} {_STILL_THE_HOUSE} (?: (?:double[ -])? mitoyen(?:ne)? | jumel[ée]e? ) \b
      | \b mitoyenne {_SPACE} (?: d['’]un (?:{_SPACE}seul)? | des {_SPACE} (?:deux|2) )
        {_SPACE} c[ôo]t[ée]s? \b
      | \b (?: une | 1 | deux | 2 | double ) (?:{_SPACE}seule)? {_SPACE} mitoyennet[ée]s? \b
    )
    | {_HOUSE} {_STILL_THE_HOUSE} (?: individuel(?:le)? | non[ -]mitoyen(?:ne)? ) \b
    | \b (?: libre{_SPACE}de(?:{_SPACE}toute)? | sans(?:{_SPACE}aucune)? | aucune )
      {_SPACE} mitoyennet[ée] \b
    """,
    re.I | re.X,
)


def with_words(draft: ListingDraft, kind: Kind | None) -> ListingDraft:
    """The same draft, with what its title and description settle, and the words that prove it.

    ``detached``, for a house: « maison individuelle » shares no wall, « semi-individuelle »
    and « mitoyenne d'un côté » do. When a listing says both, nothing is added. ``kind`` is
    what Scout knows of the property, by this draft or before it.
    """
    if kind is not Kind.HOUSE:
        return draft
    texts = (draft.title, draft.description)
    found = [match for text in texts for match in _DETACHED.finditer(text)]
    answers = {match["shares_a_wall"] is None for match in found}
    if len(answers) != 1:
        return draft
    quote = " ".join(found[0][0].split())
    return replace(
        draft, facts=(*draft.facts, Fact("detached", answers.pop(), Origin.WORDS, quote))
    )
