"""Interface elements for the offline public electronic warfare reference library."""

import base64
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from radar_rebels.atlas import DESKS, render_map

ROOT = Path(__file__).resolve().parent


def page_heading(
    heading: str, description: str, section: str = "Public reference library"
) -> None:
    st.html(
        '<div class="context-line">'
        f'<div class="desktop-context">radar-rebels <span>/</span> {escape(section)}</div>'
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
    names = ", ".join(desk["name"] for desk in DESKS if desk["id"] in packs) or "none"
    description = f"Map of four fictional regional exercise desks in Germany. Selected desks: {names}."
    st.html(
        '<section class="map-panel"><div class="map-heading"><h2>Reading-list desks</h2>'
        '<span class="map-region">Germany</span></div>'
        f'<img class="map-graphic" src="data:image/svg+xml;base64,{graphic}" alt="{escape(description, quote=True)}">'
        '<div class="map-foot"><div class="map-legend">'
        '<span><i class="selected-desk"></i>Selected desk</span>'
        '<span><i class="available-desk"></i>Available</span></div>'
        "<small>Natural Earth · NOAA</small></div></section>"
    )


def reference_table(
    records: pd.DataFrame, jobs: tuple[str, ...] = (), *, source: bool = False
) -> None:
    values = {
        "Designation": records.system_id,
        "Catalogue name": records.name,
        "Names in record": records.aliases.map(" · ".join),
    }
    if source:
        values["Historical context"] = records.context
        values["Reading lists"] = records.pack_ids.map(", ".join)
    if "citations" in jobs:
        values["Citation check"] = records.citation_flag
    if "summary" in jobs:
        values["Median names per source"] = records.median_labels_per_source
    if "echo" in jobs:
        values["Simulated editorial note"] = records.review_note
    st.dataframe(
        pd.DataFrame(values),
        hide_index=True,
        width="stretch",
        height="content",
        alt="System designations, catalogue names and indexed aliases.",
    )


def briefing_notes() -> None:
    with st.expander("EW terminology", icon=":material/menu_book:"):
        st.markdown(
            "**Electronic order of battle (EOB).** An EOB describes the emitters associated with a force "
            "or activity. In the EOB workspace, each list selects a group of fictional exercise emitters."
        )
        st.markdown(
            "**Mission data file (MDF).** Aircraft electronic warfare equipment can carry a library "
            "of reference information about signals it may encounter. A mission data file supplies "
            "that information to the onboard equipment."
        )
        st.markdown(
            "**System and emitter.** SA-6 designates the Kub surface-to-air system. A radar emitter "
            "is an individual source of radio emissions. A radar station is one component of Kub."
        )
        st.markdown(
            "**Radar warning receiver (RWR).** A receiver listens for radar emissions and alerts "
            "the crew when it detects a potential radar threat."
        )
        st.markdown(
            "**Catalogue name and alias.** Publications can use different names for one system. "
            "The library retains the source and location of each recorded name."
        )
