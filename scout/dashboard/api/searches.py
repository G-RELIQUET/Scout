"""« Ma recherche »: the form, the searches, and the files to share them."""

import re
from collections.abc import Sequence

from fastapi import APIRouter

from scout.brain import understand_search
from scout.core.criteria import (
    CRITERIA,
    MINUTES,
    MOST_TRIPS,
    Between,
    Communes,
    Criterion,
    CriterionSpec,
    FloorRange,
    FromFloor,
    Level,
    NoneOf,
    OneOf,
    Present,
    Search,
    Setting,
    TravelMode,
    Trip,
    WantedOrRefused,
    Within,
    Words,
    WorstClass,
)
from scout.core.errors import (
    BrainError,
    BudgetReachedError,
    CriteriaError,
    ToFix,
)
from scout.core.french import euros, in_short, measure, number, without_promise
from scout.core.geo import Towns
from scout.core.listing import LABELS, Kind
from scout.core.state import ControlKind
from scout.core.travel import BY
from scout.dashboard.api import wording
from scout.dashboard.api.tools import Id, Tools, Unable, Using
from scout.dashboard.schemas import (
    CriterionForm,
    Option,
    SearchReceived,
    SearchSaved,
    SearchSent,
    SentenceReceived,
    TripsForm,
    UnderstoodSent,
)

router = APIRouter()
_LAST_MILESTONE = 7  # finished. What later ones judge is shown as not ready
_MAIN = ("kind", "cities", "radius", "price")
_LIMIT_REACHED = (
    "Votre consommation Claude a atteint la limite fixée pour Scout, qui vous laisse le reste."
    " Remplissez le formulaire vous-même, ou réessayez après la remise à zéro."
)


@router.get("/criteria")
def criteria() -> list[CriterionForm]:
    """What the form offers, from ``scout.core.criteria.CRITERIA`` alone.

    Not « Transaction »: with sales only, there is nothing to choose.
    """
    return [_form(spec) for spec in CRITERIA.values() if len(spec.options) != 1]


@router.get("/trips")
def trips() -> TripsForm:
    """What the form offers for the places that count for the user."""
    return TripsForm(
        most=MOST_TRIPS,
        minutes=[Option(value=str(one), label=in_short(one)) for one in MINUTES],
        by=[Option(value=by, label=BY[by].capitalize()) for by in TravelMode],
    )


@router.get("/searches")
def searches(tools: Using) -> list[SearchSent]:
    """In the order they were created."""
    return [_sent(search) for search in tools.store.searches.all()]


@router.post("/searches", status_code=201)
def create(tools: Using, wanted: SearchReceived) -> SearchSaved:
    """From the form, or from an exported file.

    What can't run is refused with 422 and everything to fix (``CriteriaError.problems``).
    Otherwise the loop is told (``SEARCH_CHANGED``, with ``search_id``): it looks again at
    what it knows, and makes a pass at once if the search now looks elsewhere.
    """
    return _save(tools, wanted)


@router.post("/searches/understand")
async def understand(tools: Using, wanted: SentenceReceived) -> UnderstoodSent:
    """A sentence of the user, as a form for them to check. Nothing is saved.

    Claude reads it, on their subscription, and takes a few seconds: no thread waits for it.
    When it can't, 400 with the reason, as for any ``ScoutError``, and without what only the
    loop does by itself.
    """
    model = tools.settings.claude.sentence_model
    try:
        found = await understand_search.understand(
            tools.brain, wanted.text, tools.towns, model=model
        )
    except BudgetReachedError as error:
        raise BudgetReachedError(_LIMIT_REACHED) from error
    except BrainError as error:
        raise BrainError(without_promise(str(error))) from error
    return UnderstoodSent(search=found.search.to_plain(), unclear=list(found.unclear))


@router.put("/searches/{search_id}")
def replace(tools: Using, search_id: Id, wanted: SearchReceived) -> SearchSaved:
    """Same rules as ``create``. 404 when there is no such search."""
    if tools.store.searches.get(search_id) is None:
        raise Unable(404, "Cette recherche n'existe plus. Créez-en une nouvelle.")
    return _save(tools, wanted, search_id)


@router.delete("/searches/{search_id}", status_code=204)
def delete(tools: Using, search_id: Id) -> None:
    """Its verdicts go with it. The properties that the user kept stay."""
    tools.store.searches.delete(search_id)


def _form(spec: CriterionSpec) -> CriterionForm:
    return CriterionForm(
        key=spec.key,
        label=spec.label,
        group=spec.group,
        setting=re.sub(r"\B([A-Z])", r"_\1", spec.setting.__name__).lower(),  # OneOf: one_of
        options=[Option(value=option, label=LABELS[option]) for option in spec.options],
        bounds=list(spec.bounds),
        unit=spec.unit,
        ready=spec.judged_from <= _LAST_MILESTONE,
    )


def _save(tools: Tools, wanted: SearchReceived, search_id: int | None = None) -> SearchSaved:
    now, controls = tools.clock.now(), tools.store.controls
    search = Search.from_plain(wanted.model_dump(), id=search_id)
    if problems := [*search.problems(), *_unknown_towns(search, tools.towns)]:
        raise CriteriaError(problems[0].text, problems)
    search = tools.store.searches.save(search, now)
    control = controls.ask(ControlKind.SEARCH_CHANGED, now, {"search_id": search.id})
    return SearchSaved(search=_sent(search), control=control)


def _unknown_towns(search: Search, towns: Towns) -> list[ToFix]:
    """A file may name a town that no longer exists: nothing would ever be found there."""
    return [
        ToFix(
            criterion.key,
            f"Scout ne connaît pas la commune « {commune.name} » ({commune.insee})."
            " Retirez-la, puis choisissez-la de nouveau dans la liste.",
        )
        for criterion in search.criteria
        if isinstance(criterion.setting, Communes)
        for commune in criterion.setting.communes
        if towns.get(commune.insee) is None
    ]


def _sent(search: Search) -> SearchSent:
    return SearchSent(id=search.id, summary=_summary(search), **search.to_plain())


def _summary(search: Search) -> str:
    """All that it requires, for the user to see at a glance what Scout has understood.

    « Maison, à 15 km de Nantes, 350 000 € maximum · Travail : 30 min en voiture · jardin ».
    """
    order = list(CRITERIA)
    required = sorted(
        (c for c in search.criteria if c.level is Level.REQUIRED), key=lambda c: order.index(c.key)
    )
    main = {c.key: _in_words(c.setting) for c in required if c.key in _MAIN}
    place = " ou ".join(filter(None, (main.get("cities"), main.get("radius"))))  # either will do
    first = ", ".join(
        filter(None, (main.get("kind", "").capitalize(), place, main.get("price", "")))
    )
    near = [_nearness(trip) for trip in search.trips if trip.level is Level.REQUIRED]
    others = [_requirement(c) for c in required if c.key not in {*_MAIN, "transaction"}]
    return " · ".join(filter(None, (first, *near, *others)))


def _nearness(trip: Trip) -> str:
    """« Travail : 30 min en voiture »."""
    return f"{trip.name} : {in_short(trip.minutes or 0)} {BY[trip.by]}"


def _requirement(criterion: Criterion) -> str:
    """« surface habitable : 90 m² minimum », « jardin »."""
    spec = criterion.spec
    name = spec.label[0].lower() + spec.label[1:]
    match criterion.setting:
        case Between(minimum=low, maximum=high):
            said = _limits(low, high, spec.unit)
        case Present(minimum=low):
            said = _limits(low, None, spec.unit)
        case OneOf(values=values):
            said = _either([LABELS[option] for option in spec.options if option in values])
        case NoneOf(values=values):
            said = ", ".join(LABELS[option] for option in spec.options if option in values)
        case WantedOrRefused(wanted=wanted):
            said = "oui" if wanted else "non"
        case WorstClass(worst=letter):
            said = f"{letter} ou mieux"
        case FloorRange(minimum=low, maximum=high, not_ground_floor=above, top_floor=top):
            limits = _limits(low, high)
            above, top = above and "pas de rez-de-chaussée", top and "dernier étage"
            said = ", ".join(filter(None, (limits, above, top)))
        case FromFloor(floor=floor):
            said = f"à partir de l'étage {floor}"
        case Words(required=required, forbidden=forbidden):
            said = ", ".join([*required, *(f"pas « {word} »" for word in forbidden)])
        case setting:
            said = _in_words(setting)
    return f"{name} : {said}" if said else name


def _limits(low: float | None, high: float | None, unit: str = "") -> str:
    """« 90 m² minimum », « 3 à 5 », « 1 place minimum ». Empty without any limit."""

    def measured(value: float) -> str:
        return (
            measure(value, unit.removesuffix("s") if value < 2 else unit) if unit else plain(value)
        )

    def plain(value: float) -> str:
        return str(int(value)) if value == int(value) and value < 10_000 else number(value)

    if low is None:
        return "" if high is None else f"{measured(high)} maximum"
    return f"{measured(low)} minimum" if high is None else f"{plain(low)} à {measured(high)}"


def _in_words(setting: Setting) -> str:
    """For those that a search always starts with."""
    match setting:
        case OneOf(values=values):
            return _either([LABELS[kind] for kind in Kind if kind in values])
        case Communes(communes=(only,)):
            return only.name
        case Communes(communes=(first, second)):
            return f"{first.name} et {second.name}"
        case Communes(communes=(first, *others)):
            return f"{first.name} et {len(others)} autres communes"
        case Within(center=center, kilometers=distance):
            return f"à {measure(distance, 'km')} {wording.of(center.label)}"
        case Between(minimum=None, maximum=high):
            return f"{euros(high)} maximum"
        case Between(minimum=low, maximum=high):
            return f"de {euros(low)} à {euros(high)}"
    return ""


def _either(names: Sequence[str]) -> str:
    """« maison, appartement ou terrain »."""
    *others, last = names
    return f"{', '.join(others)} ou {last}" if others else last
