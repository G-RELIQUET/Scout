"""Pack the extension for the shops of Chrome and Firefox, one file each.

At each version whose extension has changed: ``python tools/pack_extension.py <folder>``. What to
do with them, and what to answer to each question of the shops, is in docs/boutiques.md.

The code is the one that Scout gives by itself, in « Ajouter une annonce ». Only the manifest
differs: Firefox wants a name of its own and the list of what leaves the browser.
"""

import json
import sys
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

EXTENSION = Path(__file__).parents[1] / "scout" / "extension"
NAME = "Scout, annonces immobilières"
"""In a shop, « Scout » alone is said of many things. The icon still says « Scout »."""

FIREFOX = {
    "gecko": {
        # For good: under another one, Firefox would take it for another extension.
        "id": "@scout-immo.g-reliquet",
        # The first that asks the user for their agreement by itself, before the installation.
        "strict_min_version": "140.0",
        # The page, and its address. They go to Scout, on the same computer: out of the browser.
        "data_collection_permissions": {"required": ["websiteContent", "browsingActivity"]},
    }
}


def for_chrome(manifest: dict[str, Any]) -> dict[str, Any]:
    """Edge, Brave and Opera take it from the same shop."""
    return manifest | {"name": NAME, "short_name": manifest["name"]}


def for_firefox(manifest: dict[str, Any]) -> dict[str, Any]:
    """Its icon goes beside the address, not behind the piece of a puzzle."""
    known = {key: value for key, value in manifest.items() if key != "minimum_chrome_version"}
    return for_chrome(known) | {
        "action": manifest["action"] | {"default_area": "navbar"},
        "browser_specific_settings": FIREFOX,
    }


def pack(folder: Path) -> list[Path]:
    """The two files, the same to the last byte when nothing has changed."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))
    packed = []
    for shop, change in (("chrome", for_chrome), ("firefox", for_firefox)):
        file = folder / f"scout-{shop}-{manifest['version']}.zip"
        with ZipFile(file, "w", ZIP_DEFLATED) as archive:
            for one in sorted(EXTENSION.iterdir()):
                if one.name.startswith("."):
                    continue
                content = one.read_bytes()
                if one.name == "manifest.json":
                    text = json.dumps(change(manifest), ensure_ascii=False, indent=2)
                    content = f"{text}\n".encode()
                archive.writestr(ZipInfo(one.name), content, ZIP_DEFLATED)
        packed.append(file)
    return packed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage : python tools/pack_extension.py <dossier>")
    for made in pack(Path(sys.argv[1])):
        print(made)
