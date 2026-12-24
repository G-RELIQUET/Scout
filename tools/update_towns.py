"""Rebuild scout/core/communes.csv from the government's list of towns.

Once a year, in January, when towns merge: ``python tools/update_towns.py``.
Source: geo.api.gouv.fr, Licence Ouverte 2.0.
"""

import csv
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).parents[1]))

from scout.core.french import bare
from scout.core.geo import FILE

API = "https://geo.api.gouv.fr"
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
    with FILE.open("w", encoding="utf-8", newline="") as file:
        file.write(f"# Communes de France. Source : {API}, {datetime.now(UTC):%d/%m/%Y}.\n")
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


def _row(town: dict, whole: str = "") -> list[object]:
    longitude, latitude = town["centre"]["coordinates"]
    codes = " ".join(town.get("codesPostaux", []))
    people = town.get("population", 0)
    return [town["code"], town["nom"], codes, latitude, longitude, people, whole]


if __name__ == "__main__":
    main()
