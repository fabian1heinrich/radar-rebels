"""SPECTRA: a deterministic, simulated AI deconfliction engine.

It proposes narrowed ranges or analyst flags for the remaining ambiguities; nothing
changes until an operator accepts a recommendation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from .core import (
    _BOUNDS,
    _DIM_LABEL,
    _DIMS,
    _NARROW_WINDOWS,
    _UNIT,
    MIN_INTERCEPTS,
    REC_COLUMNS,
    StepOutput,
    _empty_recs,
    _fmt,
    _groups,
    _set_bounds,
)
from .jobs import _THRESHOLD
from .metrics import _overlap, overlap_pairs
from .registry import register_job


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


AcceptSpec = None | str | Iterable[str]


@register_job(
    "spectra",
    "SPECTRA · AI deconfliction (simulated)",
    "Proposes narrowed ranges or analyst flags for the remaining ambiguities; "
    "nothing changes until an operator accepts a recommendation.",
    params=(_THRESHOLD,),
    order=90,
)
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
