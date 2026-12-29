import asyncio
import gc
import json
import logging
import os
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Callable
from pathlib import Path

import pytest

from scout.brain import runtime
from scout.brain.runtime import Account, Claude, Reply, locate
from scout.core.errors import (
    BrainReplyError,
    ClaudeMissingError,
    ClaudeSignedOutError,
    GaugeUnreadableError,
)
from tests.brain.fake_claude import (
    ACCOUNT,
    COMMAND,
    PRIVATE,
    SPENT,
    TOKENS,
    FakeClaude,
    result,
    usage_output,
    usage_report,
)

SCHEMA = {"type": "object", "properties": {"garden": {"type": "boolean"}}}
ISOLATED = [
    "--safe-mode",
    "--setting-sources",
    "",
    "--tools",
    "",
    "--strict-mcp-config",
    "--no-session-persistence",
]
"""Written out again: none of these may disappear unnoticed."""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    fake = FakeClaude(tmp_path / "fake")
    monkeypatch.setenv("FAKE_CLAUDE", str(fake.folder))
    return fake


@pytest.fixture
def claude(fake, tmp_path):
    return Claude(tmp_path / "empty", COMMAND)


def ask(
    claude: Claude, prompt: str = "Maison avec jardin.", model: str = "haiku", **options
) -> Reply:
    question = claude.ask(prompt, system="Réponds.", schema=SCHEMA, model=model, **options)
    return asyncio.run(question)


CALLS: dict[str, Callable[[Claude], object]] = {
    "status": lambda claude: asyncio.run(claude.account()),
    "usage": lambda claude: asyncio.run(claude.usage()),
    "ask": ask,
}


# --- What is asked, and what is kept of the answer --------------------------------


def test_the_account_is_known_without_its_names(claude):
    assert asyncio.run(claude.account()) == Account(signed_in=True, plan="max")


@pytest.mark.parametrize(
    ("status", "code", "account"),
    [
        ({"loggedIn": False, "authMethod": "none"}, 1, Account(signed_in=False)),
        ({"loggedIn": True, "authMethod": "api_key"}, 0, Account(signed_in=True)),
        ({**ACCOUNT, "subscriptionType": None}, 0, Account(signed_in=True)),
        ({**ACCOUNT, "subscriptionType": ""}, 0, Account(signed_in=True)),
        ({**ACCOUNT, "subscriptionType": {"name": "max"}}, 0, Account(signed_in=True)),
    ],
)
def test_no_plan_without_a_subscription(claude, fake, status, code, account):
    fake.prints("status", json.dumps(status), code)
    assert asyncio.run(claude.account()) == account


def test_the_gauge_is_read_in_isolation(claude, fake):
    assert asyncio.run(claude.usage()) == usage_report()
    (run,) = fake.received("usage")
    options = ["--output-format", "stream-json", "--verbose", *ISOLATED]
    assert run["arguments"] == ["-p", "/usage", *options]


def test_a_question_and_its_answer(claude, fake):
    prompt = "/usage\nMaison à rénover, 92 m² « au calme » 🏡"
    assert ask(claude, prompt) == Reply(
        data={"garden": True},
        model="claude-haiku-5-5",
        input_tokens=1477,
        output_tokens=75,
        duration_ms=1027,
    )
    (run,) = fake.received("ask")
    assert run["text"] == f"Texte :\n{prompt}"
    options = run["arguments"]
    assert options[0] == "-p"
    assert options[options.index("--output-format") + 1] == "json"
    assert options[options.index("--model") + 1] == "haiku"
    assert options[options.index("--effort") + 1] == "low"
    assert options[options.index("--system-prompt") + 1] == "Réponds."
    assert json.loads(options[options.index("--json-schema") + 1]) == SCHEMA
    assert "--disable-slash-commands" in options
    assert options[-len(ISOLATED) :] == ISOLATED
    assert not any("Maison" in option for option in options)


def test_a_harder_question_is_thought_over(claude, fake):
    ask(claude, effort="high")
    options = fake.received("ask")[0]["arguments"]
    assert options[options.index("--effort") + 1] == "high"


@pytest.mark.parametrize("listing", ["/usage", " /usage", "\n/usage"])
def test_a_listing_is_never_taken_for_a_command(claude, listing):
    assert ask(claude, listing).data == {"garden": True}


@pytest.mark.parametrize("sign", ["@", "\uff20", "\ufe6b"])
def test_a_listing_cannot_bring_a_file_of_the_computer(claude, fake, sign):
    ask(claude, f'Maison {sign}/etc/hosts {sign}"../scout.db" agence{sign}mail.example')
    (run,) = fake.received("ask")
    assert run["text"] == 'Texte :\nMaison (at)/etc/hosts (at)"../scout.db" agence(at)mail.example'
    assert run["attaches_files"] is False


def test_half_a_character_does_not_stop_the_reading(claude, fake):
    ask(claude, "Jardin \ud83c, calme")
    assert fake.received("ask")[0]["text"].endswith("Jardin ?, calme")


@pytest.mark.parametrize("asked", ["haiku", "sonnet"])
def test_the_model_that_answered_is_told_from_the_helpers(claude, fake, asked):
    used = {"claude-opus-5-6": {}, "claude-sonnet-5-6": {}, "claude-haiku-5-5": {}}
    fake.prints("ask", result("", structured_output={}, usage=TOKENS, modelUsage=used))
    assert asked in ask(claude, model=asked).model


def test_what_the_command_asks_for_itself_is_counted_too(claude, fake):
    title = {"inputTokens": 1260, "outputTokens": 24, "costUSD": 0.0002}
    used = {"claude-haiku-5-5": title, "claude-sonnet-5-6": SPENT}
    fake.prints("ask", result("", structured_output={}, usage=TOKENS, modelUsage=used))
    reply = ask(claude, model="sonnet")
    assert (reply.input_tokens, reply.output_tokens) == (1477 + 1260, 75 + 24)
    fake.prints("ask", result("", structured_output={}, usage=TOKENS))
    reply = ask(claude, model="sonnet")
    assert (reply.input_tokens, reply.output_tokens) == (1477, 75)


def test_a_question_is_not_read_twice_to_give_it_a_title(claude, fake, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_DISABLE_TERMINAL_TITLE", "0")
    ask(claude)
    assert fake.received("ask")[0]["gives_a_title"] is False


def test_what_the_answer_does_not_say_stays_unknown(claude, fake):
    fake.prints("ask", result("", structured_output={}))
    unknown = Reply(data={}, model="haiku", input_tokens=None, output_tokens=None, duration_ms=0)
    assert ask(claude) == unknown


@pytest.mark.parametrize("call", CALLS.values())
def test_what_the_command_complains_about_stays_off_the_screen(claude, capfd, call):
    call(claude)
    assert capfd.readouterr() == ("", "")


def test_a_lost_data_folder_is_not_created_again(fake, tmp_path):
    claude = Claude(tmp_path / "data" / "empty", COMMAND)
    with pytest.raises(FileNotFoundError):
        asyncio.run(claude.usage())
    assert not (tmp_path / "data").exists()


def test_the_command_runs_in_an_empty_folder_without_other_ways_to_pay(
    claude, fake, tmp_path, monkeypatch
):
    kept = ["CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"]
    removed = ["ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDECODE", "CLAUDE_CODE_USE_BEDROCK"]
    for name in [*kept, *removed, "CLAUDE_CODE_DISABLE_ATTACHMENTS"]:
        monkeypatch.setenv(name, "x")
    asyncio.run(claude.account())
    (run,) = fake.received("status")
    assert set(kept) <= set(run["variables"])
    assert set(removed).isdisjoint(run["variables"])
    assert run["attaches_files"] is False  # what the user chose for themselves doesn't count
    assert Path(run["folder"]) == (tmp_path / "empty").resolve()
    assert run["files"] == []


def test_what_the_user_set_for_their_own_work_changes_nothing_here(claude, fake, monkeypatch):
    monkeypatch.setenv("MAX_THINKING_TOKENS", "60000")
    monkeypatch.setenv("MAX_STRUCTURED_OUTPUT_RETRIES", "50")
    ask(claude)
    (run,) = fake.received("ask")
    assert (run["thinking"], run["answers_at_most"]) == (None, "3")


def test_signing_in_happens_in_the_terminal_of_the_user(claude, fake, capfd):
    fake.signs_out()
    assert asyncio.run(claude.sign_in()) == Account(signed_in=True, plan="max")
    assert "Opening browser" in capfd.readouterr().out


# --- What goes wrong --------------------------------------------------------------


REFUSAL = "Not logged in · Please run /login"


@pytest.mark.parametrize(
    "answer",
    [
        REFUSAL,
        "Login expired · Please run /login",
        "Please run /login · API Error: 401 OAuth access token has expired",
        "Failed to authenticate: OAuth session expired and could not be refreshed",
        "Failed to authenticate. API Error: 401 OAuth access token has expired",
    ],
)
def test_a_question_while_signed_out(claude, fake, answer):
    fake.prints("ask", result(answer, is_error=True), code=1)
    with pytest.raises(ClaudeSignedOutError, match="scout login"):
        ask(claude)


@pytest.mark.parametrize(
    ("answer", "is_error"),
    [(REFUSAL, False), (f"Maison. {REFUSAL} vite", True), (f"Maison.\n{REFUSAL}", True)],
)
def test_words_of_a_listing_are_not_taken_for_a_refusal(claude, fake, answer, is_error):
    fake.prints("ask", result(answer, is_error=is_error))
    with pytest.raises(BrainReplyError):
        ask(claude)


@pytest.mark.parametrize(
    ("request_", "output", "code", "expected"),
    [
        ("status", f"{PRIVATE}: unknown command", 1, BrainReplyError),
        ("status", json.dumps([PRIVATE]), 0, BrainReplyError),
        ("usage", f"{PRIVATE}: unknown option", 1, GaugeUnreadableError),
        ("usage", usage_output(None), 0, GaugeUnreadableError),
        ("usage", usage_output(PRIVATE), 0, GaugeUnreadableError),
        ("usage", usage_output(usage_report()), 1, GaugeUnreadableError),
        ("ask", f"{PRIVATE}: unknown option", 1, BrainReplyError),
        ("ask", result(PRIVATE, is_error=True), 1, BrainReplyError),
        ("ask", result(PRIVATE), 0, BrainReplyError),
        ("ask", result(PRIVATE, structured_output={}), 1, BrainReplyError),
        ("ask", result(PRIVATE, structured_output={}, is_error=True), 0, BrainReplyError),
    ],
)
def test_a_failure_is_explained_without_quoting_the_command(
    claude, fake, caplog, request_, output, code, expected
):
    caplog.set_level(logging.DEBUG)
    fake.prints(request_, output, code)
    with pytest.raises(expected) as caught:
        CALLS[request_](claude)
    error = caught.value
    assert str(error).startswith("Claude") and str(error).endswith(".")
    while error:
        assert PRIVATE not in f"{error!r} {vars(error)}"
        error = error.__cause__ or error.__context__
    assert f"exit code {code}" in caplog.text
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize("call", [*CALLS.values(), lambda claude: asyncio.run(claude.sign_in())])
def test_without_the_command_every_call_says_how_to_install_it(tmp_path, caplog, call):
    for claude in (Claude(tmp_path / "empty"), Claude(tmp_path / "empty", [str(tmp_path / "x")])):
        with pytest.raises(ClaudeMissingError, match=r"https://claude\.ai/install"):
            call(claude)
    assert "claude did not start" in caplog.text  # with the reason, which the sentence leaves out


@pytest.mark.skipif(sys.platform == "win32", reason="a script needs another form there")
def test_an_installation_is_noticed_without_a_restart(fake, tmp_path):
    claude = Claude(tmp_path / "empty")
    with pytest.raises(ClaudeMissingError):
        asyncio.run(claude.account())
    program = Path(os.environ["SCOUT_CLAUDE_PATH"])
    program.write_text(f'#!/bin/sh\nexec "{COMMAND[0]}" "{COMMAND[1]}" "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    assert asyncio.run(claude.account()).signed_in


# --- Nothing stays behind ---------------------------------------------------------


def is_gone(process: int) -> bool:
    """Waits a little: an orphan takes a moment to leave."""
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if sys.platform == "win32":
            question = ["tasklist", "/NH", "/FI", f"PID eq {process}"]
            listed = subprocess.run(question, capture_output=True, check=True).stdout
            if str(process).encode() not in listed.split():
                return True
        else:
            try:
                os.kill(process, 0)
            except ProcessLookupError:
                return True
        time.sleep(0.02)
    return False


def test_out_of_time_the_command_is_killed(claude, fake):
    fake.hangs("ask")
    seconds = 0.2
    while not fake.received("ask") and seconds < 30:  # a slow computer starts it slowly
        with pytest.raises(BrainReplyError):
            ask(claude, seconds=seconds)
        seconds *= 2
    (run,) = fake.received("ask")
    assert all(is_gone(process) for process in run["processes"])


@pytest.mark.parametrize(("request_", "call"), [("usage", Claude.usage), ("login", Claude.sign_in)])
def test_cancelled_the_command_is_killed(claude, fake, request_, call):
    fake.hangs(request_)

    async def scenario() -> None:
        running = asyncio.create_task(call(claude))
        while not fake.received(request_):  # noqa: ASYNC110 (another process writes it)
            await asyncio.sleep(0.01)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(asyncio.wait_for(scenario(), 25))
    (run,) = fake.received(request_)
    assert all(is_gone(process) for process in run["processes"])


def test_cancelled_while_it_starts_the_command_is_killed_too(claude, fake, monkeypatch):
    """On a busy computer, it is at work with its helpers before Scout has it in hand."""
    fake.hangs("usage")
    start = asyncio.create_subprocess_exec

    async def slowly(*command: str, **options) -> asyncio.subprocess.Process:
        process = await start(*command, **options)
        while not fake.received("usage"):  # noqa: ASYNC110 (another process writes it)
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        return process

    async def scenario() -> None:
        running = asyncio.create_task(claude.usage())
        while not fake.received("usage"):  # noqa: ASYNC110 (another process writes it)
            await asyncio.sleep(0.01)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    monkeypatch.setattr(asyncio, "create_subprocess_exec", slowly)
    asyncio.run(asyncio.wait_for(scenario(), 25))
    (run,) = fake.received("usage")
    assert all(is_gone(process) for process in run["processes"])


@pytest.mark.parametrize("turns", range(5))
def test_a_loop_that_ends_while_the_command_starts_does_end(claude, fake, turns):
    """Before Python 3.15, asyncio would wait forever: Scout frozen, without a word."""
    warnings.simplefilter("ignore", ResourceWarning)  # for the pipe that asyncio leaves behind
    fake.hangs("usage")

    async def scenario() -> None:
        running = asyncio.create_task(claude.usage())
        for _ in range(turns):
            await asyncio.sleep(0)
        assert not running.done()  # and nobody waits for it

    ending = threading.Thread(target=lambda: asyncio.run(scenario()), daemon=True)
    ending.start()
    ending.join(20)
    gc.collect()  # that pipe, before another test is blamed for it
    assert not ending.is_alive()
    assert all(is_gone(process) for run in fake.received("usage") for process in run["processes"])


HELPER = """
import sys, time
from pathlib import Path
Path("started").touch()
sys.stdin.read()  # until the other one is killed
time.sleep(0.2)
"""
LEAVES_A_HELPER = f"""
import subprocess, sys, time
apart = {{"stdin": subprocess.PIPE, "start_new_session": True}}
helper = subprocess.Popen([sys.executable, "-c", {HELPER!r}], **apart)
time.sleep(60)
"""


def test_killed_its_output_is_read_to_the_end(tmp_path):
    """Even when a helper out of reach still holds it: else a connection would stay half open."""

    async def scenario() -> bool:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", LEAVES_A_HELPER, stdout=subprocess.PIPE, cwd=tmp_path
        )
        running = asyncio.create_task(runtime._finish(process))
        await asyncio.sleep(0)  # cancelled before it begins, it would do nothing at all
        while not (tmp_path / "started").exists():  # noqa: ASYNC110 (another process writes it)
            await asyncio.sleep(0.01)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
        return process.stdout.at_eof()

    assert asyncio.run(asyncio.wait_for(scenario(), 25))


@pytest.mark.parametrize(
    ("request_", "expected"),
    [("status", BrainReplyError), ("usage", GaugeUnreadableError), ("ask", BrainReplyError)],
)
def test_nothing_waits_forever(claude, fake, monkeypatch, caplog, request_, expected):
    monkeypatch.setattr(runtime, "_QUICK", 0.1)
    fake.hangs(request_)
    calls = {**CALLS, "ask": lambda claude: ask(claude, seconds=0.1)}
    with pytest.raises(expected, match="pas répondu à temps"):
        calls[request_](claude)
    assert "stopped after 0.1 seconds" in caplog.text


# --- Where the command is ---------------------------------------------------------


def program(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    path.chmod(0o755)
    return str(path)


def folders(*paths: Path) -> str:
    return os.pathsep.join(map(str, paths))


def test_the_path_comes_before_the_usual_places(tmp_path):
    usual = program(tmp_path / "home" / ".local" / "bin" / "claude")
    environ = {"HOME": str(tmp_path / "home"), "PATH": folders(tmp_path / "a", tmp_path / "b")}
    assert locate(environ, "darwin") == usual
    on_path = program(tmp_path / "b" / "claude")
    assert locate(environ, "linux") == on_path


def test_where_it_was_seen_comes_after_the_path(tmp_path):
    """An older one may lie in a usual place: the one of the user's terminal is the right one."""
    usual = program(tmp_path / "home" / ".local" / "bin" / "claude")
    seen = tmp_path / "nvm" / "v24" / "bin" / "claude"
    environ = {"HOME": str(tmp_path / "home"), "PATH": folders(tmp_path / "bin")}
    assert locate(environ, "darwin", seen) == usual  # gone since: another version of Node
    program(seen)
    assert locate(environ, "darwin", seen) == str(seen)
    on_path = program(tmp_path / "bin" / "claude")
    assert locate(environ, "linux", seen) == on_path


def test_on_windows_a_known_place_is_the_last_one(tmp_path):
    seen = Path(program(tmp_path / "far" / "claude.exe"))
    environ = {"USERPROFILE": str(tmp_path / "home"), "PATH": folders(tmp_path / "npm")}
    assert locate(environ, "win32", seen) == str(seen)
    behind = program(tmp_path / "npm" / NPM)
    assert locate(environ, "win32", seen) == behind


@pytest.fixture
def terminal(fake, tmp_path, monkeypatch) -> Path:
    """The folder where only a terminal finds ``claude``. No other one on this computer."""
    folder = tmp_path / "nvm é" / "bin"
    monkeypatch.delenv("SCOUT_CLAUDE_PATH")
    monkeypatch.setattr(runtime, "_SYSTEM_FOLDERS", ())
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", folders(folder))
    script = Path(program(folder / "claude"))
    script.write_text(f'#!/bin/sh\nexec "{COMMAND[0]}" "{COMMAND[1]}" "$@"\n', encoding="utf-8")
    return folder


A_SCRIPT = pytest.mark.skipif(sys.platform == "win32", reason="a script needs another form there")


@A_SCRIPT
def test_a_scout_started_with_the_computer_finds_what_the_terminal_found(
    terminal, tmp_path, monkeypatch
):
    seen = tmp_path / "claude.txt"
    assert asyncio.run(Claude(tmp_path / "empty", seen=seen).account()).signed_in
    assert seen.read_text(encoding="utf-8") == str(terminal / "claude")
    monkeypatch.setenv("PATH", "/nowhere")
    assert asyncio.run(Claude(tmp_path / "empty", seen=seen).account()).signed_in
    with pytest.raises(ClaudeMissingError):  # nothing else led there
        asyncio.run(Claude(tmp_path / "empty").account())


@A_SCRIPT
@pytest.mark.parametrize("kept", [b"", b"claude", b"/no/such/claude", b"\xff\xfe", b"/a\0b"])
def test_a_note_that_leads_nowhere_changes_nothing(terminal, tmp_path, monkeypatch, kept):
    seen = tmp_path / "claude.txt"
    seen.write_bytes(kept)
    claude = Claude(tmp_path / "empty", seen=seen)
    monkeypatch.setenv("PATH", "/nowhere")
    with pytest.raises(ClaudeMissingError):
        asyncio.run(claude.account())
    assert seen.read_bytes() == kept
    monkeypatch.setenv("PATH", folders(terminal))
    assert asyncio.run(claude.account()).signed_in
    assert seen.read_text(encoding="utf-8") == str(terminal / "claude")


@A_SCRIPT
def test_a_note_that_cannot_be_kept_stops_nothing(terminal, tmp_path):
    """The data folder was moved while Scout runs: it must not come back either."""
    (tmp_path / "empty").mkdir()
    gone = tmp_path / "gone" / "claude.txt"
    assert asyncio.run(Claude(tmp_path / "empty", seen=gone).account()).signed_in
    assert not gone.parent.exists()


def test_the_choice_of_the_user_is_the_only_one_tried(tmp_path):
    environ = {"PATH": folders(tmp_path), "SCOUT_CLAUDE_PATH": str(tmp_path / "mine")}
    program(tmp_path / "claude")
    with pytest.raises(ClaudeMissingError, match=r"SCOUT_CLAUDE_PATH.*install\.sh"):
        locate(environ, "darwin")
    mine = program(tmp_path / "mine")
    assert locate(environ, "darwin") == mine


def test_what_cannot_be_run_is_not_the_command(tmp_path, monkeypatch):
    (tmp_path / "a" / "claude").mkdir(parents=True)
    program(tmp_path / "here" / "claude")
    monkeypatch.chdir(tmp_path / "here")  # nor whatever lies in the current folder
    good = program(tmp_path / "z" / "claude")
    places = [str(tmp_path / "a"), "", ".", str(tmp_path / "z")]
    if sys.platform != "win32":
        Path(program(tmp_path / "b" / "claude")).chmod(0o644)
        places.insert(0, str(tmp_path / "b"))
    assert locate({"PATH": os.pathsep.join(places)}, "linux") == good


NPM = Path("node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")


def test_on_windows_the_script_of_npm_is_never_run(tmp_path):
    npm = tmp_path / "npm"
    script = program(npm / "claude.cmd")
    environ = {"USERPROFILE": str(tmp_path / "home"), "PATH": folders(npm, tmp_path / "bin")}
    with pytest.raises(ClaudeMissingError, match=r"PowerShell.*install\.ps1"):
        locate(environ, "win32")
    behind = program(npm / NPM)
    assert locate(environ, "win32") == behind
    assert locate({"SCOUT_CLAUDE_PATH": script}, "win32") == behind
    usual = program(tmp_path / "home" / ".local" / "bin" / "claude.exe")
    assert locate(environ, "win32") == usual
    on_path = program(tmp_path / "bin" / "claude.exe")
    assert locate(environ, "win32") == on_path
