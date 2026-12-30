"""A real browser without a window, for the tests that need the pages to run.

Chrome, Chromium or Edge, driven through two pipes: no library to install, and no port. It
can reach nothing but this computer. Where there is none, ``find`` says so and the tests
are skipped; so they are on Windows, where a program can't be handed the two pipes.
"""

import json
import os
import select
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

PROGRAMS = (
    "google-chrome",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
SWITCHES = (
    "--headless=new",
    "--remote-debugging-pipe",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-gpu",
    "--disable-sync",
    "--disable-component-update",
    "--disable-background-networking",
    # When the screen of a Mac goes off, its pages would count as hidden: nothing is drawn then.
    "--disable-backgrounding-occluded-windows",
    # The popup of an extension starts hidden. On a busy computer, a hidden page may never run.
    "--disable-renderer-backgrounding",
    # Its own store of secrets. That of the computer may put a question on the screen, and the
    # first page then waits for an answer which nobody gives.
    "--use-mock-keychain",
    "--password-store=basic",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
)
# The ground of every map. No test has the Internet: the browser complains of it on each page that
# shows a map, sooner or later.
GROUND = "data.geopf.fr"
KEYS = {
    "Enter": (13, "\r"),
    "Tab": (9, ""),
    "Escape": (27, ""),
    "Backspace": (8, ""),
    "ArrowLeft": (37, ""),
    "ArrowUp": (38, ""),
    "ArrowRight": (39, ""),
    "ArrowDown": (40, ""),
    " ": (32, " "),
}

# The browser reads its orders at 3 and answers at 4.
_LAUNCH = """
import fcntl, os, sys
given = [int(one) for one in sys.argv[1:3]]
safe = [fcntl.fcntl(one, fcntl.F_DUPFD, 10) for one in given]
for one, place in zip(safe, (3, 4)):
    os.dup2(one, place)
for one in {*given, *safe} - {3, 4}:
    os.close(one)
os.execv(sys.argv[3], sys.argv[3:])
"""

_NAME = """(() => {
  const e = document.activeElement;
  if (e === document.body) return "";
  return e.getAttribute("aria-label") ?? e.labels?.[0]?.innerText ?? e.innerText ?? "";
})()"""

# What a page that shows nothing is waiting for: the answers that it has, how long each one is,
# and when it came. The first one is the page itself.
_STATE = """JSON.stringify([document.URL, document.readyState,
  document.hidden ? "hidden" : "in sight", Math.round(performance.now()),
  ...["navigation", "resource"].flatMap((kind) => performance.getEntriesByType(kind)).map(
    ({ name, responseStatus, decodedBodySize, responseEnd }) =>
      `${name.split("/").slice(3).join("/")} ${responseStatus} ${decodedBodySize} ${
        Math.round(responseEnd)}`)])"""

# What the browser says of a question when the page changes under it.
_CUT = ("Inspected target navigated or closed", "Execution context was destroyed")


def find() -> str | None:
    if sys.platform == "win32":
        return None
    return next(filter(None, map(shutil.which, PROGRAMS)), None)


class PageChangedError(AssertionError):
    """The page has changed under the question, which has no answer."""


def plain(text: str) -> str:
    """As it is typed, not as it is printed: ordinary spaces and apostrophes."""
    return " ".join(text.replace("’", "'").split())


class Browser:
    """One page. ``said`` holds what its console complains of, and ``asked`` the questions of
    the browser itself, such as « Leave this page? ». The answer is always yes.
    ``switches`` come after ``SWITCHES``: of two of the same name, the browser follows the last.
    """

    def __init__(self, program: str, profile: Path, *switches: str) -> None:
        self.said: list[str] = []
        self.asked: list[str] = []
        self._last, self._session, self._heard = 0, None, b""
        self._arrived: set[str] = set()  # the pages that are there, or have been
        self._site = ""  # where the one that is there comes from
        orders, self._orders = os.pipe()
        self._answers, answers = os.pipe()
        self._process = subprocess.Popen(
            [
                *(sys.executable, "-c", _LAUNCH, str(orders), str(answers)),
                *(program, *SWITCHES, *switches, f"--user-data-dir={profile}", "about:blank"),
            ],
            pass_fds=(orders, answers),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        os.close(orders)
        os.close(answers)
        try:
            self._open()
        except BaseException:
            self.close()  # nothing is left behind by one that does not start
            raise

    def close(self) -> None:
        self._process.terminate()
        try:
            self._process.wait(20)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        os.close(self._orders)
        os.close(self._answers)

    def _open(self) -> str:
        """A new page, for the orders that follow. Returns its name."""
        # The first one may take its time on a busy computer.
        page = self.ask("Target.createTarget", 60, url="about:blank")["targetId"]
        attached = self.ask("Target.attachToTarget", targetId=page, flatten=True)
        self._session = attached["sessionId"]
        for domain in ("Page", "Runtime", "Log"):
            self.ask(f"{domain}.enable")
        return page

    # --- What a test does -----------------------------------------------------------

    @contextmanager
    def another_tab(self) -> Iterator[None]:
        """What follows happens in a second tab. The first one stays open, out of sight."""
        first, self._session = self._session, None
        page = self._open()
        try:
            yield
        finally:
            self._session = None
            self.ask("Target.closeTarget", targetId=page)
            self._session = first
            self.ask("Page.bringToFront")

    def size(self, width: int, height: int = 900) -> None:
        about = {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False}
        self.ask("Emulation.setDeviceMetricsOverride", **about)

    def go(self, address: str) -> None:
        """Opens a page of Scout, and waits for all that it shows. The first page of a browser may
        take half a minute on a slow and busy computer."""
        self._change(address)
        self.wait("document.readyState === 'complete' && document.querySelector('main h1')", 60)
        self.wait("!document.querySelector('main[aria-busy]')", 60)

    def leave(self) -> None:
        """For an empty page. The last one would go on asking a server that may have stopped."""
        self._change("about:blank")

    def _change(self, address: str) -> None:
        """The browser answers a little before the page is there. A question asked meanwhile would
        have no answer, and a page opened meanwhile would be lost: the browser drops it when the
        one before, left with something unsaved, has only just gone. It says so: asked again.
        """
        until = time.monotonic() + 30
        while trouble := (told := self.ask("Page.navigate", url=address)).get("errorText"):
            if trouble != "net::ERR_ABORTED" or time.monotonic() > until:
                raise AssertionError(f"{address}: {trouble}")
            time.sleep(0.05)
        coming = told.get("loaderId")  # none: the same page
        while coming and coming not in self._arrived:
            self._note(self._next(until))

    def run(self, expression: str) -> Any:
        told = self.ask(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        if trouble := told.get("exceptionDetails"):
            raise AssertionError(trouble.get("exception", trouble).get("description", trouble))
        return told["result"].get("value")

    def wait(self, expression: str, seconds: float = 30) -> None:
        """Until it is true. What is shown then is in the failure."""
        until = time.monotonic() + seconds
        while True:
            with suppress(PageChangedError):  # by itself, or after a click: asked again
                if self.run(f"Promise.resolve({expression}).then(Boolean)"):
                    return
            if time.monotonic() > until:
                shown = f"{self.text('body')[:1500]}\n{self.run(_STATE)}\n{self.said}"
                raise AssertionError(f"never true: {expression}\n{shown}")
            time.sleep(0.05)

    def text(self, selector: str = "main") -> str:
        return plain(self.run(f"document.querySelector({selector!r})?.innerText ?? ''"))

    def wait_for(self, words: str, selector: str = "main", seconds: float = 30) -> None:
        until, seen = time.monotonic() + seconds, ""
        while True:
            with suppress(PageChangedError):
                if words in (seen := self.text(selector)):
                    return
            assert time.monotonic() < until, f"« {words} » never came. Shown: {seen[:1500]}"
            time.sleep(0.05)

    def press(self, *keys: str, repeated: int = 0) -> None:
        """``repeated``: held down, the keyboard sends them again so many times."""
        for key in keys:
            code, text = KEYS.get(key) or (ord(key.upper()), key)
            about = {"key": key, "windowsVirtualKeyCode": code}
            for again in range(1 + repeated):
                time.sleep(0.03 if again else 0)
                down = {"text": text, "autoRepeat": again > 0, **about}
                self.ask("Input.dispatchKeyEvent", type="keyDown", **down)
            self.ask("Input.dispatchKeyEvent", type="keyUp", **about)

    def click(self, selector: str, times: int = 1) -> None:
        """With the mouse. Two times: a double click, on whatever is there by then."""
        x, y = self.run(
            f"""(() => {{
                const element = document.querySelector({selector!r});
                element.scrollIntoView({{ block: "center" }});
                const {{ left, top, width, height }} = element.getBoundingClientRect();
                return [left + width / 2, top + height / 2];
            }})()"""
        )
        self.click_at(x, y, times)

    def click_at(self, x: float, y: float, times: int = 1) -> None:
        about = {"x": x, "y": y, "button": "left"}
        for count in range(1, times + 1):
            for kind in ("mousePressed", "mouseReleased"):
                self.ask("Input.dispatchMouseEvent", type=kind, clickCount=count, **about)

    def write(self, text: str, at_once: bool = False) -> None:
        """``at_once``: pasted. A field that proposes then has only one list to show."""
        for piece in [text] if at_once else text:
            self.ask("Input.insertText", text=piece)

    def tab_to(self, words: str, most: int = 80) -> None:
        """With the Tab key alone, to the element with these words in its name."""
        seen = []
        for _ in range(most):
            self.press("Tab")
            seen.append(plain(self.run(_NAME))[:60])
            if words in seen[-1]:
                return
        raise AssertionError(f"« {words} » is out of reach of the keyboard: {seen}")

    # --- The pipes --------------------------------------------------------------------

    def ask(self, method: str, patience: float = 30, /, **parameters: Any) -> dict[str, Any]:
        mine = self._send(method, parameters)
        until = time.monotonic() + patience
        while (told := self._next(until)).get("id") != mine:
            self._note(told)
        if "error" in told:
            trouble = told["error"]["message"]
            kind = PageChangedError if trouble.startswith(_CUT) else AssertionError
            raise kind(f"{method}: {trouble}")
        return told["result"]

    def _send(self, method: str, parameters: dict[str, Any]) -> int:
        self._last += 1
        order = {"id": self._last, "method": method, "params": parameters}
        if self._session:
            order["sessionId"] = self._session
        left = json.dumps(order).encode() + b"\0"
        try:
            while left:
                left = left[os.write(self._orders, left) :]
        except BrokenPipeError as error:
            raise TimeoutError("the browser has stopped") from error
        return self._last

    def _next(self, until: float) -> dict[str, Any]:
        while b"\0" not in self._heard:
            ready, _, _ = select.select([self._answers], [], [], max(0, until - time.monotonic()))
            more = os.read(self._answers, 1 << 20) if ready else b""
            if not more:
                raise TimeoutError("the browser does not answer")
            self._heard += more
        first, _, self._heard = self._heard.partition(b"\0")
        return json.loads(first)

    def _note(self, event: dict[str, Any]) -> None:
        about = event.get("params", {})
        match event.get("method"):
            case "Page.frameNavigated":
                self._arrived.add(about["frame"]["loaderId"])
                if "parentId" not in about["frame"]:
                    self._site = urlsplit(about["frame"]["url"]).netloc
            case "Page.javascriptDialogOpening":  # nothing goes on until it is answered
                # On a slow computer, a page may ask again once it has gone: the one of the last
                # test, that is, for each has a server of its own.
                if urlsplit(about["url"]).netloc == self._site:
                    self.asked.append(about["type"])
                self._send("Page.handleJavaScriptDialog", {"accept": True})
            case "Runtime.exceptionThrown":
                self.said.append(str(about["exceptionDetails"]))
            case "Runtime.consoleAPICalled" if about["type"] in ("error", "warning"):
                self.said.append(str(about["args"]))
            case "Log.entryAdded" if about["entry"]["level"] == "error":
                text, address = about["entry"]["text"], about["entry"].get("url", "")
                if urlsplit(address).netloc != GROUND:
                    self.said.append(f"{text} {address}")
