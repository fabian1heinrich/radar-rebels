"""Run preparation jobs with simulated AI review, compare, and export with provenance."""

import gzip
import math
import time
from datetime import UTC, datetime
from typing import Any

import pandas as pd
import streamlit as st

from radar_rebels import emitter_db, pipeline, report, spectrum_chart, state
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
REASON = "Reason"
OVERRIDE_COLUMNS = {
    "mode_id": st.column_config.TextColumn("Mode ID", width="small"),
    "designator": st.column_config.TextColumn("System", width="small"),
    "mode": st.column_config.TextColumn("Mode"),
    "rf_min_mhz": st.column_config.NumberColumn("RF min (MHz)", format="%.1f"),
    "rf_max_mhz": st.column_config.NumberColumn("RF max (MHz)", format="%.1f"),
    "pw_min_us": st.column_config.NumberColumn("PW min (µs)", format="%.3f"),
    "pw_max_us": st.column_config.NumberColumn("PW max (µs)", format="%.3f"),
    "pri_min_us": st.column_config.NumberColumn("PRI min (µs)", format="%.1f"),
    "pri_max_us": st.column_config.NumberColumn("PRI max (µs)", format="%.1f"),
    REASON: st.column_config.TextColumn(
        REASON, help="Required for every changed row; recorded in the manifest."
    ),
}
HEADLESS_HINT = "Rerun headless: `python -m radar_rebels.cli run <file> --out out/`"


def param_key(job_key: str, param: str) -> str:
    return f"param_{job_key}_{param}"


def job_params(job: pipeline.Job) -> dict[str, Any]:
    """The parameter values of a job as its controls hold them (defaults until shown)."""
    session = st.session_state
    values = {}
    for param in job.params:
        value = session.get(param_key(job.key, param.key), param.default)
        values[param.key] = tuple(value) if param.kind == "range" else value
    return values


def job_enabled(key: str) -> bool:
    return st.session_state.get(f"job_{key}", True)


def job_steps() -> list[tuple[str, dict]]:
    """The checked jobs with their parameter values, in execution order."""
    return [
        (key, job_params(job)) for key, job in pipeline.JOBS.items() if job_enabled(key)
    ]


def param_errors() -> dict[str, str]:
    """Validation messages by job key for the checked jobs."""
    errors = {}
    for key, params in job_steps():
        try:
            pipeline.validate_params(key, params)
        except ValueError as error:
            errors[key] = str(error)
    return errors


def run_context() -> dict[str, Any]:
    """Run-level facts for the jobs: the dataset reference date."""
    return {"as_of": state.dataset_info().get("as_of")}


def request_run() -> None:
    session = st.session_state
    state.clear_preparation()
    session.run_request = job_steps()


def _decimals(step: float | None) -> int:
    if not step or step >= 1:
        return 1
    return max(1, -math.floor(math.log10(step)))


def param_control(job: pipeline.Job, param: pipeline.Param) -> None:
    """One control for a job parameter, chosen by its kind."""
    common = {
        "key": param_key(job.key, param.key),
        "help": param.help or None,
        "on_change": state.clear_preparation,
        "disabled": not job_enabled(job.key),
        "persist_state": "session",
    }
    if param.kind in ("float", "int"):
        cast = int if param.kind == "int" else float
        st.number_input(
            param.label,
            min_value=None if param.min is None else cast(param.min),
            max_value=None if param.max is None else cast(param.max),
            value=cast(param.default),
            step=max(1, int(param.step or 1))
            if param.kind == "int"
            else (float(param.step) if param.step else None),
            format="%d" if param.kind == "int" else f"%.{_decimals(param.step)}f",
            **common,
        )
    elif param.kind == "bool":
        st.toggle(param.label, value=bool(param.default), **common)
    elif param.kind == "choice":
        choices = list(param.choices or ())
        st.selectbox(param.label, choices, index=choices.index(param.default), **common)
    else:
        low, high = (float(v) for v in param.default)
        lo = float(param.min) if param.min is not None else min(0.0, low)
        hi = float(param.max) if param.max is not None else max(high * 2, high + 1)
        st.slider(
            param.label,
            lo,
            hi,
            (low, high),
            step=float(param.step) if param.step else None,
            **common,
        )


def job_label(job: pipeline.Job) -> str:
    origin = "" if job.builtin else " · plugin"
    return f"**{job.name}** :gray[:small[v{job.version}{origin}]]  \n{job.description}"


def jobs_card() -> None:
    with st.container(key="card_jobs"):
        panel_title("Preparation jobs", count_text(len(pipeline.JOBS), "job"))
        for key, job in pipeline.JOBS.items():
            st.checkbox(
                job_label(job),
                value=True,
                key=f"job_{key}",
                on_change=state.clear_preparation,
                persist_state="session",
            )
        for name, message in pipeline.PLUGIN_ERRORS:
            st.warning(f"Job plugin {name} was skipped: {message}")
        errors = param_errors()
        with st.expander(
            "Job parameters", icon=":material/tune:", expanded=bool(errors)
        ):
            for key, job in pipeline.JOBS.items():
                if not job.params:
                    continue
                st.markdown(f"**{job.name}**")
                for param in job.params:
                    param_control(job, param)
                if key in errors:
                    st.error(errors[key], icon=":material/error:")
        chosen = job_steps()
        if errors:
            st.caption("Fix the job parameters above before running.")
        st.button(
            "Run selected jobs" if chosen else "Use queried records",
            key="run_jobs",
            type="primary",
            icon=":material/play_arrow:",
            on_click=request_run,
            disabled=bool(errors),
        )


def intercepts_for(rows: pd.DataFrame) -> pd.DataFrame:
    return emitter_db.intercepts(rows.mode_id)


def start_run(steps: list[tuple[str, dict]]) -> None:
    """Run the jobs, pausing for operator review first when SPECTRA is selected."""
    session = st.session_state
    rows = session.query_rows
    intercepts = intercepts_for(rows)
    try:
        steps = [(key, pipeline.validate_params(key, p)) for key, p in steps]
    except ValueError as error:
        st.error(f"The jobs cannot run: {error}")
        return
    if "spectra" not in {key for key, _ in steps}:
        finish(steps, intercepts, accept=None)
        return
    with st.status("SPECTRA is analysing the spectrum…", expanded=True) as status:
        for message in SPECTRA_STAGES:
            st.write(message)
            time.sleep(SPECTRA_DELAY_S)
        recs = pipeline.preview_recommendations(
            rows, intercepts, steps, context=run_context()
        )
        status.update(
            label=f"SPECTRA proposed {count_text(len(recs), 'change')} for review",
            state="complete",
            expanded=False,
        )
    session.review = {"steps": steps, "recs": recs}


def finish(steps, intercepts, accept, overrides=()) -> None:
    """Run the jobs (and any analyst overrides) and keep everything a rerun needs."""
    session = st.session_state
    session.result = pipeline.run(
        session.query_rows,
        intercepts,
        steps,
        accept=accept,
        overrides=overrides,
        context=run_context(),
    )
    session.result_time = datetime.now(UTC)
    session.run_steps = steps
    # a fresh editor for the new result, so stale edits never carry over
    session.override_rev = session.get("override_rev", 0) + 1
    session.pop("review", None)


def apply_override_request() -> None:
    """Rerun the last run with the requested overrides (same steps and decisions)."""
    session = st.session_state
    request = session.pop("override_request", None)
    if request is None or "result" not in session or "run_steps" not in session:
        return
    steps = session.run_steps
    ran_spectra = any(key == "spectra" for key, _ in steps)
    accept = list(session.result.accepted) if ran_spectra else None
    try:
        finish(steps, intercepts_for(session.query_rows), accept, overrides=request)
    except ValueError as error:
        session.override_error = str(error)
    else:
        session.pop("override_error", None)


def request_overrides(overrides: list) -> None:
    """Ask for a rerun of the current result with exactly these overrides."""
    st.session_state.override_request = list(overrides)


def _same(before: Any, after: Any) -> bool:
    if pd.isna(before) and pd.isna(after):
        return True
    if pd.isna(before) or pd.isna(after):
        return False
    return float(before) == float(after)


def overrides_from_edits(
    original: pd.DataFrame, edited: pd.DataFrame
) -> list[pipeline.Override]:
    """The changed bound cells of the override editor as ``Override`` objects.

    Every changed row needs a reason. Raises ValueError listing every problem.
    """
    edited = edited.reindex(original.index)
    found: list[pipeline.Override] = []
    problems: list[str] = []
    for index, before in original.iterrows():
        after = edited.loc[index]
        mode_id = str(before["mode_id"])
        changed = [f for f in pipeline.BOUND_FIELDS if not _same(before[f], after[f])]
        if not changed:
            continue
        reason = after.get(REASON)
        reason = reason.strip() if isinstance(reason, str) else ""
        if not reason:
            problems.append(f"{mode_id}: enter a reason for the change")
            continue
        for field in changed:
            if pd.isna(after[field]):
                problems.append(f"{mode_id}: {field} needs a number")
                continue
            try:
                found.append(
                    pipeline.Override(mode_id, field, float(after[field]), reason)
                )
            except ValueError as error:
                problems.append(f"{mode_id}: {error}")
    if problems:
        raise ValueError("\n".join(problems))
    return found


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
                    "Version": [f"v{s.version}" for s in result.log],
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
    overrides_card(result)
    downloads_card(result)


def override_details(result) -> pd.DataFrame | None:
    step = next((s for s in result.log if s.job == "overrides"), None)
    return None if step is None else step.details


def overrides_card(result) -> None:
    session = st.session_state
    with st.container(key="card_overrides"):
        panel_title(
            "Analyst overrides",
            count_text(len(result.overrides), "active override"),
        )
        st.caption(
            "Edit a bound of a prepared mode and give a reason. Overrides run as the "
            "final, recorded step on top of the same jobs and SPECTRA decisions."
        )
        table = result.prepared[["mode_id", "designator", "mode"]].copy()
        for field in pipeline.BOUND_FIELDS:
            table[field] = result.prepared[field].astype(float)
        table[REASON] = ""
        edited = st.data_editor(
            table,
            key=f"override_editor_{session.get('override_rev', 0)}",
            column_config=OVERRIDE_COLUMNS,
            disabled=["mode_id", "designator", "mode"],
            hide_index=True,
            width="stretch",
            height=280,
            num_rows="fixed",
        )
        if "override_error" in session:
            st.error(
                f"The overrides were not applied: {session.override_error}",
                icon=":material/error:",
            )
        if st.button(
            "Apply overrides", key="apply_overrides", icon=":material/edit_note:"
        ):
            try:
                changes = overrides_from_edits(table, edited)
            except ValueError as error:
                st.error(
                    "Fix the overrides first:\n\n"
                    + "\n".join(f"- {line}" for line in str(error).splitlines()),
                    icon=":material/error:",
                )
            else:
                if not changes:
                    st.info("Change at least one bound before applying.")
                else:
                    request_overrides([*result.overrides, *changes])
                    st.rerun()
        details = override_details(result)
        if details is not None and len(details):
            st.dataframe(
                details.rename(
                    columns={
                        "mode_id": "Mode ID",
                        "field": "Field",
                        "before": "Before",
                        "after": "After",
                        "reason": "Reason",
                    }
                ),
                hide_index=True,
                width="stretch",
                height="content",
            )
            st.button(
                "Clear overrides",
                key="clear_overrides",
                icon=":material/undo:",
                on_click=request_overrides,
                args=([],),
            )


def run_config(result, operator: str | None) -> pipeline.RunConfig:
    """The ``RunConfig`` that reproduces this run from the session state."""
    session = st.session_state
    steps = session.get("run_steps") or [
        (s.job, s.params) for s in result.log if s.job != "overrides"
    ]
    ran_spectra = any(key == "spectra" for key, _ in steps)
    sql = session.query_origin == state.SQL_ORIGIN
    return pipeline.RunConfig(
        scope=pipeline.Scope(
            eob_ids=list(session.query_eobs),
            region_id=state.region_id(),
            emitter_ids=list(dict.fromkeys(session.query_rows.emitter_id))
            if sql
            else None,
            custom_sql=session.custom_sql,
            query_origin=session.query_origin,
        ),
        steps=steps,
        spectra_accept=list(result.accepted) if ran_spectra else "none",
        overrides=list(result.overrides),
        operator=operator,
        as_of=result.context.get("as_of") or run_context()["as_of"],
    )


def run_manifest(result, csv: bytes, operator: str | None) -> dict:
    session = st.session_state
    config = run_config(result, operator)
    return pipeline.build_manifest(
        dataset=state.dataset_info(),
        scope={
            "region_id": state.region_id(),
            "eob_ids": list(session.query_eobs),
            "query_origin": session.query_origin,
            "custom_sql": session.custom_sql,
        },
        result=result,
        prepared_csv=csv,
        operator=operator,
        app_version=state.app_version(),
        now=session.result_time,
        config=config,
    )


def config_toml(manifest: dict) -> str:
    """The normalised TOML of the run, exactly the manifest's recorded config."""
    return pipeline.RunConfig.from_dict(manifest["config"]).to_toml()


def report_html(result, manifest: dict) -> str:
    region = region_row()
    return report.render_report(
        manifest=manifest,
        result=result,
        region_label=str(region.label),
        sites=emitter_db.sites(region_id=state.region_id()),
        region_view={
            "lat": float(region.center_lat),
            "lon": float(region.center_lon),
            "zoom": float(region.zoom),
        },
        focus_countries=tuple(region.focus_countries),
        before=st.session_state.query_rows,
    )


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
        manifest = run_manifest(result, csv, operator.strip() or None)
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
        third, fourth = st.columns(2, gap="small")
        with third:
            st.download_button(
                "Download run config (TOML)",
                data=config_toml(manifest).encode("utf-8"),
                file_name=f"{stem}-config.toml",
                mime="application/toml",
                key="download_config",
                icon=":material/settings:",
                width="stretch",
                on_click="ignore",
            )
            st.caption(HEADLESS_HINT)
        with fourth:
            st.download_button(
                "Download run report (HTML)",
                data=report_html(result, manifest).encode("utf-8"),
                file_name=f"{stem}-report.html",
                mime="text/html",
                key="download_report",
                icon=":material/description:",
                width="stretch",
                on_click="ignore",
            )
            st.caption("Self-contained and printable; opens offline in any browser.")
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


def region_row() -> pd.Series:
    return emitter_db.regions().set_index("region_id").loc[state.region_id()]


def region_label() -> str:
    return str(region_row().label)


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
    apply_override_request()
    jobs_card()
    request = session.pop("run_request", None)
    if request is not None:
        start_run(request)
    if "review" in session:
        review_card()
    elif "result" in session:
        result_view(session.result)
