"""Data-contract checks for the frames an emitter source returns (pure pandas).

Each check collects every problem it finds and raises one ``DataContractError``
listing them all, so a new backend can be fixed in one pass.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

import pandas as pd
from pandas.api import types

from radar_rebels.sources.base import (
    BOUNDS,
    DATASET_INFO_KEYS,
    EMITTER_COLUMNS,
    EOB_COLUMNS,
    INTERCEPT_COLUMNS,
    MODE_COLUMNS,
    REGION_COLUMNS,
    SITE_COLUMNS,
)

RELIABILITY_PATTERN = r"[A-F][1-6]"
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_EXAMPLES = 3


class DataContractError(ValueError):
    """A source returned data that breaks the contract; ``issues`` lists every problem."""

    def __init__(self, issues: list[str]) -> None:
        self.issues = list(issues)
        super().__init__(
            f"{len(self.issues)} data contract issue(s):\n- " + "\n- ".join(self.issues)
        )


@dataclass(frozen=True)
class FrameSpec:
    """The contract of one frame. Every listed column is required and non-null."""

    columns: list[str]
    key: str
    text: tuple[str, ...] = ()
    integers: tuple[str, ...] = ()
    numbers: tuple[str, ...] = ()
    tuples: tuple[str, ...] = ()
    positive: tuple[str, ...] = ()
    non_negative: tuple[str, ...] = ()
    ranges: dict[str, tuple[float, float]] = field(default_factory=dict)
    ordered: tuple[tuple[str, str], ...] = ()
    dates: tuple[str, ...] = ()
    reliability: tuple[str, ...] = ()


_LAT_LON = {"lat": (-90.0, 90.0), "lon": (-180.0, 180.0)}

SPECS: dict[str, FrameSpec] = {
    "regions": FrameSpec(
        REGION_COLUMNS,
        key="region_id",
        text=("region_id", "label"),
        integers=("eob_count",),
        numbers=("center_lat", "center_lon", "zoom"),
        tuples=("focus_countries",),
        positive=("zoom",),
        non_negative=("eob_count",),
        ranges={"center_lat": _LAT_LON["lat"], "center_lon": _LAT_LON["lon"]},
    ),
    "eobs": FrameSpec(
        EOB_COLUMNS,
        key="eob_id",
        text=("eob_id", "label", "description", "region_id"),
        integers=("site_count", "system_count"),
        non_negative=("site_count", "system_count"),
    ),
    "sites": FrameSpec(
        SITE_COLUMNS,
        key="site_id",
        text=(
            "site_id",
            "label",
            "system_id",
            "designator",
            "system_name",
            "category",
            "region_id",
        ),
        numbers=("lat", "lon", "threat_range_km", "antenna_height_m", "max_altitude_m"),
        tuples=("eob_ids",),
        positive=("antenna_height_m", "max_altitude_m"),
        non_negative=("threat_range_km",),
        ranges=_LAT_LON,
    ),
    "emitters": FrameSpec(
        EMITTER_COLUMNS,
        key="emitter_id",
        text=("emitter_id", "system_id", "designator", "function", "label"),
        integers=("site_count",),
        tuples=("eob_ids",),
        positive=("site_count",),
    ),
    "modes": FrameSpec(
        MODE_COLUMNS,
        key="mode_id",
        text=(
            "mode_id",
            "emitter_id",
            "system_id",
            "designator",
            "label",
            "function",
            "mode",
            "source",
            "scan",
        ),
        integers=("revision", "site_count"),
        numbers=(*BOUNDS, "erp_dbw"),
        tuples=("eob_ids",),
        positive=("revision", "site_count", *BOUNDS),
        ordered=tuple(zip(BOUNDS[::2], BOUNDS[1::2], strict=True)),
        dates=("last_observed",),
        reliability=("source_reliability",),
    ),
    "intercepts": FrameSpec(
        INTERCEPT_COLUMNS,
        key="intercept_id",
        text=("mode_id",),
        integers=("intercept_id",),
        numbers=("rf_mhz", "pw_us", "pri_us", "amplitude_dbm"),
        positive=("rf_mhz", "pw_us", "pri_us"),
    ),
}


def is_iso_date(value: object) -> bool:
    """True for a valid calendar date written as YYYY-MM-DD."""
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_reliability_code(value: object) -> bool:
    """True for a NATO admiralty code: source letter A-F, credibility digit 1-6."""
    return (
        isinstance(value, str) and re.fullmatch(RELIABILITY_PATTERN, value) is not None
    )


def _is_text(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _is_str_tuple(value: object) -> bool:
    return isinstance(value, tuple) and len(value) > 0 and all(map(_is_text, value))


def _is_number_dtype(series: pd.Series) -> bool:
    return types.is_numeric_dtype(series) and not types.is_bool_dtype(series)


def check_frame(kind: str, frame: object) -> list[str]:
    """Every contract issue of a ``kind`` frame (see ``SPECS``); empty when valid."""
    spec = SPECS[kind]
    if not isinstance(frame, pd.DataFrame):
        return [f"{kind}: expected a pandas DataFrame, got {type(frame).__name__}"]
    issues: list[str] = []
    missing = [c for c in spec.columns if c not in frame.columns]
    if missing:
        issues.append(f"{kind}: missing column(s) {', '.join(missing)}")
    duplicated = sorted(set(frame.columns[frame.columns.duplicated()]))
    if duplicated:
        issues.append(f"{kind}: duplicated column(s) {', '.join(map(str, duplicated))}")
        return issues
    if frame.empty:
        return issues

    if spec.key in frame.columns:
        ids = frame[spec.key].astype(str)
    else:
        ids = pd.Series(frame.index.astype(str), index=frame.index)

    def flag(column: str, mask: pd.Series, problem: str) -> None:
        mask = mask.fillna(False).astype(bool)
        if mask.any():
            examples = ", ".join(repr(i) for i in ids[mask].head(_EXAMPLES))
            issues.append(
                f"{kind}.{column}: {problem} in {int(mask.sum())} row(s) (e.g. {examples})"
            )

    present = [c for c in spec.columns if c in frame.columns]
    nulls = {c: frame[c].isna() for c in present}
    for column in present:
        flag(column, nulls[column], "missing value")

    numeric: set[str] = set()
    for column in [c for c in spec.integers if c in frame.columns]:
        series = frame[column]
        if types.is_integer_dtype(series) and not types.is_bool_dtype(series):
            numeric.add(column)
        else:
            issues.append(
                f"{kind}.{column}: expected an integer dtype, got {series.dtype}"
            )
    for column in [c for c in spec.numbers if c in frame.columns]:
        series = frame[column]
        if _is_number_dtype(series):
            numeric.add(column)
            flag(column, series.isin([float("inf"), float("-inf")]), "not finite")
        else:
            issues.append(
                f"{kind}.{column}: expected a numeric dtype, got {series.dtype}"
            )

    def valid(column: str) -> pd.Series:
        return ~nulls[column]

    for column in [c for c in spec.text if c in frame.columns]:
        flag(
            column,
            valid(column) & ~frame[column].map(_is_text),
            "not a non-empty string",
        )
    for column in [c for c in spec.tuples if c in frame.columns]:
        flag(
            column,
            valid(column) & ~frame[column].map(_is_str_tuple),
            "not a non-empty tuple of strings",
        )
    for column in [c for c in spec.positive if c in numeric]:
        flag(column, valid(column) & ~(frame[column] > 0), "not > 0")
    for column in [c for c in spec.non_negative if c in numeric]:
        flag(column, valid(column) & ~(frame[column] >= 0), "negative value")
    for column, (lo, hi) in spec.ranges.items():
        if column in numeric:
            flag(
                column,
                valid(column) & ~frame[column].between(lo, hi),
                f"outside [{lo:g}, {hi:g}]",
            )
    for low, high in spec.ordered:
        if low in numeric and high in numeric:
            flag(
                f"{low}/{high}",
                valid(low) & valid(high) & ~(frame[low] < frame[high]),
                f"{low} not < {high}",
            )
    for column in [c for c in spec.dates if c in frame.columns]:
        flag(column, valid(column) & ~frame[column].map(is_iso_date), "not an ISO date")
    for column in [c for c in spec.reliability if c in frame.columns]:
        flag(
            column,
            valid(column) & ~frame[column].map(is_reliability_code),
            f"not an admiralty code matching {RELIABILITY_PATTERN}",
        )
    if spec.key in frame.columns:
        flag(spec.key, frame[spec.key].duplicated(keep=False), "duplicate ID")
    return issues


def validate_frame(kind: str, frame: object) -> pd.DataFrame:
    """Return ``frame`` unchanged when it meets the contract, else raise."""
    issues = check_frame(kind, frame)
    if issues:
        raise DataContractError(issues)
    return frame


def check_dataset_info(info: object) -> list[str]:
    """Every contract issue of a dataset_info() mapping; empty when valid."""
    if not isinstance(info, Mapping):
        return [f"dataset_info: expected a mapping, got {type(info).__name__}"]
    issues = [
        f"dataset_info: missing key {k!r}" for k in DATASET_INFO_KEYS if k not in info
    ]
    issues += [
        f"dataset_info[{key!r}]: expected a non-empty string, got {value!r}"
        for key, value in info.items()
        if not _is_text(key) or not _is_text(value)
    ]
    as_of = info.get("as_of")
    if isinstance(as_of, str) and as_of and not is_iso_date(as_of):
        issues.append(f"dataset_info['as_of']: not an ISO date: {as_of!r}")
    return issues


def validate_dataset_info(info: object) -> dict[str, str]:
    """Return ``info`` as a dict when it meets the contract, else raise."""
    issues = check_dataset_info(info)
    if issues:
        raise DataContractError(issues)
    return dict(info)
