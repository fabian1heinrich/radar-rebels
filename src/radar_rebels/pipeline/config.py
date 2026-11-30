"""``RunConfig``: everything needed to reproduce a run, as TOML, JSON or a manifest.

TOML schema (``pipelines/example.toml`` shows every option)::

    operator = "Analyst"                  # optional
    as_of = "2026-06-11"                  # optional reference date (default: dataset)

    [scope]
    region = "germany"                    # optional; derived from the EOBs if omitted
    eobs = ["EOB-N", "EOB-E"]
    emitter_ids = ["E-001", "E-002"]      # optional restriction (custom SQL result)
    custom_sql = "SELECT ..."             # optional, recorded for provenance
    query_origin = "EOB selection"        # optional

    [[steps]]
    job = "tighten"
    percentiles = [5.0, 95.0]             # or the legacy lower = 5 / upper = 95

    [spectra]
    enabled = true
    threshold = 0.0                       # optional job parameter
    accept = "min_confidence"             # "none" | "all" | "min_confidence" | ["R01", ...]
    min_confidence = 0.75

    [[overrides]]
    mode_id = "M-0001"
    field = "rf_max_mhz"
    value = 9050.0
    reason = "Analyst review"
"""

from __future__ import annotations

import math
import re
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from numbers import Real
from typing import Any

import numpy as np
import pandas as pd

from .core import CLASSIFICATION, PipelineResult
from .overrides import OVERRIDES_KEY, Override, coerce_overrides
from .runner import _plan, preview_recommendations, run

MANIFEST_V1 = "radar-rebels/manifest/v1"
MANIFEST_V2 = "radar-rebels/manifest/v2"
DEFAULT_MIN_CONFIDENCE = 0.8


class ConfigError(ValueError):
    """Invalid or unreadable pipeline configuration."""


@dataclass
class Scope:
    """Which records a run starts from."""

    eob_ids: list[str]
    region_id: str | None = None
    emitter_ids: list[str] | None = None
    custom_sql: str | None = None
    query_origin: str | None = None

    def __post_init__(self) -> None:
        self.eob_ids = _str_list(self.eob_ids, "scope eob_ids")
        if self.emitter_ids is not None:
            self.emitter_ids = _str_list(self.emitter_ids, "scope emitter_ids")
        for name in ("region_id", "custom_sql", "query_origin"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise ConfigError(f"scope {name} must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "region_id": self.region_id,
            "eob_ids": list(self.eob_ids),
            "emitter_ids": None if self.emitter_ids is None else list(self.emitter_ids),
            "custom_sql": self.custom_sql,
            "query_origin": self.query_origin,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Scope:
        _no_extra(
            data,
            {"region_id", "eob_ids", "emitter_ids", "custom_sql", "query_origin"},
            "scope",
        )
        return cls(
            eob_ids=data.get("eob_ids") or [],
            region_id=data.get("region_id"),
            emitter_ids=data.get("emitter_ids"),
            custom_sql=data.get("custom_sql"),
            query_origin=data.get("query_origin"),
        )


def _str_list(value: Any, what: str) -> list[str]:
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise ConfigError(f"{what} must be a list of strings")
    out = list(value)
    if not all(isinstance(v, str) for v in out):
        raise ConfigError(f"{what} must be a list of strings")
    return out


def _no_extra(data: Mapping[str, Any], allowed: set[str], where: str) -> None:
    extra = sorted(set(data) - allowed)
    if extra:
        raise ConfigError(f"unknown key(s) in {where}: {extra}")


def _normalise_accept(value: Any) -> str | dict[str, float] | list[str]:
    if value is None:
        return "none"
    if isinstance(value, str):
        if value not in ("none", "all"):
            raise ConfigError(
                "spectra accept must be 'none', 'all', {'min_confidence': x} or a list of rec_ids"
            )
        return value
    if isinstance(value, Mapping):
        _no_extra(value, {"min_confidence"}, "spectra accept")
        x = value.get("min_confidence")
        if (
            isinstance(x, bool)
            or not isinstance(x, Real)
            or not math.isfinite(x)
            or x < 0
        ):
            raise ConfigError("min_confidence must be a number >= 0")
        return {"min_confidence": float(x)}
    ids = _str_list(value, "spectra accept")
    return list(dict.fromkeys(ids))


@dataclass
class RunConfig:
    """A complete, replayable description of one pipeline run."""

    scope: Scope
    steps: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    spectra_accept: str | dict[str, float] | list[str] = "none"
    overrides: list[Override] = field(default_factory=list)
    operator: str | None = None
    as_of: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.scope, Mapping):
            self.scope = Scope.from_dict(self.scope)
        try:
            self.steps = [
                (k, p) for k, p in _plan([(k, p or {}) for k, p in self.steps])
            ]
            self.overrides = list(coerce_overrides(self.overrides))
        except ConfigError:
            raise
        except (ValueError, TypeError) as exc:
            raise ConfigError(str(exc)) from None
        self.spectra_accept = _normalise_accept(self.spectra_accept)
        if self.operator is not None and not isinstance(self.operator, str):
            raise ConfigError("operator must be a string")
        if self.as_of is not None and (
            not isinstance(self.as_of, str)
            or pd.isna(pd.to_datetime(self.as_of, errors="coerce"))
        ):
            raise ConfigError(f"as_of {self.as_of!r} is not an ISO date")

    # ------------------------------------------------------------ helpers

    @property
    def job_keys(self) -> list[str]:
        return [k for k, _ in self.steps]

    @property
    def spectra_enabled(self) -> bool:
        return "spectra" in self.job_keys

    def accept_spec(
        self,
        modes: pd.DataFrame,
        intercepts: pd.DataFrame,
        context: Mapping[str, Any] | None = None,
    ) -> None | str | list[str]:
        """The ``accept`` argument for ``run`` (min_confidence needs a preview)."""
        acc = self.spectra_accept
        if not self.spectra_enabled or acc == "none":
            return None
        if acc == "all" or isinstance(acc, list):
            return acc
        recs = preview_recommendations(modes, intercepts, self.steps, context=context)
        if recs.empty:
            return []
        return list(recs.loc[recs["confidence"] >= acc["min_confidence"], "rec_id"])

    # --------------------------------------------------------------- JSON

    def to_dict(self) -> dict[str, Any]:
        acc = self.spectra_accept
        return {
            "scope": self.scope.to_dict(),
            "steps": [{"job": k, "params": _plain(p)} for k, p in self.steps],
            "spectra_accept": dict(acc)
            if isinstance(acc, dict)
            else (list(acc) if isinstance(acc, list) else acc),
            "overrides": [o.to_dict() for o in self.overrides],
            "operator": self.operator,
            "as_of": self.as_of,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RunConfig:
        if not isinstance(data, Mapping):
            raise ConfigError("config must be an object")
        _no_extra(
            data,
            {"scope", "steps", "spectra_accept", "overrides", "operator", "as_of"},
            "config",
        )
        steps = []
        for s in data.get("steps") or []:
            if not isinstance(s, Mapping) or "job" not in s:
                raise ConfigError("each config step needs a 'job'")
            steps.append((s["job"], dict(s.get("params") or {})))
        try:
            overrides = coerce_overrides(data.get("overrides") or [])
        except ValueError as exc:
            raise ConfigError(str(exc)) from None
        return cls(
            scope=Scope.from_dict(data.get("scope") or {}),
            steps=steps,
            spectra_accept=data.get("spectra_accept", "none"),
            overrides=list(overrides),
            operator=data.get("operator"),
            as_of=data.get("as_of"),
        )

    # --------------------------------------------------------------- TOML

    @classmethod
    def from_toml(cls, text: str) -> RunConfig:
        try:
            doc = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML: {exc}") from None
        _no_extra(
            doc,
            {"operator", "as_of", "scope", "steps", "spectra", "overrides"},
            "config",
        )
        scope = doc.get("scope")
        if not isinstance(scope, Mapping):
            raise ConfigError("[scope] is required")
        _no_extra(
            scope,
            {"region", "eobs", "emitter_ids", "custom_sql", "query_origin"},
            "[scope]",
        )
        eobs = scope.get("eobs")
        if (
            not isinstance(eobs, list)
            or not eobs
            or not all(isinstance(e, str) for e in eobs)
        ):
            raise ConfigError("[scope] eobs must be a non-empty list of EOB ids")
        steps_raw = doc.get("steps", [])
        if not isinstance(steps_raw, list) or not all(
            isinstance(s, dict) and "job" in s for s in steps_raw
        ):
            raise ConfigError("each [[steps]] entry needs a 'job' key")
        steps = [
            (s["job"], {k: v for k, v in s.items() if k != "job"}) for s in steps_raw
        ]
        spectra = doc.get("spectra", {})
        if not isinstance(spectra, Mapping):
            raise ConfigError("[spectra] must be a table")
        _no_extra(
            spectra, {"enabled", "accept", "min_confidence", "threshold"}, "[spectra]"
        )
        enabled = spectra.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ConfigError("[spectra] enabled must be true or false")
        if enabled or any(k == "spectra" for k, _ in steps):
            params = (
                {"threshold": spectra["threshold"]} if "threshold" in spectra else {}
            )
            idx = next((i for i, (k, _) in enumerate(steps) if k == "spectra"), None)
            if idx is None:
                steps.append(("spectra", params))
            else:
                steps[idx] = ("spectra", {**steps[idx][1], **params})
        accept: Any = spectra.get("accept", "none")
        if accept == "min_confidence":
            accept = {
                "min_confidence": spectra.get("min_confidence", DEFAULT_MIN_CONFIDENCE)
            }
        elif isinstance(accept, str) and accept not in ("all", "none"):
            raise ConfigError(
                "[spectra] accept must be 'all', 'none', 'min_confidence' or a list of rec_ids"
            )
        overrides = doc.get("overrides", [])
        if not isinstance(overrides, list):
            raise ConfigError("[[overrides]] must be an array of tables")
        try:
            items = list(coerce_overrides(overrides))
        except ValueError as exc:
            raise ConfigError(str(exc)) from None
        return cls(
            scope=Scope(
                eob_ids=eobs,
                region_id=scope.get("region"),
                emitter_ids=scope.get("emitter_ids"),
                custom_sql=scope.get("custom_sql"),
                query_origin=scope.get("query_origin"),
            ),
            steps=steps,
            spectra_accept=accept,
            overrides=items,
            operator=doc.get("operator"),
            as_of=doc.get("as_of"),
        )

    def to_toml(self) -> str:
        """Normalised TOML (all parameters explicit, steps in execution order)."""
        lines = [
            "# radar-rebels run configuration (normalised)",
            f"# {CLASSIFICATION}",
            "",
        ]
        for key in ("operator", "as_of"):
            if getattr(self, key) is not None:
                lines.append(f"{key} = {_toml_value(getattr(self, key))}")
        if lines[-1] != "":
            lines.append("")
        s = self.scope
        lines.append("[scope]")
        for key, value in (
            ("region", s.region_id),
            ("eobs", s.eob_ids),
            ("emitter_ids", s.emitter_ids),
            ("custom_sql", s.custom_sql),
            ("query_origin", s.query_origin),
        ):
            if value is not None:
                lines.append(f"{key} = {_toml_value(value)}")
        spectra_params = None
        for job, params in self.steps:
            if job == "spectra":
                spectra_params = params
                continue
            lines += ["", "[[steps]]", f"job = {_toml_value(job)}"]
            lines += [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in params.items()]
        lines += [
            "",
            "[spectra]",
            f"enabled = {_toml_value(spectra_params is not None)}",
        ]
        for k, v in (spectra_params or {}).items():
            lines.append(f"{_toml_key(k)} = {_toml_value(v)}")
        acc = self.spectra_accept
        if isinstance(acc, dict):
            lines.append('accept = "min_confidence"')
            lines.append(f"min_confidence = {_toml_value(acc['min_confidence'])}")
        else:
            lines.append(f"accept = {_toml_value(acc)}")
        for o in self.overrides:
            lines += ["", "[[overrides]]"]
            lines += [f"{k} = {_toml_value(v)}" for k, v in o.to_dict().items()]
        return "\n".join(lines) + "\n"

    # ----------------------------------------------------------- manifest

    @classmethod
    def from_manifest(
        cls, manifest: Mapping[str, Any], *, pin_decisions: bool = True
    ) -> RunConfig:
        """Rebuild the config of a recorded run.

        With ``pin_decisions`` (the default) the SPECTRA decision becomes the exact
        list of accepted rec_ids from the manifest, so a replay makes the same choice.
        A v1 manifest is rebuilt best-effort from its scope and steps.
        """
        schema = manifest.get("schema")
        if schema == MANIFEST_V2 and isinstance(manifest.get("config"), Mapping):
            cfg = cls.from_dict(manifest["config"])
        elif schema in (MANIFEST_V1, MANIFEST_V2):
            scope = dict(manifest.get("scope") or {})
            if scope.get("custom_sql") and not scope.get("emitter_ids"):
                raise ConfigError(
                    "this manifest comes from a custom SQL query but does not record the "
                    "queried emitter ids, so the scope cannot be rebuilt"
                )
            steps = [
                (s["job"], dict(s.get("params") or {}))
                for s in manifest.get("steps") or []
                if s.get("job") != OVERRIDES_KEY
            ]
            cfg = cls(
                scope=Scope(
                    eob_ids=scope.get("eob_ids") or [],
                    region_id=scope.get("region_id"),
                    emitter_ids=scope.get("emitter_ids"),
                    custom_sql=scope.get("custom_sql"),
                    query_origin=scope.get("query_origin"),
                ),
                steps=steps,
                overrides=list(manifest.get("overrides") or []),
                operator=manifest.get("operator"),
            )
        else:
            raise ConfigError(f"unsupported manifest schema {schema!r}")
        if pin_decisions and cfg.spectra_enabled:
            accepted = (manifest.get("ai") or {}).get("accepted") or []
            cfg = replace(cfg, spectra_accept=list(accepted))
        return cfg


# ------------------------------------------------------------------ TOML


_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def _toml_key(key: str) -> str:
    return key if _BARE_KEY.match(key) else _toml_str(key)


def _toml_str(value: str) -> str:
    out = ['"']
    for ch in value:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ConfigError(f"cannot write {value!r} to TOML")
        text = repr(value)
        return text if any(c in text for c in ".e") else text + ".0"
    if isinstance(value, str):
        return _toml_str(value)
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise ConfigError(f"cannot write {type(value).__name__} to TOML")


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [_plain(v) for v in value]
    return value


# ------------------------------------------------------------- execution


Loader = Callable[
    [Sequence[str], Sequence[str] | None],
    tuple[pd.DataFrame, pd.DataFrame, Mapping[str, Any]],
]


def order_by_emitters(
    modes: pd.DataFrame, emitter_ids: Sequence[str] | None
) -> pd.DataFrame:
    """Stable-sort ``modes`` into the recorded emitter order (rows of unknown last)."""
    if not emitter_ids or modes.empty:
        return modes.reset_index(drop=True)
    rank = {e: i for i, e in enumerate(emitter_ids)}
    keys = modes["emitter_id"].map(rank).fillna(len(rank)).to_numpy()
    return modes.iloc[np.argsort(keys, kind="stable")].reset_index(drop=True)


def load_data(
    eob_ids: Sequence[str], emitter_ids: Sequence[str] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Query modes, intercepts and dataset info through ``emitter_db``."""
    from radar_rebels import emitter_db

    modes = emitter_db.query_modes(
        list(eob_ids), None if emitter_ids is None else list(emitter_ids)
    )
    modes = order_by_emitters(modes, emitter_ids)
    return modes, emitter_db.intercepts(modes["mode_id"]), emitter_db.dataset_info()


def run_config(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    config: RunConfig,
    *,
    dataset: Mapping[str, Any] | None = None,
    clock: Callable[[], float] = time.perf_counter,
    missing_overrides: str = "error",
) -> PipelineResult:
    """Run ``config`` on already-loaded data (the CLI and replay use this)."""
    context = {"as_of": config.as_of or (dataset or {}).get("as_of")}
    accept = config.accept_spec(modes, intercepts, context)
    return run(
        modes,
        intercepts,
        config.steps,
        accept=accept,
        clock=clock,
        overrides=config.overrides,
        context=context,
        missing_overrides=missing_overrides,
    )
