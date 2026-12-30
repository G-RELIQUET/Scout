"""The official ``claude`` command, called in isolation.

Scout never reads, copies or stores Claude credentials: the command finds them
by itself. Behaviour checked on 23 December 2026 with version 2.1.332.
"""

import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scout.core.codec import to_plain
from scout.core.errors import (
    TRIES_AGAIN,
    BrainError,
    BrainReplyError,
    ClaudeMissingError,
    ClaudeSignedOutError,
    GaugeUnreadableError,
)

log = logging.getLogger(__name__)

ISOLATION = (
    "--safe-mode",
    "--setting-sources",
    "",
    "--tools",
    "",
    "--strict-mcp-config",
    "--no-session-persistence",
)
"""No tool, no MCP server, no setting or CLAUDE.md of the user, no session kept."""

SIGNED_OUT = (
    "Claude Code n'est relié à aucun compte, ou sa connexion a expiré."
    " Pour vous connecter, lancez la commande « scout login »."
)
_TOO_SLOW = f"Claude Code n'a pas répondu à temps. {TRIES_AGAIN}"

_SIGN_IN_AGAIN = re.compile(
    r"Not logged in|Failed to authenticate|Please run /login|.* · Please run /login$"
)
"""How a refused question starts, or ends, when the account must be connected again.
From https://code.claude.com/docs/en/errors; a « /login » elsewhere means nothing."""

_QUICK = 30.0  # seconds, for what doesn't ask Claude anything

_KEPT_VARIABLES = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH")
_SET_VARIABLES = {
    "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",  # see ``_as_plain_text``
    # Or it reads every question a second time, to give a title to a session nobody keeps.
    "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
    "MAX_STRUCTURED_OUTPUT_RETRIES": "3",  # answers in all, until one has the imposed format
}

_AT_SIGN = re.compile("[@\ufe6b\uff20]")  # the usual one and its two look-alikes

_APART: dict[str, Any] = (
    {"creationflags": subprocess.CREATE_NO_WINDOW}
    if sys.platform == "win32"
    else {"start_new_session": True}
)
"""No console window on Windows. Elsewhere, a group of its own: Ctrl-C is for Scout
alone, and whatever the command started can be killed with it."""

_SYSTEM_FOLDERS = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
_NPM_PROGRAM = Path("node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")
"""What npm's ``claude.cmd`` starts, from its own folder."""


@dataclass(frozen=True, slots=True)
class Account:
    signed_in: bool
    plan: str | None = None  # "pro", "max"; None when it isn't a Claude subscription


@dataclass(frozen=True, slots=True)
class Reply:
    data: Any  # the answer, in the imposed format
    model: str  # the exact model that answered
    input_tokens: int | None  # cached ones included; None when the answer doesn't say
    output_tokens: int | None
    duration_ms: int


class WastedCallError(BrainReplyError):
    """Claude was asked, for nothing. ``reply`` has no data, only what to record."""

    def __init__(self, message: str, reply: Reply) -> None:
        super().__init__(message)
        self.reply = reply


def locate(
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    seen: Path | None = None,
) -> str:
    """Path of the ``claude`` command, found without running it.

    ``SCOUT_CLAUDE_PATH`` alone when it is set, even if it leads nowhere. Else the
    ``PATH``, then where it was last ``seen``, then the usual places, because a program
    started with the computer gets a short ``PATH``. On Windows, a real ``claude.exe``
    comes before npm's ``claude.cmd``, whose arguments would go through another command
    interpreter.

    ``ClaudeMissingError`` says how to install Claude Code.
    """
    environ = os.environ if environ is None else environ
    platform = platform or sys.platform
    chosen = environ.get("SCOUT_CLAUDE_PATH", "").strip()
    if chosen:
        path = Path(chosen)
        places = [path.parent / _NPM_PROGRAM if path.suffix.lower() == ".cmd" else path]
        problem = "Le réglage SCOUT_CLAUDE_PATH ne mène pas à Claude Code : corrigez-le."
    else:
        places = _usual_places(environ, platform, seen)
        problem = "Claude Code est introuvable sur cet ordinateur."
    for place in places:
        if os.access(place, os.X_OK) and place.is_file():
            return str(place.absolute())
    raise _missing(problem, platform)


def _usual_places(environ: Mapping[str, str], platform: str, seen: Path | None) -> list[Path]:
    windows = platform == "win32"
    on_path = [Path(folder) for folder in environ.get("PATH", "").split(os.pathsep)]
    on_path = [folder for folder in on_path if folder.is_absolute()]
    home = environ.get("USERPROFILE" if windows else "HOME")
    usual = [Path(home, ".local", "bin")] if home else []
    known = [seen] if seen else []
    if windows:
        names = (Path("claude.exe"), _NPM_PROGRAM)
        return [folder / name for name in names for folder in (*on_path, *usual)] + known
    # The one of the user's terminal: an older one may lie in a usual place.
    return [
        *(folder / "claude" for folder in on_path),
        *known,
        *(folder / "claude" for folder in (*usual, *_SYSTEM_FOLDERS)),
    ]


class _Whereabouts:
    """Where the command was last found, in a small file.

    Tools such as nvm put it in a folder that only a terminal knows: started with the computer,
    Scout would not find it any more. What the file says is only a place to look at. One that
    cannot be read, or written, changes nothing else.
    """

    def __init__(self, file: Path | None) -> None:
        self._file = file

    def locate(self) -> str:
        seen = self._read()
        found = locate(seen=seen)
        if self._file and found != str(seen):
            with contextlib.suppress(OSError, ValueError):
                self._file.write_text(found, encoding="utf-8")
        return found

    def _read(self) -> Path | None:
        if self._file:
            with contextlib.suppress(OSError, ValueError):
                seen = self._file.read_text(encoding="utf-8")
                if "\0" not in seen and Path(seen).is_absolute():
                    return Path(seen)
        return None


def _missing(problem: str, platform: str) -> ClaudeMissingError:
    terminal, line = (
        ("PowerShell", "irm https://claude.ai/install.ps1 | iex")
        if platform == "win32"
        else ("un terminal", "curl -fsSL https://claude.ai/install.sh | bash")
    )
    return ClaudeMissingError(
        f"{problem} Pour installer Claude Code, ouvrez {terminal} et collez cette ligne : {line}"
    )


class Claude:
    """Runs the command. Knows nothing of listings, limits or the database.

    Every run: the environment is cleaned, so that an API key or another provider
    is never billed instead of the subscription; the current folder is an empty
    one; the process is killed when its time is up or when the caller is cancelled.
    Command output is never logged.

    Every method raises ``ClaudeMissingError`` when the command isn't there.
    """

    def __init__(
        self, folder: Path, command: Sequence[str] | None = None, seen: Path | None = None
    ) -> None:
        """``folder`` is empty. Created when missing, but never its parent: a data folder
        moved while Scout runs must not come back.

        ``command`` starts the program: a path, or an interpreter and a script.
        Without it, ``locate`` is asked at every run: Claude Code installed while
        Scout runs is noticed without a restart. ``seen`` is the file that keeps where it was.
        """
        self._folder = folder
        self._command = None if command is None else tuple(command)
        self._whereabouts = _Whereabouts(seen)

    async def account(self) -> Account:
        """``claude auth status``: JSON, exit code 1 when nobody is signed in.

        It also holds an e-mail address and names: they are dropped on the spot.
        """
        late = BrainReplyError(_TOO_SLOW)
        code, output = await self._run("auth", "status", seconds=_QUICK, late=late)
        answer = _read_object(output)
        signed_in, plan = answer.get("loggedIn"), answer.get("subscriptionType")
        if not isinstance(signed_in, bool):
            log.warning("claude auth status: exit code %s, no usable answer", code)
            raise BrainReplyError(
                "Claude Code ne dit pas si un compte est connecté."
                " Mettez-le à jour avec la commande « claude update »."
            )
        return Account(signed_in, plan if plan and isinstance(plan, str) else None)

    async def usage(self) -> Mapping[str, Any]:
        """The report behind ``claude -p "/usage"``, for ``parse_usage``. No token.

        Never the text of the answer: when the server can't be asked, it goes on
        giving the last figures without a word, while the report says ``null``. It
        also holds names of the user's folders, dropped here. Only ``stream-json``
        carries the report, since version 2.1.273. ``--disable-slash-commands``
        would make the command unavailable.

        ``GaugeUnreadableError`` without a report: nobody is signed in, the account
        has no subscription, Claude Code is too old, or 30 seconds have passed.
        """
        code, output = await self._run(
            "-p",
            "/usage",
            "--output-format",
            "stream-json",
            "--verbose",
            *ISOLATION,
            seconds=_QUICK,
            late=GaugeUnreadableError(_TOO_SLOW),
        )
        for line in output.splitlines():
            report = _read_object(line).get("usage_report")
            if code == 0 and isinstance(report, dict):
                return report
        log.warning("claude -p /usage: exit code %s, no usable answer", code)
        raise GaugeUnreadableError(
            "Claude Code ne donne pas votre consommation à Scout."
            " Mettez-le à jour avec la commande « claude update »."
            " Si ce message reste, mettez aussi Scout à jour."
        )

    async def ask(
        self,
        prompt: str,
        *,
        system: str,
        schema: Mapping[str, Any],
        model: str,
        effort: str = "low",
        seconds: float = 120.0,
    ) -> Reply:
        """One question, one answer in the imposed format (``structured_output``).

        ``prompt`` goes through standard input: it is long and untrusted, and a
        command line is short and visible to other programs. ``_as_plain_text``
        makes it harmless: where the text says « @ », a quote of it says « (at) ».
        ``system`` and ``schema`` do go on that line: Scout's own words, never those of
        a listing nor of the user, and under 32 767 characters together, for Windows.

        ``effort`` is how much Claude thinks before it answers, from "low" to "max".

        ``ClaudeSignedOutError`` when the account must be connected again,
        ``BrainReplyError`` for any other failure, a timeout or an answer without
        the imposed format.
        """
        nothing = Reply(None, model, None, None, round(seconds * 1000))
        code, output = await self._run(
            "-p",
            "--output-format",
            "json",
            "--model",
            model,
            "--effort",
            effort,
            "--system-prompt",
            system,
            "--json-schema",
            json.dumps(to_plain(schema)),
            "--disable-slash-commands",
            *ISOLATION,
            seconds=seconds,
            late=WastedCallError(_TOO_SLOW, nothing),
            text=_as_plain_text(prompt),
        )
        answer = _read_object(output)
        reply = _read_reply(answer, model)
        failed = code != 0 or answer.get("is_error")
        if reply.data is not None and not failed:
            return reply
        if failed and _SIGN_IN_AGAIN.match(str(answer.get("result"))):
            raise ClaudeSignedOutError(SIGNED_OUT)
        status = _count(answer, "api_error_status")
        log.warning("claude -p: exit code %s, server status %s, no usable answer", code, status)
        problem = f"Claude n'a pas donné de réponse utilisable. {TRIES_AGAIN}"
        if answer:
            raise WastedCallError(problem, reply)
        raise BrainReplyError(problem)  # the command itself refused: Claude was never asked

    async def sign_in(self) -> Account:
        """Run the official ``claude auth login`` in the user's terminal, then check."""
        await _finish(await self._start("auth", "login"))
        return await self.account()

    async def _run(
        self, *arguments: str, seconds: float, late: BrainError, text: str | None = None
    ) -> tuple[int | None, bytes]:
        """The exit code and the raw output. ``late`` is raised when the time is up."""
        process = await self._start(
            *arguments,
            stdin=subprocess.DEVNULL if text is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **_APART,
        )
        # "replace": half an emoji, cut by a careless site, must not stop the reading.
        given = None if text is None else text.encode("utf-8", "replace")
        try:
            output = await _finish(process, given, seconds)
        except TimeoutError:
            log.warning("claude %s: stopped after %s seconds", arguments[0], seconds)
            raise late from None
        return process.returncode, output

    async def _start(self, *arguments: str, **options: Any) -> asyncio.subprocess.Process:
        command = (self._whereabouts.locate(),) if self._command is None else self._command
        self._folder.mkdir(exist_ok=True)
        starting = asyncio.ensure_future(
            asyncio.create_subprocess_exec(
                *command, *arguments, cwd=self._folder, env=_clean_environment(), **options
            )
        )
        try:
            return await asyncio.shield(starting)
        except asyncio.CancelledError:
            # It may be at work already: asyncio would kill it, and forget its helpers.
            if process := await _once_started(starting):
                await _stop(process)
            raise
        except OSError as error:
            log.warning("claude did not start: %s", error)
            problem = "Claude Code ne démarre pas sur cet ordinateur."
            raise _missing(problem, sys.platform) from error


async def _once_started(
    starting: asyncio.Task[asyncio.subprocess.Process],
) -> asyncio.subprocess.Process | None:
    """What was being started when its caller gave up. None when nothing came of it.

    A loop that ends cancels the start as well. Before Python 3.15, asyncio may then wait
    forever for the end of a program it had not finished connecting to: only a second
    cancellation sets it free.
    """
    while not starting.done():
        with contextlib.suppress(asyncio.CancelledError):  # its caller is leaving already
            await asyncio.wait({starting}, timeout=2)
        if starting.cancelling():
            starting.cancel()
    return None if starting.cancelled() or starting.exception() else starting.result()


async def _finish(
    process: asyncio.subprocess.Process, given: bytes | None = None, seconds: float | None = None
) -> bytes:
    """Its output, once it ends by itself. ``TimeoutError`` when its time is up.

    Interrupted for any reason, it is killed: nothing goes on behind Scout's back.
    """
    try:
        async with asyncio.timeout(seconds):
            output, _ = await process.communicate(given)
            return output
    except BaseException:
        await _stop(process)
        raise


async def _stop(process: asyncio.subprocess.Process) -> None:
    """Killed with its helpers, and what it left in its pipe read, for nothing to stay open."""
    gone = contextlib.suppress(ProcessLookupError, PermissionError)
    with gone:
        process.kill()
    if sys.platform != "win32":
        with gone:  # its helpers, when it has a group of its own
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(5):  # a helper out of reach may keep the pipe open
            # Not wait(): recent Pythons come back from it before the pipe is closed.
            await process.communicate()


def _as_plain_text(prompt: str) -> str:
    """Whatever the options, Claude Code acts on two things in a question.

    A « / » at the very start is taken for a command, and « @path » attaches that
    file of the computer, even without any tool. Seen with version 2.1.332. The
    environment turns the second one off too: each is there in case the other fails.
    """
    return "Texte :\n" + _AT_SIGN.sub("(at)", prompt)


def _clean_environment() -> dict[str, str]:
    """What the command needs, without what would replace the subscription.

    Nor what the user set for their own work with Claude, which would weigh on every
    question of Scout.
    """
    kept = {
        name: value
        for name, value in os.environ.items()
        if name in _KEPT_VARIABLES
        or not (
            name in ("CLAUDECODE", "MAX_THINKING_TOKENS")
            or name.startswith(("ANTHROPIC_", "CLAUDE_CODE_"))
        )
    }
    return kept | _SET_VARIABLES


def _read_object(output: bytes) -> dict[str, Any]:
    """The error is dropped here: it would carry the raw output along."""
    try:
        answer = json.loads(output)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _read_reply(answer: Mapping[str, Any], asked: str) -> Reply:
    models = _part(answer, "modelUsage")
    return Reply(
        data=answer.get("structured_output"),
        # Several models when the command used another one for itself.
        model=min(models, key=lambda name: asked not in name, default=asked),
        input_tokens=_spent(
            answer,
            ("inputTokens", "cacheCreationInputTokens", "cacheReadInputTokens"),
            ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"),
        ),
        output_tokens=_spent(answer, ("outputTokens",), ("output_tokens",)),
        duration_ms=_count(answer, "duration_ms") or 0,
    )


def _spent(answer: Mapping[str, Any], by_model: Sequence[str], usage: Sequence[str]) -> int | None:
    """Tokens, whatever model they went to: the subscription pays for all of them.

    « usage » leaves out what the command asked for itself. It serves when it is all there is.
    """
    models = _part(answer, "modelUsage")
    counts = [_count(_part(models, name), *by_model) for name in models]
    known = [count for count in counts if count is not None]
    return sum(known) if known else _count(_part(answer, "usage"), *usage)


def _part(answer: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    part = answer.get(name)
    return part if isinstance(part, dict) else {}


def _count(part: Mapping[str, Any], *names: str) -> int | None:
    counts = [value for name in names if isinstance(value := part.get(name), int)]
    return sum(counts) if counts else None
