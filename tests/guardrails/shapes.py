"""Check at run time that a dataclass holds what its annotations say."""

from __future__ import annotations

import dataclasses
import types
import typing
from collections.abc import Iterator
from typing import Any


def misfits(value: Any, hint: Any, path: str) -> Iterator[str]:
    """Yield each place where a value is not of its declared type."""
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if hint is Any or isinstance(hint, typing.TypeVar):
        return
    if origin in (typing.Union, types.UnionType):
        if all(any(True for _ in misfits(value, option, path)) for option in args):
            yield f"{path} is {type(value).__name__}, not {hint}"
    elif origin is typing.Literal:
        if value not in args:
            yield f"{path} is not one of {args}"
    elif origin in (list, set, frozenset, tuple):
        if not isinstance(value, origin):
            yield f"{path} is {type(value).__name__}, not {origin.__name__}"
        elif origin is not tuple or args[-1:] == (Ellipsis,):
            for item in value:
                yield from misfits(item, args[0], f"{path}[]")
    elif origin is dict:
        if not isinstance(value, dict):
            yield f"{path} is {type(value).__name__}, not dict"
        else:
            for key, item in value.items():
                yield from misfits(key, args[0], f"{path} key")
                yield from misfits(item, args[1], f"{path}{{}}")
    elif dataclasses.is_dataclass(hint):
        if not isinstance(value, hint):
            yield f"{path} is {type(value).__name__}, not {hint.__name__}"
        else:
            hints = typing.get_type_hints(hint)
            for field in dataclasses.fields(hint):
                name = f"{path}.{field.name}"
                yield from misfits(getattr(value, field.name), hints[field.name], name)
    elif hint is None or hint is type(None):
        if value is not None:
            yield f"{path} is not None"
    elif hint is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            yield f"{path} is {type(value).__name__}, not float"
    elif hint is int:
        if isinstance(value, bool) or not isinstance(value, int):
            yield f"{path} is {type(value).__name__}, not int"
    elif isinstance(hint, type) and not isinstance(value, hint):
        yield f"{path} is {type(value).__name__}, not {hint.__name__}"
