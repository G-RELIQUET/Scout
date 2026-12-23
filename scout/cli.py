"""The ``scout`` command."""

from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code.

    ``scout run``
        Hold the lock and work until Ctrl-C or a stop signal, which are normal
        ends. ``--verbose`` logs more.
    ``scout status``
        Whether the loop is alive, paused or stopped, and until when; the real
        gauge, read on the spot, with its reset times; the last passes; what the
        user has to fix. Works while the loop runs, and before its first run.
        ``--json`` prints the same for programs::

            {"version", "home", "loop": {"alive", "snapshot"}, "claude": {"found",
             "signed_in", "plan"}, "gauge", "permission", "limits", "last_runs",
             "problems"}

    ``scout login``
        Open the official Claude sign-in, then say whether it worked.
    ``scout --version``

    Text is French, « vous », without jargon. Exit codes: 0 done, 1 an expected
    problem (the message of the ``ScoutError`` on stderr, never a traceback),
    2 a command that does not exist. Output stays readable on a Windows console
    that does not speak UTF-8.
    """
    raise NotImplementedError
