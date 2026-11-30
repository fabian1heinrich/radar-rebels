"""Run preparation jobs with simulated AI review, compare, and export with provenance."""

import gzip
import time
from datetime import UTC, datetime

import pandas as pd
import streamlit as st

from radar_rebels import emitter_db, pipeline, spectrum_chart, state
from radar_rebels.presentation import (
    count_text,
    joined,
    metric_row,
    page_heading,
    panel_title,
)
from radar_rebels.query_view import axis_selector, top_pairs

SPECTRA_DELAY_S = 0.4
ACCEPT_CONFIDENCE = 0.75
SPECTRA_STAGES = (
    "Embedding emitter modes…",
    "Scoring pairwise ambiguity…",
    "Drafting deconfliction proposals…",
    "Ranking proposals by confidence…",
)
MOCK_BINARY = bytes(2_000_000)
AIRCRAFT = {
    "Eurofighter": "eurofighter",
    "PA-200 Tornado": "tornado",
    "Airbus A400M": "a400m",
}
REVIEW_COLUMNS = {
    "Accept": st.column_config.CheckboxColumn("Accept", width="small"),
    "rec_id": st.column_config.TextColumn("ID", width="small"),
    "action": st.column_config.TextColumn("Action", width="small"),
    "title": st.column_config.TextColumn("Proposal"),
    "confidence": st.column_config.ProgressColumn(
        "Confidence", min_value=0.0, max_value=1.0, format="%.2f"
    ),
    "expected_effect": st.column_config.TextColumn("Expected effect"),
    "rationale": st.column_config.TextColumn("Rationale"),
}


def job_steps() -> list[tuple[str, dict]]:
    """The checked jobs with their parameter controls, in display order."""
    session = st.session_state
    lower, upper = session.get("param_percentiles", (5.0, 95.0))
    threshold = session.get("param_threshold", 0.0)
    params = {
        "outliers": {"k": session.get("param_k", 1.5)},
        "tighten": {"lower": lower, "upper": upper},
        "ambiguity": {"threshold": threshold},
        "spectra": {"threshold": threshold},
    }
    return [
        (key, params.get(key, {}))
        for key in pipeline.JOBS
        if session.get(f"job_{key}", True)
    ]


def request_run() -> None:
    session = st.session_state
    state.clear_preparation()
    session.run_request = job_steps()


def jobs_card() -> None:
    with st.container(key="card_jobs"):
        panel_title("Preparation jobs")
        for key, job in pipeline.JOBS.items():
            st.checkbox(
                f"**{job.name}**  \n{job.description}",
                value=True,
                key=f"job_{key}",
                on_change=state.clear_preparation,
                persist_state="session",
            )
        with st.expander("Job parameters", icon=":material/tune:"):
            st.number_input(
                "Outlier fence (IQR k)",
                min_value=0.0,
                max_value=10.0,
                value=1.5,
                step=0.1,
                key="param_k",
                on_change=state.clear_preparation,
                persist_state="session",
            )
            st.slider(
                "Tighten percentiles",
                0.0,
                100.0,
                (5.0, 95.0),
                step=1.0,
                key="param_percentiles",
                on_change=state.clear_preparation,
                persist_state="session",
            )
            st.slider(
                "Ambiguity threshold (score)",
                0.0,
                1.0,
                0.0,
                step=0.05,
                key="param_threshold",
                on_change=state.clear_preparation,
                persist_state="session",
            )
        chosen = job_steps()
        st.button(
            "Run selected jobs" if chosen else "Use queried records",
            key="run_jobs",
            type="primary",
            icon=":material/play_arrow:",
            on_click=request_run,
        )


def intercepts_for(rows: pd.DataFrame) -> pd.DataFrame:
    return emitter_db.intercepts(rows.mode_id)


def start_run(steps: list[tuple[str, dict]]) -> None:
    """Run the jobs, pausing for operator review first when SPECTRA is selected."""
    session = st.session_state
    rows = session.query_rows
    intercepts = intercepts_for(rows)
    if "spectra" not in {key for key, _ in steps}:
        finish(steps, intercepts, accept=None)
        return
    with st.status("SPECTRA is analysing the spectrum…", expanded=True) as status:
        for message in SPECTRA_STAGES:
            st.write(message)
            time.sleep(SPECTRA_DELAY_S)
        recs = pipeline.preview_recommendations(rows, intercepts, steps)
        status.update(
            label=f"SPECTRA proposed {count_text(len(recs), 'change')} for review",
            state="complete",
            expanded=False,
        )
    session.review = {"steps": steps, "recs": recs}


def finish(steps, intercepts, accept) -> None:
    session = st.session_state
    session.result = pipeline.run(session.query_rows, intercepts, steps, accept=accept)
    session.result_time = datetime.now(UTC)
    session.pop("review", None)


def review_card() -> None:
    session = st.session_state
    review = session.review
    recs = review["recs"]
    with st.container(key="card_review"):
        panel_title("SPECTRA proposals", "Simulated AI · you decide")
        if recs.empty:
            st.info("SPECTRA found nothing to propose for the remaining records.")
        else:
            st.caption(
                "Nothing changes until you accept a proposal. Proposals with a "
                f"confidence of {ACCEPT_CONFIDENCE:.0%} or more are pre-selected."
            )
        table = recs[
            ["rec_id", "action", "title", "confidence", "expected_effect", "rationale"]
        ].copy()
        table.insert(0, "Accept", table.confidence >= ACCEPT_CONFIDENCE)
        edited = st.data_editor(
            table,
            key="spectra_review",
            column_config=REVIEW_COLUMNS,
            disabled=[c for c in table.columns if c != "Accept"],
            hide_index=True,
            width="stretch",
            num_rows="fixed",
        )
        accepted = list(edited.loc[edited["Accept"], "rec_id"])
        if st.button(
            "Apply decisions",
            key="apply_decisions",
            type="primary",
            icon=":material/check:",
        ):
            finish(review["steps"], intercepts_for(session.query_rows), accepted)
            st.rerun()


def charts_card(result) -> None:
    before_rows = st.session_state.query_rows
    with st.container(key="card_compare"):
        panel_title("Before and after", "Same axes, same colours")
        x, y = axis_selector("axes_result")
        domains = spectrum_chart.axis_domains(before_rows, result.prepared, x=x, y=y)
        palette = spectrum_chart.system_palette(before_rows.designator.unique())
        left, right = st.columns(2, gap="medium")
        with left:
            st.caption("Before")
            shown = top_pairs(result.pairs_before, key="show_all_before")
            st.altair_chart(
                spectrum_chart.spectrum_chart(
                    before_rows,
                    shown,
                    x=x,
                    y=y,
                    domains=domains,
                    palette=palette,
                    height=360,
                ),
                width="stretch",
            )
        with right:
            st.caption("After")
            st.altair_chart(
                spectrum_chart.spectrum_chart(
                    result.prepared,
                    result.pairs_after,
                    x=x,
                    y=y,
                    domains=domains,
                    palette=palette,
                    height=360,
                ),
                width="stretch",
            )


def result_view(result) -> None:
    before, after = result.metrics_before, result.metrics_after
    rows = []
    for label, key, fmt in (
        ("Ambiguous pairs", "ambiguous_pairs", "{:d}"),
        ("Systems in conflict", "systems_in_conflict", "{:d}"),
        ("Modes", "modes", "{:d}"),
        ("Median RF span (MHz)", "median_rf_span_mhz", "{:,.1f}"),
    ):
        delta = after[key] - before[key]
        rows.append(
            (
                label,
                fmt.format(after[key]),
                f"{delta:+,.1f}" if isinstance(delta, float) else f"{delta:+d}",
            )
        )
    metric_row(rows, inverse=True)
    st.caption(
        "Before → after: "
        + " · ".join(
            f"{label} {fmt.format(before[key])}"
            for label, key, fmt in (
                ("pairs", "ambiguous_pairs", "{:d}"),
                ("systems in conflict", "systems_in_conflict", "{:d}"),
                ("modes", "modes", "{:d}"),
                ("median RF span", "median_rf_span_mhz", "{:,.1f} MHz"),
            )
        )
    )
    charts_card(result)
    with st.container(key="card_log"):
        panel_title("Run log")
        st.dataframe(
            pd.DataFrame(
                {
                    "Step": [s.name for s in result.log],
                    "Summary": [s.summary for s in result.log],
                    "Pairs": [
                        f"{s.before['ambiguous_pairs']} → {s.after['ambiguous_pairs']}"
                        for s in result.log
                    ],
                    "Duration (ms)": [round(s.duration_ms, 1) for s in result.log],
                }
            ),
            hide_index=True,
            width="stretch",
            height="content",
        )
        with st.expander(f"Remaining ambiguous pairs ({len(result.pairs_after)})"):
            st.dataframe(
                spectrum_chart.pair_table(result.pairs_after),
                hide_index=True,
                width="stretch",
                height="content",
            )
    with st.container(key="card_records"):
        panel_title("Prepared dataframe", count_text(len(result.prepared), "row"))
        st.dataframe(
            joined(result.prepared), hide_index=True, width="stretch", height=320
        )
    downloads_card(result)


def downloads_card(result) -> None:
    session = st.session_state
    prepared = result.prepared
    with st.container(key="card_downloads"):
        panel_title("Downloads")
        operator = st.text_input(
            "Operator (optional)", key="operator", persist_state="session"
        )
        compressed = st.checkbox(
            "Compress CSV with gzip", key="compress_export", persist_state="session"
        )
        csv = pipeline.csv_bytes(prepared)
        manifest = pipeline.build_manifest(
            dataset=state.dataset_info(),
            scope={
                "region_id": state.region_id(),
                "eob_ids": list(session.query_eobs),
                "query_origin": session.query_origin,
                "custom_sql": session.custom_sql,
            },
            result=result,
            prepared_csv=csv,
            operator=operator.strip() or None,
            app_version=state.app_version(),
            now=session.result_time,
        )
        stem = "radar-rebels-" + "-".join(session.query_eobs).lower()
        first, second = st.columns(2, gap="small")
        first.download_button(
            "Download compressed CSV" if compressed else "Download prepared CSV",
            data=gzip.compress(csv, mtime=0) if compressed else csv,
            file_name=f"{stem}-prepared.csv" + (".gz" if compressed else ""),
            mime="application/gzip" if compressed else "text/csv",
            key="download_rows",
            icon=":material/download:",
            type="primary",
            width="stretch",
            on_click="ignore",
        )
        second.download_button(
            "Download manifest (JSON)",
            data=pipeline.manifest_bytes(manifest),
            file_name=f"{stem}-manifest.json",
            mime="application/json",
            key="download_manifest",
            icon=":material/download:",
            width="stretch",
            on_click="ignore",
        )
        sha = manifest["outputs"]["prepared_csv"]["sha256"]
        st.caption(
            f"Run {manifest['run_id']} · SHA-256 {sha[:12]}… of the uncompressed CSV · "
            "SYNTHETIC / UNCLASSIFIED"
        )
        aircraft = st.selectbox(
            "German Air Force aircraft",
            list(AIRCRAFT),
            key="export_aircraft",
            persist_state="session",
        )
        st.download_button(
            "Download mock MDF binary (placeholder)",
            data=MOCK_BINARY,
            file_name=f"radar-rebels-{AIRCRAFT[aircraft]}-demo.bin",
            mime="application/octet-stream",
            key="download_mock",
            icon=":material/download:",
            width="stretch",
            on_click="ignore",
        )
        st.caption(
            "The compiled MDF format is not part of this PoC. The aircraft only labels the "
            "filename; the payload is 2,000,000 zero bytes."
        )


def region_label() -> str:
    regions = emitter_db.regions().set_index("region_id").label
    return regions[state.region_id()]


def prepare_view(codes: tuple[str, ...]) -> None:
    session = st.session_state
    page_heading(
        "Prepare & export",
        "Run the jobs, review what SPECTRA proposes, then export with provenance.",
    )
    st.caption(
        f"{region_label()} · {' / '.join(codes) or 'No EOB selected'} · {session.query_origin} · "
        f"{count_text(len(session.query_rows), 'mode')}"
    )
    jobs_card()
    request = session.pop("run_request", None)
    if request is not None:
        start_run(request)
    if "review" in session:
        review_card()
    elif "result" in session:
        result_view(session.result)
