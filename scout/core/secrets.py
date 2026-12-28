"""The passwords that the user gives, in the keychain of the computer and nowhere else.

macOS: Trousseaux. Windows: Gestionnaire d'identification. Linux: the one of the desktop.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

import keyring
from keyring.backend import KeyringBackend
from keyring.errors import KeyringLocked, PasswordDeleteError

from scout.core.errors import TRIES_AGAIN, VaultClosedError, VaultError

log = logging.getLogger(__name__)

T = TypeVar("T")

SERVICE = "Scout"  # what the keychain shows beside each of them

_REAL = frozenset(
    f"keyring.backends.{name}"
    for name in ("macOS", "Windows", "SecretService", "libsecret", "kwallet")
)
"""Those that cipher what they keep. ``keyring`` knows others, that write it in a file."""

_REFUSES = re.compile(r"-(?:128|25293)\b|cancel|dismiss|denied|\b(?:un)?lock", re.I)
"""How they say that the user has refused, or was asked to open them and did not. macOS says it by
a number."""

_CAN_NOT_ASK = re.compile(r"-(?:25308|25315)\b")
"""macOS: it is locked, and nobody could be asked anything."""

_AGAIN = "puis saisissez à nouveau le mot de passe dans Scout."


@dataclass(frozen=True, slots=True)
class _Trouble:
    what: str
    to_do: str
    later: str = ""  # when it may pass by itself: what the loop says, which comes back to it


_NO_KEYCHAIN = _Trouble(
    "Scout ne trouve pas de trousseau sur cet ordinateur, et n'écrit jamais un mot de passe"
    " ailleurs.",
    f"Sous Linux, installez « GNOME Keyring » ou « KWallet », rouvrez votre session, {_AGAIN}",
)
_REFUSED = _Trouble(
    "Le trousseau de l'ordinateur est verrouillé, ou n'a pas laissé entrer Scout.",
    f"Déverrouillez-le et acceptez ce qu'il demande, {_AGAIN}",
)
_LOCKED = _Trouble(
    "Le trousseau de l'ordinateur est verrouillé.",
    f"Déverrouillez-le, {_AGAIN}",
    f"{TRIES_AGAIN} Si cela dure, rouvrez votre session.",
)
_BROKEN = _Trouble(
    "Le trousseau de l'ordinateur ne répond pas comme prévu.",
    f"Redémarrez l'ordinateur, {_AGAIN}",
    f"{TRIES_AGAIN} Si cela dure, redémarrez l'ordinateur.",
)
_BY_HAND = f"Pour effacer ce mot de passe vous-même, cherchez « {SERVICE} » dans le trousseau."


class Vault(Protocol):
    """Every call may raise a ``VaultError``, in French: no keychain, or the user refused."""

    def get(self, name: str) -> str | None:
        """None when there is none under this name. ``VaultClosedError`` when it may be there, and
        be given later: only the loop reads a password."""
        ...

    def put(self, name: str, secret: str) -> None: ...

    def forget(self, name: str) -> None:
        """Nothing to forget: nothing is said."""
        ...


class Keychain:
    """The real one, through ``keyring``. A ``Vault``.

    A keychain that would write a password in clear, in a file, is no keychain: ``VaultError``.
    The secret is in no message, nor in the log.
    """

    def get(self, name: str) -> str | None:
        return _use(lambda keychain: keychain.get_password(SERVICE, name), comes_back=True)

    def put(self, name: str, secret: str) -> None:
        _use(lambda keychain: keychain.set_password(SERVICE, name, secret))

    def forget(self, name: str) -> None:
        _use(lambda keychain: _forget(keychain, name), what_else=_BY_HAND)


def _use(
    work: Callable[[KeyringBackend], T], what_else: str = "", *, comes_back: bool = False
) -> T:
    """Raises once the error of the system is over: it may hold the secret, and would follow."""
    trouble = _NO_KEYCHAIN
    try:
        keychain = _find()
        if keychain is not None:
            return work(keychain)
    except Exception as error:  # noqa: BLE001, each system has errors of its own
        log.warning("the keychain can't be used: %s", type(error).__name__)
        trouble = _meaning(error)
    if comes_back and trouble.later:
        raise VaultClosedError(f"{trouble.what} {trouble.later}")
    raise VaultError(f"{trouble.what} {what_else or trouble.to_do}")


def _meaning(error: Exception) -> _Trouble:
    if _CAN_NOT_ASK.search(str(error)):
        return _LOCKED
    is_refused = isinstance(error, KeyringLocked) or _REFUSES.search(str(error))
    return _REFUSED if is_refused else _BROKEN


def _find() -> KeyringBackend | None:
    """``keyring`` may give several as one, that tries each in turn: the bad ones as well."""
    chosen = keyring.get_keyring()
    several = getattr(chosen, "backends", [chosen])
    return next((one for one in several if type(one).__module__ in _REAL), None)


def _forget(keychain: KeyringBackend, name: str) -> None:
    try:
        keychain.delete_password(SERVICE, name)
    except PasswordDeleteError:  # also when there is nothing to delete
        if keychain.get_password(SERVICE, name) is not None:
            raise
