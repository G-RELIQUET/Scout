"""JSON-ready values to typed ones, and back.

One place for everything Scout keeps or receives as JSON: facts, criteria, the
state of the loop, Claude's answers. Strict on purpose: a wrong type is a
``ValueError``, never a silent conversion.
"""

import math
from collections.abc import Iterable, Mapping
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from functools import cache
from types import NoneType, UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

from scout.core.clock import from_text, to_text


def to_plain(value: Any) -> Any:
    """Only what ``json.dumps`` accepts: enums by value, times as text, sets sorted."""
    if isinstance(value, Enum):
        return value.value
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime):
        return to_text(value)
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): to_plain(item) for key, item in value.items()}
    if isinstance(value, set | frozenset):
        return sorted(to_plain(item) for item in value)
    if isinstance(value, list | tuple):
        return [to_plain(item) for item in value]
    raise TypeError(f"no JSON form for {type(value).__name__}")


def from_plain(kind: Any, value: Any) -> Any:
    """Read ``value`` as ``kind``, or raise ``ValueError``.

    Kinds: str, int, float, bool, date, datetime, enums, dataclasses, ``X | None``,
    ``frozenset[X]``, ``tuple[X, ...]``, ``Mapping[str, X]`` and ``Any``.
    A value that already has the right type is accepted as it is.
    """
    if kind is Any:
        return value
    origin, args = get_origin(kind), get_args(kind)
    if origin in (Union, UnionType):
        if value is None and NoneType in args:
            return None
        (inner,) = (arg for arg in args if arg is not NoneType)
        return from_plain(inner, value)
    if origin in (frozenset, tuple):
        return origin(from_plain(args[0], item) for item in _items(value))
    if origin is Mapping:
        return {from_plain(args[0], k): from_plain(args[1], v) for k, v in _object(value).items()}
    if is_dataclass(kind):
        return value if isinstance(value, kind) else _record(kind, _object(value))
    if issubclass(kind, Enum):
        return kind(value)
    return _SCALARS[kind](value)


_hints = cache(get_type_hints)


def _record(kind: Any, value: Mapping[str, Any]) -> Any:
    hints = _hints(kind)
    unknown = value.keys() - {f.name for f in fields(kind)}
    if unknown:
        raise ValueError(f"{kind.__name__}: unknown {sorted(unknown)}")
    arguments = {name: from_plain(hints[name], item) for name, item in value.items()}
    try:
        return kind(**arguments)
    except TypeError as error:  # a required field is missing
        raise ValueError(f"{kind.__name__}: {error}") from error


def _items(value: Any) -> Iterable[Any]:
    if isinstance(value, list | tuple | set | frozenset):
        return value
    raise ValueError(f"expected a list, got {type(value).__name__}")


def _object(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    raise ValueError(f"expected an object, got {type(value).__name__}")


def _text(value: Any) -> str:
    if isinstance(value, str):
        return str(value)
    raise ValueError(f"expected a text, got {type(value).__name__}")


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    raise ValueError(f"expected true or false, got {type(value).__name__}")


def _decimal(value: Any) -> float:
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    raise ValueError(f"expected a number, got {type(value).__name__}")


def _whole(value: Any) -> int:
    if _decimal(value).is_integer():
        return int(value)
    raise ValueError(f"expected a whole number, got {value}")


def _moment(value: Any) -> datetime:
    return value if isinstance(value, datetime) else from_text(_text(value))


def _day(value: Any) -> date:
    if isinstance(value, datetime):
        raise ValueError("expected a day, got a moment")
    return value if isinstance(value, date) else date.fromisoformat(_text(value))


_SCALARS = {
    str: _text,
    bool: _flag,
    int: _whole,
    float: _decimal,
    date: _day,
    datetime: _moment,
}
