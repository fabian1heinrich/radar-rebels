"""Local interface elements for the Feldatlas survey workflow."""

from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from radar_rebels import weather

ROOT = Path(__file__).resolve().parent
COLORS = ["#19715d", "#bc633c", "#5968a1", "#8b7624"]


def masthead() -> None:
    st.html(ROOT / "style.css")
    st.html(
        '<header class="masthead"><div class="mast-inner"><div class="wordmark">'
        '<img src="app/static/mark.svg" alt="" width="32" height="32"><span>Feldatlas</span><span class="product">Observation studio</span>'
        '</div><span class="local-state"><i></i>Offline workspace</span></div></header>'
    )


def title(heading: str, subheading: str) -> None:
    st.html(
        '<div class="page-heading"><div>'
        f"<h1>{escape(heading)}</h1><p>{escape(subheading)}</p></div>"
        '<span class="dataset-tag">Synthetic weather data</span></div>'
    )


def panel_title(heading: str, metadata: str = "") -> None:
    st.html(
        f'<div class="panel-title"><h2>{escape(heading)}</h2>'
        f"<span>{escape(metadata)}</span></div>"
    )


def stats(items: list[tuple[str, str]]) -> None:
    content = "".join(
        f"<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>"
        for label, value in items
    )
    st.html(f'<dl class="statistics">{content}</dl>')


def range_plot(ranges: pd.DataFrame, reference: pd.DataFrame, key: str) -> None:
    """Keep both stages on the same physical axes for a given selection."""
    low = float(reference.temp_min.min()) - 2
    high = float(reference.temp_max.max()) + 2
    data = ranges.assign(plan=ranges.plan_id.map(weather.PLANS))
    spec = {
        "height": 310,
        "mark": {"type": "rect", "fillOpacity": 0.1, "strokeWidth": 1.8},
        "encoding": {
            "x": {
                "field": "temp_min",
                "type": "quantitative",
                "title": "Air temperature (°C)",
                "scale": {"domain": [low, high]},
            },
            "x2": {"field": "temp_max"},
            "y": {
                "field": "humidity_min",
                "type": "quantitative",
                "title": "Relative humidity (%)",
                "scale": {"domain": [0, 100]},
            },
            "y2": {"field": "humidity_max"},
            "color": {
                "field": "plan",
                "type": "nominal",
                "title": None,
                "scale": {"domain": list(weather.PLANS.values()), "range": COLORS},
                "legend": {
                    "orient": "bottom",
                    "columns": 2,
                    "values": list(data.plan.unique()),
                },
            },
            "stroke": {
                "field": "plan",
                "type": "nominal",
                "scale": {"domain": list(weather.PLANS.values()), "range": COLORS},
                "legend": None,
            },
            "tooltip": [
                {"field": field, "title": label, "type": kind}
                for field, label, kind in [
                    ("station", "Station", "nominal"),
                    ("station_id", "ID", "nominal"),
                    ("temp_min", "Lower °C", "quantitative"),
                    ("temp_max", "Upper °C", "quantitative"),
                    ("humidity_min", "Lower RH %", "quantitative"),
                    ("humidity_max", "Upper RH %", "quantitative"),
                ]
            ],
        },
        "config": {
            "background": "#ffffff",
            "axis": {
                "labelColor": "#496157",
                "titleColor": "#344d43",
                "gridColor": "#e5ebe4",
                "domainColor": "#aebcaf",
                "titleFontSize": 13,
                "labelFontSize": 12,
                "titlePadding": 10,
            },
            "legend": {"labelColor": "#344d43", "labelFontSize": 13},
            "view": {"stroke": None},
        },
    }
    st.vega_lite_chart(
        data,
        spec,
        theme=None,
        width="stretch",
        key=key,
        alt="One rectangle per weather station, bounded by its temperature and humidity ranges. Overlapping rectangles share both ranges.",
    )


def range_table(ranges: pd.DataFrame, jobs: tuple[str, ...] = ()) -> None:
    columns = {
        "station_id": "ID",
        "station": "Station",
        "sample_count": "Samples",
        "temp_min": "Low °C",
        "temp_max": "High °C",
        "humidity_min": "Low RH %",
        "humidity_max": "High RH %",
    }
    if "flag" in jobs:
        columns["overlap_with"] = "Overlapping station IDs"
    if "cirrus" in jobs:
        columns["quality_note"] = "Cirrus note (simulated)"
    st.dataframe(
        ranges[list(columns)].rename(columns=columns), hide_index=True, width="stretch"
    )
