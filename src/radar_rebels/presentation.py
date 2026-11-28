"""Interface elements for the offline public electronic warfare reference library."""

import base64
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from radar_rebels import library
from radar_rebels.atlas import DESKS, render_map

ROOT = Path(__file__).resolve().parent


def page_heading(heading: str, description: str) -> None:
    st.html(
        '<div class="context-line">'
        '<div class="desktop-context">Electronic warfare <span>/</span> Public reference library</div>'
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
        '<section class="map-panel"><div class="map-heading"><h2>Exercise EOB regions</h2>'
        '<span class="map-region">Germany</span></div>'
        f'<img class="map-graphic" src="data:image/svg+xml;base64,{graphic}" alt="{escape(description, quote=True)}">'
        '<div class="map-foot"><div class="map-legend">'
        '<span><i class="selected-desk"></i>Selected desk</span>'
        '<span><i class="available-desk"></i>Available</span></div>'
        "<small>Natural Earth · NOAA</small></div></section>"
    )


def alias_chart(
    source: pd.DataFrame, prepared: pd.DataFrame | None = None, *, key: str
) -> None:
    """Count the actual label occurrences in each version of the selected records."""
    if source.empty:
        st.caption("Select a collection to see its recorded names.")
        return
    versions = {"Source": source}
    if prepared is not None:
        versions["Reviewed"] = prepared
    data = pd.DataFrame.from_records(
        {
            "system": record.system_id,
            "version": version,
            "entries": len(record.aliases),
            "names": " · ".join(record.aliases),
        }
        for version, records in versions.items()
        for record in records.itertuples(index=False)
    )
    # Both versions use the source scale, so a reduction in bar length remains
    # visible when a reviewer navigates back and forth between workflow stages.
    maximum = int(data.entries.max()) + 1
    labels = list(versions)
    groups = list(source.system_id)
    spec = {
        "height": 74 * len(groups) if prepared is not None else 48 * len(groups),
        "background": "#151c24",
        "encoding": {
            "y": {
                "field": "system",
                "type": "nominal",
                "title": None,
                "sort": groups,
                "axis": {"ticks": False, "domain": False, "labelPadding": 12},
            },
            "yOffset": {"field": "version", "type": "nominal", "sort": labels},
            "x": {
                "field": "entries",
                "type": "quantitative",
                "title": "Catalogue name entries",
                "scale": {"domain": [0, maximum], "nice": False},
                "axis": {
                    "tickMinStep": 1,
                    "format": "d",
                    "tickCount": min(maximum + 1, 8),
                },
            },
            "tooltip": [
                {"field": "system", "title": "Designation", "type": "nominal"},
                {"field": "version", "title": "Record", "type": "nominal"},
                {"field": "entries", "title": "Entries", "type": "quantitative"},
                {"field": "names", "title": "Names", "type": "nominal"},
            ],
        },
        "layer": [
            {
                "mark": {"type": "bar", "height": 14, "cornerRadiusEnd": 3},
                "encoding": {
                    "color": {
                        "field": "version",
                        "type": "nominal",
                        "title": None,
                        "scale": {
                            "domain": labels,
                            "range": ["#78a9c9", "#ffb653"][: len(labels)],
                        },
                        "legend": {
                            "orient": "top",
                            "direction": "horizontal",
                            "symbolType": "square",
                        },
                    }
                },
            },
            {
                "mark": {
                    "type": "text",
                    "align": "left",
                    "baseline": "middle",
                    "dx": 7,
                    "fontSize": 13,
                    "fontWeight": 600,
                    "color": "#e4ebf1",
                },
                "encoding": {
                    "text": {"field": "entries", "type": "quantitative", "format": "d"}
                },
            },
        ],
        "config": {
            "axis": {
                "labelColor": "#b6c3cf",
                "titleColor": "#d5e0e8",
                "gridColor": "#303b47",
                "domainColor": "#566575",
                "tickColor": "#566575",
                "labelFontSize": 12,
                "titleFontSize": 13,
                "titlePadding": 10,
            },
            "legend": {"labelColor": "#d5e0e8", "labelFontSize": 12, "offset": 9},
            "view": {"stroke": None},
        },
    }
    counts = data.groupby("system", sort=False)
    summary = ". ".join(
        f"{system}: "
        + ", ".join(f"{r.version.lower()} {r.entries}" for r in group.itertuples())
        for system, group in counts
    )
    st.vega_lite_chart(
        data,
        spec,
        width="stretch",
        theme=None,
        key=key,
        alt=f"Counts of recorded name entries by system. {summary}.",
    )


def reference_table(
    records: pd.DataFrame, jobs: tuple[str, ...] = (), *, source: bool = False
) -> None:
    values = {
        "Designation": records.system_id,
        "Catalogue name": records.name,
        "Names in record": records.aliases.map(" · ".join),
        "Citations": records.source_ids.map(", ".join),
    }
    if source:
        values["Historical context"] = records.context
        values["Exercise EOBs"] = records.pack_ids.map(", ".join)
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
        alt="Public system designations with their catalogue names, recorded aliases and citation identifiers.",
    )


def bibliography(records: pd.DataFrame) -> None:
    """Show local bibliographic and name-level evidence, grouped by publication."""
    if records.empty:
        st.caption("The selection contains no publications.")
        return
    ids = tuple(records.system_id)
    sources = library.sources(ids)
    names = library.alias_citations(ids)
    for source_id, entries in sources.groupby("source_id", sort=False):
        publication = entries.iloc[0]
        with st.expander(f"{publication.publisher} · {publication.title}"):
            st.caption(f"{source_id} · Accessed {publication.accessed}")
            evidence = names[names.source_id == source_id]
            for item in entries.itertuples(index=False):
                cited = evidence.loc[
                    evidence.system_id == item.system_id, "alias"
                ].drop_duplicates()
                st.markdown(f"**{item.system_id}** · {item.locator}")
                st.write(item.annotation)
                if not cited.empty:
                    st.caption("Names recorded here · " + " · ".join(cited))
            st.markdown(f"[Open publisher’s original]({publication.url})")


def briefing_notes() -> None:
    with st.expander("EW terminology", icon=":material/menu_book:"):
        st.markdown(
            "**Electronic order of battle (EOB).** An EOB describes the emitters associated with a force "
            "or activity. Here each fictional exercise list selects which systems to study."
        )
        st.markdown(
            "**Mission data file (MDF).** Aircraft electronic warfare equipment can carry a library "
            "of reference information about signals it may encounter. A mission data file supplies "
            "that information to the onboard equipment. "
            "[U.S. Air Force, 53rd Wing](https://www.eglin.af.mil/News/Article/1368188/53rd-wing-delivers-f-35-mission-data-file-to-norway/)"
        )
        st.markdown(
            "**System and emitter.** SA-6 designates the Kub surface-to-air system. A radar emitter "
            "is an individual source of radio emissions. The Polish Aviation Museum catalogues "
            "a radar station as one component of Kub. "
            "[Polish Aviation Museum](https://muzeumlotnictwa.pl/en/eksponaty/stacja-wykrywania-i-naprowadzania-surn-1s91m1-2/)"
        )
        st.markdown(
            "**Radar warning receiver (RWR).** A receiver listens for radar emissions and alerts "
            "the crew when it detects a potential radar threat. "
            "[U.S. Air Force, Yokota](https://www.yokota.af.mil/News/Yokota-News/Article-Display/Article/3108117/374th-maintainers-keep-c-130s-flying/)"
        )
        st.markdown(
            "**Catalogue name and alias.** Publications can use different names for one system. "
            "The library retains the source and location of each recorded name."
        )


def spectrum_vocabulary() -> None:
    with st.expander(
        "Signal vocabulary · RF and pulse width", icon=":material/graphic_eq:"
    ):
        st.html(
            '<img class="concept-plot" src="app/static/spectrum-example.svg" '
            'alt="Unscaled radio frequency and pulse width axes with two example rectangles. '
            'Hatching marks the area they share.">'
        )
        st.caption(
            "Radio frequency counts wave cycles per second. Pulse width measures how long one pulse lasts. "
            "Hatching shows the intersection of two invented ranges in this glossary illustration."
        )
