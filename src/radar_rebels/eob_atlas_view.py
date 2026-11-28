"""One scope for the EOB controls, query result, and its visualization."""

import streamlit as st

from radar_rebels import bench, regional_eobs
from radar_rebels.bench_plot import plot_pulses
from radar_rebels.presentation import page_heading, panel_title
from radar_rebels.region_map import figure
from radar_rebels.roster_query import RosterQueryError, select_ids

ALL_EMITTERS = "SELECT DISTINCT emitter_id\nFROM emitters\nORDER BY emitter_id"


def _query_editor(area, complete, selected, result_key):
    state = st.session_state
    with st.expander("Custom SQL query", icon=":material/code:"):
        st.caption(
            "Query emitters(emitter_id, label, eob_id) for the entire current exercise. "
            "There is one row per EOB membership. Return emitter_id to select records."
        )
        with st.form(f"query_form_{area}"):
            sql = st.text_area(
                "SQL",
                value=ALL_EMITTERS,
                key=f"sql_{area}",
                height=105,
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
            try:
                found = select_ids(sql, complete)
            except RosterQueryError as error:
                st.error(str(error))
            else:
                current = state.get(result_key, tuple(selected.emitter_id))
                updated = (
                    tuple(dict.fromkeys((*current, *found)))
                    if mode == "Add to list"
                    else found
                )
                if mode == "Replace list" or updated != current:
                    state[result_key] = updated
                noun = "emitter ID" if len(found) == 1 else "emitter IDs"
                st.success(f"SQL matched {len(found)} distinct {noun}.")
        if result_key in state:
            st.button(
                "Restore EOB list",
                key=f"restore_{area}",
                on_click=state.pop,
                args=(result_key, None),
            )
    if result_key in state:
        ids = list(state[result_key])
        return (
            complete.set_index("emitter_id", drop=False).loc[ids].reset_index(drop=True)
        )
    return selected


def atlas_view() -> None:
    page_heading(
        "EOB workspace",
        "Select an exercise and its EOBs, or use SQL to build the emitter list.",
        section="Electronic warfare",
    )
    areas = {
        **regional_eobs.regions().set_index("region_id").label.to_dict(),
        "bench": "Signal bench (lab)",
    }
    area_col, lists_col = st.columns([1, 2], gap="medium")
    area = area_col.selectbox(
        "Exercise area",
        list(areas),
        format_func=areas.__getitem__,
        key="atlas_area",
        persist_state="session",
    )
    if area == "bench":
        names = bench.rosters()
        complete = bench.emitters()
    else:
        names = regional_eobs.eobs(area).set_index("eob_id").label.to_dict()
        complete = regional_eobs.emitters(area, names)
    result_key = f"roster_result_{area}"
    chosen = lists_col.pills(
        "EOB lists",
        list(names),
        selection_mode="multi",
        default=list(names),
        format_func=lambda code: f"{code} · {names[code]}",
        key=f"atlas_lists_{area}",
        persist_state="session",
        on_change=st.session_state.pop,
        args=(result_key, None),
    )
    selected = complete.copy()
    selected["eob_ids"] = selected.eob_ids.map(
        lambda ids: tuple(code for code in ids if code in chosen)
    )
    selected = selected[selected.eob_ids.map(bool)]
    emitters = _query_editor(area, complete, selected, result_key)
    manual = result_key in st.session_state
    legend_ids = (
        {code for ids in emitters.eob_ids for code in ids} if manual else set(chosen)
    )
    active = {code: name for code, name in names.items() if code in legend_ids}
    register = emitters[["emitter_id", "label"]].rename(
        columns={"emitter_id": "Emitter ID", "label": "Name"}
    )
    register["EOB"] = emitters.eob_ids.map(" / ".join)
    chart, inventory = st.columns([1.75, 1], gap="medium")
    with chart:
        if area == "bench":
            with st.container(key="card_bench"):
                panel_title("RF and pulse-width overlap")
                st.caption(
                    "Fictional generator ranges for the emitters in the query result."
                )
                signals = (
                    bench.samples()
                    .set_index("key", drop=False)
                    .loc[list(emitters.emitter_id)]
                )
                plot_pulses(signals, key="bench_envelopes")
        else:
            st.html(figure(area, areas[area], emitters, active))
    with inventory, st.container(key="card_emitter_register"):
        noun = "record" if len(emitters) == 1 else "records"
        panel_title("Queried emitters", f"{len(emitters)} {noun}")
        if manual:
            st.caption("Manual selection · memberships across this exercise")
        if emitters.empty:
            st.info("No emitters matched. Select an EOB or run another query.")
        else:
            st.dataframe(
                register,
                hide_index=True,
                width="stretch",
                height="content",
                alt="Emitter IDs and EOB memberships in the current query result.",
            )
        if area != "bench":
            st.caption(
                "Regional rosters contain illustrative map positions. RF measurements are available in the signal bench."
            )
