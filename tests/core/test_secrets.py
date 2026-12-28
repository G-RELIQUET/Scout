"""The keychain of the computer is never touched here: another one, in memory, takes its place."""

import logging
import traceback
from collections.abc import Callable, Iterator
from importlib.util import find_spec

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.backends.chainer import ChainerBackend
from keyring.backends.fail import Keyring as NoKeychain
from keyring.backends.null import Keyring as Forgetful
from keyring.errors import KeyringError, KeyringLocked, PasswordDeleteError, PasswordSetError

from scout.core.errors import VaultClosedError, VaultError
from scout.core.secrets import Keychain

NAME, SECRET = "mes.alertes@exemple.fr", "un-secret-inventé"


def keep() -> None:
    Keychain().put(NAME, SECRET)


def find() -> str | None:
    return Keychain().get(NAME)


ASKS = (keep, find)
REAL = [
    "keyring.backends.macOS",
    "keyring.backends.Windows",
    "keyring.backends.SecretService",
    "keyring.backends.libsecret",
    "keyring.backends.kwallet",
]


class InMemory(KeyringBackend):
    """Passes for the one of macOS. ``fails`` is raised by whatever is asked of it."""

    __module__ = "keyring.backends.macOS"
    priority = 5

    def __init__(self) -> None:
        super().__init__()
        self.kept: dict[tuple[str, str], str] = {}
        self.fails: Exception | None = None

    def get_password(self, service: str, username: str) -> str | None:
        self._fail()
        return self.kept.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._fail()
        self.kept[service, username] = password

    def delete_password(self, service: str, username: str) -> None:
        self._fail()
        if self.kept.pop((service, username), None) is None:
            raise PasswordDeleteError(
                "Can't delete password in keychain: (-25300, 'Item not found')"
            )

    def _fail(self) -> None:
        if self.fails is not None:
            raise self.fails


class InClear(InMemory):
    """Passes for one that writes the passwords in a file, as those of ``keyrings.alt``."""

    __module__ = "keyrings.alt.file"
    priority = 9


Plug = Callable[[KeyringBackend], None]


@pytest.fixture
def plug() -> Iterator[Plug]:
    before = keyring.get_keyring()
    yield keyring.set_keyring
    keyring.set_keyring(before)


@pytest.fixture
def real(plug: Plug) -> InMemory:
    keychain = InMemory()
    plug(keychain)
    return keychain


def test_a_password_is_kept_found_and_forgotten(real: InMemory):
    Keychain().put(NAME, SECRET)
    assert real.kept == {("Scout", NAME): SECRET}
    assert Keychain().get(NAME) == SECRET
    Keychain().forget(NAME)
    assert real.kept == {}


def test_nothing_under_this_name(real: InMemory):
    Keychain().put("autre@exemple.fr", SECRET)
    assert Keychain().get(NAME) is None
    Keychain().forget(NAME)
    assert Keychain().get("autre@exemple.fr") == SECRET


@pytest.mark.parametrize("module", REAL)
def test_the_keychains_of_every_system_are_accepted(plug: Plug, module: str):
    assert find_spec(module), "keyring gives it another name now"
    keychain = type("Keyring", (InMemory,), {"__module__": module})()
    plug(keychain)
    Keychain().put(NAME, SECRET)
    assert Keychain().get(NAME) == SECRET


@pytest.mark.parametrize("bad", [NoKeychain, Forgetful, InClear])
def test_a_password_never_goes_anywhere_else(plug: Plug, bad: type[KeyringBackend]):
    keychain = bad()
    plug(keychain)
    for ask in ASKS:
        with pytest.raises(VaultError, match=r"ne trouve pas de trousseau.*« GNOME Keyring »"):
            ask()
    assert getattr(keychain, "kept", {}) == {}


def test_among_several_only_a_real_one_is_used(plug: Plug, monkeypatch: pytest.MonkeyPatch):
    in_clear, real = InClear(), InMemory()
    in_clear.kept["Scout", NAME] = "un-ancien-secret"
    monkeypatch.setattr("keyring.backend.get_all_keyring", lambda: [in_clear, real])
    plug(ChainerBackend())
    assert keyring.get_password("Scout", NAME) == "un-ancien-secret", "the bad one is asked first"
    assert Keychain().get(NAME) is None
    Keychain().put(NAME, SECRET)
    Keychain().forget(NAME)
    assert (in_clear.kept, real.kept) == ({("Scout", NAME): "un-ancien-secret"}, {})

    monkeypatch.setattr("keyring.backend.get_all_keyring", lambda: [in_clear, InClear()])
    with pytest.raises(VaultError, match="ne trouve pas de trousseau"):
        Keychain().put(NAME, SECRET)


@pytest.mark.parametrize(
    "error",
    [
        KeyringLocked("Failed to open it"),
        PasswordSetError("Can't store password on keychain: (-128, 'Unknown Error')"),
        PasswordSetError("Can't store password on keychain: (-25293, 'Unknown Error')"),
        PasswordSetError("Cancelled by user"),
        RuntimeError("Prompt dismissed."),
        RuntimeError("The collection is locked"),
        RuntimeError("Failed to unlock the collection"),
        OSError(5, "CredWrite", "Access is denied."),
    ],
    ids=str,
)
def test_a_keychain_that_stays_closed(real: InMemory, error: Exception):
    """The user has said no. The loop would ask them again every ten minutes."""
    real.fails = error
    for ask in ASKS:
        with pytest.raises(VaultError, match=r"verrouillé.*Déverrouillez-le.* dans Scout\.$") as no:
            ask()
        assert not isinstance(no.value, VaultClosedError)


@pytest.mark.parametrize("number", [-25308, -25315])
def test_one_that_can_not_ask_for_now(real: InMemory, number: int):
    """The session is locked, or has just been opened. To the user who types, it says what to do;
    to the loop, that it may come back."""
    real.fails = KeyringError(f"Can't get password from keychain: ({number}, 'Unknown Error')")
    with pytest.raises(VaultError, match=r"verrouillé. Déverrouillez-le.* dans Scout\.$") as typed:
        keep()
    assert not isinstance(typed.value, VaultClosedError)
    with pytest.raises(VaultClosedError, match=r"verrouillé\. Scout réessaiera tout seul\."):
        find()


@pytest.mark.parametrize(
    "error",
    [
        PasswordSetError("Can't store password on keychain: (-12800, 'Unknown Error')"),
        PasswordSetError("Can't store password on keychain: (-25299, 'The lid is blocked')"),
        OSError(1312, "CredWrite", "A specified logon session does not exist."),
        ConnectionRefusedError("the bus is gone"),
        UnicodeDecodeError("utf-8", SECRET.encode(), 0, 1, "invalid"),
        OverflowError(SECRET),
    ],
    ids=lambda error: type(error).__name__,
)
def test_a_keychain_that_breaks(real: InMemory, error: Exception, caplog: pytest.LogCaptureFixture):
    """Whatever it raises, and even when it repeats the secret."""
    real.fails = error
    for ask, may_pass in ((keep, False), (find, True)):
        with caplog.at_level(logging.DEBUG), pytest.raises(VaultError) as raised:
            ask()
        assert str(raised.value).startswith("Le trousseau de l'ordinateur ne répond pas")
        assert isinstance(raised.value, VaultClosedError) is may_pass
        assert ("Scout réessaiera" in str(raised.value)) is may_pass
        assert raised.value.__context__ is raised.value.__cause__ is None
        assert SECRET not in "".join(traceback.format_exception(raised.value)) + caplog.text
        assert type(error).__name__ in caplog.text


def test_a_password_that_can_t_be_forgotten(real: InMemory, monkeypatch: pytest.MonkeyPatch):
    Keychain().put(NAME, SECRET)

    def refuses(*_: str) -> None:
        raise PasswordDeleteError("Can't delete password in keychain: (-128, 'Unknown Error')")

    monkeypatch.setattr(real, "delete_password", refuses)
    with pytest.raises(VaultError, match=r"verrouillé.*vous-même, cherchez « Scout »"):
        Keychain().forget(NAME)


def test_keyring_itself_can_break(monkeypatch: pytest.MonkeyPatch):
    """Its settings may name a keychain that is no longer there."""
    monkeypatch.setattr(keyring.core, "_keyring_backend", None)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "no.such.module.Keyring")
    with pytest.raises(VaultError, match="ne répond pas comme prévu"):
        Keychain().get(NAME)


def test_the_tests_can_t_reach_the_one_of_the_computer():
    assert isinstance(keyring.get_keyring(), NoKeychain)
