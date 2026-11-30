"""Data-health report for a queried set of emitter modes and their intercepts.

Pure pandas / numpy, no Streamlit. Checks duplicate records, thin intercept
support, estimated outliers (IQR fences in log space for PW and PRI, the same
rule as the pipeline's outlier job), record age and source reliability (NATO
admiralty code such as ``B2``). ``last_observed`` and ``source_reliability``
are optional columns: without them the age and reliability checks are skipped
and reported as such. All data is SYNTHETIC / UNCLASSIFIED.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

IQR_K = 1.5
_CODE = re.compile(r"^\s*([A-Fa-f])\s*([1-6])\s*$")
# Severity order of the findings (lower sorts first).
_SEVERITY = {
    "no_intercepts": 0,
    "below_min": 1,
    "low_reliability": 2,
    "duplicates": 3,
    "stale": 4,
    "outliers": 5,
    "unrated": 6,
    "skipped": 7,
}
PER_MODE_COLUMNS = [
    "mode_id",
    "designator",
    "mode",
    "source",
    "intercepts",
    "outlier_share",
    "age_days",
    "source_reliability",
    "issues",
]


@dataclass(frozen=True)
class HealthReport:
    """Result of ``data_health``.

    ``summary``: modes, intercepts, duplicates (redundant records, i.e. records
    beyond the first per emitter + mode), modes_below_min_intercepts,
    estimated_outliers, stale, low_reliability (None when the column is
    missing), sources (record count per source), as_of (ISO date or None).
    ``per_mode``: one row per mode, ``issues`` a list of short strings.
    ``issues``: short human-readable findings, most severe first.
    """

    summary: dict[str, Any]
    per_mode: pd.DataFrame
    issues: list[str] = field(default_factory=list)


def parse_reliability(code: Any) -> tuple[str, int] | None:
    """``'B2'`` -> ``('B', 2)``; None for anything that is not an admiralty code."""
    if code is None or (not isinstance(code, str) and pd.isna(code)):
        return None
    match = _CODE.match(str(code))
    if not match:
        return None
    return match.group(1).upper(), int(match.group(2))


def is_low_reliability(code: Any, minimum: str = "C3") -> bool | None:
    """True when the source letter or the credibility digit is worse than
    ``minimum``; None when the code cannot be read."""
    parsed, floor = parse_reliability(code), parse_reliability(minimum)
    if floor is None:
        raise ValueError(f"invalid minimum reliability {minimum!r}")
    if parsed is None:
        return None
    return parsed[0] > floor[0] or parsed[1] > floor[1]


def _to_timestamp(value: Any) -> pd.Timestamp | None:
    if value is None:
        return None
    if isinstance(value, datetime | date | pd.Timestamp | str):
        ts = pd.to_datetime(value, errors="coerce")
        return None if pd.isna(ts) else pd.Timestamp(ts).tz_localize(None).normalize()
    return None


def _outlier_mask(group: pd.DataFrame, k: float) -> np.ndarray:
    """True for intercepts beyond the IQR fences of log(PW) or log(PRI)."""
    mask = np.zeros(len(group), dtype=bool)
    for col in ("pw_us", "pri_us"):
        if col not in group:
            continue
        x = pd.to_numeric(group[col], errors="coerce").to_numpy(dtype=float)
        v = np.log(np.maximum(x, 1e-12))
        finite = np.isfinite(x)
        if finite.sum() < 4:
            continue
        q1, q3 = np.percentile(v[finite], [25, 75])
        spread = k * (q3 - q1)
        mask |= finite & ((v < q1 - spread) | (v > q3 + spread))
    return mask


def _dup_key(modes: pd.DataFrame) -> pd.Series:
    if "emitter_id" in modes:
        base = modes["emitter_id"].astype(str)
    else:
        base = (
            modes.get("designator", pd.Series("", index=modes.index)).astype(str)
            + "|"
            + modes.get("label", pd.Series("", index=modes.index)).astype(str)
        )
    mode = modes.get("mode", pd.Series("", index=modes.index)).astype(str)
    return base + "|" + mode.str.strip().str.lower()


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def data_health(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame | None,
    *,
    as_of: Any = None,
    min_intercepts: int = 8,
    max_age_days: int = 730,
    min_reliability: str = "C3",
) -> HealthReport:
    """Data-health report for ``modes`` and their ``intercepts``.

    ``as_of`` (date, datetime or ISO string; normally ``dataset_info()['as_of']``)
    is the reference date for record age; when None the newest
    ``last_observed`` in ``modes`` is used.
    """
    if parse_reliability(min_reliability) is None:
        raise ValueError(f"invalid minimum reliability {min_reliability!r}")
    modes = modes.reset_index(drop=True) if modes is not None else pd.DataFrame()
    if "mode_id" not in modes:
        modes = modes.assign(mode_id=pd.Series(dtype=str))
    ids = modes["mode_id"].astype(str)
    icpt = intercepts if intercepts is not None else pd.DataFrame()
    if len(icpt) and "mode_id" in icpt:
        icpt = icpt.assign(mode_id=icpt["mode_id"].astype(str))
        icpt = icpt[icpt["mode_id"].isin(set(ids))]
    else:
        icpt = pd.DataFrame({"mode_id": pd.Series(dtype=str)})

    # intercept support and outliers
    counts = icpt.groupby("mode_id").size()
    n_icpt = ids.map(counts).fillna(0).astype(int)
    outliers = pd.Series(0, index=counts.index, dtype=int)
    for mode_id, group in icpt.groupby("mode_id"):
        if len(group) >= min_intercepts:
            outliers[mode_id] = int(_outlier_mask(group, IQR_K).sum())
    n_out = ids.map(outliers).fillna(0).astype(int)
    share = (n_out / n_icpt.where(n_icpt > 0)).fillna(0.0).round(4)

    # duplicates
    key = _dup_key(modes) if len(modes) else pd.Series(dtype=str)
    group_size = key.map(key.value_counts()) if len(modes) else key
    duplicates = int(len(key) - key.nunique()) if len(modes) else 0

    # age
    has_age = "last_observed" in modes
    observed = (
        pd.to_datetime(modes["last_observed"], errors="coerce")
        if has_age
        else pd.Series(pd.NaT, index=modes.index)
    )
    ref = _to_timestamp(as_of)
    if ref is None and has_age and observed.notna().any():
        ref = observed.max().normalize()
    age = (
        (ref - observed).dt.days.astype("Float64")
        if ref is not None and has_age
        else pd.Series(pd.NA, index=modes.index, dtype="Float64")
    )
    stale_mask = (age > max_age_days).fillna(False).astype(bool)

    # reliability
    has_rel = "source_reliability" in modes
    codes = (
        modes["source_reliability"].map(
            lambda c: (
                ""
                if c is None or (not isinstance(c, str) and pd.isna(c))
                else str(c).strip()
            )
        )
        if has_rel
        else pd.Series("", index=modes.index)
    )
    low = codes.map(lambda c: is_low_reliability(c, min_reliability))
    low_mask = low.eq(True)
    unrated_mask = low.isna() & has_rel

    # per-mode issues
    per_issues: list[list[str]] = []
    for i in range(len(modes)):
        found: list[str] = []
        n = int(n_icpt.iloc[i])
        if n == 0:
            found.append("no intercepts")
        elif n < min_intercepts:
            found.append(f"only {_plural(n, 'intercept')}")
        if low_mask.iloc[i]:
            found.append(f"low reliability ({codes.iloc[i]})")
        if len(modes) and int(group_size.iloc[i]) > 1:
            found.append("duplicate record")
        if stale_mask.iloc[i]:
            found.append(f"stale ({int(age.iloc[i]):,} days)")
        if float(share.iloc[i]) >= 0.05:
            found.append(f"{float(share.iloc[i]):.0%} outliers")
        if unrated_mask.iloc[i]:
            found.append("no reliability code")
        per_issues.append(found)

    def col(name: str) -> pd.Series:
        if name in modes:
            return modes[name].map(lambda v: "" if v is None else str(v))
        return pd.Series("", index=modes.index, dtype=str)

    per_mode = pd.DataFrame(
        {
            "mode_id": ids,
            "designator": col("designator"),
            "mode": col("mode"),
            "source": col("source"),
            "intercepts": n_icpt,
            "outlier_share": share.astype(float),
            "age_days": age,
            "source_reliability": codes,
            "issues": pd.Series(per_issues, index=modes.index, dtype=object),
        },
        columns=PER_MODE_COLUMNS,
    )

    below = int(((n_icpt > 0) & (n_icpt < min_intercepts)).sum())
    empty = int((n_icpt == 0).sum())
    summary: dict[str, Any] = {
        "modes": len(modes),
        "intercepts": len(icpt),
        "duplicates": duplicates,
        "modes_below_min_intercepts": below + empty,
        "estimated_outliers": int(n_out.sum()),
        "stale": int(stale_mask.sum()) if has_age and ref is not None else None,
        "low_reliability": int(low_mask.sum()) if has_rel else None,
        "sources": {
            str(k): int(v)
            for k, v in (
                modes["source"].astype(str).value_counts().sort_index().items()
                if "source" in modes
                else []
            )
        },
        "as_of": ref.date().isoformat() if ref is not None else None,
    }

    findings: list[tuple[int, str]] = []
    if empty:
        findings.append(
            (
                _SEVERITY["no_intercepts"],
                f"{_plural(empty, 'mode')} without intercepts: bounds cannot be refit",
            )
        )
    if below:
        findings.append(
            (
                _SEVERITY["below_min"],
                (
                    f"{_plural(below, 'mode')} with fewer than {min_intercepts} intercepts: "
                    "outlier removal and tightening skip them"
                ),
            )
        )
    if has_rel and low_mask.any():
        findings.append(
            (
                _SEVERITY["low_reliability"],
                (
                    f"{_plural(int(low_mask.sum()), 'record')} below reliability "
                    f"{min_reliability.upper()}"
                ),
            )
        )
    if duplicates:
        findings.append(
            (
                _SEVERITY["duplicates"],
                (
                    f"{_plural(duplicates, 'duplicate record')} (same emitter and mode "
                    "from several sources)"
                ),
            )
        )
    if has_age and ref is not None and stale_mask.any():
        findings.append(
            (
                _SEVERITY["stale"],
                (
                    f"{_plural(int(stale_mask.sum()), 'record')} older than "
                    f"{max_age_days:,} days (as of {ref.date().isoformat()})"
                ),
            )
        )
    if int(n_out.sum()):
        hit = int((share > 0).sum())
        findings.append(
            (
                _SEVERITY["outliers"],
                (
                    f"{_plural(int(n_out.sum()), 'intercept')} look like outliers "
                    f"(IQR k={IQR_K:g}, log PW / PRI) in {_plural(hit, 'mode')}"
                ),
            )
        )
    if has_rel and unrated_mask.any():
        findings.append(
            (
                _SEVERITY["unrated"],
                (
                    f"{_plural(int(unrated_mask.sum()), 'record')} without a valid "
                    "reliability code"
                ),
            )
        )
    if not has_age:
        findings.append(
            (_SEVERITY["skipped"], "No last_observed column: record age not checked")
        )
    if not has_rel:
        findings.append(
            (
                _SEVERITY["skipped"],
                "No source_reliability column: reliability not checked",
            )
        )
    findings.sort(key=lambda f: f[0])
    return HealthReport(
        summary=summary, per_mode=per_mode, issues=[text for _, text in findings]
    )
