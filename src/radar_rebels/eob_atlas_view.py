"""Select an exercise scope and preview its expected emitters on a local map."""

import streamlit as st

from radar_rebels import workflow
from radar_rebels.presentation import page_heading, panel_title
from radar_rebels.region_map import figure


def atlas_view(areas, area, names, open_query) -> None:
    page_heading(
        "EOB scope",
        "Choose the electronic orders of battle for this exercise.",
        section="Mission data exercise",
    )
    area_col, lists_col = st.columns([1, 2], gap="medium")
    area_col.selectbox(
        "Exercise area",
        list(areas),
        format_func=areas.__getitem__,
        key="atlas_area",
        persist_state="session",
    )
    chosen = lists_col.pills(
        "EOB lists",
        list(names),
        selection_mode="multi",
        default=list(names),
        format_func=lambda code: f"{code} · {names[code]}",
        key=f"atlas_lists_{area}",
        persist_state="session",
    )
    expected = workflow.roster(area, chosen)
    register = expected[["emitter_id", "label"]].rename(
        columns={"emitter_id": "Emitter ID", "label": "Name"}
    )
    register["EOB"] = expected.eob_ids.map(" / ".join)
    if area != "bench":
        chart, inventory = st.columns([1.65, 1], gap="medium")
        active = {code: names[code] for code in chosen}
        with chart:
            st.html(figure(area, areas[area], expected, active))
    else:
        inventory = st.container()

    with inventory, st.container(key="card_emitter_register"):
        panel_title("Expected emitters", str(len(register)))
        if expected.empty:
            st.info(
                "Choose an EOB, or open the emitter query to select records manually."
            )
        else:
            st.dataframe(register, hide_index=True, width="stretch", height="content")
        st.button(
            "Query emitter database",
            key="open_query",
            type="primary",
            width="stretch",
            icon=":material/database:",
            on_click=open_query,
            args=(area, tuple(chosen)),
        )
