"""Altair charts that make spectral overlap between emitter modes visible.

Every mode is a box in a two-dimensional parameter plane (RF x PW by default).
Ambiguous pairs are drawn as their intersection box in alert red on top.
All data is inlined; nothing is fetched at render time.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import altair as alt
import pandas as pd

ALERT_RED = "#ff5d5d"
BACKGROUND = "#0d1117"
TEXT = "#e8edf2"
MUTED = "#8b98a5"
GRID = "#2a3541"
FONT = "Geist, sans-serif"

AXES: dict[str, dict[str, str]] = {
    "rf": {
        "min": "rf_min_mhz",
        "max": "rf_max_mhz",
        "title": "RF (MHz)",
        "scale": "linear",
    },
    "pw": {
        "min": "pw_min_us",
        "max": "pw_max_us",
        "title": "Pulse width (µs)",
        "scale": "log",
    },
    "pri": {
        "min": "pri_min_us",
        "max": "pri_max_us",
        "title": "PRI (µs)",
        "scale": "log",
    },
}

# Preferred colour per known system (keyed by upper-case first designator token).
# Alert red is deliberately absent: it is reserved for overlaps.
_KNOWN = {
    "SA-6": "#f1f5f9",
    "SA-8": "#4cc9f0",
    "SA-11": "#7ee081",
    "SA-13": "#b794f6",
    "SA-15": "#ff8fcf",
    "SA-17": "#2ec4b6",
    "SA-22": "#e9d758",
    "S-300PMU2": "#6f8cff",
    "S-400": "#a3e635",
}
_POOL = ["#c9d1d9", "#d4a373", "#84a98c", "#e0aaff", "#9bb7d4", "#f4a261"]


def _key(designator: str) -> str:
    return str(designator).split("/")[0].strip().upper()


def system_palette(designators: Iterable[str]) -> dict[str, str]:
    """Stable, distinct colour per designator. Known systems keep their colour
    regardless of which other systems are shown."""
    names = sorted({str(d) for d in designators})
    result: dict[str, str] = {}
    used: set[str] = set()
    for name in names:
        colour = _KNOWN.get(_key(name))
        if colour and colour not in used:
            result[name] = colour
            used.add(colour)
    free = [c for c in [*_KNOWN.values(), *_POOL] if c not in used]
    i = 0
    for name in names:
        if name not in result:
            result[name] = free[i % len(free)]
            i += 1
    return result


def _cols(axis: str) -> tuple[str, str]:
    return AXES[axis]["min"], AXES[axis]["max"]


def _to_log(v: float) -> float:
    return math.log10(v)


def axis_domains(
    *frames: pd.DataFrame, x: str = "rf", y: str = "pw", pad: float = 0.04
) -> dict:
    """Shared [lo, hi] domains for the x and y axes over all frames."""
    out: dict[str, list[float]] = {}
    for key, axis in (("x", x), ("y", y)):
        lo_col, hi_col = _cols(axis)
        log = AXES[axis]["scale"] == "log"
        los, his = [], []
        for frame in frames:
            if (
                frame is None
                or len(frame) == 0
                or lo_col not in frame
                or hi_col not in frame
            ):
                continue
            lo = pd.to_numeric(frame[lo_col], errors="coerce")
            hi = pd.to_numeric(frame[hi_col], errors="coerce")
            if log:
                lo, hi = lo[lo > 0], hi[hi > 0]
            if len(lo):
                los.append(float(lo.min()))
            if len(hi):
                his.append(float(hi.max()))
        if not los or not his:
            out[key] = [1.0, 10.0] if log else [0.0, 1.0]
            continue
        lo, hi = min(los), max(his)
        if log:
            a, b = _to_log(lo), _to_log(hi)
            span = (b - a) or 1.0
            out[key] = [10 ** (a - pad * span), 10 ** (b + pad * span)]
        else:
            span = (hi - lo) or max(abs(hi), 1.0)
            out[key] = [lo - pad * span, hi + pad * span]
    return out


def _fmt(v: Any) -> str:
    return "–" if pd.isna(v) else f"{v:,.6g}"


def _range(row: pd.Series, axis: str, unit: str) -> str:
    lo, hi = _cols(axis)
    if lo not in row or hi not in row:
        return ""
    return f"{_fmt(row[lo])} – {_fmt(row[hi])} {unit}"


def _text(value: Any) -> str:
    if isinstance(value, (tuple, list, set, frozenset)):
        return ", ".join(str(v) for v in value)
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return ""
    return str(value)


def _prepare_modes(
    modes: pd.DataFrame | None, pairs: pd.DataFrame | None, x: str, y: str
):
    cols = [
        "mode_id",
        "designator",
        "label",
        "mode",
        "source",
        "ambiguous_with",
        "eob_ids",
        "rf_range",
        "pw_range",
        "pri_range",
        "x0",
        "x1",
        "y0",
        "y1",
        "stroke_width",
    ]
    if modes is None or len(modes) == 0:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in cols}).astype(
            {"x0": float, "x1": float, "y0": float, "y1": float, "stroke_width": float}
        )
    df = modes.reset_index(drop=True).copy()
    for c in (
        "mode_id",
        "designator",
        "label",
        "mode",
        "source",
        "ambiguous_with",
        "eob_ids",
    ):
        if c not in df:
            df[c] = ""
    partners: dict[str, list[str]] = {}
    if pairs is not None and len(pairs):
        for _, p in pairs.iterrows():
            lm, rm = str(p["left_mode_id"]), str(p["right_mode_id"])
            partners.setdefault(lm, []).append(rm)
            partners.setdefault(rm, []).append(lm)
    out = pd.DataFrame(index=df.index)
    for c in ("mode_id", "designator", "label", "mode", "source", "eob_ids"):
        out[c] = df[c].map(_text)
    given = df["ambiguous_with"].map(_text)
    derived = out["mode_id"].map(lambda m: ", ".join(partners.get(m, [])))
    out["ambiguous_with"] = given.where(given != "", derived)
    out["rf_range"] = [_range(r, "rf", "MHz") for _, r in df.iterrows()]
    out["pw_range"] = [_range(r, "pw", "µs") for _, r in df.iterrows()]
    out["pri_range"] = [_range(r, "pri", "µs") for _, r in df.iterrows()]
    xl, xh = _cols(x)
    yl, yh = _cols(y)
    out["x0"], out["x1"] = df[xl].astype(float), df[xh].astype(float)
    out["y0"], out["y1"] = df[yl].astype(float), df[yh].astype(float)
    out["stroke_width"] = [2.6 if m in partners else 1.0 for m in out["mode_id"]]
    return out


def _prepare_pairs(pairs: pd.DataFrame | None, x: str, y: str) -> pd.DataFrame:
    cols = ["pair", "left", "right", "score_pct", "overlaps", "x0", "x1", "y0", "y1"]
    if pairs is None or len(pairs) == 0:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in cols}).astype(
            {"score_pct": float, "x0": float, "x1": float, "y0": float, "y1": float}
        )
    xl, xh = _cols(x)
    yl, yh = _cols(y)
    rows = []
    for _, p in pairs.iterrows():
        rows.append(
            {
                "pair": f"{p['left_designator']} × {p['right_designator']}",
                "left": f"{p['left_designator']} ({p['left_mode_id']})",
                "right": f"{p['right_designator']} ({p['right_mode_id']})",
                "score_pct": round(float(p["score"]) * 100, 1),
                "overlaps": " · ".join(
                    f"{AXES[a]['title'].split(' (')[0]} {float(p[f'{a}_overlap']) * 100:.0f}%"
                    for a in ("rf", "pw", "pri")
                ),
                "x0": float(p[xl]),
                "x1": float(p[xh]),
                "y0": float(p[yl]),
                "y1": float(p[yh]),
            }
        )
    return pd.DataFrame(rows, columns=cols)


def _scale(axis: str, domain: list[float] | None) -> alt.Scale:
    kwargs: dict[str, Any] = {"type": AXES[axis]["scale"], "nice": False, "zero": False}
    if domain is not None:
        kwargs["domain"] = list(domain)
    return alt.Scale(**kwargs)


def _style(chart):
    return (
        chart.configure(background="rgba(0,0,0,0)", font=FONT)
        .configure_view(stroke=None, fill="rgba(0,0,0,0)")
        .configure_axis(
            gridColor=GRID,
            gridOpacity=0.7,
            domainColor=GRID,
            tickColor=GRID,
            labelColor=TEXT,
            titleColor=MUTED,
            labelFont=FONT,
            titleFont=FONT,
        )
        .configure_legend(
            labelColor=TEXT,
            titleColor=MUTED,
            labelFont=FONT,
            titleFont=FONT,
            symbolType="square",
        )
        .configure_title(
            color=TEXT, font=FONT, anchor="start", fontSize=14, fontWeight=600
        )
    )


def spectrum_chart(
    modes: pd.DataFrame,
    pairs: pd.DataFrame | None = None,
    *,
    x: str = "rf",
    y: str = "pw",
    domains: dict | None = None,
    palette: dict[str, str] | None = None,
    height: int = 420,
    title: str | None = None,
) -> alt.LayerChart:
    """Modes as boxes in the x/y plane with ambiguous-pair intersections in red."""
    mdata = _prepare_modes(modes, pairs, x, y)
    pdata = _prepare_pairs(pairs, x, y)
    domains = domains or axis_domains(
        *(f for f in (modes, pairs) if f is not None), x=x, y=y
    )
    designators = sorted(mdata["designator"].unique())
    colours = {**system_palette(designators), **(palette or {})}

    x_scale = _scale(x, domains.get("x"))
    y_scale = _scale(y, domains.get("y"))
    x_enc = alt.X("x0:Q", scale=x_scale, title=AXES[x]["title"])
    y_enc = alt.Y("y0:Q", scale=y_scale, title=AXES[y]["title"])
    colour_scale = alt.Scale(
        domain=designators, range=[colours[d] for d in designators]
    )

    zoom = alt.selection_interval(bind="scales", encodings=["x", "y"])
    pick = alt.selection_point(fields=["designator"], bind="legend")

    color = alt.Color(
        "designator:N",
        scale=colour_scale,
        legend=alt.Legend(title="System", orient="right"),
    )
    mode_tooltip = [
        alt.Tooltip("designator:N", title="Designator"),
        alt.Tooltip("label:N", title="Label"),
        alt.Tooltip("mode:N", title="Mode"),
        alt.Tooltip("source:N", title="Source"),
        alt.Tooltip("rf_range:N", title="RF"),
        alt.Tooltip("pw_range:N", title="PW"),
        alt.Tooltip("pri_range:N", title="PRI"),
        alt.Tooltip("ambiguous_with:N", title="Ambiguous with"),
    ]
    rects = (
        alt.Chart(mdata)
        .mark_rect(clip=True)
        .encode(
            x=x_enc,
            x2="x1:Q",
            y=y_enc,
            y2="y1:Q",
            color=color,
            fillOpacity=alt.condition(pick, alt.value(0.16), alt.value(0.03)),
            stroke=alt.Stroke("designator:N", scale=colour_scale, legend=None),
            strokeOpacity=alt.condition(pick, alt.value(0.95), alt.value(0.2)),
            strokeWidth=alt.StrokeWidth("stroke_width:Q", scale=None, legend=None),
            tooltip=mode_tooltip,
        )
        .add_params(zoom, pick)
    )
    boxes = (
        alt.Chart(pdata)
        .mark_rect(
            clip=True,
            fill=ALERT_RED,
            fillOpacity=0.4,
            stroke=ALERT_RED,
            strokeWidth=1.6,
            strokeDash=[5, 3],
        )
        .encode(
            x=alt.X("x0:Q", scale=x_scale, title=AXES[x]["title"]),
            x2="x1:Q",
            y=alt.Y("y0:Q", scale=y_scale, title=AXES[y]["title"]),
            y2="y1:Q",
            tooltip=[
                alt.Tooltip("left:N", title="Mode A"),
                alt.Tooltip("right:N", title="Mode B"),
                alt.Tooltip("score_pct:Q", title="Score (%)", format=".1f"),
                alt.Tooltip("overlaps:N", title="Overlap per dimension"),
            ],
        )
    )
    props: dict[str, Any] = {"height": height}
    if title:
        props["title"] = title
    return _style(alt.layer(rects, boxes).properties(**props))


def _pair_counts(pairs: pd.DataFrame | None) -> pd.DataFrame:
    if pairs is None or len(pairs) == 0:
        return pd.DataFrame(columns=["a", "b", "count"])
    rows: dict[tuple[str, str], int] = {}
    for left, right in zip(
        pairs["left_designator"], pairs["right_designator"], strict=True
    ):
        for key in ((str(left), str(right)), (str(right), str(left))):
            rows[key] = rows.get(key, 0) + 1
    return pd.DataFrame(
        [(a, b, n) for (a, b), n in rows.items()], columns=["a", "b", "count"]
    )


def overlap_matrix(
    pairs: pd.DataFrame | None, designators: Iterable[str] | None = None
):
    """Symmetric designator x designator heatmap of ambiguous-pair counts."""
    counts = _pair_counts(pairs)
    names = sorted(
        {str(d) for d in designators}
        if designators is not None
        else set(counts["a"]) | set(counts["b"])
    )
    if not names or counts.empty:
        empty = pd.DataFrame({"msg": ["No ambiguous pairs"]})
        chart = (
            alt.Chart(empty)
            .mark_text(color=MUTED, fontSize=14, font=FONT)
            .encode(text="msg:N")
            .properties(height=80)
        )
        return _style(chart)
    grid = pd.DataFrame([(a, b) for a in names for b in names], columns=["a", "b"])
    grid = grid.merge(counts, on=["a", "b"], how="left").fillna({"count": 0})
    grid["count"] = grid["count"].astype(int)
    peak = int(grid["count"].max())
    base = alt.Chart(grid).encode(
        x=alt.X(
            "a:N", sort=names, title=None, axis=alt.Axis(labelAngle=-40, grid=False)
        ),
        y=alt.Y("b:N", sort=names, title=None, axis=alt.Axis(grid=False)),
    )
    cells = base.mark_rect(stroke=BACKGROUND, strokeWidth=2).encode(
        color=alt.Color(
            "count:Q",
            scale=alt.Scale(range=["#19222c", ALERT_RED], domain=[0, max(peak, 1)]),
            legend=None,
        ),
        tooltip=[
            alt.Tooltip("a:N", title="System"),
            alt.Tooltip("b:N", title="System"),
            alt.Tooltip("count:Q", title="Ambiguous pairs"),
        ],
    )
    labels = base.mark_text(font=FONT, fontSize=12).encode(
        text="count:Q",
        color=alt.condition(
            alt.datum.count > peak / 2, alt.value(BACKGROUND), alt.value(TEXT)
        ),
        opacity=alt.condition(alt.datum.count > 0, alt.value(1.0), alt.value(0.35)),
    )
    size = max(24 * len(names) + 80, 160)
    return _style(alt.layer(cells, labels).properties(height=size, width=size))


def pair_table(pairs: pd.DataFrame | None) -> pd.DataFrame:
    """Display-ready table of ambiguous pairs for st.dataframe."""
    columns = [
        "Pair",
        "Modes",
        "Score %",
        "RF overlap %",
        "PW overlap %",
        "PRI overlap %",
    ]
    if pairs is None or len(pairs) == 0:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(
        {
            "Pair": [
                f"{a} × {b}"
                for a, b in zip(
                    pairs["left_designator"], pairs["right_designator"], strict=True
                )
            ],
            "Modes": [
                f"{a} / {b}"
                for a, b in zip(
                    pairs["left_mode_id"], pairs["right_mode_id"], strict=True
                )
            ],
            "Score %": (pairs["score"].astype(float) * 100).round(1),
            "RF overlap %": (pairs["rf_overlap"].astype(float) * 100).round(0),
            "PW overlap %": (pairs["pw_overlap"].astype(float) * 100).round(0),
            "PRI overlap %": (pairs["pri_overlap"].astype(float) * 100).round(0),
        }
    ).reset_index(drop=True)
