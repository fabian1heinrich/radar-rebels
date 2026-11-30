"""Job registry: parameter metadata, ``@register_job`` and plugin discovery.

A job is a function ``fn(modes, intercepts, *, <params>) -> StepOutput``. It may also
accept a keyword ``context`` (a mapping with at least ``as_of``, the reference date of
the dataset) when it needs run-level information.

Plugins are ordinary modules that call ``@register_job`` at import time. They are
found through the entry-point group ``radar_rebels.jobs`` and the environment
variable ``RADAR_REBELS_JOB_MODULES`` (comma-separated module names).
"""

from __future__ import annotations

import importlib
import inspect
import math
import os
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from numbers import Real
from types import MappingProxyType
from typing import Any, Literal

ENTRY_POINT_GROUP = "radar_rebels.jobs"
MODULES_ENV = "RADAR_REBELS_JOB_MODULES"
PARAM_KINDS = ("float", "int", "bool", "choice", "range")
ParamKind = Literal["float", "int", "bool", "choice", "range"]


@dataclass(frozen=True)
class Param:
    """UI and validation metadata of one job parameter.

    ``kind`` is one of ``float``, ``int``, ``bool``, ``choice`` (one of ``choices``) or
    ``range`` (a ``(lo, hi)`` pair with ``lo < hi``; ``min`` / ``max`` bound both ends).
    """

    key: str
    kind: ParamKind
    default: Any
    label: str
    help: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: tuple[Any, ...] | None = None

    def __post_init__(self) -> None:
        if self.kind not in PARAM_KINDS:
            raise ValueError(f"param {self.key!r}: unknown kind {self.kind!r}")
        if self.kind == "choice":
            if not self.choices:
                raise ValueError(f"param {self.key!r}: a choice needs choices")
            object.__setattr__(self, "choices", tuple(self.choices))
        if self.kind == "range" and isinstance(self.default, list):
            object.__setattr__(self, "default", tuple(self.default))
        self.coerce(self.default)  # the default itself must be valid

    def _number(self, value: Any, integral: bool) -> float | int:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError(f"{self.key}: expected a number, got {value!r}")  # noqa: TRY004
        x = float(value)
        if math.isnan(x) or math.isinf(x):
            raise ValueError(f"{self.key}: {value!r} is not a finite number")
        if integral:
            if x != int(x):
                raise ValueError(f"{self.key}: expected an integer, got {value!r}")
            x = int(x)
        if self.min is not None and x < self.min:
            raise ValueError(f"{self.key}: {value!r} is below the minimum {self.min:g}")
        if self.max is not None and x > self.max:
            raise ValueError(f"{self.key}: {value!r} is above the maximum {self.max:g}")
        return x

    def coerce(self, value: Any) -> Any:
        """Return ``value`` converted to this parameter's type or raise ValueError."""
        if self.kind == "float":
            return float(self._number(value, False))
        if self.kind == "int":
            return int(self._number(value, True))
        if self.kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{self.key}: expected true or false, got {value!r}")
            return value
        if self.kind == "choice":
            if value not in self.choices:  # type: ignore[operator]
                raise ValueError(
                    f"{self.key}: {value!r} is not one of {list(self.choices or ())}"
                )
            return value
        if isinstance(value, str | bytes) or not isinstance(value, Sequence):
            raise ValueError(f"{self.key}: expected a (low, high) pair, got {value!r}")  # noqa: TRY004
        if len(value) != 2:
            raise ValueError(f"{self.key}: expected a (low, high) pair, got {value!r}")
        lo, hi = (float(self._number(v, False)) for v in value)
        if not lo < hi:
            raise ValueError(f"{self.key}: low must be below high, got {value!r}")
        return (lo, hi)


@dataclass(frozen=True)
class Job:
    key: str
    name: str
    description: str
    defaults: Mapping[str, Any]
    params: tuple[Param, ...] = ()
    version: str = "1"
    order: int = 0
    func: Callable[..., Any] | None = field(default=None, compare=False, repr=False)
    # legacy parameter name -> (param key, index into a range or None)
    aliases: Mapping[str, tuple[str, int | None]] = field(
        default_factory=lambda: MappingProxyType({}), compare=False, repr=False
    )
    module: str = ""

    @property
    def builtin(self) -> bool:
        return self.module.startswith("radar_rebels.pipeline")

    @property
    def wants_context(self) -> bool:
        if self.func is None:
            return False
        try:
            return "context" in inspect.signature(self.func).parameters
        except (TypeError, ValueError):
            return False

    def param(self, key: str) -> Param:
        return next(p for p in self.params if p.key == key)


_REGISTRY: dict[str, Job] = {}
#: Registered jobs in execution order. The same dict object is rebuilt in place on
#: every registration, so ``pipeline.JOBS`` always reflects plugins too.
JOBS: dict[str, Job] = {}
#: Problems met while loading plugins: (plugin name, message).
PLUGIN_ERRORS: list[tuple[str, str]] = []
_plugins_loaded = False


def _rebuild() -> None:
    ordered = sorted(_REGISTRY.values(), key=lambda j: (j.order, j.key))
    JOBS.clear()
    JOBS.update((j.key, j) for j in ordered)


def register_job(
    key: str,
    name: str,
    description: str,
    *,
    params: Sequence[Param] = (),
    order: int,
    version: str = "1",
    aliases: Mapping[str, tuple[str, int | None]] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator registering ``fn(modes, intercepts, *, **params) -> StepOutput``.

    Re-registering a key from the same module (a reload) replaces the job; a key that
    belongs to another module raises ValueError.
    """
    if not key or not key.replace("_", "").isalnum():
        raise ValueError(f"invalid job key {key!r}")
    params = tuple(params)
    keys = [p.key for p in params]
    if len(set(keys)) != len(keys):
        raise ValueError(f"job {key!r}: duplicate parameter keys")

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        module = getattr(fn, "__module__", "") or ""
        existing = _REGISTRY.get(key)
        if existing is not None and existing.module != module:
            raise ValueError(
                f"job {key!r} is already registered by {existing.module or 'another module'}"
            )
        _REGISTRY[key] = Job(
            key=key,
            name=name,
            description=description,
            defaults=MappingProxyType({p.key: p.default for p in params}),
            params=params,
            version=str(version),
            order=int(order),
            func=fn,
            aliases=MappingProxyType(dict(aliases or {})),
            module=module,
        )
        _rebuild()
        return fn

    return decorate


def unregister_job(key: str) -> None:
    """Remove a job (used by tests and by plugin authors while iterating)."""
    _REGISTRY.pop(key, None)
    _rebuild()


def get_job(key: str) -> Job:
    try:
        return JOBS[key]
    except KeyError:
        raise ValueError(
            f"unknown job {key!r}; known jobs: {', '.join(JOBS)}"
        ) from None


def validate_params(job_key: str, params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Coerce ``params`` for ``job_key``, fill defaults and reject anything unknown.

    Raises ValueError for an unknown job, an unknown parameter or a value of the
    wrong type or out of range. Legacy aliases (``lower`` / ``upper`` for the tighten
    percentiles) are folded into their parameter.
    """
    job = get_job(job_key)
    given = dict(params or {})
    out: dict[str, Any] = {}
    alias_parts: dict[str, dict[int, Any]] = {}
    for name in list(given):
        if name in job.aliases and name not in job.defaults:
            target, index = job.aliases[name]
            value = given.pop(name)
            if index is None:
                given.setdefault(target, value)
            else:
                alias_parts.setdefault(target, {})[index] = value
    unknown = sorted(set(given) - set(job.defaults))
    if unknown:
        raise ValueError(f"unknown parameter(s) for {job_key!r}: {unknown}")
    for target, parts in alias_parts.items():
        if target in given:
            raise ValueError(
                f"{job_key}: give either {target!r} or its parts, not both"
            )
        base = list(job.defaults[target])
        for index, value in parts.items():
            base[index] = value
        given[target] = base
    for p in job.params:
        out[p.key] = p.coerce(given[p.key]) if p.key in given else p.default
    return out


# ---------------------------------------------------------------- plugins


def _warn(name: str, exc: BaseException) -> None:
    message = f"{type(exc).__name__}: {exc}"
    PLUGIN_ERRORS.append((name, message))
    warnings.warn(
        f"radar-rebels: skipped job plugin {name!r} ({message})",
        RuntimeWarning,
        stacklevel=3,
    )


def load_plugins(*, refresh: bool = False) -> list[str]:
    """Import plugin job modules once; return the names that loaded.

    Sources: entry points in the group ``radar_rebels.jobs`` and the comma-separated
    module names in ``RADAR_REBELS_JOB_MODULES``. A plugin that fails to import or to
    register is reported as a RuntimeWarning (and in ``PLUGIN_ERRORS``) and skipped.
    ``refresh=True`` scans again (already imported modules are not re-executed).
    """
    global _plugins_loaded
    if _plugins_loaded and not refresh:
        return []
    _plugins_loaded = True
    loaded: list[str] = []
    try:
        eps = list(metadata.entry_points(group=ENTRY_POINT_GROUP))
    except Exception as exc:  # noqa: BLE001 - broken metadata must not stop the app
        _warn(ENTRY_POINT_GROUP, exc)
        eps = []
    for ep in sorted(eps, key=lambda e: e.name):
        try:
            ep.load()
        except Exception as exc:  # noqa: BLE001
            _warn(ep.name, exc)
        else:
            loaded.append(ep.name)
    for name in (m.strip() for m in os.environ.get(MODULES_ENV, "").split(",")):
        if not name:
            continue
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            _warn(name, exc)
        else:
            loaded.append(name)
    return loaded
