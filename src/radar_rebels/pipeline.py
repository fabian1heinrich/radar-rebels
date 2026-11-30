"""Data-preparation pipeline for the mission data file (MDF) workflow.

Pure pandas / numpy, no Streamlit.  Jobs transform the ``modes`` and
``intercepts`` DataFrames of ``emitter_db``; ``run`` chains them, records
before/after metrics per step and an optional, simulated AI deconfliction step
whose recommendations an operator accepts or rejects.  ``build_manifest``
makes every run traceable.  All data is SYNTHETIC / UNCLASSIFIED.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

CLASSIFICATION = "SYNTHETIC / UNCLASSIFIED"
MANIFEST_SCHEMA = "radar-rebels/manifest/v1"
AI_ENGINE = "SPECTRA (simulated)"
MIN_INTERCEPTS = 8

# (short name, intercept column, min column, max column, unit)
_DIMS = (
    ("rf", "rf_mhz", "rf_min_mhz", "rf_max_mhz", "MHz"),
    ("pw", "pw_us", "pw_min_us", "pw_max_us", "µs"),
    ("pri", "pri_us", "pri_min_us", "pri_max_us", "µs"),
)
_BOUNDS = [c for d in _DIMS for c in d[2:4]]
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


@dataclass(frozen=True)
class Job:
    key: str
    name: str
    description: str
    defaults: Mapping[str, Any]


JOBS: dict[str, Job] = {
    j.key: j
    for j in (
        Job(
            "dedupe",
            "Merge duplicate records",
            "Collapses the same emitter mode recorded in several registers into one record "
            "with the union of the bounds, the highest revision and joined sources.",
            MappingProxyType({"rf_gap_mhz": 50.0}),
        ),
        Job(
            "outliers",
            "Remove outlier intercepts",
            "Drops spurious intercepts outside the IQR fences of each mode and shrinks the "
            "register bounds to the intercepts that remain.",
            MappingProxyType({"k": 1.5}),
        ),
        Job(
            "tighten",
            "Tighten parameter ranges",
            "Replaces the register RF, PW and PRI bounds by percentile bounds of the "
            "observed intercepts so modes stop claiming spectrum they never use.",
            MappingProxyType({"lower": 5.0, "upper": 95.0}),
        ),
        Job(
            "ambiguity",
            "Mark ambiguities",
            "Flags modes of different systems whose RF, PW and PRI ranges overlap, with a "
            "score and the list of conflicting modes.",
            MappingProxyType({"threshold": 0.0}),
        ),
        Job(
            "spectra",
            "SPECTRA · AI deconfliction (simulated)",
            "Proposes narrowed ranges or analyst flags for the remaining ambiguities; "
            "nothing changes until an operator accepts a recommendation.",
            MappingProxyType({"threshold": 0.0}),
        ),
    )
}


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


# ---------------------------------------------------------------- overlap


def _empty_pairs() -> pd.DataFrame:
    return pd.DataFrame({c: [] for c in PAIR_COLUMNS})


def _empty_recs() -> pd.DataFrame:
    return pd.DataFrame({c: [] for c in REC_COLUMNS})


def _overlap(a_min, a_max, b_min, b_max):
    """Per-dimension overlap fraction (intersection / shorter interval) and intersection."""
    lo = np.maximum(a_min, b_min)
    hi = np.minimum(a_max, b_max)
    inter = hi - lo
    shorter = np.minimum(a_max - a_min, b_max - b_min)
    frac = np.ones_like(inter, dtype=float)
    np.divide(inter, shorter, out=frac, where=shorter > 0)
    frac = np.where(inter < 0, 0.0, np.minimum(frac, 1.0))
    return frac, lo, hi


def overlap_pairs(modes: pd.DataFrame, threshold: float = 0.0) -> pd.DataFrame:
    """Ambiguous pairs of modes from different systems (see the shared contract)."""
    if len(modes) < 2:
        return _empty_pairs()
    m = modes.sort_values("mode_id").reset_index(drop=True)
    i, j = np.triu_indices(len(m), 1)
    system = m["system_id"].to_numpy()
    keep = system[i] != system[j]
    i, j = i[keep], j[keep]
    if not len(i):
        return _empty_pairs()
    b = {c: m[c].to_numpy(dtype=float) for c in _BOUNDS}
    out: dict[str, Any] = {}
    fracs, boxes = [], {}
    for name, _, lo_c, hi_c, _ in _DIMS:
        frac, lo, hi = _overlap(b[lo_c][i], b[hi_c][i], b[lo_c][j], b[hi_c][j])
        out[f"{name}_overlap"] = frac
        fracs.append(frac)
        boxes[lo_c], boxes[hi_c] = lo, hi
    score = fracs[0] * fracs[1] * fracs[2]
    hit = (score > 0) & (score >= threshold)
    ids = m["mode_id"].to_numpy()
    des = m["designator"].to_numpy()
    frame = pd.DataFrame(
        {
            "left_mode_id": ids[i],
            "right_mode_id": ids[j],
            "left_designator": des[i],
            "right_designator": des[j],
            **out,
            "score": score,
            **boxes,
        }
    )[hit]
    frame = frame.sort_values(
        ["score", "left_mode_id", "right_mode_id"], ascending=[False, True, True]
    )
    return frame[PAIR_COLUMNS].reset_index(drop=True)


def _median_span(modes: pd.DataFrame, lo: str, hi: str) -> float:
    if modes.empty:
        return 0.0
    return float((modes[hi] - modes[lo]).median())


def metrics(modes: pd.DataFrame, threshold: float = 0.0) -> dict[str, Any]:
    """Headline numbers for a modes table, as plain Python types."""
    pairs = overlap_pairs(modes, threshold)
    sys_of = dict(zip(modes["mode_id"], modes["system_id"], strict=True))
    conflict = {sys_of[m] for m in (*pairs["left_mode_id"], *pairs["right_mode_id"])}
    return {
        "modes": len(modes),
        "emitters": int(modes["emitter_id"].nunique()),
        "systems": int(modes["system_id"].nunique()),
        "ambiguous_pairs": len(pairs),
        "systems_in_conflict": len(conflict),
        "mean_score": float(pairs["score"].mean()) if len(pairs) else 0.0,
        "max_score": float(pairs["score"].max()) if len(pairs) else 0.0,
        "median_rf_span_mhz": _median_span(modes, "rf_min_mhz", "rf_max_mhz"),
        "median_pw_span_us": _median_span(modes, "pw_min_us", "pw_max_us"),
        "median_pri_span_us": _median_span(modes, "pri_min_us", "pri_max_us"),
    }


# ---------------------------------------------------------------- helpers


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


# ---------------------------------------------------------------- dedupe


def dedupe(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    *,
    rf_gap_mhz: float = 50.0,
) -> StepOutput:
    """Merge records of the same emitter and mode name (RF ranges at most ``rf_gap_mhz`` apart)."""
    rows = modes.reset_index(drop=True)
    remap: dict[str, str] = {}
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
            sub = rows.loc[cluster].sort_values(
                ["revision", "mode_id"], ascending=[False, True]
            )
            kept = sub.iloc[0]
            dropped = [str(x) for x in sub["mode_id"].iloc[1:]]
            vals = {}
            for _, _, lo_c, hi_c, _ in _DIMS:
                vals[lo_c] = float(sub[lo_c].min())
                vals[hi_c] = float(sub[hi_c].max())
            sources = list(dict.fromkeys(sorted(map(str, sub["source"]))))
            merged[str(kept["mode_id"])] = {
                **vals,
                "source": " + ".join(sources),
                "merged_from": tuple(dropped),
            }
            for d in dropped:
                remap[d] = str(kept["mode_id"])
            detail_rows.append(
                {
                    "emitter_id": emitter,
                    "mode": mode_name,
                    "designator": kept["designator"],
                    "kept_mode_id": str(kept["mode_id"]),
                    "merged_from": " / ".join(dropped),
                    "sources": " + ".join(sources),
                    "rf_span_before_mhz": float(
                        kept["rf_max_mhz"] - kept["rf_min_mhz"]
                    ),
                    "rf_span_after_mhz": vals["rf_max_mhz"] - vals["rf_min_mhz"],
                }
            )
    out = rows[~rows["mode_id"].isin(remap)].reset_index(drop=True)
    out["merged_from"] = [()] * len(out)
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
        new_inter["mode_id"] = new_inter["mode_id"].map(lambda m: remap.get(m, m))
    moved = int(intercepts["mode_id"].isin(remap).sum())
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
        ],
    )
    summary = (
        f"Merged {len(remap)} duplicate records into {len(merged)} modes "
        f"({len(rows)} → {len(out)} modes); {moved:,} intercepts remapped."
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


def _annotate(modes: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    out = modes.copy()
    score: dict[str, float] = {}
    others: dict[str, list[str]] = {}
    for left, right, s in zip(
        pairs["left_mode_id"], pairs["right_mode_id"], pairs["score"], strict=True
    ):
        for a, b in ((left, right), (right, left)):
            score[a] = max(score.get(a, 0.0), float(s))
            others.setdefault(a, []).append(b)
    out["ambiguity_score"] = out["mode_id"].map(score).fillna(0.0).astype(float)
    out["ambiguous_with"] = [tuple(sorted(others.get(m, []))) for m in out["mode_id"]]
    out["ambiguous"] = out["ambiguity_score"] > 0
    return out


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


# ------------------------------------------------------- SPECTRA (simulated)


def _box(row: Mapping[str, Any]) -> dict[str, float]:
    return {c: float(row[c]) for c in _BOUNDS}


def _score(a: Mapping[str, float], b: Mapping[str, float]) -> float:
    s = 1.0
    for _, _, lo, hi, _ in _DIMS:
        frac, _, _ = _overlap(a[lo], a[hi], b[lo], b[hi])
        s *= float(frac)
    return s


def _is_resolved(score: float, threshold: float) -> bool:
    return score <= 0.0 or score < threshold


def _window_bounds(
    x: np.ndarray, window: tuple[float, float], cur_lo: float, cur_hi: float
):
    lo, hi = np.percentile(x, list(window))
    return max(float(lo), cur_lo), min(float(hi), cur_hi)


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        self.parent[self.find(a)] = self.find(b)


def spectra_recommendations(
    modes: pd.DataFrame, intercepts: pd.DataFrame, threshold: float = 0.0
) -> pd.DataFrame:
    """Deterministic mock of an AI deconfliction engine (no ML, no randomness).

    Confidence means "how sure the engine is that the recommendation is right".

    * narrow: ``min(0.95, 0.35 + 0.35 * retained + 0.30 * min(1, margin / 0.15))`` where
      ``retained`` is the fraction of the mode's intercepts kept inside the narrowed
      window and ``margin = gap / (gap + narrowed width)`` is the separation from the
      other mode (about 0.9 for ~80 % retained with margin >= 0.15, about 0.6 for a
      marginal separation with margin ~0). A mode narrowed for several pairs gets the
      minimum of its parts.
    * flag: ``min(0.95, 0.55 + 0.4 * max_score)`` of the component's pairs; a deep overlap
      is clearly a real ambiguity.

    ``expected_effect`` is a short UI text; rec_ids are stable for identical inputs.
    """
    pairs = overlap_pairs(modes, threshold)
    if pairs.empty:
        return _empty_recs()
    info = modes.set_index("mode_id")
    boxes = {m: _box(info.loc[m]) for m in info.index}
    groups = _groups(intercepts)
    data = {
        m: {d[0]: intercepts[d[1]].to_numpy(dtype=float)[idx] for d in _DIMS}
        for m, idx in groups.items()
        if len(idx) >= MIN_INTERCEPTS and m in boxes
    }

    def desc(m: str) -> str:
        r = info.loc[m]
        return f"{r['designator']} {str(r['mode']).lower()} ({m})"

    # 1. per pair, the most confident single-mode narrowing that removes the overlap
    chosen: dict[
        str, dict[str, Any]
    ] = {}  # mode_id -> {dim: (window_idx, lo, hi)}, conf, partners
    for p in pairs.itertuples():
        best = None
        for m, o in (
            (p.left_mode_id, p.right_mode_id),
            (p.right_mode_id, p.left_mode_id),
        ):
            if m not in data:
                continue
            for dim, _, lo_c, hi_c, _ in _DIMS:
                x = data[m][dim]
                for w_idx, window in enumerate(_NARROW_WINDOWS):
                    lo, hi = _window_bounds(x, window, boxes[m][lo_c], boxes[m][hi_c])
                    trial = {**boxes[m], lo_c: lo, hi_c: hi}
                    if not _is_resolved(_score(trial, boxes[o]), threshold):
                        continue
                    retained = float(((x >= lo) & (x <= hi)).mean())
                    gap = max(lo - boxes[o][hi_c], boxes[o][lo_c] - hi, 0.0)
                    margin = gap / (gap + (hi - lo)) if gap + (hi - lo) > 0 else 0.0
                    conf = round(
                        min(
                            0.95, 0.35 + 0.35 * retained + 0.3 * min(1.0, margin / 0.15)
                        ),
                        3,
                    )
                    if best is None or conf > best[0]:
                        best = (conf, m, dim, w_idx, lo, hi, o)
                    break  # milder windows first; stricter ones only if needed
        if best is not None:
            conf, m, dim, w_idx, lo, hi, o = best
            entry = chosen.setdefault(m, {"dims": {}, "conf": [], "partners": set()})
            prev = entry["dims"].get(dim)
            if prev is None or w_idx > prev[0]:
                entry["dims"][dim] = (w_idx, lo, hi)
            entry["conf"].append(conf)
            entry["partners"].add(o)

    recs: list[dict[str, Any]] = []
    work = {m: dict(b) for m, b in boxes.items()}
    for m, entry in chosen.items():
        trial = dict(boxes[m])
        parts, windows = [], {}
        for dim, lo_c, hi_c in ((d[0], d[2], d[3]) for d in _DIMS):
            if dim not in entry["dims"]:
                continue
            w_idx, lo, hi = entry["dims"][dim]
            trial[lo_c], trial[hi_c] = lo, hi
            windows[dim] = list(_NARROW_WINDOWS[w_idx])
            w = _NARROW_WINDOWS[w_idx]
            parts.append(
                f"{_DIM_LABEL[dim]} to P{w[0]:g}–P{w[1]:g} ({_fmt(lo)}–{_fmt(hi)} {_UNIT[dim]})"
            )
        work[m] = trial
        mask = np.ones(len(groups[m]), dtype=bool)
        for dim in windows:
            lo_c, hi_c = next(d[2:4] for d in _DIMS if d[0] == dim)
            mask &= (data[m][dim] >= trial[lo_c]) & (data[m][dim] <= trial[hi_c])
        retained = float(mask.mean())
        resolved = sum(
            1
            for p in pairs.itertuples()
            if m in (p.left_mode_id, p.right_mode_id)
            and _is_resolved(
                _score(
                    trial,
                    boxes[p.right_mode_id if p.left_mode_id == m else p.left_mode_id],
                ),
                threshold,
            )
        )
        partners = ", ".join(
            sorted(info.loc[o, "designator"] for o in entry["partners"])
        )
        recs.append(
            {
                "action": "narrow",
                "mode_ids": (m,),
                "title": f"Narrow {desc(m)}",
                "rationale": (
                    f"Narrowing {desc(m)}: {', '.join(parts)} separates it from {partners}, "
                    f"resolving {resolved} ambiguous pair{'s' if resolved != 1 else ''} while keeping "
                    f"{retained:.0%} of its {len(groups[m]):,} intercepts."
                ),
                "confidence": min(entry["conf"]),
                "pairs_resolved": resolved,
                "expected_effect": f"Resolves {resolved} pair{'s' if resolved != 1 else ''}",
                "params": {"windows": windows},
            }
        )

    # 2. what narrowing cannot resolve is flagged for the analyst
    uf = _UnionFind()
    residual = []
    for p in pairs.itertuples():
        s = _score(work[p.left_mode_id], work[p.right_mode_id])
        if not _is_resolved(s, threshold):
            residual.append((p.left_mode_id, p.right_mode_id, s))
            uf.union(p.left_mode_id, p.right_mode_id)
    comps: dict[str, list[tuple[str, str, float]]] = {}
    for left, right, s in residual:
        comps.setdefault(uf.find(left), []).append((left, right, s))
    for plist in comps.values():
        ids = tuple(sorted({x for a, b, _ in plist for x in (a, b)}))
        worst = max(plist, key=lambda t: (t[2], t[0], t[1]))
        flags = {}
        for mid in ids:
            partners = sorted(
                {b if a == mid else a for a, b, _ in plist if mid in (a, b)}
            )
            flags[mid] = "Residual overlap with " + ", ".join(desc(x) for x in partners)
        recs.append(
            {
                "action": "flag",
                "mode_ids": ids,
                "title": f"Flag {len(plist)} unresolved overlap{'s' if len(plist) != 1 else ''} "
                f"({', '.join(sorted({info.loc[i, 'designator'] for i in ids}))})",
                "rationale": (
                    f"Narrowing to P20–P80 cannot separate {desc(worst[0])} from {desc(worst[1])} "
                    f"(residual score {worst[2]:.2f}); an analyst must set a priority rule in the MDF."
                ),
                "confidence": round(
                    min(0.95, 0.55 + 0.4 * max(t[2] for t in plist)), 3
                ),
                "expected_effect": "Kept as residual ambiguity; MDF priority rule required",
                "pairs_resolved": 0,
                "params": {"flags": flags},
            }
        )

    if not recs:
        return _empty_recs()
    frame = pd.DataFrame(recs)
    frame["_k"] = frame["mode_ids"].map(lambda t: t[0])
    frame = frame.sort_values(
        ["confidence", "action", "_k"], ascending=[False, True, True]
    )
    width = max(2, len(str(len(frame))))
    frame["rec_id"] = [f"R{i + 1:0{width}d}" for i in range(len(frame))]
    return frame[REC_COLUMNS].reset_index(drop=True)


def apply_recommendations(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    recs: pd.DataFrame,
    accepted: Iterable[str],
    threshold: float = 0.0,
) -> StepOutput:
    """Apply the accepted recommendations; rejected ones change nothing."""
    acc = set(accepted)
    unknown = acc - set(recs["rec_id"]) if len(recs) else acc
    if unknown:
        raise ValueError(f"unknown recommendation ids: {sorted(unknown)}")
    groups = _groups(intercepts)
    cur = modes.set_index("mode_id")
    new: dict[str, list[float]] = {}
    flags: dict[str, list[str]] = {}
    for r in recs.itertuples():
        if r.rec_id not in acc:
            continue
        if r.action == "narrow":
            (m,) = r.mode_ids
            box = new.get(m) or [float(cur.loc[m, c]) for c in _BOUNDS]
            for dim, window in r.params["windows"].items():
                k = next(n for n, d in enumerate(_DIMS) if d[0] == dim)
                col = _DIMS[k][1]
                lo, hi = _window_bounds(
                    intercepts[col].to_numpy(dtype=float)[groups[m]],
                    tuple(window),
                    box[2 * k],
                    box[2 * k + 1],
                )
                box[2 * k], box[2 * k + 1] = lo, hi
            new[m] = box
        else:
            for m, text in r.params["flags"].items():
                flags.setdefault(m, []).append(text)
    out = _set_bounds(modes, new)
    if flags:
        old = (
            out["analyst_flag"]
            if "analyst_flag" in out
            else pd.Series("", index=out.index)
        )
        add = out["mode_id"].map(lambda m: "; ".join(flags.get(m, [])))
        out["analyst_flag"] = [
            f"{a}; {b}" if a and b else (a or b)
            for a, b in zip(old.fillna(""), add, strict=True)
        ]
    before_n, after_n = (
        len(overlap_pairs(modes, threshold)),
        len(overlap_pairs(out, threshold)),
    )
    n_narrow = sum(
        1 for r in recs.itertuples() if r.rec_id in acc and r.action == "narrow"
    )
    n_flag = len(acc) - n_narrow
    details = recs[["rec_id", "action", "title", "confidence", "pairs_resolved"]].copy()
    details["decision"] = np.where(details["rec_id"].isin(acc), "accepted", "rejected")
    summary = (
        f"Operator accepted {len(acc)} of {len(recs)} recommendations "
        f"({n_narrow} narrowed, {n_flag} flagged); ambiguous pairs {before_n} → {after_n}."
    )
    return StepOutput(out, intercepts, summary, details)


# ---------------------------------------------------------------------- run

AcceptSpec = None | str | Iterable[str]


def spectra(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    *,
    threshold: float = 0.0,
    accept: AcceptSpec = None,
) -> tuple[StepOutput, pd.DataFrame, tuple[str, ...]]:
    recs = spectra_recommendations(modes, intercepts, threshold)
    ids = _resolve_accept(recs, accept)
    return apply_recommendations(modes, intercepts, recs, ids, threshold), recs, ids


def _resolve_accept(recs: pd.DataFrame, accept: AcceptSpec) -> tuple[str, ...]:
    all_ids = tuple(recs["rec_id"]) if len(recs) else ()
    if accept is None:
        return ()
    if isinstance(accept, str):
        if accept != "all":
            raise ValueError("accept must be None, 'all' or an iterable of rec_ids")
        return all_ids
    ids = tuple(dict.fromkeys(accept))
    bad = [i for i in ids if i not in all_ids]
    if bad:
        raise ValueError(f"unknown recommendation ids: {bad}")
    return tuple(i for i in all_ids if i in ids)


_RUNNERS: dict[str, Callable[..., StepOutput]] = {
    "dedupe": dedupe,
    "outliers": outliers,
    "tighten": tighten,
    "ambiguity": ambiguity,
}


def _plan(
    steps: Sequence[tuple[str, Mapping[str, Any]]],
) -> list[tuple[str, dict[str, Any]]]:
    seen: dict[str, dict[str, Any]] = {}
    for key, params in steps:
        if key not in JOBS:
            raise ValueError(f"unknown job {key!r}; known jobs: {', '.join(JOBS)}")
        if key in seen:
            raise ValueError(f"job {key!r} given more than once")
        extra = set(params) - set(JOBS[key].defaults)
        if extra:
            raise ValueError(f"unknown parameter(s) for {key!r}: {sorted(extra)}")
        seen[key] = {**JOBS[key].defaults, **params}
    return [(k, seen[k]) for k in JOBS if k in seen]


def _run_plan(modes, intercepts, plan, accept, clock, with_ai):
    log: list[StepRecord] = []
    thr = next((p["threshold"] for k, p in plan if k == "ambiguity"), 0.0)
    cur_m, cur_i = modes, intercepts
    m_now = metrics(cur_m, thr)
    recs, accepted = _empty_recs(), ()
    for key, params in plan:
        if key == "spectra" and not with_ai:
            continue
        t0 = clock()
        if key == "spectra":
            out, recs, accepted = spectra(cur_m, cur_i, accept=accept, **params)
            if "ambiguous" in out.modes.columns:
                out.modes = _annotate(out.modes, overlap_pairs(out.modes, thr))
        else:
            out = _RUNNERS[key](cur_m, cur_i, **params)
        ms = round((clock() - t0) * 1000.0, 3)
        cur_m, cur_i = out.modes, out.intercepts
        m_next = metrics(cur_m, thr)
        log.append(
            StepRecord(
                key,
                JOBS[key].name,
                dict(params),
                out.summary,
                m_now,
                m_next,
                out.details,
                ms,
            )
        )
        m_now = m_next
    return cur_m, cur_i, log, recs, accepted, thr


def run(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    steps: Sequence[tuple[str, Mapping[str, Any]]],
    *,
    accept: AcceptSpec = None,
    clock: Callable[[], float] = time.perf_counter,
) -> PipelineResult:
    """Run jobs in canonical order; ``accept`` only matters for the ``spectra`` step."""
    plan = _plan(steps)
    m, i, log, recs, accepted, thr = _run_plan(
        modes, intercepts, plan, accept, clock, True
    )
    return PipelineResult(
        prepared=m,
        intercepts=i,
        log=log,
        pairs_before=overlap_pairs(modes, thr),
        pairs_after=overlap_pairs(m, thr),
        metrics_before=metrics(modes, thr),
        metrics_after=metrics(m, thr),
        recommendations=recs,
        accepted=accepted,
    )


def preview_recommendations(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    steps: Sequence[tuple[str, Mapping[str, Any]]],
) -> pd.DataFrame:
    """Run the non-AI steps and return the SPECTRA recommendations for review."""
    plan = _plan(steps)
    m, i, *_ = _run_plan(modes, intercepts, plan, None, time.perf_counter, False)
    spectra_params = dict(
        next((p for k, p in plan if k == "spectra"), JOBS["spectra"].defaults)
    )
    return spectra_recommendations(m, i, spectra_params["threshold"])


# --------------------------------------------------------------- provenance


def csv_bytes(df: pd.DataFrame) -> bytes:
    """Deterministic UTF-8 CSV; tuple / list cells are joined with ' / '."""
    out = df.copy()
    for col in out.columns:
        if (
            out[col].dtype == object
            and out[col].map(lambda v: isinstance(v, tuple | list)).any()
        ):
            out[col] = out[col].map(
                lambda v: " / ".join(map(str, v)) if isinstance(v, tuple | list) else v
            )
    buf = io.StringIO()
    out.to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue().encode("utf-8")


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, pd.DataFrame):
        return _jsonable(obj.to_dict(orient="records"))
    if isinstance(obj, Mapping):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, tuple | list | set | frozenset):
        items = sorted(obj) if isinstance(obj, set | frozenset) else obj
        return [_jsonable(v) for v in items]
    if isinstance(obj, np.generic):
        return _jsonable(obj.item())
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else obj
    if isinstance(obj, datetime):
        return obj.isoformat()
    if obj is None or isinstance(obj, str | int | bool):
        return obj
    return str(obj)


def build_manifest(
    *,
    dataset: Mapping[str, Any],
    scope: Mapping[str, Any],
    result: PipelineResult,
    prepared_csv: bytes,
    operator: str | None = None,
    app_version: str,
    now: datetime | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Provenance record for one run (JSON-ready, see ``manifest_bytes``)."""
    now = now or datetime.now(UTC)
    created = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    csv_sha = hashlib.sha256(prepared_csv).hexdigest()
    steps = [
        {
            "job": s.job,
            "name": s.name,
            "params": _jsonable(s.params),
            "summary": s.summary,
            "before": _jsonable(s.before),
            "after": _jsonable(s.after),
            "duration_ms": s.duration_ms,
        }
        for s in result.log
    ]
    scope_out = {
        "region_id": scope.get("region_id"),
        "eob_ids": list(scope.get("eob_ids") or []),
        "query_origin": scope.get("query_origin", "selection"),
        "custom_sql": scope.get("custom_sql"),
    }
    if run_id is None:
        seed = json.dumps(
            _jsonable(
                {
                    "dataset": dataset,
                    "scope": scope_out,
                    "steps": [(s["job"], s["params"]) for s in steps],
                    "accepted": result.accepted,
                    "csv": csv_sha,
                    "created": created,
                }
            ),
            sort_keys=True,
        )
        run_id = "RR-" + hashlib.sha256(seed.encode()).hexdigest()[:12].upper()
    recs = result.recommendations
    all_ids = list(recs["rec_id"]) if len(recs) else []
    return {
        "schema": MANIFEST_SCHEMA,
        "run_id": run_id,
        "created_utc": created,
        "classification": CLASSIFICATION,
        "app_version": app_version,
        "operator": operator,
        "dataset": _jsonable(dataset),
        "scope": _jsonable(scope_out),
        "steps": steps,
        "ai": {
            "engine": AI_ENGINE,
            "recommendations": _jsonable(recs),
            "accepted": list(result.accepted),
            "rejected": [i for i in all_ids if i not in result.accepted],
        },
        "metrics": {
            "before": _jsonable(result.metrics_before),
            "after": _jsonable(result.metrics_after),
        },
        "outputs": {
            "prepared_csv": {
                "sha256": csv_sha,
                "bytes": len(prepared_csv),
                "rows": len(result.prepared),
                "columns": [str(c) for c in result.prepared.columns],
            }
        },
    }


def manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    """Indented, key-sorted UTF-8 JSON with a trailing newline."""
    return (
        json.dumps(_jsonable(manifest), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
