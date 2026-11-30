"""Built-in data-preparation jobs: stale, dedupe, outliers, tighten, ambiguity."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from .core import (
    _BOUNDS,
    _DIMS,
    MIN_INTERCEPTS,
    StepOutput,
    _groups,
    _set_bounds,
    _span_phrase,
    _spans,
)
from .metrics import _annotate, overlap_pairs
from .registry import Param, register_job

# ---------------------------------------------------------- data quality

RELIABILITY_LETTERS = "ABCDEF"  # source reliability, A best
CREDIBILITY_DIGITS = "123456"  # information credibility, 1 best
RELIABILITY_CODES = tuple(
    a + d for a in RELIABILITY_LETTERS for d in CREDIBILITY_DIGITS
)
_WORST = (len(RELIABILITY_LETTERS), len(CREDIBILITY_DIGITS))


def reliability_rank(code: Any) -> tuple[int, int] | None:
    """``(letter, digit)`` ranks of a NATO admiralty code, 0 = best; None if invalid."""
    if not isinstance(code, str):
        return None
    c = code.strip().upper()
    if len(c) != 2 or c[0] not in RELIABILITY_LETTERS or c[1] not in CREDIBILITY_DIGITS:
        return None
    return RELIABILITY_LETTERS.index(c[0]), CREDIBILITY_DIGITS.index(c[1])


def _dates(modes: pd.DataFrame) -> pd.Series:
    if "last_observed" not in modes.columns:
        return pd.Series(pd.NaT, index=modes.index, dtype="datetime64[ns]")
    return pd.to_datetime(modes["last_observed"], errors="coerce", format="mixed")


def resolve_as_of(
    modes: pd.DataFrame, context: Mapping[str, Any] | None = None
) -> str | None:
    """Reference date: ``context['as_of']``, else the newest ``last_observed``."""
    given = (context or {}).get("as_of")
    if given:
        ts = pd.to_datetime(str(given), errors="coerce")
        if pd.isna(ts):
            raise ValueError(f"as_of {given!r} is not a date")
        return ts.strftime("%Y-%m-%d")
    dates = _dates(modes).dropna()
    return dates.max().strftime("%Y-%m-%d") if len(dates) else None


@register_job(
    "stale",
    "Flag stale or unreliable records",
    "Flags records last observed too long before the dataset date and records whose "
    "source reliability (A–F) or information credibility (1–6) is worse than the "
    "minimum, so dedupe can prefer the better record and analysts can review them.",
    params=(
        Param(
            "max_age_days",
            "int",
            730,
            "Maximum age (days)",
            help="Records last observed more than this many days before the dataset "
            "reference date are flagged as stale.",
            min=0,
            max=36500,
            step=30,
        ),
        Param(
            "min_reliability",
            "choice",
            "C3",
            "Minimum reliability",
            help="NATO admiralty code. A record whose letter or digit is worse "
            "(A best, F worst; 1 best, 6 worst) is flagged as low reliability.",
            choices=RELIABILITY_CODES,
        ),
    ),
    order=5,
)
def stale(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    *,
    max_age_days: int = 730,
    min_reliability: str = "C3",
    context: Mapping[str, Any] | None = None,
) -> StepOutput:
    """Add ``age_days``, ``stale``, ``low_reliability`` and ``quality_flag``."""
    floor = reliability_rank(min_reliability)
    if floor is None:
        raise ValueError(f"min_reliability {min_reliability!r} is not a code like 'C3'")
    if max_age_days < 0:
        raise ValueError("max_age_days must be >= 0")
    out = modes.copy()
    notes: list[str] = []
    has_dates = "last_observed" in out.columns
    has_rel = "source_reliability" in out.columns
    as_of = resolve_as_of(out, context)
    if has_dates and as_of is not None:
        age = (pd.Timestamp(as_of) - _dates(out)).dt.days
        out["age_days"] = age.astype("Int64")
        is_stale = (age > max_age_days).fillna(False).astype(bool)
    else:
        out["age_days"] = pd.array([pd.NA] * len(out), dtype="Int64")
        is_stale = pd.Series(False, index=out.index)
        notes.append("no last_observed column: age not checked")
    if has_rel:
        ranks = out["source_reliability"].map(reliability_rank)
        low = ranks.map(
            lambda r: r is None or r[0] > floor[0] or r[1] > floor[1]
        ).astype(bool)
    else:
        ranks = pd.Series([None] * len(out), index=out.index, dtype=object)
        low = pd.Series(False, index=out.index)
        notes.append("no source_reliability column: reliability not checked")
    out["stale"] = is_stale.to_numpy()
    out["low_reliability"] = low.to_numpy()
    flags = []
    for ix in out.index:
        parts = []
        if out.at[ix, "stale"]:
            parts.append(f"stale: {int(out.at[ix, 'age_days'])} d > {max_age_days} d")
        if out.at[ix, "low_reliability"]:
            code = out.at[ix, "source_reliability"]
            parts.append(
                f"low reliability: {code} worse than {min_reliability}"
                if ranks[ix] is not None
                else "low reliability: no valid code"
            )
        flags.append("; ".join(parts))
    out["quality_flag"] = flags
    flagged = out[out["stale"] | out["low_reliability"]]
    cols = [
        c
        for c in (
            "mode_id",
            "designator",
            "mode",
            "source",
            "last_observed",
            "age_days",
            "source_reliability",
            "quality_flag",
        )
        if c in out.columns
    ]
    details = flagged[cols].reset_index(drop=True)
    summary = (
        f"Flagged {len(flagged)} of {len(out)} records: {int(out['stale'].sum())} stale "
        f"(> {max_age_days} days before {as_of or 'n/a'}), "
        f"{int(out['low_reliability'].sum())} below reliability {min_reliability}."
    )
    if notes:
        summary += " Note: " + "; ".join(notes) + "."
    return StepOutput(out, intercepts, summary, details)


# ---------------------------------------------------------------- dedupe


def _preference_key(row: pd.Series, date: pd.Timestamp) -> tuple:
    """Sort key: better reliability, then newer observation, then higher revision."""
    rank = reliability_rank(row.get("source_reliability")) or _WORST
    newest = -date.value if not pd.isna(date) else float("inf")
    revision = row.get("revision")
    revision = (
        -float(revision) if revision is not None and not pd.isna(revision) else 0.0
    )
    return (rank, newest, revision, str(row["mode_id"]))


def _clearly_better(primary: pd.Series, other: pd.Series) -> str | None:
    """Why ``primary`` replaces ``other`` outright, or None when both count."""
    if bool(other.get("stale", False)) and not bool(primary.get("stale", False)):
        return f"{other['mode_id']} is stale"
    p = reliability_rank(primary.get("source_reliability"))
    o = reliability_rank(other.get("source_reliability"))
    if p is not None and o is not None and p[0] < o[0]:
        return (
            f"better source reliability than {other['mode_id']} "
            f"({primary['source_reliability']} vs {other['source_reliability']})"
        )
    return None


@register_job(
    "dedupe",
    "Merge duplicate records",
    "Collapses the same emitter mode recorded in several registers into one record. "
    "The better record (source reliability, then recency, then revision) is kept; a "
    "clearly better record replaces stale or less reliable duplicates, otherwise the "
    "bounds are the union.",
    params=(
        Param(
            "rf_gap_mhz",
            "float",
            50.0,
            "RF gap (MHz)",
            help="Records of the same emitter and mode name whose RF ranges are at "
            "most this far apart are treated as duplicates.",
            min=0.0,
            max=10000.0,
            step=5.0,
        ),
    ),
    order=10,
    version="2",
)
def dedupe(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    *,
    rf_gap_mhz: float = 50.0,
) -> StepOutput:
    """Merge records of the same emitter and mode name (RF ranges at most ``rf_gap_mhz`` apart)."""
    rows = modes.reset_index(drop=True)
    dates = _dates(rows)
    remap: dict[str, str] = {}
    dropped_ids: set[str] = set()
    merged: dict[str, dict[str, Any]] = {}
    detail_rows: list[dict[str, Any]] = []
    for (emitter, mode_name), grp in rows.groupby(["emitter_id", "mode"], sort=False):
        if len(grp) < 2:
            continue
        clusters: list[list[int]] = []
        lo_hi: list[tuple[float, float]] = []
        for ix in grp.sort_values(["rf_min_mhz", "mode_id"]).index:
            lo, hi = rows.at[ix, "rf_min_mhz"], rows.at[ix, "rf_max_mhz"]
            if clusters and lo - lo_hi[-1][1] <= rf_gap_mhz:
                clusters[-1].append(ix)
                lo_hi[-1] = (min(lo_hi[-1][0], lo), max(lo_hi[-1][1], hi))
            else:
                clusters.append([ix])
                lo_hi.append((lo, hi))
        for cluster in clusters:
            if len(cluster) < 2:
                continue
            ranked = sorted(
                cluster, key=lambda i: _preference_key(rows.loc[i], dates[i])
            )
            kept = rows.loc[ranked[0]]
            kept_id = str(kept["mode_id"])
            included, reasons, excluded = [ranked[0]], [], []
            for i in ranked[1:]:
                why = _clearly_better(kept, rows.loc[i])
                if why:
                    reasons.append(why)
                    excluded.append(str(rows.at[i, "mode_id"]))
                else:
                    included.append(i)
            sub = rows.loc[included]
            others = [str(rows.at[i, "mode_id"]) for i in ranked[1:]]
            vals = {}
            for _, _, lo_c, hi_c, _ in _DIMS:
                vals[lo_c] = float(sub[lo_c].min())
                vals[hi_c] = float(sub[hi_c].max())
            sources = list(dict.fromkeys(sorted(map(str, sub["source"]))))
            if not excluded:
                basis = "union"
            else:
                basis = f"preferred {kept_id}: " + "; ".join(reasons)
                if len(included) > 1:
                    joined = ", ".join(str(rows.at[i, "mode_id"]) for i in included[1:])
                    basis += f"; union with {joined}"
            merged[kept_id] = {
                **vals,
                "source": " + ".join(sources),
                "merged_from": tuple(others),
                "merge_basis": basis,
            }
            for d in others:
                if d in excluded:
                    dropped_ids.add(d)
                else:
                    remap[d] = kept_id
            detail_rows.append(
                {
                    "emitter_id": emitter,
                    "mode": mode_name,
                    "designator": kept["designator"],
                    "kept_mode_id": kept_id,
                    "merged_from": " / ".join(others),
                    "sources": " + ".join(sources),
                    "rf_span_before_mhz": float(
                        kept["rf_max_mhz"] - kept["rf_min_mhz"]
                    ),
                    "rf_span_after_mhz": vals["rf_max_mhz"] - vals["rf_min_mhz"],
                    "merge_basis": basis,
                    "intercepts_dropped": int(
                        intercepts["mode_id"].isin(excluded).sum()
                    ),
                }
            )
    gone = set(remap) | dropped_ids
    out = rows[~rows["mode_id"].isin(gone)].reset_index(drop=True)
    out["merged_from"] = [()] * len(out)
    out["merge_basis"] = ""
    new_inter = intercepts.copy()
    if merged:
        out = _set_bounds(out, {k: [v[c] for c in _BOUNDS] for k, v in merged.items()})
        out["source"] = (
            out["mode_id"]
            .map({k: v["source"] for k, v in merged.items()})
            .where(out["mode_id"].isin(merged), out["source"])
        )
        out["merged_from"] = [
            merged.get(m, {}).get("merged_from", ()) for m in out["mode_id"]
        ]
        out["merge_basis"] = [
            merged.get(m, {}).get("merge_basis", "") for m in out["mode_id"]
        ]
        if dropped_ids:
            new_inter = new_inter[~new_inter["mode_id"].isin(dropped_ids)]
            new_inter = new_inter.reset_index(drop=True)
        new_inter["mode_id"] = new_inter["mode_id"].map(lambda m: remap.get(m, m))
    moved = int(intercepts["mode_id"].isin(remap).sum())
    dropped_n = int(intercepts["mode_id"].isin(dropped_ids).sum())
    details = pd.DataFrame(
        detail_rows,
        columns=[
            "emitter_id",
            "mode",
            "designator",
            "kept_mode_id",
            "merged_from",
            "sources",
            "rf_span_before_mhz",
            "rf_span_after_mhz",
            "merge_basis",
            "intercepts_dropped",
        ],
    )
    n_pref = sum(1 for v in merged.values() if v["merge_basis"] != "union")
    summary = (
        f"Merged {len(gone)} duplicate records into {len(merged)} modes "
        f"({len(rows)} → {len(out)} modes); {moved:,} intercepts remapped"
        + (
            f"; {n_pref} merges kept the clearly better record only "
            f"({dropped_n:,} intercepts of the other records dropped)."
            if n_pref
            else "."
        )
    )
    return StepOutput(out, new_inter, summary, details)


# ------------------------------------------------- outliers and tightening


def _log_safe(a: np.ndarray) -> np.ndarray:
    return np.log(np.maximum(a, 1e-12))


def _bounds_from_mask(
    modes: pd.DataFrame, intercepts: pd.DataFrame, keep: np.ndarray, groups
) -> dict[str, list[float]]:
    new: dict[str, list[float]] = {}
    for mid, idx in groups.items():
        sel = idx[keep[idx]]
        if not len(sel):
            continue
        vals: list[float] = []
        for _, col, *_ in _DIMS:
            x = intercepts[col].to_numpy(dtype=float)[sel]
            vals += [float(x.min()), float(x.max())]
        new[mid] = vals
    return new


def _stat_details(
    before: pd.DataFrame, after: pd.DataFrame, counts: pd.DataFrame
) -> pd.DataFrame:
    sb, sa = _spans(before, counts["mode_id"]), _spans(after, counts["mode_id"])
    det = counts.copy()
    for d in ("rf", "pw", "pri"):
        det[f"{d}_span_before"] = sb[d]
        det[f"{d}_span_after"] = sa[d]
    return det


@register_job(
    "outliers",
    "Remove outlier intercepts",
    "Drops spurious intercepts outside the IQR fences of each mode and shrinks the "
    "register bounds to the intercepts that remain.",
    params=(
        Param(
            "k",
            "float",
            1.5,
            "Outlier fence (IQR k)",
            help="Intercepts more than k inter-quartile ranges outside the quartiles "
            "of their mode are dropped.",
            min=0.0,
            max=10.0,
            step=0.1,
        ),
    ),
    order=20,
)
def outliers(
    modes: pd.DataFrame, intercepts: pd.DataFrame, *, k: float = 1.5
) -> StepOutput:
    """Drop intercepts beyond the IQR fences of their mode, then refit the bounds."""
    if k < 0:
        raise ValueError("k must be >= 0")
    groups = _groups(intercepts)
    keep = np.ones(len(intercepts), dtype=bool)
    cols = {d[0]: intercepts[d[1]].to_numpy(dtype=float) for d in _DIMS}
    for idx in groups.values():
        if len(idx) < MIN_INTERCEPTS:
            continue
        for name, x in cols.items():
            v = x[idx] if name == "rf" else _log_safe(x[idx])
            q1, q3 = np.percentile(v, [25, 75])
            keep[idx] &= (v >= q1 - k * (q3 - q1)) & (v <= q3 + k * (q3 - q1))
    return _finish_refit(
        modes, intercepts, groups, keep, drop_rows=True, label=f"IQR fences (k={k:g})"
    )


def tighten(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    *,
    lower: float = 5.0,
    upper: float = 95.0,
) -> StepOutput:
    """Set bounds to the ``lower``..``upper`` percentiles of each mode's intercepts."""
    if not 0 <= lower < upper <= 100:
        raise ValueError("need 0 <= lower < upper <= 100")
    groups = _groups(intercepts)
    new: dict[str, list[float]] = {}
    for mid, idx in groups.items():
        if len(idx) < MIN_INTERCEPTS:
            continue
        vals: list[float] = []
        for _, col, *_ in _DIMS:
            x = intercepts[col].to_numpy(dtype=float)[idx]
            vals += [float(p) for p in np.percentile(x, [lower, upper])]
        new[mid] = vals
    out = _set_bounds(modes, new)
    counts = _count_frame(modes, groups, None)
    details = _stat_details(modes, out, counts)
    short = int((counts["intercepts_before"] < MIN_INTERCEPTS).sum())
    details["note"] = np.where(
        details["intercepts_before"] < MIN_INTERCEPTS,
        f"< {MIN_INTERCEPTS} intercepts: register bounds kept",
        "",
    )
    summary = (
        f"Bounds set to P{lower:g}–P{upper:g} of the intercepts for {len(new)} modes; "
        f"{_span_phrase(modes, out)}"
        + (
            f"; {short} modes kept register bounds (< {MIN_INTERCEPTS} intercepts)."
            if short
            else "."
        )
    )
    return StepOutput(out, intercepts, summary, details)


@register_job(
    "tighten",
    "Tighten parameter ranges",
    "Replaces the register RF, PW and PRI bounds by percentile bounds of the "
    "observed intercepts so modes stop claiming spectrum they never use.",
    params=(
        Param(
            "percentiles",
            "range",
            (5.0, 95.0),
            "Tighten percentiles",
            help="Lower and upper percentile of each mode's intercepts that become "
            "its new bounds.",
            min=0.0,
            max=100.0,
            step=1.0,
        ),
    ),
    order=30,
    aliases={"lower": ("percentiles", 0), "upper": ("percentiles", 1)},
)
def _tighten_job(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    *,
    percentiles: tuple[float, float] = (5.0, 95.0),
) -> StepOutput:
    lower, upper = percentiles
    return tighten(modes, intercepts, lower=lower, upper=upper)


def _count_frame(modes: pd.DataFrame, groups, keep: np.ndarray | None) -> pd.DataFrame:
    rows = []
    for mid, des, name in zip(
        modes["mode_id"], modes["designator"], modes["mode"], strict=True
    ):
        idx = groups.get(mid, np.empty(0, dtype=int))
        kept = int(keep[idx].sum()) if keep is not None else len(idx)
        rows.append(
            {
                "mode_id": mid,
                "designator": des,
                "mode": name,
                "intercepts_before": len(idx),
                "intercepts_kept": kept,
                "intercepts_removed": len(idx) - kept,
            }
        )
    return pd.DataFrame(rows)


def _finish_refit(
    modes, intercepts, groups, keep, *, drop_rows: bool, label: str
) -> StepOutput:
    eligible = {m: i for m, i in groups.items() if len(i) >= MIN_INTERCEPTS}
    new = _bounds_from_mask(modes, intercepts, keep, eligible)
    out = _set_bounds(modes, new)
    counts = _count_frame(modes, groups, keep)
    out = out.merge(
        counts[["mode_id", "intercepts_kept", "intercepts_removed"]],
        on="mode_id",
        how="left",
    )
    out["intercepts_kept"] = out["intercepts_kept"].astype(int)
    out["intercepts_removed"] = out["intercepts_removed"].astype(int)
    details = _stat_details(modes, out, counts)
    details["note"] = np.where(
        details["intercepts_before"] < MIN_INTERCEPTS,
        f"< {MIN_INTERCEPTS} intercepts: register bounds kept",
        "",
    )
    new_inter = intercepts[keep].reset_index(drop=True) if drop_rows else intercepts
    removed = int((~keep).sum())
    short = int((counts["intercepts_before"] < MIN_INTERCEPTS).sum())
    summary = (
        f"Removed {removed:,} of {len(intercepts):,} intercepts "
        f"({removed / max(len(intercepts), 1):.1%}) beyond {label}; {_span_phrase(modes, out)}"
        + (
            f"; {short} modes kept register bounds (< {MIN_INTERCEPTS} intercepts)."
            if short
            else "."
        )
    )
    return StepOutput(out, new_inter, summary, details)


# ---------------------------------------------------------------- ambiguity

_THRESHOLD = Param(
    "threshold",
    "float",
    0.0,
    "Ambiguity threshold (score)",
    help="Pairs whose overlap score (RF × PW × PRI overlap, 0–1) is below this "
    "threshold are not counted as ambiguous; 0 flags any 3-D overlap.",
    min=0.0,
    max=1.0,
    step=0.05,
)


@register_job(
    "ambiguity",
    "Mark ambiguities",
    "Flags modes of different systems whose RF, PW and PRI ranges overlap, with a "
    "score and the list of conflicting modes.",
    params=(_THRESHOLD,),
    order=40,
)
def ambiguity(
    modes: pd.DataFrame, intercepts: pd.DataFrame, *, threshold: float = 0.0
) -> StepOutput:
    """Annotate each mode with its worst overlap score and the modes it conflicts with."""
    pairs = overlap_pairs(modes, threshold)
    out = _annotate(modes, pairs)
    n_sys = len(set(out.loc[out["ambiguous"], "system_id"]))
    peak = float(pairs["score"].max()) if len(pairs) else 0.0
    summary = (
        f"Found {len(pairs)} ambiguous pairs across {n_sys} systems; "
        f"{int(out['ambiguous'].sum())} of {len(out)} modes affected; peak score {peak:.2f}."
    )
    details = pairs[
        [
            "left_mode_id",
            "right_mode_id",
            "left_designator",
            "right_designator",
            "score",
        ]
    ]
    return StepOutput(out, intercepts, summary, details.reset_index(drop=True))
