import stat
import sys
from pathlib import Path

import pytest

from scout.core.errors import StoreError
from scout.core.paths import Home, find_home, prepare

REPOSITORY = Path(__file__).parents[2]
LEA = Path("/home/lea").absolute()


@pytest.fixture
def installed(tmp_path) -> Path:
    """The package as ``pip`` installs it: nothing of the project around."""
    package = tmp_path / "site-packages" / "scout"
    package.mkdir(parents=True)
    return package


def folder_of(package: Path, platform: str = "linux", **environ: str) -> Path:
    return find_home(environ, platform, package, user=LEA).root


def test_the_choice_of_the_user_comes_first(tmp_path):
    chosen = tmp_path / "ailleurs"
    assert folder_of(REPOSITORY / "scout", SCOUT_HOME=f" {chosen} ") == chosen
    assert folder_of(REPOSITORY / "scout", SCOUT_HOME="~/Scout") == LEA / "Scout"
    assert folder_of(REPOSITORY / "scout", SCOUT_HOME="~") == LEA


def test_a_relative_choice_does_not_move_with_the_current_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert folder_of(REPOSITORY / "scout", SCOUT_HOME="essai") == Path.cwd() / "essai"
    assert folder_of(REPOSITORY / "scout", SCOUT_HOME=".") == Path.cwd()


def test_a_checkout_keeps_its_data_with_it():
    assert folder_of(REPOSITORY / "scout") == REPOSITORY
    assert folder_of(REPOSITORY / "scout", SCOUT_HOME="  ") == REPOSITORY
    assert find_home(environ={}).root == REPOSITORY


@pytest.mark.parametrize(
    "project",
    ['[project]\nname = "autre"', "[tool.ruff]", 'project = "scout-immo"', "[[[", "\udcff"],
)
def test_the_project_around_may_be_another_one(installed, project):
    file = installed.parent / "pyproject.toml"
    file.write_text(project, encoding="utf-8", errors="surrogateescape")
    assert folder_of(installed) == LEA / ".local" / "share" / "scout"


def test_the_usual_folder_of_each_system(installed, tmp_path):
    assert folder_of(installed, "darwin") == LEA / "Library" / "Application Support" / "Scout"
    assert folder_of(installed, "win32") == LEA / "AppData" / "Local" / "Scout"
    assert folder_of(installed, "win32", LOCALAPPDATA=str(tmp_path)) == tmp_path / "Scout"
    assert folder_of(installed, "linux") == LEA / ".local" / "share" / "scout"
    assert folder_of(installed, "linux", XDG_DATA_HOME=str(tmp_path)) == tmp_path / "scout"
    assert folder_of(installed, "linux", XDG_DATA_HOME="data") == LEA / ".local/share/scout"
    assert find_home({}, "linux", installed).root == Path.home() / ".local" / "share" / "scout"


def test_looking_for_the_folder_creates_nothing(private_home):
    assert find_home() == Home(private_home)
    assert not private_home.exists()


def test_every_folder_is_ready_and_may_be_prepared_again(private_home):
    home = Home(private_home)
    prepare(home)
    home.database.touch()
    prepare(home)
    assert all(f.is_dir() for f in (home.data, home.empty, home.cache, home.logs))
    assert home.database.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="rights work another way there")
def test_only_the_user_opens_the_data(private_home, tmp_path):
    def rights(folder: Path) -> int:
        return stat.S_IMODE(folder.stat().st_mode)

    home = Home(private_home)
    prepare(home)
    folders = (home.root, home.data, home.empty, home.cache, home.logs)
    assert {rights(folder) for folder in folders} == {0o700}

    checkout = Home(tmp_path / "checkout")
    checkout.data.mkdir(parents=True)
    checkout.root.chmod(0o755)
    checkout.data.chmod(0o755)
    prepare(checkout)
    assert rights(checkout.root) == 0o755  # the user's own folder
    assert rights(checkout.data) == 0o700


def test_a_disk_that_refuses_is_explained(tmp_path):
    (tmp_path / "scout.txt").touch()
    with pytest.raises(StoreError, match=r"scout\.txt.*Vérifiez"):
        prepare(Home(tmp_path / "scout.txt" / "home"))


def test_the_log_is_the_only_folder_scout_can_do_without(tmp_path):
    home = Home(tmp_path)
    home.data.mkdir()
    home.logs.touch()
    prepare(home)
    home.cache.rmdir()
    home.cache.touch()
    with pytest.raises(StoreError, match="cache"):
        prepare(home)
