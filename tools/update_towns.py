"""Rebuild scout/core/communes.csv from two public lists.

Once a year, in January, when towns merge: ``python tools/update_towns.py``.
Towns, districts and former towns come from geo.api.gouv.fr. The other names that addresses use,
« Le Cap-d'Agde » or « Olonne-sur-Mer », come from La Poste. Both under Licence Ouverte 2.0.
"""

import csv
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).parents[1]))

from scout.core.french import bare
from scout.core.geo import FILE, name_key

API = "https://geo.api.gouv.fr"
POST = "https://data.laposte.fr/data-fair/api/v1/datasets/laposte-hexasmal/raw"
LISTS = {
    "communes": "/communes?fields=nom,code,codesPostaux,centre,population",
    "arrondissements": "/communes?type=arrondissement-municipal"
    "&fields=nom,code,codesPostaux,centre,population",
    "anciennes": "/communes_associees_deleguees?fields=nom,code,type,chefLieu,centre",
}
CITIES = {"75": "75056", "69": "69123", "13": "13055"}


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else None  # already downloaded
    towns, districts, former = (_read(name, folder) for name in LISTS)
    names = {town["code"]: town["nom"] for town in towns}
    rows = [_row(town) for town in towns]
    rows += [_row(town, CITIES[town["code"][:2]]) for town in districts]
    for town in former:
        whole = town["chefLieu"]
        same_name = bare(town["nom"]) == bare(names.get(whole, ""))
        if whole in names and not (same_name and town["code"] == whole):
            rows.append(_row(town, whole))
    rows += _places(rows, _read_post(folder))
    with FILE.open("w", encoding="utf-8", newline="") as file:
        file.write(f"# Communes de France. Source : {API}, {datetime.now(UTC):%d/%m/%Y}.\n")
        file.write("# Lieux-dits et autres anciennes communes : La Poste, base officielle des")
        file.write(" codes postaux.\n")
        file.write("# Licence Ouverte 2.0. Refait par tools/update_towns.py.\n")
        writer = csv.writer(file, delimiter=";", lineterminator="\n")
        writer.writerow(
            ["insee", "nom", "codes_postaux", "latitude", "longitude", "population", "partie_de"]
        )
        writer.writerows(sorted(rows))
    print(f"{len(rows)} lignes dans {FILE}")


def _read(name: str, folder: Path | None) -> list[dict]:
    if folder:
        return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    with urlopen(API + LISTS[name], timeout=60) as answer:  # noqa: S310, always https
        return json.load(answer)


def _read_post(folder: Path | None) -> list[tuple[str, str]]:
    """The code of a town, and another name used in its addresses: « OLONNE SUR MER »."""
    if folder:
        content = (folder / "codes.csv").read_bytes()
    else:
        with urlopen(POST, timeout=60) as answer:
            content = answer.read()
    lines = csv.reader(content.decode("latin-1").splitlines(), delimiter=";")
    return [(line[0], line[4].strip()) for line in lines if len(line) > 4 and line[4].strip()]


def _places(rows: list[list], names: list[tuple[str, str]]) -> Iterator[list[object]]:
    """Those that no line has yet. Each one is put at the centre of the town that holds it."""
    held = {row[0]: row for row in rows if not row[6] or row[2]}  # towns and districts
    known = {(row[6] or row[0], name_key(row[1])) for row in rows}
    known |= {(row[0], name_key(row[1])) for row in rows}
    write = _spelling([row[1] for row in rows])
    for code, capitals in names:
        key = code, name_key(capitals)
        if code in held and key not in known:
            known.add(key)
            name, town = write(capitals), held[code]
            place = f"{code}-{bare(name).replace(' ', '-')}"
            yield [place, name, "", town[3], town[4], 0, code]


def _spelling(names: list[str]):
    """La Poste writes « ST GEREON ». Accents come from the names of towns: « Saint-Géréon »."""
    seen: dict[str, Counter] = defaultdict(Counter)
    small = Counter()  # « sur », « lès »: more often without a capital, inside a name
    for name in names:
        for place, word in enumerate(name.replace("'", "' ").replace("-", " ").split()):
            seen[bare(word)][word.lower().rstrip("'")] += 1
            if place:
                small[bare(word)] += 1 if word.islower() else -1
    saints = {"st": "saint", "ste": "sainte", "sts": "saints", "stes": "saintes"}

    def write(capitals: str) -> str:
        words = [saints.get(word, word) for word in bare(capitals).split()]
        written = []
        for place, word in enumerate(words):
            best = seen[word].most_common(1)[0][0] if word in seen else word
            best = best if place and small[word] > 0 else best[:1].upper() + best[1:]
            written.append(best + ("'" if word in ("d", "l") else "-"))
        if words[0] in ("le", "la", "les"):
            written[0] = written[0].replace("-", " ")
        return "".join(written).strip("-'")

    return write


def _row(town: dict, whole: str = "") -> list[object]:
    longitude, latitude = town["centre"]["coordinates"]
    codes = " ".join(town.get("codesPostaux", []))
    people = town.get("population", 0)
    return [town["code"], town["nom"], codes, latitude, longitude, people, whole]


if __name__ == "__main__":
    main()
