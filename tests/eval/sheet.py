"""A set of real listings, read once by three models, then corrected by a person.

    python -m tests.eval.sheet make 50    # from the listings that this copy of Scout holds
    python -m tests.eval.sheet            # to correct them, in the browser

They are read first so that nobody starts from a blank page. Where the models disagree, the
person decides. Everything stays in ``tests/fixtures/private/eval``.
"""

import asyncio
import json
import random
import re
import socket
import sys
import webbrowser
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, get_args, get_origin

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from scout.brain.calls import Asks, Brain
from scout.brain.guard import Guard
from scout.brain.prompts import how_many
from scout.brain.read_listing import read_listings
from scout.brain.runtime import Claude
from scout.brain.schemas import READ_FACTS, Reading
from scout.core.clock import SystemClock
from scout.core.codec import to_plain
from scout.core.criteria import CRITERIA
from scout.core.errors import BrainReplyError, BudgetReachedError, ScoutError
from scout.core.french import measure
from scout.core.listing import LABELS, Listing, Origin, fact_type
from scout.core.paths import find_home, prepare
from scout.core.settings import load_settings
from scout.store import Store
from tests.eval.cases import FOLDER, Case, load, read_case, save

READERS = ("opus", "sonnet", "haiku")
"""The first one fills the sheet, the others raise doubts. The last is the one that Scout uses:
it never fills the sheet, or it would be marked on its own answers. But what it alone has seen
is shown, or a right answer would count as an invented one."""

PAGE = Path(__file__).parent / "page"
STATIC = Path(__file__).parents[2] / "scout" / "dashboard" / "static"

_HINTS = {
    "detached": "Non si elle touche une voisine, même par le garage.",
    "newness": "Seulement si le texte le dit.",
    "condition": "Refait : tout ou presque. Bon état : rien à prévoir. À rafraîchir : décoration."
    " Gros travaux : le bien ne s'habite pas ainsi, ou mal.",
    "sale_forms": "Viager, bien loué… Rien à cocher pour une vente ordinaire.",
    "condo_fees": "Par an. Un montant par mois se multiplie par 12.",
    "land_area": "Le terrain entier. 1 are vaut 100 m².",
    "rooms": "Seulement si le texte donne leur nombre, « T4 » compris. Ne les comptez pas.",
    "bathrooms": "Salles de bain et salles d'eau ensemble.",
    "single_level": "Oui aussi pour une chambre au rez-de-chaussée.",
    "garden": "Un jardin privatif.",
    "garden_area": "Seulement si la surface est donnée pour le jardin.",
    "orientations": "« Sud-ouest » coche sud et ouest.",
    "parking_spaces": "Garages, places et boxes ensemble, en nombre de voitures.",
    "floor": "0 pour le rez-de-chaussée.",
}
_OTHER_NAMES = {
    "single_level": "Plain-pied, ou chambre au rez-de-chaussée",
    "garden_area": "Surface du jardin",
    "pool": "Piscine",
    "parking_spaces": "Places de stationnement",
    "top_floor": "Dernier étage",
    "lift": "Ascenseur",
    "sale_forms": "Vente particulière",
}


# --- Making the set -----------------------------------------------------------------------


def choose(listings: Sequence[Listing], count: int, seed: int = 1) -> list[Listing]:
    """At random, and as many from each site as it has: a site has its own way of writing.

    The same ones every time, for the same listings and the same ``seed``.
    """
    by_site = defaultdict(list)
    for listing in sorted(listings, key=lambda one: (one.source, one.external_id)):
        by_site[listing.source].append(listing)
    for one_site in by_site.values():
        random.Random(seed).shuffle(one_site)
    chosen = []
    while len(chosen) < count and any(by_site.values()):
        for one_site in by_site.values():
            if one_site and len(chosen) < count:
                chosen.append(one_site.pop())
    return chosen


def a_case(listing: Listing) -> Case:
    fields = {fact.name: fact.value for fact in listing.facts if fact.origin is Origin.FIELD}
    return Case(
        id=re.sub(r"[^\w-]", "-", f"{listing.source}-{listing.external_id}"),
        title=listing.title,
        description=listing.description,
        fields=fields,
    )


async def make(brain: Asks, listings: Sequence[Listing], folder: Path = FOLDER) -> tuple[int, int]:
    """Read these, and add them to the set. One that is already there is left as it is.

    Returns how many were added, and how many a model has left out.
    """
    held = {case.id for case in load(folder)}
    waiting = [case for case in map(a_case, listings) if case.id not in held]
    wanted, made = len(waiting), 0
    while batch := waiting[: how_many(case.sheet for case in waiting)]:
        waiting = waiting[len(batch) :]
        sheets = [case.sheet for case in batch]
        told = await asyncio.gather(
            *(read_listings(brain, sheets, model=model) for model in READERS)
        )
        for place, case in enumerate(batch):
            if all(place in readings for readings in told):
                _keep_readings(folder, case, [readings[place] for readings in told])
                says = {fact.name: fact.value for fact in told[0][place].facts}
                save(_with(case, says=says), folder)
                made += 1
    return made, wanted - made


def _with(case: Case, **changes: Any) -> Case:
    return read_case(to_plain(case) | to_plain(changes))


def _keep_readings(folder: Path, case: Case, readings: Sequence[Reading]) -> None:
    beside = folder / "readings"
    beside.mkdir(parents=True, exist_ok=True)
    told = [
        {fact.name: {"value": to_plain(fact.value), "quote": fact.quote} for fact in one.facts}
        for one in readings
    ]
    text = json.dumps(told, ensure_ascii=False, indent=1)
    (beside / f"{case.id}.json").write_text(text, encoding="utf-8")


# --- Correcting it ------------------------------------------------------------------------


def create_app(folder: Path = FOLDER) -> FastAPI:
    """For this computer alone. Only a ``PUT`` writes: the page of another site can't send one."""
    app = FastAPI(openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    app.mount("/static", StaticFiles(directory=STATIC))
    app.mount("/page", StaticFiles(directory=PAGE))

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(PAGE / "index.html")

    @app.get("/facts")
    def facts() -> list[dict[str, Any]]:
        return [describe(name) for name in READ_FACTS]

    @app.get("/cases")
    def cases() -> list[dict[str, Any]]:
        return [
            to_plain(case) | {"readings": _readings(folder, case.id), "told": _told(case.fields)}
            for case in load(folder)
        ]

    @app.put("/cases/{case_id}", status_code=204)
    async def keep(case_id: str, request: Request) -> Response:
        try:
            case = read_case(await request.json())
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if case.id != case_id or case.id not in {one.id for one in load(folder)}:
            raise HTTPException(404)
        save(case, folder)
        return Response(status_code=204)

    return app


def describe(name: str) -> dict[str, Any]:
    """One fact, for the page to draw its field."""
    kind = next(one for one in get_args(fact_type(name)) if one is not type(None))
    several = get_origin(kind) is frozenset
    choices = get_args(kind)[0] if several else kind
    options = list(choices) if hasattr(choices, "__members__") else []
    criterion = CRITERIA.get(name)
    shape = "many" if several else "one" if options else "flag" if kind is bool else "number"
    return {
        "name": name,
        "label": _OTHER_NAMES.get(name) or criterion.label,
        "hint": _HINTS.get(name, ""),
        "shape": shape,
        "unit": "m²" if name.endswith("_area") else "€" if name == "condo_fees" else "",
        "options": [{"value": one.value, "label": LABELS[one]} for one in options],
    }


def _readings(folder: Path, case_id: str) -> list[Mapping[str, Any]]:
    file = folder / "readings" / f"{case_id}.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else []


def _told(fields: Mapping[str, Any]) -> list[str]:
    """What the page of the listing already gives, in words: Claude isn't asked for it."""
    lines = []
    for name in READ_FACTS:
        if name in fields:
            about, value = describe(name), to_plain(fields[name])
            lines.append(f"{about['label']} : {_in_words(about, value)}")
    return lines


def _in_words(about: Mapping[str, Any], value: Any) -> str:
    names = {option["value"]: option["label"] for option in about["options"]}
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, list):
        return ", ".join(names[one] for one in value) or "aucun"
    # Without a unit, it is a year or a small count.
    return names.get(value) or (measure(value, unit) if (unit := about["unit"]) else f"{value:g}")


# --- Commands -----------------------------------------------------------------------------

PASSING = re.compile(r"\b(Scout|Il) réessaiera tout seul\b")
"""What the loop says of a trouble that ends by itself."""


def why(error: BaseException) -> str:
    """The sentences of the loop say that it will go on by itself. This command ends there."""
    match error:
        case BudgetReachedError():
            return (
                "Votre consommation Claude a atteint la limite que Scout respecte."
                " Relancez cette commande après la remise à zéro."
            )
        case BrainReplyError():
            return (
                "Claude ne donne pas de réponse utilisable. Réessayez plus tard. Si vous avez"
                " choisi un modèle, vérifiez son nom."
            )
        case KeyboardInterrupt():
            return "Vous avez arrêté la lecture."
    return PASSING.sub("Réessayez plus tard", str(error))


def _described(store: Store) -> Iterator[Listing]:
    after = 0
    while page := store.listings.online(after):
        after = page[-1].id
        yield from (one for one in page if one.opened_at and one.description.strip())


async def _make(count: int) -> tuple[int, int]:
    home, clock = find_home(), SystemClock()
    prepare(home)
    settings, store = load_settings(home.settings_file), Store.existing(home.database)
    if store is None:
        raise SystemExit("Scout n'a encore aucune annonce : lancez d'abord « scout start ».")
    claude = Claude(home.empty)
    brain = Brain(claude, Guard(claude, settings.claude, clock), store.brain_calls, clock)
    return await make(brain, choose(list(_described(store)), count))


def _free_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


_USAGE = """python -m tests.eval.sheet           vérifier les annonces, dans le navigateur
python -m tests.eval.sheet make 50   en préparer 50, à partir de votre Scout"""


def main(arguments: Sequence[str]) -> None:
    make, count = arguments[:1] == ["make"], arguments[1:] or ["50"]
    if arguments and not (make and len(count) == 1 and count[0].isdecimal()):
        raise SystemExit(_USAGE)  # a page never opens for an option that isn't known
    if make:
        try:
            made, left_out = asyncio.run(_make(int(count[0])))
        except (ScoutError, KeyboardInterrupt) as error:
            raise SystemExit(f"{why(error)} Ce qui est déjà prêt est gardé.") from error
        if left_out:
            print(f"Claude n'a rien dit de {left_out} annonces : relancez pour les ajouter.")
        print(f"{made} annonces de plus. Pour les vérifier : python -m tests.eval.sheet")
        return
    if not load():
        raise SystemExit("Aucune annonce à vérifier. Pour en préparer 50 : … sheet make 50")
    port = _free_port()
    address = f"http://127.0.0.1:{port}/"
    print(f"La feuille est ouverte : {address}\nCtrl-C pour la fermer. Tout est déjà enregistré.")
    webbrowser.open(address)
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="error")


if __name__ == "__main__":
    main(sys.argv[1:])
