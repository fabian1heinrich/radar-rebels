"""Display the envelopes and annotated shared areas of the pulse-generator bench."""

from html import escape

import pandas as pd
import streamlit as st

from radar_rebels import bench

CHANNEL_COLORS = {
    "A": "#f7ae69",
    "B": "#6baaff",
    "C": "#68d5ad",
    "D": "#c398fc",
    "E": "#e9d5a1",
}
ZOOM_DOMAIN = {"zero": True, "nice": True}


def _rf_interval(row) -> str:
    return f"{row.rf_min_mhz:g}–{row.rf_max_mhz:g} MHz"


def _width_interval(row) -> str:
    return f"{row.width_min_us:g}–{row.width_max_us:g} µs"


def _plot_spec(channels: list[str], colors: list[str], full_bench: pd.DataFrame):
    positions = {
        "x": {
            "field": "rf_min_mhz",
            "type": "quantitative",
            "title": "RF carrier frequency (MHz)",
            "scale": {**ZOOM_DOMAIN, "domain": [0, full_bench.rf_max_mhz.max() * 1.08]},
            "axis": {
                "tickCount": {"expr": "width < 450 ? 4 : 8"},
                "labelOverlap": True,
            },
        },
        "x2": {"field": "rf_max_mhz"},
        "y": {
            "field": "width_min_us",
            "type": "quantitative",
            "title": "Pulse width (µs)",
            "scale": {
                **ZOOM_DOMAIN,
                "domain": [0, full_bench.width_max_us.max() * 1.08],
            },
            "axis": {"tickCount": 6},
        },
        "y2": {"field": "width_max_us"},
    }
    palette = {
        "field": "name",
        "type": "nominal",
        "scale": {"domain": channels, "range": colors},
    }
    tooltip = [
        {"field": "name", "type": "nominal", "title": "Bench trace"},
        {"field": "rf_range", "type": "nominal", "title": "Carrier frequency"},
        {"field": "width_range", "type": "nominal", "title": "Pulse width"},
    ]
    bench_only = [{"filter": {"field": "kind", "equal": "channel"}}]
    return {
        "height": 290,
        "background": "#121b24",
        "padding": {"left": 3, "right": 12, "top": 12, "bottom": 4},
        "layer": [
            {
                "transform": bench_only,
                "mark": {"type": "rect", "fillOpacity": 0.26, "strokeWidth": 1.9},
                "encoding": {
                    **positions,
                    "fill": {
                        **palette,
                        "legend": {
                            "title": None,
                            "orient": "bottom",
                            "columns": 3,
                            "columnPadding": 16,
                            "rowPadding": 7,
                            "symbolType": "square",
                            "symbolOpacity": 1,
                        },
                    },
                    "stroke": {**palette, "legend": None},
                    "tooltip": tooltip,
                },
            },
            {
                "transform": [{"filter": {"field": "kind", "equal": "shared"}}],
                "mark": {
                    "type": "rect",
                    "fill": "#fff3ca",
                    "fillOpacity": 0.24,
                    "stroke": "#fff3ca",
                    "strokeWidth": 1.7,
                    "strokeDash": [4, 3],
                },
                "encoding": {**positions, "tooltip": tooltip},
            },
            {
                "transform": bench_only,
                "mark": {
                    "type": "text",
                    "align": "left",
                    "baseline": "top",
                    "dx": 4,
                    "dy": 3,
                    "fontSize": 13,
                    "fontWeight": "bold",
                    "fill": "#f6f8fb",
                },
                "encoding": {
                    "x": positions["x"],
                    "y": {**positions["y"], "field": "width_max_us"},
                    "text": {"field": "key", "type": "nominal"},
                    "tooltip": tooltip,
                },
            },
        ],
        "config": {
            "font": "Geist, sans-serif",
            "view": {"stroke": None},
            "axis": {
                "gridColor": "#2b3947",
                "gridDash": [2, 4],
                "domainColor": "#6d8295",
                "tickColor": "#566b7c",
                "labelColor": "#b8c7d3",
                "titleColor": "#e2eaf1",
                "labelFontSize": 12,
                "titleFontSize": 13,
                "labelPadding": 5,
                "titlePadding": 10,
            },
            "legend": {"labelColor": "#d9e3ec", "labelFontSize": 12, "offset": 14},
        },
    }


def plot_pulses(rows: pd.DataFrame, *, key: str) -> None:
    """Render selected channels from the saved bench against a fixed pair of axes."""
    if rows.empty:
        st.info(
            "Select a bench EOB or return a generator ID with SQL to show its RF range."
        )
        return

    names = dict(zip(rows.key, rows.label, strict=True))
    shared = bench.shared_ranges(rows)
    items = []
    for channel in rows.itertuples(index=False):
        items.append(
            {
                **channel._asdict(),
                "name": f"{channel.key} · {channel.label}",
                "kind": "channel",
                "rf_range": _rf_interval(channel),
                "width_range": _width_interval(channel),
            }
        )
    labels = [item["name"] for item in items]
    for pair in shared.itertuples(index=False):
        items.append(
            {
                **pair._asdict(),
                "name": f"{names[pair.left_key]} + {names[pair.right_key]}",
                "kind": "shared",
                "rf_range": _rf_interval(pair),
                "width_range": _width_interval(pair),
            }
        )

    st.vega_lite_chart(
        pd.DataFrame(items),
        _plot_spec(
            labels, [CHANNEL_COLORS[code] for code in rows.key], bench.samples()
        ),
        key=key,
        theme=None,
        width="stretch",
        alt=(
            "Horizontal axis is RF carrier frequency in MHz. Vertical axis is the duration "
            f"of one pulse in µs. {len(rows)} channel {'rectangle' if len(rows) == 1 else 'rectangles'} "
            f"and {len(shared)} shared {'area' if len(shared) == 1 else 'areas'}. "
            "Exact intervals appear below the chart."
        ),
    )
    rf_span = (rows.rf_max_mhz - rows.rf_min_mhz).median()
    pulse_span = (rows.width_max_us - rows.width_min_us).median()
    st.caption(
        f"{len(shared)} overlapping {'pair' if len(shared) == 1 else 'pairs'} · "
        f"Median RF span {rf_span:g} MHz · Median pulse-width span {pulse_span:g} µs"
    )
    st.markdown("**Shared ranges**")
    if shared.empty:
        st.caption(
            "Select another channel to compare its range."
            if len(rows) == 1
            else "The selected channels have no common area on these axes."
        )
    else:
        st.caption("Dashed outlines mark the area that each pair shares on both axes.")
        cards = "".join(
            "<li><strong>"
            + escape(item["name"])
            + "</strong><span>"
            + escape(item["rf_range"])
            + "</span><span>"
            + escape(item["width_range"])
            + "</span></li>"
            for item in items
            if item["kind"] == "shared"
        )
        st.html(
            """
            <style>
              .bench-ranges {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(145px,100%),1fr));gap:.55rem;
                padding:0!important;margin:0!important;list-style:none;color:#e3ebf2;}
              .bench-ranges li {display:grid;gap:.12rem;padding:.55rem .75rem;border:1px solid #364552;
                border-radius:.4rem;background:#16212b;font-size:.83rem;font-variant-numeric:tabular-nums;}
              .bench-ranges li strong {font-size:.88rem;margin-bottom:.12rem;}
              .bench-ranges li span {color:#c2ced8;}
            </style>
            """
            f'<ul class="bench-ranges" aria-label="Shared ranges">{cards}</ul>'
        )
    with st.expander("Bench measurements"):
        st.table(
            pd.DataFrame(
                [
                    {
                        "Channel": item["name"],
                        "RF carrier frequency": item["rf_range"],
                        "Pulse width": item["width_range"],
                    }
                    for item in items
                    if item["kind"] == "channel"
                ]
            ),
            hide_index=True,
        )
