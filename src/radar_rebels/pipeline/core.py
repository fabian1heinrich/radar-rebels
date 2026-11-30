"""Shared constants, result types and small helpers of the pipeline package."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

CLASSIFICATION = "SYNTHETIC / UNCLASSIFIED"
AI_ENGINE = "SPECTRA (simulated)"
MIN_INTERCEPTS = 8

# (short name, intercept column, min column, max column, unit)
_DIMS = (
    ("rf", "rf_mhz", "rf_min_mhz", "rf_max_mhz", "MHz"),
    ("pw", "pw_us", "pw_min_us", "pw_max_us", "µs"),
    ("pri", "pri_us", "pri_min_us", "pri_max_us", "µs"),
)
_BOUNDS = [c for d in _DIMS for c in d[2:4]]
BOUND_FIELDS = tuple(_BOUNDS)
_DIM_LABEL = {"rf": "RF", "pw": "PW", "pri": "PRI"}
_UNIT = {d[0]: d[4] for d in _DIMS}
_NARROW_WINDOWS = ((10.0, 90.0), (15.0, 85.0), (20.0, 80.0))

PAIR_COLUMNS = [
    "left_mode_id",
    "right_mode_id",
    "left_designator",
    "right_designator",
    "rf_overlap",
    "pw_overlap",
    "pri_overlap",
    "score",
    *_BOUNDS,
]
REC_COLUMNS = [
    "rec_id",
    "action",
    "mode_ids",
    "title",
    "rationale",
    "confidence",
    "pairs_resolved",
    "expected_effect",
    "params",
]


def _empty_pairs() -> pd.DataFrame:
    return pd.DataFrame({c: [] for c in PAIR_COLUMNS})


def _empty_recs() -> pd.DataFrame:
    return pd.DataFrame({c: [] for c in REC_COLUMNS})


@dataclass
class StepOutput:
    modes: pd.DataFrame
    intercepts: pd.DataFrame
    summary: str
    details: pd.DataFrame


@dataclass
class StepRecord:
    job: str
    name: str
    params: dict[str, Any]
    summary: str
    before: dict[str, Any]
    after: dict[str, Any]
    details: pd.DataFrame
    duration_ms: float
    version: str = "1"


@dataclass
class PipelineResult:
    prepared: pd.DataFrame
    intercepts: pd.DataFrame
    log: list[StepRecord] = field(default_factory=list)
    pairs_before: pd.DataFrame = field(default_factory=lambda: _empty_pairs())
    pairs_after: pd.DataFrame = field(default_factory=lambda: _empty_pairs())
    metrics_before: dict[str, Any] = field(default_factory=dict)
    metrics_after: dict[str, Any] = field(default_factory=dict)
    recommendations: pd.DataFrame = field(default_factory=lambda: _empty_recs())
    accepted: tuple[str, ...] = ()
    # v2 additions (all optional, so older call sites keep working)
    overrides: tuple[Any, ...] = ()  # tuple[Override, ...] actually applied
    context: dict[str, Any] = field(default_factory=dict)  # e.g. {"as_of": "..."}
    input_emitter_ids: tuple[str, ...] = ()  # first-appearance order of the input


# ---------------------------------------------------------------- helpers


def _median_span(modes: pd.DataFrame, lo: str, hi: str) -> float:
    if modes.empty:
        return 0.0
    return float((modes[hi] - modes[lo]).median())


def _set_bounds(
    modes: pd.DataFrame, new: Mapping[str, Sequence[float]]
) -> pd.DataFrame:
    """Replace the six bounds of the modes listed in ``new`` (mode_id -> 6 floats)."""
    out = modes.copy()
    for k, col in enumerate(_BOUNDS):
        mapped = out["mode_id"].map({mid: vals[k] for mid, vals in new.items()})
        merged = mapped.where(mapped.notna(), out[col]).astype(float)
        # MHz to 3 decimals, µs to 4: no float noise in exported bounds.
        out[col] = merged.round(3 if col.endswith("_mhz") else 4)
    return out


def _groups(intercepts: pd.DataFrame) -> dict[str, np.ndarray]:
    return {mid: idx for mid, idx in intercepts.groupby("mode_id").indices.items()}


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.1f}"


def _span_phrase(before: pd.DataFrame, after: pd.DataFrame) -> str:
    return (
        f"median RF span {_fmt(_median_span(before, 'rf_min_mhz', 'rf_max_mhz'))} → "
        f"{_fmt(_median_span(after, 'rf_min_mhz', 'rf_max_mhz'))} MHz"
    )


def _spans(modes: pd.DataFrame, mode_id_values) -> dict[str, np.ndarray]:
    idx = modes.set_index("mode_id").loc[list(mode_id_values)]
    return {d[0]: (idx[d[3]] - idx[d[2]]).to_numpy() for d in _DIMS}
