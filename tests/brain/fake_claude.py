"""A stand-in for the ``claude`` command, with the outputs of version 2.1.332.

``Claude(folder, COMMAND)`` starts it. Unless told otherwise, someone is signed in
with a Max plan and has used 10 %. ``FakeClaude`` is the side of the test: it sets
the answers and tells what was received. The two talk through files, because the
stand-in is another process.
"""

import json
import os
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

COMMAND = (sys.executable, __file__)
PRIVATE = "dossier-tres-prive"  # everything that must stay in the raw output holds this word


def result(text: str, *, is_error: bool = False, **more: Any) -> str:
    """What ``claude -p --output-format json`` prints."""
    answer = {"type": "result", "subtype": "success", "is_error": is_error, "num_turns": 0}
    return json.dumps({**answer, "result": text, **more}, ensure_ascii=False)


SESSION_RESET = datetime(2026, 12, 23, 13, 20, tzinfo=UTC)
WEEK_RESET = datetime(2026, 12, 25, 22, 0, tzinfo=UTC)


def usage_report(
    session: float = 10,
    week: float = 6,
    *,
    session_reset: datetime | None = SESSION_RESET,
    week_reset: datetime | None = WEEK_RESET,
    **models: float,
) -> dict[str, Any]:
    """The structured part of the answer to ``/usage``."""

    def row(kind: str, percent: float, resets_at: datetime | None, model: str = "") -> dict:
        return {
            "kind": kind,
            "group": kind.partition("_")[0],
            "percent": percent,
            "resets_at": resets_at and resets_at.isoformat(),
            "scope": {"model": {"display_name": model.title()}, "surface": None} if model else None,
            "severity": "normal",
            "is_active": kind == "session",
        }

    weeks = [row("weekly_scoped", percent, week_reset, name) for name, percent in models.items()]
    limits = [row("session", session, session_reset), row("weekly_all", week, week_reset), *weeks]
    return {
        "session": {"total_cost_usd": 0, "model_usage": {}},
        "rate_limits": {"limits": limits, "extra_usage": {"is_enabled": False}},
    }


OFFLINE = {"rate_limits": {"limits": None, "extra_usage": {"is_enabled": False}}}
"""The same, a minute after the last reading, when the server can't be asked."""


def usage_output(report: Mapping[str, Any] | None) -> str:
    """What ``claude -p "/usage" --output-format stream-json --verbose`` prints.

    No ``report``, and no error either, when nobody is signed in or without a
    subscription. Offline, the text still gives old figures, as if they were new.
    """
    text = f"Current session: 1% used\n62% ~/Projets/{PRIVATE}/CLAUDE.md · 49k tokens per request"
    message = {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}
    if report is not None:
        message["usage_report"] = report
    events = [{"type": "system", "subtype": "init", "cwd": f"/tmp/{PRIVATE}"}, message]
    lines = [json.dumps(event, ensure_ascii=False) for event in events]
    return "\n".join([*lines, result(text), ""])


TOKENS = {
    "input_tokens": 2,
    "cache_creation_input_tokens": 1475,
    "cache_read_input_tokens": 0,
    "output_tokens": 75,
}
"""What the question cost."""
SPENT = {
    "inputTokens": TOKENS["input_tokens"],
    "outputTokens": TOKENS["output_tokens"],
    "cacheReadInputTokens": TOKENS["cache_read_input_tokens"],
    "cacheCreationInputTokens": TOKENS["cache_creation_input_tokens"],
    "costUSD": 0.0003,
}
"""The same, as the command counts it for each model it used."""

ACCOUNT = {
    "loggedIn": True,
    "authMethod": "claude.ai",
    "apiProvider": "firstParty",
    "email": f"{PRIVATE}@mail.example",
    "orgName": f"Organisation de {PRIVATE}",
    "subscriptionType": "max",
}

SIGNED_IN = {
    "status": (json.dumps(ACCOUNT), 0),
    "usage": (usage_output(usage_report()), 0),
    "ask": (
        result(
            '{"garden": true}',
            duration_ms=1027,
            structured_output={"garden": True},
            usage=TOKENS,
            modelUsage={"claude-haiku-5-5": SPENT},
        ),
        0,
    ),
    "login": ("Opening browser to sign in…\n", 0),
}
SIGNED_OUT = {
    "status": ('{"loggedIn": false, "authMethod": "none", "apiProvider": "firstParty"}', 1),
    "usage": (usage_output(None), 0),
    "ask": (result("Not logged in · Please run /login", is_error=True), 1),
}


class FakeClaude:
    """Its ``folder`` goes into the ``FAKE_CLAUDE`` variable, before the command starts."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()

    def prints(self, request: str, output: str, code: int = 0) -> None:
        """``request`` is « status », « usage », « ask » or « login »."""
        self._set(request, output=output, code=code)

    def hangs(self, request: str) -> None:
        """No answer for a minute, and a helper started aside (not on Windows)."""
        self._set(request, output="", code=0, hangs=True)

    def signs_out(self) -> None:
        """Until « login »."""
        for request, (output, code) in SIGNED_OUT.items():
            self.prints(request, output, code)

    def received(self, request: str) -> list[dict[str, Any]]:
        """One entry each time the command was started for this, oldest first."""
        journal = self.folder / "journal"
        lines = journal.read_text(encoding="utf-8").splitlines() if journal.exists() else []
        return [run for run in map(json.loads, lines) if run["request"] == request]

    def _set(self, request: str, **answer: Any) -> None:
        (self.folder / request).write_text(json.dumps(answer), encoding="utf-8")


def main(arguments: list[str]) -> int:
    if arguments[0] == "auth":
        request = arguments[1]
    else:
        request = "usage" if "/usage" in arguments else "ask"
    output, code = SIGNED_IN[request]
    answer = {"output": output, "code": code}
    text = "" if request == "login" else sys.stdin.buffer.read().decode("utf-8")
    if "FAKE_CLAUDE" in os.environ:
        folder = Path(os.environ["FAKE_CLAUDE"])
        if (folder / request).exists():
            answer = json.loads((folder / request).read_text(encoding="utf-8"))
        if request == "ask" and text.lstrip().startswith("/"):  # taken for a command
            answer["output"] = result(f"{text.split()[0]} isn't available in this environment.")
        run = {
            "request": request,
            "arguments": arguments,
            "text": text,
            "folder": str(Path.cwd()),
            "files": [file.name for file in Path.cwd().iterdir()],
            "variables": [n for n in sorted(os.environ) if n.startswith(("ANTHROPIC", "CLAUDE"))],
            "attaches_files": os.environ.get("CLAUDE_CODE_DISABLE_ATTACHMENTS") != "1",
            "gives_a_title": os.environ.get("CLAUDE_CODE_DISABLE_TERMINAL_TITLE") != "1",
            "thinking": os.environ.get("MAX_THINKING_TOKENS"),
            "answers_at_most": os.environ.get("MAX_STRUCTURED_OUTPUT_RETRIES"),
            "processes": [os.getpid(), *(_start_helper(request) if answer.get("hangs") else [])],
        }
        with (folder / "journal").open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(run) + "\n")
        if request == "login":
            for name in SIGNED_OUT:
                (folder / name).unlink(missing_ok=True)
    if answer.get("hangs"):
        time.sleep(60)
    sys.stdout.buffer.write(answer["output"].encode("utf-8"))
    if request != "login":
        print(f"warning: {PRIVATE}", file=sys.stderr)
    return answer["code"]


def _start_helper(request: str) -> list[int]:
    if sys.platform == "win32" or request == "login":  # only the command itself is stopped then
        return []
    import subprocess  # slow to load, and rarely needed

    return [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]).pid]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
