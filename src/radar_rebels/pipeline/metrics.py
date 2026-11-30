"""Ambiguous pairs (see the shared contract) and headline metrics."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .core import _BOUNDS, _DIMS, PAIR_COLUMNS, _empty_pairs, _median_span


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


def _annotate(modes: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """Add ``ambiguity_score``, ``ambiguous_with`` and ``ambiguous`` from ``pairs``."""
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


def reannotate(modes: pd.DataFrame, threshold: float = 0.0) -> pd.DataFrame:
    """Recompute the ambiguity columns if the table already carries them."""
    if "ambiguous" not in modes.columns:
        return modes
    return _annotate(modes, overlap_pairs(modes, threshold))
