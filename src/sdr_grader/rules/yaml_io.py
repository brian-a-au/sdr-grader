"""Bounded loading of rubric and suppression YAML config files."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from yaml.composer import Composer, ComposerError
from yaml.constructor import SafeConstructor
from yaml.resolver import Resolver

from sdr_grader.core.exceptions import RubricValidationError

MAX_YAML_DEPTH = 64
_BUNDLED_PACKS = Path(__file__).resolve().parent / "packs"
_MAX_REPR = 80


class _AliasError(ComposerError):
    pass


class _DepthError(ComposerError):
    pass


class _BoundedComposer(Composer):
    """Reject aliases and deep nesting while the nodes are composed."""

    _depth = 0

    if TYPE_CHECKING:
        # The loaders below inherit both from a parser.
        def check_event(self, *choices: Any) -> bool: ...
        def peek_event(self) -> Any: ...

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise _AliasError(None, None, "aliases are not supported", self.peek_event().start_mark)
        self._depth += 1
        try:
            if self._depth > MAX_YAML_DEPTH:
                raise _DepthError(
                    None,
                    None,
                    f"nesting exceeds {MAX_YAML_DEPTH} levels",
                    self.peek_event().start_mark,
                )
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1


class _ConfigLoader(_BoundedComposer, yaml.SafeLoader):
    pass


def _bundled_loader() -> type:
    """Return a loader that parses with libyaml, or the usual one without it."""
    try:
        from yaml.cyaml import CParser  # type: ignore[attr-defined]
    except ImportError:
        return _ConfigLoader

    class _BundledLoader(_BoundedComposer, CParser, SafeConstructor, Resolver):
        def __init__(self, stream: Any) -> None:
            CParser.__init__(self, stream)
            Composer.__init__(self)
            SafeConstructor.__init__(self)
            Resolver.__init__(self)

    return _BundledLoader


_BundledLoader = _bundled_loader()


def _loader_for(path: Path) -> type:
    """Use the fast parser for the packs that ship with the grader only.

    libyaml accepts some text that the Python parser rejects, e.g. ``key:<tab>value``,
    so with it a custom pack could be valid on one machine and not on another.
    """
    try:
        bundled = path.resolve().parent.parent == _BUNDLED_PACKS
    except (OSError, RuntimeError):  # e.g. the working directory was deleted
        bundled = False
    return _BundledLoader if bundled else _ConfigLoader


def load_config_yaml(path: Path) -> Any:
    """Load a config YAML file; every failure is a RubricValidationError."""
    name = path.name
    try:
        with path.open(encoding="utf-8-sig") as handle:
            try:
                loaded = yaml.load(handle, Loader=_loader_for(path))  # noqa: S506
            except UnicodeDecodeError:
                raise
            except ValueError as exc:
                raise RubricValidationError(f"{name}: invalid YAML scalar") from exc
            return {} if loaded is None else loaded
    except UnicodeDecodeError as exc:
        raise RubricValidationError(f"{name}: YAML must be UTF-8 encoded") from exc
    except _AliasError as exc:
        raise RubricValidationError(f"{name}: YAML aliases are not supported") from exc
    except (_DepthError, RecursionError) as exc:
        raise RubricValidationError(f"{name}: YAML nesting exceeds limits") from exc
    except yaml.YAMLError as exc:
        raise RubricValidationError(f"{name}: invalid YAML syntax") from exc
    except OSError as exc:
        raise RubricValidationError(f"{name}: could not read YAML") from exc


def describe_value(value: Any) -> str:
    """Payload-safe description: scalar repr (bounded) or the type name."""
    if value is None or isinstance(value, (str, int, float, bool)):
        text = repr(value)
        if len(text) > _MAX_REPR:
            return text[: _MAX_REPR - 3] + "..."
        return text
    return type(value).__name__
