"""The official ``claude`` command, called in isolation.

Scout never reads, copies or stores Claude credentials: the command finds them
by itself. Behaviour checked on 23 December 2026 with version 2.1.332.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


@dataclass(frozen=True, slots=True)
class Account:
    signed_in: bool
    plan: str | None = None  # "pro", "max"; None when it isn't a Claude subscription


@dataclass(frozen=True, slots=True)
class Reply:
    data: Any  # the answer, in the imposed format
    model: str  # the exact model that answered
    input_tokens: int  # cached ones included
    output_tokens: int
    duration_ms: int


def locate(environ: Mapping[str, str] | None = None, platform: str | None = None) -> str:
    """Path of the ``claude`` command, found without running it.

    ``SCOUT_CLAUDE_PATH`` alone when it is set, even if it leads nowhere. Else the
    ``PATH``, then the usual places, because a program started with the computer
    gets a short ``PATH``. On Windows, a real ``claude.exe`` comes before npm's
    ``claude.cmd``, whose arguments would go through another command interpreter.

    ``ClaudeMissingError`` says how to install Claude Code.
    """
    raise NotImplementedError


class Claude:
    """Runs the command. Knows nothing of listings, limits or the database.

    Every run: the environment is cleaned, so that an API key or another provider
    is never billed instead of the subscription; the current folder is an empty
    one; the process is killed when its time is up or when the caller is cancelled.
    Command output is never logged.

    Every method raises ``ClaudeMissingError`` when the command isn't there.
    """

    def __init__(self, folder: Path, command: Sequence[str] | None = None) -> None:
        """``folder`` is empty, and created when missing.

        ``command`` starts the program: a path, or an interpreter and a script.
        Without it, ``locate`` is asked at every run: Claude Code installed while
        Scout runs is noticed without a restart.
        """
        self._folder = folder
        self._command = None if command is None else tuple(command)

    async def account(self) -> Account:
        """``claude auth status``: JSON, exit code 1 when nobody is signed in.

        It also holds an e-mail address and names: they are dropped on the spot.
        """
        raise NotImplementedError

    async def usage(self) -> str:
        """The text of ``claude -p "/usage"``. Costs no token.

        It holds names of the user's folders: ``scout.brain.gauge`` keeps the
        figures, nothing else may store or show it. ``--disable-slash-commands``
        would make the command unavailable. ``GaugeUnreadableError`` when the
        command fails or takes more than 30 seconds.
        """
        raise NotImplementedError

    async def ask(
        self,
        prompt: str,
        *,
        system: str,
        schema: Mapping[str, Any],
        model: str,
        seconds: float = 120.0,
    ) -> Reply:
        """One question, one answer in the imposed format (``structured_output``).

        ``prompt`` goes through standard input: it is long and untrusted, and a
        command line is short and visible to other programs. Slash commands are
        disabled, so a listing that starts with « / » is only text.

        ``ClaudeSignedOutError`` for « Not logged in », ``BrainReplyError`` for any
        other failure, a timeout or an answer without the imposed format.
        """
        raise NotImplementedError

    async def sign_in(self) -> Account:
        """Run the official ``claude auth login`` in the user's terminal, then check."""
        raise NotImplementedError
