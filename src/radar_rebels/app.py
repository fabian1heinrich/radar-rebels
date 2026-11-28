"""EOB selection, local exercise database query and dataframe preparation."""

import pandas as pd
import streamlit as st

from radar_rebels import bench, workflow
from radar_rebels.bench_plot import plot_pulses
from radar_rebels.eob_atlas_view import atlas_view
from radar_rebels.presentation import ROOT, page_heading, panel_title
from radar_rebels.roster_query import RosterQueryError, select_ids

NAVIGATION = {
    "scope": ("EOB scope", "map"),
    "query": ("Emitter query", "database"),
    "jobs": ("Prepare & export", "tune"),
}
ALL_EMITTERS = "SELECT DISTINCT emitter_id\nFROM emitters\nORDER BY emitter_id"
COLUMN_NAMES = {
    "emitter_id": "Emitter ID",
    "label": "Name",
    "eob": "EOB",
    "source_batch": "Register batch",
    "revision": "Revision",
    "rf_min_mhz": "RF min (MHz)",
    "rf_max_mhz": "RF max (MHz)",
    "width_min_us": "Pulse min (µs)",
    "width_max_us": "Pulse max (µs)",
    "membership_count": "Memberships",
    "shared_entry": "Shared entry",
    "bench_overlap_with": "Shared range with",
    "simulated_review": "Simulated review",
}


def count_text(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def go(view):
    st.session_state.view = view


def clear_preparation():
    st.session_state.pop("prepared_rows", None)


def use_eob_result(area, codes):
    scoped = workflow.roster(area, codes)
    replace_result(workflow.query_records(area, scoped), "EOB selection")


def open_eob_query(area, codes):
    use_eob_result(area, codes)
    go("query")


def replace_result(rows, origin):
    state = st.session_state
    if "query_rows" not in state or not state.query_rows.equals(rows):
        clear_preparation()
    state.query_rows = rows
    state.query_origin = origin


def sidebar():
    state = st.session_state
    with st.sidebar:
        st.html(
            '<div class="brand"><img src="app/static/mark.svg" width="42" height="42" alt="">'
            "<div><strong>radar-rebels</strong><span>EW mission data exercise</span></div></div>"
        )
        with st.container(key="workflow_navigation", gap="xxsmall"):
            st.html('<p class="rail-label">Workflow</p>')
            for view, (name, icon) in NAVIGATION.items():
                blocked = view == "jobs" and (
                    "query_rows" not in state or state.query_rows.empty
                )
                st.button(
                    name,
                    icon=f":material/{icon}:",
                    key=f"nav_{view}",
                    width="stretch",
                    type="primary" if state.view == view else "tertiary",
                    on_click=go,
                    args=(view,),
                    disabled=blocked,
                    help="Query at least one exercise record first."
                    if blocked
                    else None,
                )
        with st.container(key="rail_source"):
            st.html(
                '<div class="rail-library"><span class="rail-label">Data source</span>'
                "<strong>Exercise emitter register</strong><code>FICTIONAL RECORDS</code></div>"
            )


def sql_editor(area, codes, names):
    state = st.session_state
    with st.expander("Custom SQL query", icon=":material/code:"):
        st.caption(
            "Query emitters(emitter_id, label, eob_id) across this exercise area. "
            "Return emitter_id to fetch its memberships. Replace loads all matches. Add loads only new IDs."
        )
        with st.form(f"query_form_{area}"):
            sql = st.text_area(
                "SQL",
                value=ALL_EMITTERS,
                key=f"sql_{area}",
                height=104,
                max_chars=6000,
                persist_state="session",
            )
            mode = st.radio(
                "Apply results",
                ("Replace list", "Add to list"),
                horizontal=True,
                key=f"sql_mode_{area}",
            )
            run = st.form_submit_button("Run SQL", icon=":material/play_arrow:")
        if run:
            complete = workflow.roster(area, names)
            try:
                found = select_ids(sql, complete)
            except RosterQueryError as error:
                st.error(str(error))
            else:
                if mode == "Add to list":
                    existing = set(state.query_rows.emitter_id)
                    fetch = [key for key in found if key not in existing]
                else:
                    fetch = list(found)
                if fetch or mode == "Replace list":
                    selected = complete.set_index("emitter_id", drop=False).loc[fetch]
                    rows = workflow.query_records(area, selected.reset_index(drop=True))
                    if mode == "Add to list":
                        rows = pd.concat([state.query_rows, rows], ignore_index=True)
                    replace_result(rows, "Custom SQL")
                st.success(f"Matched {count_text(len(found), 'distinct emitter ID')}.")
        if state.query_origin == "Custom SQL":
            st.button(
                "Restore EOB query",
                key="restore_query",
                on_click=use_eob_result,
                args=(area, codes),
            )


def record_table(rows):
    st.dataframe(
        rows,
        column_config=COLUMN_NAMES,
        hide_index=True,
        width="stretch",
        height="content",
    )


def bench_chart(rows, *, key, repeat=False, stage="Queried rows"):
    panel_title("RF and pulse-width overlap", stage)
    st.caption(
        "Fictional generator measurements · "
        + ("repeat run" if repeat else "initial run")
    )
    channels = rows.drop_duplicates("emitter_id")[
        ["emitter_id", "label", *workflow.BOUNDS]
    ]
    plot_pulses(channels.rename(columns={"emitter_id": "key"}), key=key, repeat=repeat)


def query_view(area, codes, names, area_label):
    state = st.session_state
    page_heading(
        "Emitter query",
        "Fetch the records for your EOBs or select emitters with SQL.",
        section="Mission data exercise",
    )
    st.caption(f"{area_label} · " + (" / ".join(codes) if codes else "No EOB selected"))
    sql_editor(area, codes, names)
    rows = state.query_rows
    with st.container(key="card_query"):
        panel_title("Query result", state.query_origin)
        if rows.empty:
            st.info(
                "The query returned no rows. Change the EOB selection or run a custom SQL query."
            )
        else:
            st.caption(
                f"{count_text(rows.emitter_id.nunique(), 'distinct emitter')} · "
                f"{count_text(len(rows), 'membership row')}"
            )
            record_table(rows)
            st.button(
                "Prepare these records",
                key="prepare_result",
                type="primary",
                icon=":material/arrow_forward:",
                on_click=go,
                args=("jobs",),
            )
    if area != "bench":
        st.caption(
            "Choose Signal bench (lab) in EOB scope to explore RF and pulse-width measurements."
        )
    if area == "bench" and not rows.empty:
        with st.container(key="card_bench"):
            bench_chart(rows, key="query_envelopes")


def jobs_view(area, codes, area_label):
    state = st.session_state
    source = state.query_rows
    page_heading(
        "Prepare & export",
        "Run jobs on the queried dataframe and download the resulting rows.",
        section="Mission data exercise",
    )
    st.caption(
        f"{area_label} · {' / '.join(codes) or 'No EOB selected'} · {state.query_origin}"
    )
    chart_column, jobs_column = st.columns([1.85, 1], gap="medium")
    with jobs_column, st.container(key="card_jobs"):
        panel_title("Preparation jobs")
        chosen = []
        for job, (name, detail) in workflow.JOBS.items():
            if area != "bench" and job in {"repeat", "pairs"}:
                continue
            if st.checkbox(
                f"**{name}**  \n{detail}",
                value=job in {"merge", "counts"},
                key=f"job_{job}",
                on_change=clear_preparation,
                persist_state="session",
            ):
                chosen.append(job)
        if st.button(
            "Run selected jobs" if chosen else "Use queried rows",
            key="run_jobs",
            type="primary",
            icon=":material/play_arrow:",
            width="stretch",
        ):
            state.prepared_rows = workflow.prepare(source, tuple(chosen))

    prepared = state.get("prepared_rows")
    with chart_column, st.container(key="card_bench"):
        if area == "bench":
            bench_chart(
                prepared if prepared is not None else source,
                key="prepared_envelopes",
                repeat=prepared is not None and "repeat" in chosen,
                stage="Prepared rows" if prepared is not None else "Queried rows",
            )
        else:
            panel_title("RF and pulse-width overlap", "Signal-bench example")
            st.caption(
                "The regional register contains roster data only. "
                "These example ranges come from five fictional lab generators."
            )
            plot_pulses(bench.samples(), key="example_envelopes")

    with st.container(key="card_records"):
        if prepared is None:
            panel_title("Queried dataframe", count_text(len(source), "row"))
            record_table(source)
        else:
            panel_title("Prepared dataframe")
            st.caption(
                f"{count_text(len(source), 'source row')} → {count_text(len(prepared), 'prepared row')} · "
                f"{count_text(prepared.emitter_id.nunique(), 'distinct emitter')}"
            )
            record_table(prepared)
            st.download_button(
                "Download exercise file",
                data=workflow.download_bytes(prepared),
                file_name=f"radar-rebels-{area}-exercise.csv.gz",
                mime="application/gzip",
                key="download_rows",
                type="primary",
                icon=":material/download:",
                on_click="ignore",
            )
            st.caption("Gzip-compressed CSV · desktop exercise format")


def main():
    st.set_page_config(
        page_title="radar-rebels · EW mission data exercise",
        page_icon=str(ROOT / "static/mark.svg"),
        layout="wide",
        initial_sidebar_state=248,
    )
    state = st.session_state
    areas = workflow.areas()
    area = state.get("atlas_area", "germany")
    names = workflow.lists(area)
    codes = tuple(state.get(f"atlas_lists_{area}", list(names)))
    scope = (area, codes)
    if state.get("exercise_scope") != scope:
        state.exercise_scope = scope
        state.pop("query_rows", None)
        clear_preparation()
    if state.get("view") not in NAVIGATION:
        state.view = "scope"
    if state.view == "jobs" and ("query_rows" not in state or state.query_rows.empty):
        state.view = "query"
    if state.view == "query" and "query_rows" not in state:
        use_eob_result(area, codes)

    st.html(ROOT / "style.css")
    if state.view == "scope":
        atlas_view(areas, area, names, open_eob_query)
    elif state.view == "query":
        query_view(area, codes, names, areas[area])
    else:
        jobs_view(area, codes, areas[area])
    sidebar()


if __name__ == "__main__":
    main()
