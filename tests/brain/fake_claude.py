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
from pathlib import Path
from typing import Any

COMMAND = (sys.executable, __file__)
PRIVATE = "dossier-tres-prive"  # everything that must stay in the raw output holds this word


def result(text: str, *, is_error: bool = False, **more: Any) -> str:
    """What ``claude -p --output-format json`` prints."""
    answer = {"type": "result", "subtype": "success", "is_error": is_error, "num_turns": 0}
    return json.dumps({**answer, "result": text, **more}, ensure_ascii=False)


def usage_text(session: int = 10, week: int = 6, **models: int) -> str:
    return "\n".join(
        [
            "You are currently using your subscription to power your Claude Code usage",
            "",
            f"Current session: {session}% used · resets Dec 23 at 2:20pm (Europe/Paris)",
            f"Current week (all models): {week}% used · resets Dec 25 at 11pm (Europe/Paris)",
            *(
                f"Current week ({name.title()}): {percent}% used"
                " · resets Dec 25 at 11pm (Europe/Paris)"
                for name, percent in models.items()
            ),
            "",
            "What's contributing to your limits usage?",
            f"62% ~/Projets/{PRIVATE}/CLAUDE.md · 49k tokens per request",
        ]
    )


COST_TEXT = (
    "Estimated cost:        $0.0000\n"
    "Total duration (API):  0s\n"
    "Total duration (wall): 0s\n"
    "Total code changes:    0 lines added, 0 lines removed"
)
"""The same command when nobody is signed in: no gauge, and no error either."""

TOKENS = {
    "input_tokens": 2,
    "cache_creation_input_tokens": 1475,
    "cache_read_input_tokens": 0,
    "output_tokens": 75,
}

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
    "usage": (result(usage_text()), 0),
    "ask": (
        result(
            '{"garden": true}',
            duration_ms=1027,
            structured_output={"garden": True},
            usage=TOKENS,
            modelUsage={"claude-haiku-5-5": {"inputTokens": 2, "outputTokens": 75}},
        ),
        0,
    ),
    "login": ("Opening browser to sign in…\n", 0),
}
SIGNED_OUT = {
    "status": ('{"loggedIn": false, "authMethod": "none", "apiProvider": "firstParty"}', 1),
    "usage": (result(COST_TEXT), 0),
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
            "processes": [os.getpid(), *(_start_helper() if answer.get("hangs") else [])],
        }
        with (folder / "journal").open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(run) + "\n")
        if request == "login":
            for name in SIGNED_OUT:
                (folder / name).unlink(missing_ok=True)
    if answer.get("hangs"):
        time.sleep(60)
    sys.stdout.buffer.write(answer["output"].encode("utf-8"))
    return answer["code"]


def _start_helper() -> list[int]:
    if sys.platform == "win32":  # only the command itself is stopped there
        return []
    import subprocess  # slow to load, and rarely needed

    return [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]).pid]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
