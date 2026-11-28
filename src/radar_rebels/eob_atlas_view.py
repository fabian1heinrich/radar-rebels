"""Regional exercise selection and the corresponding offline emitter map."""

import streamlit as st

from radar_rebels import regional_eobs
from radar_rebels.presentation import page_heading, panel_title
from radar_rebels.region_map import figure


def atlas_view() -> None:
    page_heading(
        "Regional EOB atlas",
        "Choose an area and its exercise orders of battle to see which fictional emitters they include.",
        section="Electronic warfare",
    )
    areas = regional_eobs.regions().set_index("region_id").label.to_dict()
    area_col, lists_col = st.columns([1, 2], gap="medium")
    area = area_col.selectbox(
        "Exercise area",
        list(areas),
        format_func=areas.__getitem__,
        key="atlas_area",
        persist_state="session",
    )
    lists = regional_eobs.eobs(area)
    names = dict(zip(lists.eob_id, lists.label, strict=True))
    chosen = lists_col.pills(
        "Visible EOBs",
        list(names),
        selection_mode="multi",
        default=list(names),
        format_func=names.__getitem__,
        key=f"atlas_lists_{area}",
        persist_state="session",
    )
    active = {code: name for code, name in names.items() if code in chosen}
    emitters = regional_eobs.emitters(area, tuple(active))
    chart, inventory = st.columns([1.75, 1], gap="medium")
    with chart:
        st.html(figure(area, areas[area], emitters, active))
    with inventory, st.container(key="card_emitter_register"):
        panel_title("Emitter register", f"{len(emitters)} visible")
        if emitters.empty:
            st.info("Select an EOB to show its emitters.")
        else:
            register = emitters[["emitter_id", "label"]].rename(
                columns={"emitter_id": "Map ID", "label": "Exercise name"}
            )
            register["EOB"] = emitters.eob_ids.map(" / ".join)
            st.dataframe(
                register,
                hide_index=True,
                width="stretch",
                height="content",
                alt="Fictional emitters on the map and their selected EOB memberships.",
            )
            shared = sum(len(ids) > 1 for ids in emitters.eob_ids)
            if shared:
                st.caption(
                    f"{shared} emitters appear in both EOBs. Each has one marker."
                )
