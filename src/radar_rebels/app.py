"""Feldatlas, an offline workspace for preparing synthetic weather surveys."""

import base64
import hashlib

import streamlit as st

from radar_rebels import weather
from radar_rebels.atlas import render_map
from radar_rebels.presentation import (
    ROOT,
    masthead,
    panel_title,
    range_plot,
    range_table,
    stats,
    title,
)

STAGES = ("Plans", "Query", "Processing", "Export")
PLAN_TERRAIN = {
    "NORTH": "Dunes & salt marshes",
    "RHINE": "Floodplains & vineyards",
    "ALPINE": "Pastures & lake shores",
    "ELBE": "Meadows & riverbanks",
}
JOB_HINT = {
    "calibrate": "Apply each probe’s humidity offset.",
    "trim": "Use the central 80% of readings.",
    "flag": "Mark pairs that share both ranges.",
    "cirrus": "Generate a rule-based quality note.",
}


def go(stage: int) -> None:
    st.session_state.stage = stage


def change_plan(plan_id: str) -> None:
    state = st.session_state
    selected = set(state.plans)
    if state[f"pick_{plan_id}"]:
        selected.add(plan_id)
    else:
        selected.discard(plan_id)
    state.plans = tuple(p for p in weather.PLANS if p in selected)
    for key in ("readings", "baseline", "prepared"):
        state.pop(key, None)


def change_job(job_id: str) -> None:
    state = st.session_state
    selected = set(state.jobs)
    if state[f"job_{job_id}"]:
        selected.add(job_id)
    else:
        selected.discard(job_id)
    state.jobs = tuple(j for j in weather.JOBS if j in selected)
    state.pop("prepared", None)


def query_catalog() -> None:
    state = st.session_state
    state.readings = weather.query(state.plans)
    state.baseline = weather.summarize(state.readings)
    state.pop("prepared", None)
    go(1)


def run_jobs() -> None:
    state = st.session_state
    state.prepared = weather.summarize(state.readings, state.jobs)


def progress() -> None:
    state = st.session_state
    entered = [True, "readings" in state, "readings" in state, "prepared" in state]
    with st.container(key="progress"):
        columns = st.columns(4, gap="xsmall", wrap=False)
        for ix, column in enumerate(columns):
            with column:
                status = "current" if state.stage == ix else "open"
                st.button(
                    STAGES[ix],
                    key=f"{status}_step_{ix}",
                    disabled=not entered[ix],
                    width="stretch",
                    on_click=go,
                    args=(ix,),
                )


def plan_view() -> None:
    state = st.session_state
    catalog = weather.catalog()
    active = catalog[catalog.plan_id.isin(state.plans)]
    left, right = st.columns([1.62, 1], gap="medium")
    with left:
        stations = catalog.rename(
            columns={
                "station_id": "id",
                "station": "name",
                "latitude": "lat",
                "longitude": "lon",
            }
        ).to_dict(orient="records")
        map_svg = render_map(stations, set(active.station_id))
        encoded_map = base64.b64encode(map_svg.encode()).decode("ascii")
        map_description = (
            f"Map of Germany with {len(active)} selected weather stations. "
            + ", ".join(active.station)
        )
        st.html(
            '<section class="map-plate"><div class="map-head"><h2>Station coverage</h2>'
            '<span class="map-head-meta">DE / Germany</span></div>'
            f'<div class="map-body"><img src="data:image/svg+xml;base64,{encoded_map}" '
            f'alt="{map_description}"></div>'
            '<div class="map-foot"><span class="map-legend"><b></b>Selected'
            "<i></i>Other stations</span><small>Natural Earth · NOAA</small></div></section>"
        )
    with right, st.container(key="card_plan"):
        panel_title("Collection plans", f"{len(state.plans)} of {len(weather.PLANS)}")
        st.caption("Select the regions to include in your survey.")
        for plan_id, name in weather.PLANS.items():
            count = (catalog.plan_id == plan_id).sum()
            st.checkbox(
                f"**{name}**  \n{count} stations · {PLAN_TERRAIN[plan_id]}",
                value=plan_id in state.plans,
                key=f"pick_{plan_id}",
                on_change=change_plan,
                args=(plan_id,),
                width="stretch",
            )
        st.button(
            "Query station catalogue",
            icon=":material/database:",
            type="primary",
            key="query_catalog",
            width="stretch",
            disabled=active.empty,
            on_click=query_catalog,
        )
        if active.empty:
            st.caption("Select at least one plan to query the catalogue.")
        else:
            st.caption(f"{len(active)} selected stations · Hourly observations")
    st.html(
        '<div class="footer-line"><span>Survey window · 12–13 May 2026 UTC</span>'
        "<span>Source · Bundled station catalogue</span></div>"
    )


def query_view() -> None:
    state = st.session_state
    stats(
        [
            ("Observations", f"{len(state.readings):,}"),
            ("Stations", str(len(state.baseline))),
            ("Overlapping pairs", str(len(weather.overlap_pairs(state.baseline)))),
        ]
    )
    with st.container(key="card_baseline"):
        panel_title("Measured ranges", "Source observations")
        st.caption(
            "Each box spans one station’s observed temperature and humidity. Hover for its bounds."
        )
        range_plot(state.baseline, state.baseline, "source_chart")
    with st.container(key="card_records"):
        panel_title("Queried observations", f"{len(state.readings):,} records")
        st.dataframe(
            state.readings.rename(
                columns={
                    "station_id": "ID",
                    "station": "Station",
                    "observed_at": "Timestamp (UTC)",
                    "temperature_c": "Air °C",
                    "humidity_pct": "RH %",
                    "plan_id": "Plan",
                    "humidity_bias_pct": "RH bias (pp)",
                    "latitude": "Latitude",
                    "longitude": "Longitude",
                }
            ),
            hide_index=True,
            height=240,
            column_order=[
                "ID",
                "Station",
                "Timestamp (UTC)",
                "Air °C",
                "RH %",
                "Plan",
                "RH bias (pp)",
                "Latitude",
                "Longitude",
            ],
        )
    st.button(
        "Choose processing jobs",
        type="primary",
        icon=":material/tune:",
        on_click=go,
        args=(2,),
    )


def processing_view() -> None:
    state = st.session_state
    finished = "prepared" in state
    left, right = st.columns([1.65, 1], gap="medium")
    with left, st.container(key="card_result_chart"):
        if finished:
            panel_title("Prepared ranges", f"{len(state.jobs)} jobs run")
            pairs = len(weather.overlap_pairs(state.prepared))
            baseline_pairs = len(weather.overlap_pairs(state.baseline))
            st.caption(
                f"{pairs} overlapping station pairs after processing · {baseline_pairs} before"
            )
            range_plot(state.prepared, state.baseline, "prepared_chart")
        else:
            panel_title("Source ranges", "Before processing")
            st.caption("Run the selected jobs to view the prepared station ranges.")
            range_plot(state.baseline, state.baseline, "pending_chart")
    with right, st.container(key="card_jobs"):
        panel_title("Processing jobs", f"{len(state.jobs)} selected")
        for job_id, name in weather.JOBS.items():
            st.checkbox(
                f"**{name}**  \n{JOB_HINT[job_id]}",
                value=job_id in state.jobs,
                width="stretch",
                key=f"job_{job_id}",
                on_change=change_job,
                args=(job_id,),
            )
        st.button(
            "Run selected jobs",
            icon=":material/play_arrow:",
            type="primary",
            width="stretch",
            on_click=run_jobs,
            disabled=not state.jobs,
        )
        if not state.jobs:
            st.caption("Select at least one job to prepare the survey.")
    if finished:
        with st.container(key="card_result_table"):
            panel_title("Prepared station records")
            range_table(state.prepared, state.jobs)
        st.button(
            "Review export",
            type="primary",
            icon=":material/inventory_2:",
            on_click=go,
            args=(3,),
        )


def export_view() -> None:
    state = st.session_state
    blob = weather.export_snapshot(state.plans, state.jobs, state.prepared)
    manifest = weather.read_snapshot(blob)
    fingerprint = hashlib.sha256(blob).hexdigest()
    filename = f"feldatlas-{fingerprint[:10]}.wxobs"
    stats(
        [
            ("Prepared stations", str(len(manifest["stations"]))),
            ("Jobs applied", str(len(manifest["jobs"]))),
            ("Archive size", f"{len(blob):,} B"),
        ]
    )
    left, right = st.columns([1.55, 1], gap="medium")
    with left, st.container(key="card_export"):
        panel_title("Weather archive", "WXOBS / v1")
        st.html(
            f'<div class="file-head"><span class="file-symbol">WX</span><div>'
            f"<h3>{filename}</h3><p>Verified binary snapshot</p></div></div>"
        )
        st.caption(
            "Includes station ranges, units, job methods, quality notes and source provenance."
        )
        st.download_button(
            "Download weather archive",
            key="download",
            data=blob,
            file_name=filename,
            mime="application/octet-stream",
            type="primary",
            icon=":material/download:",
            on_click="ignore",
        )
        with st.expander("Integrity details"):
            st.write(
                "The app verified the embedded payload checksum by reading the archive back."
            )
            st.caption("SHA-256 of the complete download")
            st.code(fingerprint, language=None, wrap_lines=True)
    with right, st.container(key="card_manifest"):
        panel_title("Run manifest")
        st.markdown("**Collection plans**")
        st.write(", ".join(plan["name"] for plan in manifest["plans"]))
        st.markdown("**Jobs applied, in order**")
        st.markdown(
            "\n".join(
                f"{i}. {job['name']}" for i, job in enumerate(manifest["jobs"], 1)
            )
        )
        st.caption("Survey window · 12–13 May 2026 UTC")


def main() -> None:
    st.set_page_config(
        page_title="Feldatlas · Observation studio",
        page_icon=str(ROOT / "static/mark.svg"),
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    state = st.session_state
    state.setdefault("stage", 0)
    state.setdefault("plans", ("NORTH", "RHINE"))
    state.setdefault("jobs", ("trim", "flag"))
    masthead()
    headings = [
        (
            "Survey workspace",
            "Assemble a regional weather survey from the German station catalogue.",
        ),
        (
            "Station query",
            "Inspect the selected observations and see where station ranges overlap.",
        ),
        (
            "Processing studio",
            "Prepare station ranges and review the effects of each job.",
        ),
        (
            "Export survey",
            "Review the run manifest and download the prepared weather archive.",
        ),
    ]
    title(*headings[state.stage])
    progress()
    (plan_view, query_view, processing_view, export_view)[state.stage]()


if __name__ == "__main__":
    main()
