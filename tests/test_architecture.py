"""Who may use what inside Scout. The table of docs/architecture.md says who imports whom.

The code is read, never run. ``check`` takes a folder, so that every rule is also
tried on code that breaks it.
"""

import ast
import re
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def read_table(document: str) -> dict[str, set[str]]:
    """Each module of Scout, and the ones it may import."""
    rows = re.findall(r"^\| (`scout/.+?) \|.*\| (.+) \|$", document, re.MULTILINE)
    cells = {name: cell for names, cell in rows for name in re.findall(r"`scout/(\w+)", names)}
    return {
        name: set(cells) if cell == "Tout" else set(re.findall(r"`(\w+)`", cell))
        for name, cell in cells.items()
    }


TABLE = read_table((ROOT / "docs" / "architecture.md").read_text(encoding="utf-8"))
MAY_IMPORT = TABLE | {
    "__init__": set(),
    "__main__": set(TABLE),
    "prompts": set(),  # texts, no code
}
PROGRAMS = re.compile(
    r"(subprocess|asyncio\.(subprocess|create_subprocess_\w+)|pty\.spawn"
    r"|os\.(system|popen|startfile|exec\w+|spawn\w+|posix_spawn\w*))\b"
)
NETWORK = re.compile(
    r"(socket|socketserver|ssl|http|urllib\.(request|robotparser)|ftplib|imaplib|nntplib|poplib"
    r"|smtplib|telnetlib|wsgiref|xmlrpc|asyncio\.(open|start)_\w+)\b"
)
MAILBOX = re.compile(r"(imaplib|poplib|smtplib)\b")
# Any other library is refused in scout/core: a list of those that use the network
# would never be complete.
CORE_LIBRARIES = {"scout", "yaml", "keyring", *sys.stdlib_module_names}


def broken_rule(module: str, name: str) -> str | None:
    """The rule that a module of Scout breaks by using ``name``, in French."""
    library, _, rest = name.partition(".")
    target = rest.partition(".")[0] if library == "scout" else ""
    if {module, target} == {"search", "dashboard"}:
        return "la recherche et le tableau de bord ne s'importent jamais, passez par scout/store."
    if target in MAY_IMPORT and target not in {module, *MAY_IMPORT[module]}:
        allowed = ", ".join(sorted(MAY_IMPORT[module]))
        only = f"que {allowed}" if allowed else "rien d'autre de Scout"
        return f"scout/{module} n'importe {only}, d'après docs/architecture.md."
    if library == "sqlite3" and module != "store":
        return "seul scout/store ouvre la base, passez par ses fonctions."
    if PROGRAMS.match(name) and module not in {"brain", "notify", "start"}:
        return "seul scout/brain lance un programme, sauf scout/start.py et scout/notify.py."
    if MAILBOX.match(name) and (module != "search" or library != "imaplib"):
        return "seul scout/search ouvre la boîte mail, pour la lire. Scout n'écrit à personne."
    if module == "core" and (NETWORK.match(name) or library not in CORE_LIBRARIES):
        return (
            "scout/core n'accède pas au réseau. "
            "Seuls yaml, keyring et la bibliothèque standard, hors réseau, y sont permis."
        )
    return None


def check(package: Path) -> list[str]:
    """Every broken rule in a ``scout`` folder, one French sentence each."""
    files = [file for file in package.rglob("*.*") if file.suffix not in ("", ".pyc")]
    assert files, f"no code to check in {package}"
    first_level = {file.relative_to(package).parts[0] for file in files}
    faults = [
        f"scout/{name} : absent du tableau de docs/architecture.md. "
        "Ajoutez-y une ligne qui dit ce qu'il peut importer."
        for name in sorted(first_level)
        if name.removesuffix(".py") not in MAY_IMPORT
    ]
    for file in sorted(file for file in files if file.suffix == ".py"):
        path = file.relative_to(package.parent)
        module = path.with_suffix("").parts[1]
        if module in MAY_IMPORT:
            tree = ast.parse(file.read_bytes(), str(file))
            lines = faulty_lines(tree, module, ".".join(path.parent.parts))
            faults += [f"{path.as_posix()}, ligne {line}, {lines[line]}" for line in sorted(lines)]
    return faults


def faulty_lines(tree: ast.Module, module: str, package: str) -> dict[int, str]:
    """What is wrong, by line number. Relative imports start from ``package``."""
    faults: dict[int, str] = {}
    known = {"__import__": "importlib.import_module"}  # name in this file -> full name

    def accept(node: ast.stmt | ast.expr, name: str) -> bool:
        rule = broken_rule(module, name)
        if rule:
            faults.setdefault(node.lineno, f"« {name} » : {rule}")
        return rule is None

    def full_name(node: ast.expr) -> str:
        """``o.system`` is ``os.system`` after ``import os as o``. Empty when unknown."""
        if isinstance(node, ast.Attribute):
            owner = full_name(node.value)
            return owner and f"{owner}.{node.attr}"
        return known.get(node.id, "") if isinstance(node, ast.Name) else ""

    nodes = list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.Import):
            for item in node.names:
                if accept(node, item.name):
                    top = item.name.partition(".")[0]
                    known[item.asname or top] = item.name if item.asname else top
        elif isinstance(node, ast.ImportFrom):
            origin = resolve_name("." * node.level + (node.module or ""), package)
            for item in node.names:
                if accept(node, f"{origin}.{item.name}"):
                    known[item.asname or item.name] = f"{origin}.{item.name}"
    for node in nodes:
        if isinstance(node, ast.Attribute) and full_name(node):
            accept(node, full_name(node))
        elif isinstance(node, ast.Call) and full_name(node.func) == "importlib.import_module":
            constants = [arg.value for arg in node.args if isinstance(arg, ast.Constant)]
            texts = [value for value in constants if isinstance(value, str)]
            if texts:
                accept(node, resolve_name(texts[0], texts[1] if texts[1:] else package))
    return faults


def test_scout_follows_its_architecture():
    faults = check(ROOT / "scout")
    if faults:
        pytest.fail("\n".join(faults), pytrace=False)


def write(folder: Path, files: dict[str, str]) -> Path:
    """A small ``scout`` folder."""
    for name, code in files.items():
        file = folder / "scout" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code, encoding="utf-8")
    return folder / "scout"


HALVES = "ne s'importent jamais"
STORE = "seul scout/store ouvre la base"
BRAIN = "seul scout/brain lance un programme"
OFFLINE = "scout/core n'accède pas au réseau"
LETTERS = "Scout n'écrit à personne"


@pytest.mark.parametrize(
    ("file", "code", "rule"),
    [
        ("search/loop.py", "import scout.dashboard as x", HALVES),
        ("search/loop.py", "from scout import core, dashboard", HALVES),
        ("search/steps/open.py", "from ...dashboard.app import create", HALVES),
        ("dashboard/__init__.py", "from .. import search", HALVES),
        ("search/loop.py", "if TYPE_CHECKING:\n    from scout.dashboard import app", HALVES),
        ("search/loop.py", "def later():\n    import scout.dashboard.app", HALVES),
        ("search/loop.py", "import scout.core\nscout.dashboard.app", HALVES),
        ("search/loop.py", 'import importlib\nimportlib.import_module("scout.dashboard")', HALVES),
        ("search/loop.py", 'from importlib import import_module as x\nx("..dashboard", y)', HALVES),
        ("search/loop.py", '__import__("scout.dashboard", None, None, [], 0)', HALVES),
        ("core/geo.py", "from scout.store import Store", "scout/core n'importe rien d'autre"),
        ("store/runs.py", "from scout.brain import guard", "scout/store n'importe que core"),
        ("search/loop.py", "from scout import cli", "scout/search n'importe que brain, core"),
        ("__init__.py", "from scout.core import clock", "scout/__init__ n'importe rien d'autre"),
        ("dashboard/app.py", "import sqlite3", STORE),
        ("cli.py", "from sqlite3 import connect", STORE),
        ("search/loop.py", "import subprocess", BRAIN),
        ("cli.py", "import subprocess", BRAIN),
        ("start.py", "from scout.search import loop", "scout/start n'importe que core"),
        ("search/loop.py", 'import asyncio\nasyncio.create_subprocess_exec("ls")', BRAIN),
        ("store/database.py", 'import os\nos.system("ls")', BRAIN),
        ("dashboard/app.py", 'import os as o\no.startfile("x")', BRAIN),
        ("cli.py", "from os import execv", BRAIN),
        ("dashboard/api/mailbox.py", "import imaplib", LETTERS),
        ("search/mail/imap.py", "from smtplib import SMTP_SSL", LETTERS),
        ("core/geo.py", "import socket", OFFLINE),
        ("core/geo.py", "from urllib import request", OFFLINE),
        ("core/geo.py", "import httpx2", OFFLINE),
        ("core/clock.py", 'import asyncio\nasyncio.open_connection("x", 1)', OFFLINE),
    ],
)
def test_a_broken_rule_is_reported(tmp_path, file, code, rule):
    (fault,) = check(write(tmp_path, {file: code}))
    last_line = code.count("\n") + 1
    assert fault.startswith(f"scout/{file}, ligne {last_line}, « ")
    assert rule in fault


@pytest.mark.parametrize("name", ["helpers/__init__.py", "helpers/logo.svg", "helpers.py"])
def test_a_module_missing_from_the_table_is_reported(tmp_path, name):
    (fault,) = check(write(tmp_path, {name: ""}))
    assert fault.startswith(f"scout/{name.partition('/')[0]} : absent du tableau")


def test_what_is_allowed_is_not_reported(tmp_path):
    files = {
        "__main__.py": "from scout.cli import main",
        "cli.py": "from scout import __version__, search\nfrom .dashboard import app",
        "core/clock.py": "import asyncio, yaml\nfrom urllib.parse import quote\nasyncio.sleep(1)",
        "store/database.py": "import os, sqlite3\nfrom ..core import clock\nos.replace(a, b)",
        "brain/runtime.py": "import subprocess\nfrom scout.store import Store",
        "search/loop.py": "import httpx2\nfrom . import lock\n__import__(name, None, None, [], 0)",
        "dashboard/app.py": "import fastapi\nfrom scout.store import Store\nsearch = Store.search",
        "prompts/read_listing.md": "import sqlite3",
        "gone/__pycache__/old.pyc": "",  # left behind by git after a change of branch
    }
    assert check(write(tmp_path, files)) == []


def test_an_empty_folder_proves_nothing(tmp_path):
    with pytest.raises(AssertionError):
        check(tmp_path)
