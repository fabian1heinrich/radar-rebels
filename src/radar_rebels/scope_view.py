"""Select EOBs on a map of Germany and preview the emitters they should contain."""

import math

import streamlit as st

from radar_rebels import emitter_db, state, threat_map
from radar_rebels.presentation import joined, metric_row, page_heading, panel_title

MAP_HEIGHT = 560
MAP_WIDTH_PX = 900  # typical content width, only used to fit the zoom
MIN_SPAN_DEG = 4.0
PADDING = 1.35
EMITTER_COLUMNS = {
    "emitter_id": "Emitter ID",
    "label": "Name",
    "designator": "System",
    "function": "Function",
    "site_count": "Sites",
    "eob_ids": "EOB",
}


def region_view(region, sites) -> dict[str, float]:
    """Map view fitted to the region's site extent; falls back to the stored view."""
    stored = {
        "lat": float(region.center_lat),
        "lon": float(region.center_lon),
        "zoom": float(region.zoom),
    }
    if sites.empty:
        return stored
    lat = (float(sites.lat.min()), float(sites.lat.max()))
    lon = (float(sites.lon.min()), float(sites.lon.max()))
    centre_lat = sum(lat) / 2
    # Pad the extent, keep a minimum span so tight clusters still show their surroundings.
    lon_span = max(lon[1] - lon[0], MIN_SPAN_DEG) * PADDING
    lat_span = max(lat[1] - lat[0], MIN_SPAN_DEG / 2) * PADDING
    lat_span /= math.cos(math.radians(centre_lat))
    fit = min(
        math.log2(360 * MAP_WIDTH_PX / (256 * lon_span)),
        math.log2(360 * MAP_HEIGHT / (256 * lat_span)),
    )
    zoom = min(max(fit, stored["zoom"] - 0.5), stored["zoom"] + 1.0)
    return {
        "lat": round(centre_lat, 2),
        "lon": round(sum(lon) / 2, 2),
        "zoom": round(zoom, 1),
    }


def scope_view(codes: tuple[str, ...]) -> None:
    page_heading(
        "EOB scope",
        "Choose the electronic orders of battle, then query the emitters they contain.",
        section="Mission data workflow",
    )
    regions = emitter_db.regions().set_index("region_id")
    st.segmented_control(
        "Exercise area",
        list(regions.index),
        default=state.DEFAULT_REGION,
        format_func=lambda key: regions.label[key],
        selection_mode="single",
        key="scope_region",
        persist_state="session",
    )
    region_id = state.region_id()
    region = regions.loc[region_id]
    eobs = emitter_db.eobs(region_id=region_id).set_index("eob_id")
    st.pills(
        "EOBs",
        list(eobs.index),
        selection_mode="multi",
        default=state.default_eobs(region_id),
        format_func=lambda code: f"{code} · {eobs.label[code]}",
        key=state.eobs_key(region_id),
        persist_state="session",
    )
    sites = emitter_db.sites(codes)
    expected = emitter_db.emitters(codes)
    colors = threat_map.eob_colors(codes)
    region_sites = emitter_db.sites(region_id=region_id)
    with st.container(key="card_map"):
        panel_title(region.label, "Fictional training laydown")
        st.pydeck_chart(
            threat_map.threat_map(
                region_sites,
                codes,
                colors=colors,
                height=MAP_HEIGHT,
                view=region_view(region, region_sites),
                focus_countries=region.focus_countries,
            ),
            height=MAP_HEIGHT,
        )
        st.html(
            threat_map.legend_html(
                codes, {code: f"{code} · {eobs.label[code]}" for code in codes}, colors
            )
        )
    shared = int(sites.eob_ids.map(len).gt(1).sum()) if len(sites) else 0
    metric_row(
        [
            ("Sites", len(sites), None),
            ("Systems", int(sites.system_id.nunique()), None),
            ("Emitters", len(expected), None),
            ("Shared sites", shared, None),
        ]
    )
    with st.container(key="card_emitter_register"):
        panel_title("Expected emitters", f"{region.label} · {len(expected)}")
        if not codes:
            st.info("Select at least one EOB to see its expected emitters.")
        else:
            st.dataframe(
                joined(expected).rename(columns=EMITTER_COLUMNS)[
                    list(EMITTER_COLUMNS.values())
                ],
                hide_index=True,
                width="stretch",
                height="content",
            )
        st.button(
            "Query emitter database",
            key="open_query",
            type="primary",
            icon=":material/database:",
            disabled=not codes,
            on_click=state.open_query,
            args=(codes,),
        )
