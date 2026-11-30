"""Manual analyst overrides: the final, recorded step of a run."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from numbers import Real
from typing import Any

import pandas as pd

from .core import _DIMS, BOUND_FIELDS, StepOutput, _set_bounds
from .metrics import overlap_pairs, reannotate

OVERRIDES_KEY = "overrides"
OVERRIDES_NAME = "Analyst overrides"
OVERRIDES_VERSION = "1"
DETAIL_COLUMNS = ["mode_id", "field", "before", "after", "reason"]


@dataclass(frozen=True)
class Override:
    """Set one bound column of one mode to ``value``, with the analyst's reason."""

    mode_id: str
    field: str
    value: float
    reason: str

    def __post_init__(self) -> None:
        if self.field not in BOUND_FIELDS:
            raise ValueError(
                f"override field {self.field!r} must be one of {list(BOUND_FIELDS)}"
            )
        if isinstance(self.value, bool) or not isinstance(self.value, Real):
            raise ValueError(f"override value {self.value!r} must be a number")  # noqa: TRY004
        if not math.isfinite(float(self.value)):
            raise ValueError(f"override value {self.value!r} must be finite")
        object.__setattr__(self, "value", float(self.value))
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError(f"override of {self.mode_id} {self.field}: give a reason")
        if not isinstance(self.mode_id, str) or not self.mode_id:
            raise ValueError("override mode_id must be a non-empty string")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Override:
        extra = set(data) - {"mode_id", "field", "value", "reason"}
        if extra:
            raise ValueError(f"unknown override key(s): {sorted(extra)}")
        try:
            return cls(
                str(data["mode_id"]), str(data["field"]), data["value"], data["reason"]
            )
        except KeyError as exc:
            raise ValueError(f"override is missing {exc.args[0]!r}") from None


def coerce_overrides(
    items: Iterable[Override | Mapping[str, Any]],
) -> tuple[Override, ...]:
    return tuple(
        o if isinstance(o, Override) else Override.from_dict(o) for o in items or ()
    )


def apply_overrides(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    overrides: Iterable[Override | Mapping[str, Any]],
    *,
    threshold: float = 0.0,
    missing: str = "error",
) -> StepOutput:
    """Apply analyst overrides in order (a later one wins for the same field).

    Raises ValueError when a mode does not exist (unless ``missing="skip"``), when a
    reason is empty or when a dimension ends up with ``min >= max``. Recomputes the
    ambiguity columns if present and adds the text column ``analyst_override``.
    """
    items = coerce_overrides(overrides)
    if missing not in ("error", "skip"):
        raise ValueError("missing must be 'error' or 'skip'")
    known = set(modes["mode_id"])
    skipped = [o for o in items if o.mode_id not in known]
    if skipped and missing == "error":
        ids = sorted({o.mode_id for o in skipped})
        raise ValueError(f"override for unknown mode(s) {ids} (merged or not queried?)")
    items = tuple(o for o in items if o.mode_id in known)
    cur = modes.set_index("mode_id")
    boxes: dict[str, dict[str, float]] = {}
    rows: list[dict[str, Any]] = []
    for o in items:
        box = boxes.setdefault(
            o.mode_id, {c: float(cur.at[o.mode_id, c]) for c in BOUND_FIELDS}
        )
        rows.append(
            {
                "mode_id": o.mode_id,
                "field": o.field,
                "before": box[o.field],
                "after": o.value,
                "reason": o.reason.strip(),
            }
        )
        box[o.field] = o.value
    for mid, box in boxes.items():
        for _, _, lo, hi, _ in _DIMS:
            if not box[lo] < box[hi]:
                raise ValueError(
                    f"override of {mid} leaves {lo} {box[lo]:g} >= {hi} {box[hi]:g}"
                )
    out = _set_bounds(
        modes, {m: [b[c] for c in BOUND_FIELDS] for m, b in boxes.items()}
    )
    text: dict[str, list[str]] = {}
    for r in rows:
        text.setdefault(r["mode_id"], []).append(
            f"{r['field']} {r['before']:g} → {r['after']:g} ({r['reason']})"
        )
    old = out["analyst_override"].fillna("") if "analyst_override" in out else None
    add = ["; ".join(text.get(m, [])) for m in out["mode_id"]]
    out["analyst_override"] = (
        add
        if old is None
        else [
            f"{a}; {b}" if a and b else (a or b) for a, b in zip(old, add, strict=True)
        ]
    )
    out = reannotate(out, threshold)
    before_n = len(overlap_pairs(modes, threshold))
    after_n = len(overlap_pairs(out, threshold))
    summary = (
        f"Applied {len(rows)} analyst override{'s' if len(rows) != 1 else ''} to "
        f"{len(boxes)} mode{'s' if len(boxes) != 1 else ''}; ambiguous pairs "
        f"{before_n} → {after_n}."
    )
    if skipped:
        summary += f" Skipped {len(skipped)} for modes not in the data."
    details = pd.DataFrame(rows, columns=DETAIL_COLUMNS)
    return StepOutput(out, intercepts, summary, details)
