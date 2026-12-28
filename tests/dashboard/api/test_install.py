"""One shape for every answer that isn't a success, and no detail lost."""

import logging

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scout.core.errors import CriteriaError, SettingsError, StoreError, ToFix
from scout.core.geo import Towns
from scout.core.settings import Settings
from scout.dashboard.api import install
from scout.dashboard.api.tools import Tools, Unable
from scout.dashboard.schemas import SearchReceived
from scout.store import Store
from tests.fakes import START, FakeBrain, FakeClock, FakeVault


@pytest.fixture
def app(tmp_path) -> FastAPI:
    app = FastAPI()
    tools = Tools(
        store=Store.open(tmp_path / "scout.db"),
        clock=FakeClock(START),
        towns=Towns([]),
        settings=Settings(),
        loop_is_running=lambda: False,
        web=httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(500))),
        brain=FakeBrain(),
        vault=FakeVault(),
    )
    install(app, tools)
    return app


def answer(app: FastAPI, error: Exception) -> tuple[int, dict]:
    @app.get("/broken")
    def broken() -> None:
        raise error

    response = TestClient(app, raise_server_exceptions=False).get("/broken")
    return response.status_code, response.json()


@pytest.mark.parametrize(
    ("error", "code", "problems"),
    [
        (Unable(404, "Ce bien n'existe plus."), 404, []),
        (StoreError("Ce bien n'existe plus."), 503, []),
        (SettingsError("Ce bien n'existe plus."), 400, []),
        (CriteriaError("Ce bien n'existe plus."), 422, []),
        (
            CriteriaError("Ce bien n'existe plus.", [ToFix("price", "Trop bas.")]),
            422,
            [{"key": "price", "text": "Trop bas."}],
        ),
    ],
)
def test_a_sentence_written_for_the_user_is_shown_as_it_is(app, error, code, problems):
    assert answer(app, error) == (code, {"message": "Ce bien n'existe plus.", "problems": problems})


def test_a_bug_says_nothing_of_itself_except_in_the_log(app, caplog):
    code, body = answer(app, RuntimeError("secret detail"))
    assert (code, body["problems"]) == (500, [])
    assert "secret" not in body["message"]
    assert "secret detail" in caplog.text


@pytest.mark.parametrize(
    ("method", "path", "code"), [("GET", "/api/nothing", 404), ("PATCH", "/api/status", 405)]
)
def test_an_unknown_address_is_answered_in_french(app, method, path, code):
    response = TestClient(app).request(method, path)
    assert response.status_code == code
    assert response.json()["message"].startswith("Scout n'a pas compris")


def test_a_misshapen_search_is_refused_without_being_logged(app, caplog):
    caplog.set_level(logging.DEBUG)
    body = {"name": "Près de chez Paul", "criteria": [], "colour": "blue"}
    response = TestClient(app).post("/api/searches", json=body)
    assert (response.status_code, response.json()["problems"]) == (422, [])
    assert "colour" in caplog.text
    assert "Paul" not in caplog.text


def test_a_long_mistake_does_not_push_the_other_lines_out_of_the_log(app, caplog):
    """Any program of the computer may send this. The log holds a few megabytes."""
    body = {f"{number}{'x' * 500}": 1 for number in range(500)}
    assert TestClient(app).post("/api/proofs", json=body).status_code == 422
    lines = [one.getMessage() for one in caplog.records if one.name.startswith("scout")]
    assert len(lines) == 1
    assert len(lines[0]) < 1_000
    assert "extra_forbidden" in lines[0] or "missing" in lines[0]


def test_what_is_wrong_in_a_search_is_said_to_the_user_and_not_to_the_log(app, caplog):
    error = CriteriaError("À corriger.", [ToFix("price", "Prix : 12 est trop bas.")])
    error.__cause__ = ValueError("12 rue des Lilas")
    assert answer(app, error)[0] == 422
    assert "search refused, 1 to fix" in caplog.text
    assert "12 " not in caplog.text


def test_what_comes_from_a_page_is_checked():
    assert SearchReceived(name="  Maison ", criteria=[]).name == "Maison"
    with pytest.raises(ValueError, match="wishes"):
        SearchReceived(name="Maison", criteria=[], wishes=["  "])


def test_an_expected_error_keeps_its_cause_for_the_log(app, caplog):
    error = StoreError("Le disque est plein.")
    error.__cause__ = OSError("No space left on device")
    answer(app, error)
    assert "No space left on device" in caplog.text


def test_a_number_too_long_for_the_database_is_a_mistake_of_the_address(client):
    """Not a crash. Of every route, those still to come included."""
    longest, asked = 2**63 - 1, 0
    for path, ways in client.app.openapi()["paths"].items():
        for method, way in ways.items():
            for one in way.get("parameters", ()):
                shapes = one["schema"].get("anyOf", [one["schema"]])
                for shape in (shape for shape in shapes if shape.get("type") == "integer"):
                    asked += 1
                    assert shape.get("maximum", 10**30) <= longest, (method, path, one["name"])
    assert asked >= 8
    for address in ("/api/estates/{}", "/api/searches/{}/inbox", "/api/tracked?offset={}"):
        assert client.get(address.format(longest)).status_code in (200, 404)
        assert client.get(address.format(longest + 1)).status_code == 422
