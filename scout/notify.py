"""A short notice on the screen, with what each system already has. Nothing leaves the computer.

It may show on a locked screen, in front of anybody: the words never name a place, a price or a
home. They are given apart from the command, which never reads them as its own.
"""

import base64
import logging
import os
import shutil
import subprocess
import sys

from scout.core.errors import NoticeError

log = logging.getLogger(__name__)

PATIENCE = 15  # seconds. Windows takes a few to start what shows it, and Scout may be stopping

HELP = {
    "darwin": (
        "Rien ne s'est affiché ? Dans les réglages de votre Mac, page « Notifications »,"
        " autorisez « Éditeur de script » : c'est lui qui les montre pour Scout. Un clic dessus"
        " ouvre ce programme, pas Scout."
    ),
    "win32": (
        "Rien ne s'est affiché ? Dans les paramètres de Windows, page « Notifications »,"
        " autorisez « Windows PowerShell » : c'est lui qui les montre pour Scout."
    ),
}
"""Neither system says when it keeps a notice for itself."""

_MAC = 'on run argv\ndisplay notification (item 1 of argv) with title "Scout"\nend run'
_WINDOWS = """
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$notice = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02')
$lines = $notice.GetElementsByTagName('text')
$lines.Item(0).AppendChild($notice.CreateTextNode('Scout')) | Out-Null
$lines.Item(1).AppendChild($notice.CreateTextNode($env:SCOUT_NOTICE)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
$toast = New-Object Windows.UI.Notifications.ToastNotification $notice
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show($toast)
"""  # noqa: E501, one instruction


def show(words: str) -> None:
    """Waits until the system has it. ``NoticeError`` when it can't be asked, or refuses."""
    command = _command(words)
    try:
        subprocess.run(  # noqa: S603 - a program of the system, and our own words
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=os.environ | {"SCOUT_NOTICE": words},
            timeout=PATIENCE,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.SubprocessError) as error:
        code, said = getattr(error, "returncode", ""), getattr(error, "stderr", None) or b""
        why = said[:500].decode(errors="replace")
        log.warning("This computer shows no notice: %s %s %s", type(error).__name__, code, why)
        raise NoticeError(
            "Cet ordinateur n'a pas laissé Scout afficher de notification. Vérifiez dans ses"
            " réglages qu'elles sont permises."
        ) from error


def _command(words: str, platform: str = sys.platform) -> list[str]:
    if platform == "darwin":
        return ["/usr/bin/osascript", "-e", _MAC, words]
    if platform == "win32":
        folder = os.environ.get("SYSTEMROOT", r"C:\Windows")
        program = rf"{folder}\System32\WindowsPowerShell\v1.0\powershell.exe"
        script = base64.b64encode(_WINDOWS.encode("utf-16-le")).decode()  # no quote to protect
        return [program, "-NoProfile", "-NonInteractive", "-EncodedCommand", script]
    program = shutil.which("notify-send")
    if program is None:
        raise NoticeError(
            "Il manque à cet ordinateur le programme « notify-send », qui affiche les"
            " notifications. Sur la plupart des systèmes, il vient avec « libnotify »."
        )
    return [program, "--app-name=Scout", "--", "Scout", words]
