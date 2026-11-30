"""Altair charts that make spectral overlap between emitter modes visible.

Every mode is a box in a two-dimensional parameter plane (RF x PW by default).
Ambiguous pairs are drawn as their intersection box in alert red on top.
All data is inlined; nothing is fetched at render time.

Click selections for ``st.altair_chart(on_select="rerun")``:

* ``PAIR_SELECTION`` (``"pair_pick"``) on the red intersection boxes, fields
  ``left_mode_id`` / ``right_mode_id``;
* ``MODE_SELECTION`` (``"mode_pick"``) on the mode boxes, field ``mode_id``.

``intercept_drilldown`` shows the raw intercepts behind one ambiguous pair.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Iterable, Mapping
from typing import Any

import altair as alt
import numpy as np
import pandas as pd

ALERT_RED = "#ff5d5d"
BACKGROUND = "#0d1117"
TEXT = "#e8edf2"
MUTED = "#8b98a5"
GRID = "#2a3541"
FONT = "Geist, sans-serif"

PAIR_SELECTION = "pair_pick"
MODE_SELECTION = "mode_pick"
MAX_DRILL_POINTS = 400
INSIDE = "inside current bounds"
OUTSIDE = "outside current bounds"
# Intercept column per axis key.
INTERCEPT_COLUMNS = {"rf": "rf_mhz", "pw": "pw_us", "pri": "pri_us"}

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


# NATO reporting names used by the dataset for systems listed above by name.
_ALIASES = {"SA-20": "S-300PMU2", "SA-21": "S-400"}


def _key(designator: str) -> str:
    key = str(designator).split("/")[0].strip().upper()
    return _ALIASES.get(key, key)


def system_palette(designators: Iterable[str]) -> dict[str, str]:
    """Stable, distinct colour per designator. Known systems keep their colour
    regardless of which other systems are shown; other names start at a pool
    colour picked by a hash of the name, so a subset (e.g. the two systems of
    one pair) gets the same colours as the full set unless two names collide."""
    names = sorted({str(d) for d in designators})
    result: dict[str, str] = {}
    used: set[str] = set()
    for name in names:
        colour = _KNOWN.get(_key(name))
        if colour and colour not in used:
            result[name] = colour
            used.add(colour)
    every = [*_POOL, *_KNOWN.values()]
    i = 0
    for name in names:
        if name in result:
            continue
        start = zlib.crc32(_key(name).encode()) % len(_POOL)
        order = [*_POOL[start:], *_POOL[:start], *_KNOWN.values()]
        colour = next((c for c in order if c not in used), None)
        if colour is None:  # more systems than colours
            colour = every[i % len(every)]
            i += 1
        result[name] = colour
        used.add(colour)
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
    modes: pd.DataFrame | None,
    pairs: pd.DataFrame | None,
    x: str,
    y: str,
    highlight: Iterable[str] = (),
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
        "fill_op",
        "stroke_op",
    ]
    if modes is None or len(modes) == 0:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in cols}).astype(
            {
                "x0": float,
                "x1": float,
                "y0": float,
                "y1": float,
                "stroke_width": float,
                "fill_op": float,
                "stroke_op": float,
            }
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
    out["fill_op"], out["stroke_op"] = 0.16, 0.95
    chosen = {str(m) for m in highlight}
    if chosen:
        hit = out["mode_id"].isin(chosen)
        out.loc[hit, ["fill_op", "stroke_op", "stroke_width"]] = [0.34, 1.0, 3.4]
        out.loc[~hit, ["fill_op", "stroke_op", "stroke_width"]] = [0.03, 0.22, 1.0]
    return out


def _prepare_pairs(
    pairs: pd.DataFrame | None, x: str, y: str, highlight: Iterable[str] = ()
) -> pd.DataFrame:
    cols = [
        "left_mode_id",
        "right_mode_id",
        "pair",
        "left",
        "right",
        "score_pct",
        "overlaps",
        "x0",
        "x1",
        "y0",
        "y1",
        "box_op",
    ]
    if pairs is None or len(pairs) == 0:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in cols}).astype(
            {
                "score_pct": float,
                "x0": float,
                "x1": float,
                "y0": float,
                "y1": float,
                "box_op": float,
            }
        )
    chosen = {str(m) for m in highlight}
    xl, xh = _cols(x)
    yl, yh = _cols(y)
    rows = []
    for _, p in pairs.iterrows():
        involved = not chosen or bool(
            {str(p["left_mode_id"]), str(p["right_mode_id"])} & chosen
        )
        rows.append(
            {
                "left_mode_id": str(p["left_mode_id"]),
                "right_mode_id": str(p["right_mode_id"]),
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
                "box_op": 0.4 if involved else 0.1,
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
    highlight_mode_ids: Iterable[str] = (),
) -> alt.LayerChart:
    """Modes as boxes in the x/y plane with ambiguous-pair intersections in red.

    ``highlight_mode_ids`` draws those modes at full strength with a thick outline
    and dims every other mode (and the pairs that do not involve them).
    Clicking a red box sets the ``PAIR_SELECTION`` point selection, clicking a
    mode box sets ``MODE_SELECTION``.
    """
    highlight = tuple(str(m) for m in highlight_mode_ids)
    mdata = _prepare_modes(modes, pairs, x, y, highlight)
    pdata = _prepare_pairs(pairs, x, y, highlight)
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
    mode_pick = alt.selection_point(
        name=MODE_SELECTION, fields=["mode_id"], on="click", clear="dblclick"
    )
    pair_pick = alt.selection_point(
        name=PAIR_SELECTION,
        fields=["left_mode_id", "right_mode_id"],
        on="click",
        clear="dblclick",
    )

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
            fillOpacity=alt.condition(
                pick,
                alt.FillOpacity("fill_op:Q", scale=None, legend=None),
                alt.value(0.03),
            ),
            stroke=alt.Stroke("designator:N", scale=colour_scale, legend=None),
            strokeOpacity=alt.condition(
                pick,
                alt.StrokeOpacity("stroke_op:Q", scale=None, legend=None),
                alt.value(0.2),
            ),
            strokeWidth=alt.StrokeWidth("stroke_width:Q", scale=None, legend=None),
            tooltip=mode_tooltip,
        )
        .add_params(zoom, pick, mode_pick)
    )
    boxes = (
        alt.Chart(pdata)
        .mark_rect(
            clip=True,
            fill=ALERT_RED,
            stroke=ALERT_RED,
            strokeDash=[5, 3],
            cursor="pointer",
        )
        .encode(
            x=alt.X("x0:Q", scale=x_scale, title=AXES[x]["title"]),
            x2="x1:Q",
            y=alt.Y("y0:Q", scale=y_scale, title=AXES[y]["title"]),
            y2="y1:Q",
            fillOpacity=alt.FillOpacity("box_op:Q", scale=None, legend=None),
            strokeWidth=alt.condition(
                pair_pick, alt.value(3.0), alt.value(1.6), empty=False
            ),
            tooltip=[
                alt.Tooltip("left:N", title="Mode A"),
                alt.Tooltip("right:N", title="Mode B"),
                alt.Tooltip("score_pct:Q", title="Score (%)", format=".1f"),
                alt.Tooltip("overlaps:N", title="Overlap per dimension"),
            ],
        )
        .add_params(pair_pick)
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


# ---------------------------------------------------------------- drill-down


def _spread(frame: pd.DataFrame, k: int) -> pd.DataFrame:
    """Deterministic, evenly spaced subset of at most ``k`` rows."""
    if k <= 0:
        return frame.iloc[0:0]
    if len(frame) <= k:
        return frame
    idx = np.unique(np.linspace(0, len(frame) - 1, k).round().astype(int))
    return frame.iloc[idx]


def _cap_points(frame: pd.DataFrame, cap: int) -> pd.DataFrame:
    """At most ``cap`` rows; points outside the bounds are kept first."""
    if len(frame) <= cap:
        return frame
    outside = frame[frame["status"] == OUTSIDE]
    inside = frame[frame["status"] != OUTSIDE]
    kept_out = _spread(outside, max(cap // 2, cap - len(inside)))
    kept_in = _spread(inside, cap - len(kept_out))
    return pd.concat([kept_out, kept_in]).sort_index()


def _pair_dict(pair: Mapping | pd.Series) -> dict[str, Any]:
    return dict(pair.items()) if isinstance(pair, pd.Series) else dict(pair)


def _drill_series(
    modes: pd.DataFrame | None, pair: dict[str, Any]
) -> list[dict[str, Any]]:
    """One entry per mode of the pair: id, designator, display name and bounds."""
    lookup = (
        modes.assign(_id=modes["mode_id"].astype(str)).set_index("_id")
        if modes is not None and len(modes) and "mode_id" in modes
        else pd.DataFrame()
    )
    out = []
    for side in ("left", "right"):
        mode_id = str(pair[f"{side}_mode_id"])
        row = lookup.loc[mode_id] if mode_id in lookup.index else None
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        designator = _text(
            row["designator"]
            if row is not None and "designator" in row
            else pair.get(f"{side}_designator", "")
        )
        mode = _text(row["mode"]) if row is not None and "mode" in row else ""
        name = " ".join(p for p in (designator, mode.lower()) if p)
        bounds = {}
        if row is not None:
            for axis in AXES:
                lo, hi = _cols(axis)
                if lo in row and hi in row and pd.notna(row[lo]) and pd.notna(row[hi]):
                    bounds[axis] = (float(row[lo]), float(row[hi]))
        out.append(
            {
                "mode_id": mode_id,
                "designator": designator,
                "series": f"{name} ({mode_id})",
                "bounds": bounds,
            }
        )
    return out


def _drill_points(
    intercepts: pd.DataFrame | None, series: list[dict[str, Any]], cap: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(all intercepts of both modes, capped points for the scatter)."""
    cols = ["series", "mode_id", "status", *INTERCEPT_COLUMNS.values()]
    empty = pd.DataFrame({c: pd.Series(dtype="object") for c in cols}).astype(
        {c: float for c in INTERCEPT_COLUMNS.values()}
    )
    if intercepts is None or len(intercepts) == 0 or "mode_id" not in intercepts:
        return empty, empty
    frames, capped = [], []
    ids = intercepts["mode_id"].astype(str)
    for s in series:
        rows = intercepts[ids == s["mode_id"]]
        if "intercept_id" in rows:
            rows = rows.sort_values("intercept_id", kind="stable")
        rows = rows.reset_index(drop=True)
        inside = pd.Series(True, index=rows.index)
        for axis, col in INTERCEPT_COLUMNS.items():
            if col not in rows:
                rows[col] = np.nan
            rows[col] = pd.to_numeric(rows[col], errors="coerce").astype(float)
            if axis in s["bounds"]:
                lo, hi = s["bounds"][axis]
                inside &= rows[col].between(lo, hi) | rows[col].isna()
        frame = pd.DataFrame(
            {
                "series": s["series"],
                "mode_id": s["mode_id"],
                "status": np.where(inside, INSIDE, OUTSIDE),
                **{c: rows[c] for c in INTERCEPT_COLUMNS.values()},
            }
        )
        frames.append(frame)
        capped.append(_cap_points(frame, cap))
    return (
        pd.concat(frames, ignore_index=True),
        pd.concat(capped, ignore_index=True),
    )


FOCUS_PAD = 0.6  # of the boxes' span, on each side


def _focus_domain(
    axis: str,
    series: list[dict[str, Any]],
    pair: dict[str, Any],
    values: pd.Series | None,
) -> tuple[float, float] | None:
    """Axis range around the two boxes (and their overlap), padded by
    ``FOCUS_PAD`` of their span; the intercepts' range when no box is known."""
    log = AXES[axis]["scale"] == "log"
    lo_c, hi_c = _cols(axis)
    ends = [v for s in series for v in s["bounds"].get(axis, ())]
    ends += [float(pair[c]) for c in (lo_c, hi_c) if pd.notna(pair.get(c))]
    if not ends and values is not None:
        ends = list(pd.to_numeric(values, errors="coerce").dropna())
    if log:
        ends = [v for v in ends if v > 0]
    if not ends:
        return None
    lo, hi = min(ends), max(ends)
    if log:
        a, b = math.log10(lo), math.log10(hi)
        pad = max((b - a) * FOCUS_PAD, 0.05)
        return 10 ** (a - pad), 10 ** (b + pad)
    pad = max((hi - lo) * FOCUS_PAD, abs(hi) * 0.005, 1e-6)
    return lo - pad, hi + pad


def _histogram(
    points: pd.DataFrame,
    series: list[dict[str, Any]],
    pair: dict[str, Any],
    axis: str,
    colour_scale: alt.Scale,
    width: float,
    bins: int = 24,
) -> alt.LayerChart:
    col = INTERCEPT_COLUMNS[axis]
    log = AXES[axis]["scale"] == "log"
    values = pd.to_numeric(points[col], errors="coerce") if len(points) else None
    domain = _focus_domain(axis, series, pair, values)
    rows = []
    if domain is not None:
        lo, hi = domain
        if log:
            edges = np.logspace(math.log10(lo), math.log10(hi), bins + 1)
        else:
            edges = np.linspace(lo, hi, bins + 1)
        for s in series:
            v = (
                values[points["mode_id"] == s["mode_id"]].dropna().to_numpy()
                if values is not None
                else np.array([], dtype=float)
            )
            if log:
                v = v[v > 0]
            # values beyond the focus range pile up in the edge bins
            v = np.clip(v, edges[0], edges[-1])
            counts, _ = np.histogram(v, bins=edges)
            for a, b, n in zip(edges[:-1], edges[1:], counts, strict=True):
                if n:
                    rows.append(
                        {"series": s["series"], "b0": a, "b1": b, "count": int(n)}
                    )
    hist = pd.DataFrame(rows, columns=["series", "b0", "b1", "count"]).astype(
        {"b0": float, "b1": float, "count": int}
    )
    rules = pd.DataFrame(
        [
            {"series": s["series"], "value": v, "kind": kind}
            for s in series
            if axis in s["bounds"]
            for v, kind in zip(s["bounds"][axis], ("min", "max"), strict=True)
        ],
        columns=["series", "value", "kind"],
    ).astype({"value": float})
    lo_c, hi_c = _cols(axis)
    inter = pd.DataFrame(
        [{"value": float(pair[c])} for c in (lo_c, hi_c) if pd.notna(pair.get(c))],
        columns=["value"],
    ).astype({"value": float})
    title = AXES[axis]["title"]
    x_scale = alt.Scale(
        type=AXES[axis]["scale"],
        nice=False,
        zero=False,
        clamp=True,
        **({"domain": list(domain)} if domain is not None else {}),
    )
    bars = (
        alt.Chart(hist)
        .mark_rect(fillOpacity=0.45, stroke=BACKGROUND, strokeWidth=0.5)
        .encode(
            x=alt.X("b0:Q", scale=x_scale, title=title, axis=alt.Axis(tickCount=4)),
            x2="b1:Q",
            y=alt.Y("count:Q", title="Intercepts", stack=None),
            y2=alt.datum(0),
            color=alt.Color("series:N", scale=colour_scale, legend=None),
            tooltip=[
                alt.Tooltip("series:N", title="Mode"),
                alt.Tooltip("b0:Q", title="From", format=",.4~g"),
                alt.Tooltip("b1:Q", title="To", format=",.4~g"),
                alt.Tooltip("count:Q", title="Intercepts"),
            ],
        )
    )
    bound_rules = (
        alt.Chart(rules)
        .mark_rule(strokeWidth=1.6)
        .encode(
            x=alt.X("value:Q", scale=x_scale),
            color=alt.Color("series:N", scale=colour_scale, legend=None),
            tooltip=[
                alt.Tooltip("series:N", title="Mode"),
                alt.Tooltip("kind:N", title="Bound"),
                alt.Tooltip("value:Q", title=title, format=",.6~g"),
            ],
        )
    )
    overlap_rules = (
        alt.Chart(inter)
        .mark_rule(color=ALERT_RED, strokeDash=[4, 3], strokeWidth=1.4)
        .encode(x=alt.X("value:Q", scale=x_scale))
    )
    return alt.layer(bars, bound_rules, overlap_rules).properties(
        width=width, height=120, title=AXES[axis]["title"].split(" (")[0]
    )


def intercept_drilldown(
    modes: pd.DataFrame | None,
    intercepts: pd.DataFrame | None,
    pair: Mapping | pd.Series,
    *,
    x: str = "rf",
    y: str = "pw",
    palette: dict[str, str] | None = None,
    height: int = 360,
    width: int = 620,
    max_points: int = MAX_DRILL_POINTS,
) -> alt.VConcatChart:
    """The intercepts behind one ambiguous pair.

    Top: both modes' intercepts over their current boxes and the red
    intersection box. Intercepts outside their mode's current bounds (dropped
    as outliers or cut by tightening) are drawn hollow, those inside filled.
    At most ``max_points`` per mode are drawn (outside points first, then an
    evenly spaced subset). Below: per-dimension histograms of all intercepts of
    both modes with their bounds as rules and the overlap as dashed red rules.
    """
    p = _pair_dict(pair)
    series = _drill_series(modes, p)
    points, capped = _drill_points(intercepts, series, max_points)
    colours = {**system_palette(s["designator"] for s in series), **(palette or {})}
    names = [s["series"] for s in series]
    colour_scale = alt.Scale(
        domain=names, range=[colours.get(s["designator"], TEXT) for s in series]
    )

    xl, xh = _cols(x)
    yl, yh = _cols(y)
    xc, yc = INTERCEPT_COLUMNS[x], INTERCEPT_COLUMNS[y]
    boxes = pd.DataFrame(
        [
            {
                "series": s["series"],
                "x0": s["bounds"][x][0],
                "x1": s["bounds"][x][1],
                "y0": s["bounds"][y][0],
                "y1": s["bounds"][y][1],
                "rf_range": _range(_bounds_row(s), "rf", "MHz"),
                "pw_range": _range(_bounds_row(s), "pw", "µs"),
                "pri_range": _range(_bounds_row(s), "pri", "µs"),
            }
            for s in series
            if x in s["bounds"] and y in s["bounds"]
        ],
        columns=["series", "x0", "x1", "y0", "y1", "rf_range", "pw_range", "pri_range"],
    ).astype({"x0": float, "x1": float, "y0": float, "y1": float})
    inter = pd.DataFrame(
        [
            {
                "x0": float(p[xl]),
                "x1": float(p[xh]),
                "y0": float(p[yl]),
                "y1": float(p[yh]),
                "score_pct": round(float(p.get("score", 0.0)) * 100, 1),
            }
        ]
        if all(pd.notna(p.get(c)) for c in (xl, xh, yl, yh))
        else [],
        columns=["x0", "x1", "y0", "y1", "score_pct"],
    ).astype({"x0": float, "x1": float, "y0": float, "y1": float, "score_pct": float})
    x_dom = _focus_domain(x, series, p, capped[xc])
    y_dom = _focus_domain(y, series, p, capped[yc])
    # Far outliers are clamped to the frame edge so the boxes stay readable;
    # zoom / pan (scroll, drag) reveals their true position.
    x_scale = alt.Scale(
        type=AXES[x]["scale"],
        nice=False,
        zero=False,
        clamp=True,
        **({"domain": list(x_dom)} if x_dom else {}),
    )
    y_scale = alt.Scale(
        type=AXES[y]["scale"],
        nice=False,
        zero=False,
        clamp=True,
        **({"domain": list(y_dom)} if y_dom else {}),
    )
    if AXES[y]["scale"] == "log":
        capped = capped[capped[yc] > 0]
    if AXES[x]["scale"] == "log":
        capped = capped[capped[xc] > 0]
    colour = alt.Color(
        "series:N",
        scale=colour_scale,
        legend=alt.Legend(
            title="Mode", orient="bottom", direction="vertical", labelLimit=480
        ),
    )

    box_layer = (
        alt.Chart(boxes)
        .mark_rect(clip=True, fillOpacity=0.07, strokeWidth=1.6)
        .encode(
            x=alt.X("x0:Q", scale=x_scale, title=AXES[x]["title"]),
            x2="x1:Q",
            y=alt.Y("y0:Q", scale=y_scale, title=AXES[y]["title"]),
            y2="y1:Q",
            color=colour,
            stroke=alt.Stroke("series:N", scale=colour_scale, legend=None),
            tooltip=[
                alt.Tooltip("series:N", title="Mode"),
                alt.Tooltip("rf_range:N", title="RF"),
                alt.Tooltip("pw_range:N", title="PW"),
                alt.Tooltip("pri_range:N", title="PRI"),
            ],
        )
    )
    inter_layer = (
        alt.Chart(inter)
        .mark_rect(
            clip=True,
            fill=ALERT_RED,
            fillOpacity=0.22,
            stroke=ALERT_RED,
            strokeWidth=1.6,
            strokeDash=[5, 3],
        )
        .encode(
            x=alt.X("x0:Q", scale=x_scale),
            x2="x1:Q",
            y=alt.Y("y0:Q", scale=y_scale),
            y2="y1:Q",
            tooltip=[alt.Tooltip("score_pct:Q", title="Overlap score (%)")],
        )
    )
    point_layer = (
        alt.Chart(capped)
        .mark_circle(clip=False, size=26, strokeWidth=1.1)
        .encode(
            x=alt.X(f"{xc}:Q", scale=x_scale),
            y=alt.Y(f"{yc}:Q", scale=y_scale),
            color=alt.Color("series:N", scale=colour_scale, legend=None),
            stroke=alt.Stroke("series:N", scale=colour_scale, legend=None),
            fillOpacity=alt.FillOpacity(
                "status:N",
                scale=alt.Scale(domain=[INSIDE, OUTSIDE], range=[0.7, 0.0]),
                legend=alt.Legend(title="Intercepts", orient="right"),
            ),
            strokeOpacity=alt.StrokeOpacity(
                "status:N",
                scale=alt.Scale(domain=[INSIDE, OUTSIDE], range=[0.35, 0.95]),
                legend=None,
            ),
            tooltip=[
                alt.Tooltip("series:N", title="Mode"),
                alt.Tooltip("status:N", title="Status"),
                alt.Tooltip("rf_mhz:Q", title="RF (MHz)", format=",.6~g"),
                alt.Tooltip("pw_us:Q", title="PW (µs)", format=",.4~g"),
                alt.Tooltip("pri_us:Q", title="PRI (µs)", format=",.5~g"),
            ],
        )
    )
    zoom = alt.selection_interval(bind="scales", encodings=["x", "y"])
    top = alt.layer(box_layer, inter_layer, point_layer.add_params(zoom)).properties(
        width=width,
        height=height,
        title=f"{' × '.join(names)}: intercepts",
    )
    spacing = 16
    small = max((width - 2 * spacing) / 3 - 40, 80)
    hists = alt.hconcat(
        *(
            _histogram(points, series, p, axis, colour_scale, small)
            for axis in ("rf", "pw", "pri")
        ),
        spacing=spacing,
    )
    chart = alt.vconcat(top, hists, spacing=20).resolve_scale(
        color="shared", x="independent", y="independent"
    )
    return _style(chart)


def _bounds_row(series: dict[str, Any]) -> pd.Series:
    row: dict[str, float] = {}
    for axis, (lo, hi) in series["bounds"].items():
        lo_c, hi_c = _cols(axis)
        row[lo_c], row[hi_c] = lo, hi
    return pd.Series(row, dtype=float)
