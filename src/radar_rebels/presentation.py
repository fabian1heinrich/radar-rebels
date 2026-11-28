"""Interface elements for the offline radar-rebels classroom."""

import base64
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from radar_rebels import exercise
from radar_rebels.atlas import DESKS, render_map

ROOT = Path(__file__).resolve().parent
CATEGORY_COLORS = {
    "Vocabulary": "#ffb653",
    "References": "#76bdf2",
    "Recordkeeping": "#83d4be",
    "Change history": "#bcacef",
}


def page_heading(heading: str, description: str) -> None:
    st.html(
        '<div class="context-line">'
        '<div class="desktop-context">German Air Force training <span>/</span> Classroom exercise</div>'
        '<div class="mobile-brand"><img src="app/static/mark.svg" alt="">radar-rebels</div>'
        '<span class="offline-state"><i></i>Offline</span></div>'
        f'<div class="page-heading"><h1>{escape(heading)}</h1><p>{escape(description)}</p></div>'
    )


def panel_title(heading: str, detail: str = "") -> None:
    meta = f'<span class="panel-detail">{escape(detail)}</span>' if detail else ""
    st.html(f'<div class="panel-heading"><h2>{escape(heading)}</h2>{meta}</div>')


def metrics(items: list[tuple[str, str, str]]) -> None:
    fields = "".join(
        f"<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd>"
        f'<span class="metric-detail">{escape(detail)}</span></div>'
        for label, value, detail in items
    )
    st.html(f'<dl class="metrics">{fields}</dl>')


def exercise_map(packs: tuple[str, ...]) -> None:
    graphic = base64.b64encode(render_map(DESKS, packs).encode()).decode("ascii")
    names = ", ".join(exercise.PACKS[pack] for pack in packs) or "None"
    description = f"Map of four fictional regional exercise desks in Germany. Selected desks: {names}."
    st.html(
        '<section class="map-panel"><div class="map-heading"><h2>Exercise map</h2>'
        '<span class="map-region">Germany</span></div>'
        f'<img class="map-graphic" src="data:image/svg+xml;base64,{graphic}" alt="{escape(description, quote=True)}">'
        '<div class="map-foot"><div class="map-legend">'
        '<span><i class="selected-desk"></i>Selected desk</span>'
        '<span><i class="available-desk"></i>Available</span></div>'
        "<small>Natural Earth · NOAA</small></div></section>"
    )


def citation_chart(cards: pd.DataFrame, key: str) -> None:
    """Plot inclusive page and edition intervals as boxes with half-unit margins."""
    plot = cards.assign(
        left=cards.page_start - 0.5,
        right=cards.page_end + 0.5,
        bottom=cards.edition_start - 0.5,
        top=cards.edition_end + 0.5,
    )
    palette = {"domain": list(CATEGORY_COLORS), "range": list(CATEGORY_COLORS.values())}
    spec = {
        "height": 290,
        "background": "#151c24",
        "mark": {"type": "rect", "fillOpacity": 0.13, "strokeWidth": 1.7},
        "encoding": {
            "x": {
                "field": "left",
                "type": "quantitative",
                "title": "Handbook page",
                "scale": {"domain": [0.5, 55.5], "nice": False, "zero": False},
                "axis": {"tickCount": 8, "format": "d"},
            },
            "x2": {"field": "right"},
            "y": {
                "field": "bottom",
                "type": "quantitative",
                "title": "Handbook edition",
                "scale": {"domain": [0.35, 6.65], "nice": False, "zero": False},
                "axis": {"values": [1, 2, 3, 4, 5, 6], "format": "d"},
            },
            "y2": {"field": "top"},
            "color": {
                "field": "category",
                "type": "nominal",
                "title": None,
                "scale": palette,
                "legend": {
                    "orient": "bottom",
                    "columns": 2,
                    "values": sorted(set(cards.category)),
                },
            },
            "stroke": {
                "field": "category",
                "type": "nominal",
                "scale": palette,
                "legend": None,
            },
            "tooltip": [
                {"field": field, "title": title, "type": kind}
                for field, title, kind in (
                    ("title", "Card", "nominal"),
                    ("card_id", "ID", "nominal"),
                    ("page_start", "First page", "quantitative"),
                    ("page_end", "Last page", "quantitative"),
                    ("edition_start", "First edition", "quantitative"),
                    ("edition_end", "Last edition", "quantitative"),
                )
            ],
        },
        "config": {
            "axis": {
                "labelColor": "#b6c3cf",
                "titleColor": "#d5e0e8",
                "gridColor": "#2b3643",
                "domainColor": "#566575",
                "tickColor": "#566575",
                "labelFontSize": 12,
                "titleFontSize": 13,
                "titlePadding": 9,
            },
            "legend": {"labelColor": "#c0ccd7", "labelFontSize": 12, "labelLimit": 150},
            "view": {"stroke": None},
        },
    }
    st.vega_lite_chart(
        plot,
        spec,
        width="stretch",
        theme=None,
        key=key,
        alt="Each card covers a range of pages and editions. Boxes overlap when two cards share at least one page in the same edition.",
    )


def card_table(
    cards: pd.DataFrame, jobs: tuple[str, ...] = (), *, source: bool = False
) -> None:
    values = {
        "ID": cards.card_id,
        "Teaching card": cards.title,
        "Pages": cards.page_start.astype(str) + "–" + cards.page_end.astype(str),
        "Editions": cards.edition_start.astype(str)
        + "–"
        + cards.edition_end.astype(str),
        "Topic": cards.category,
        "Exercise packs": cards.pack_ids,
    }
    if "flag" in jobs:
        values["Shares citation with"] = cards.overlap_with.replace("", "—")
    if "median" in jobs:
        values["Median clarity (1–5)"] = cards.median_rating
    if "echo" in jobs:
        values["EchoScribe review note"] = cards.review_note
    if source:
        values["Clarity ratings (1–5)"] = (
            cards[["rating_1", "rating_2", "rating_3"]]
            .astype(str)
            .agg(" / ".join, axis=1)
        )
        values["Learning prompt"] = cards.learning_prompt
    st.dataframe(
        pd.DataFrame(values),
        hide_index=True,
        width="stretch",
        height=min(360, 38 + 35 * len(cards)),
        alt="Tabular card citations, including the handbook pages and editions used in the chart.",
    )


def briefing_notes() -> None:
    with st.expander("EW briefing notes", icon=":material/menu_book:"):
        st.markdown(
            "**EloKa.** The Bundeswehr uses this abbreviation for Elektronische Kampfführung, or electronic warfare."
        )
        st.markdown(
            "**Electronic order of battle (EOB).** An EOB lists the emitters and sensors expected during a mission. "
            "Each classroom pack selects teaching material for a fictional regional desk."
        )
        st.markdown(
            "**Catalogue vocabulary.** SA-6, SA-8, SA-13 and S-300 are examples of system designations. "
            "Radio frequency, pulse width, amplitude and pulse repetition interval are signal terms a reader may encounter."
        )
        st.markdown(
            "**Mission data file (MDF).** In the aircraft workflow, a prepared binary is loaded onto the aircraft. "
            "This exercise produces a desktop debrief containing the reviewed citations and job history."
        )
