"""Query the emitter database for the selected EOBs and inspect spectral overlap."""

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
from radar_rebels.roster_query import RosterQueryError, select_ids

ALL_EMITTERS = "SELECT DISTINCT emitter_id\nFROM emitters\nORDER BY emitter_id"
EXAMPLE_SQL = "SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz > 8000"
TOP_PAIRS = 25
AXIS_PAIRS = {
    "RF × PW": ("rf", "pw"),
    "RF × PRI": ("rf", "pri"),
    "PRI × PW": ("pri", "pw"),
}
MODE_COLUMNS = {
    "mode_id": st.column_config.TextColumn("Mode ID"),
    "designator": st.column_config.TextColumn("System"),
    "label": st.column_config.TextColumn("Emitter"),
    "mode": st.column_config.TextColumn("Mode"),
    "source": st.column_config.TextColumn("Source"),
    "revision": st.column_config.NumberColumn("Rev", format="%d"),
    "rf_min_mhz": st.column_config.NumberColumn("RF min (MHz)", format="%.0f"),
    "rf_max_mhz": st.column_config.NumberColumn("RF max (MHz)", format="%.0f"),
    "pw_min_us": st.column_config.NumberColumn("PW min (µs)", format="%.2f"),
    "pw_max_us": st.column_config.NumberColumn("PW max (µs)", format="%.2f"),
    "pri_min_us": st.column_config.NumberColumn("PRI min (µs)", format="%.0f"),
    "pri_max_us": st.column_config.NumberColumn("PRI max (µs)", format="%.0f"),
    "eob_ids": st.column_config.TextColumn("EOB"),
}


def sql_editor(codes: tuple[str, ...]) -> None:
    session = st.session_state
    with st.expander("Custom SQL query", icon=":material/code:"):
        st.caption(
            "Tables: emitters(emitter_id, label, designator, function, eob_id) and "
            "modes(mode_id, emitter_id, designator, mode, rf_min_mhz, rf_max_mhz, pw_min_us, "
            "pw_max_us, pri_min_us, pri_max_us), limited to the selected EOBs. "
            f"Return emitter_id, for example `{EXAMPLE_SQL}`. "
            "Replace loads all matches, Add loads only new emitters."
        )
        with st.form("sql_form"):
            sql = st.text_area(
                "SQL",
                value=ALL_EMITTERS,
                key="sql",
                height=104,
                max_chars=6000,
                persist_state="session",
            )
            mode = st.radio(
                "Apply results",
                ("Replace list", "Add to list"),
                horizontal=True,
                key="sql_mode",
            )
            run = st.form_submit_button("Run SQL", icon=":material/play_arrow:")
        if run:
            try:
                found = select_ids(
                    sql, emitter_db.emitters(codes), emitter_db.query_modes(codes)
                )
            except RosterQueryError as error:
                st.error(str(error))
            else:
                if mode == "Add to list":
                    existing = set(session.query_rows.emitter_id)
                    fetch = [key for key in found if key not in existing]
                    rows = session.query_rows
                    if fetch:
                        rows = pd.concat(
                            [rows, emitter_db.query_modes(codes, fetch)],
                            ignore_index=True,
                        )
                else:
                    rows = emitter_db.query_modes(codes, list(found))
                state.set_query(rows, state.SQL_ORIGIN, sql)
                st.success(f"Matched {count_text(len(found), 'distinct emitter')}.")
        if session.query_origin == state.SQL_ORIGIN:
            st.button(
                "Restore EOB query",
                key="restore_query",
                on_click=state.use_eob_query,
                args=(codes,),
            )


def top_pairs(pairs: pd.DataFrame, *, key: str) -> pd.DataFrame:
    """The strongest overlaps unless the user asks for all of them."""
    if len(pairs) <= TOP_PAIRS:
        return pairs
    if st.toggle(f"Show all {len(pairs)} overlaps", key=key):
        return pairs
    st.caption(f"Showing the {TOP_PAIRS} strongest of {len(pairs)} overlaps by score.")
    return pairs.head(TOP_PAIRS)


def axis_selector(key: str) -> tuple[str, str]:
    choice = st.segmented_control(
        "Axes",
        list(AXIS_PAIRS),
        default="RF × PW",
        key=key,
        persist_state="session",
        label_visibility="collapsed",
    )
    return AXIS_PAIRS[choice or "RF × PW"]


def overlap_card(rows: pd.DataFrame) -> None:
    pairs = pipeline.overlap_pairs(rows)
    with st.container(key="card_overlap"):
        panel_title("Spectral overlap", f"{len(pairs)} ambiguous pairs")
        x, y = axis_selector("axes_query")
        chart_tab, matrix_tab = st.tabs(["Spectrum", "Overlap matrix"])
        with chart_tab:
            shown = top_pairs(pairs, key="show_all_query")
            st.altair_chart(
                spectrum_chart.spectrum_chart(rows, shown, x=x, y=y),
                width="stretch",
            )
        with matrix_tab:
            st.altair_chart(
                spectrum_chart.overlap_matrix(pairs, rows.designator.unique()),
            )


def query_view(codes: tuple[str, ...]) -> None:
    session = st.session_state
    page_heading(
        "Emitter query",
        "Fetch every mode of the expected emitters, or narrow the list with SQL.",
    )
    region = emitter_db.regions().set_index("region_id").label[state.region_id()]
    st.caption(f"{region} · {' / '.join(codes) if codes else 'No EOB selected'}")
    sql_editor(codes)
    rows = session.query_rows
    if rows.empty:
        st.info(
            "The query returned no modes. Change the EOB selection or run a custom SQL query."
        )
        return
    summary = pipeline.metrics(rows)
    metric_row(
        [
            ("Modes", summary["modes"], None),
            ("Emitters", summary["emitters"], None),
            ("Systems", summary["systems"], None),
            ("Ambiguous pairs", summary["ambiguous_pairs"], None),
        ]
    )
    with st.container(key="card_query"):
        panel_title("Query result", session.query_origin)
        shown = joined(rows)[list(MODE_COLUMNS)]
        st.dataframe(
            shown,
            column_config=MODE_COLUMNS,
            hide_index=True,
            width="stretch",
            height=320,
        )
    overlap_card(rows)
    st.button(
        "Prepare these records",
        key="prepare_result",
        type="primary",
        icon=":material/arrow_forward:",
        on_click=state.go,
        args=("jobs",),
    )
