"""Select EOBs on a map of Germany and preview the emitters they should contain."""

import math
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from typing import Any

import pandas as pd
import streamlit as st

from radar_rebels import emitter_db, state, threat_map
from radar_rebels.presentation import joined, metric_row, page_heading, panel_title

MAP_HEIGHT = 560
MAP_WIDTH_PX = 900  # typical content width, only used to fit the zoom
MIN_SPAN_DEG = 2.5
PADDING = 1.35
EMITTER_COLUMNS = {
    "emitter_id": "Emitter ID",
    "label": "Name",
    "designator": "System",
    "function": "Function",
    "site_count": "Sites",
    "eob_ids": "EOB",
}
# Target altitudes for the threat rings; None draws the nominal ranges.
ALTITUDES: tuple[int | None, ...] = (None, 30, 100, 300, 1_000, 3_000, 10_000, 20_000)
ALTITUDE_KEY = "target_altitude"
MAP_KEY = "scope_map"
SITES_KEY = "scope_sites"
SITE_COLUMNS = {
    "focus": st.column_config.CheckboxColumn(
        "Focus", help="Highlighted on the map", width="small"
    ),
    "label": st.column_config.TextColumn("Site"),
    "designator": st.column_config.TextColumn("System"),
    "category": st.column_config.TextColumn("Category"),
    "nominal_km": st.column_config.NumberColumn("Nominal range", format="%.0f km"),
    "effective_km": st.column_config.NumberColumn(
        "At altitude",
        format="%.1f km",
        help="Ring radius at the chosen target altitude: the nominal range, cut to "
        "the radar horizon, and 0 above the system's engagement ceiling.",
    ),
    "eob_ids": st.column_config.TextColumn("EOB"),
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
        math.log2(360 * MAP_WIDTH_PX / (threat_map.TILE_SIZE * lon_span)),
        math.log2(360 * MAP_HEIGHT / (threat_map.TILE_SIZE * lat_span)),
    )
    zoom = min(max(fit, stored["zoom"] - 0.5), stored["zoom"] + 1.0)
    return {
        "lat": round(centre_lat, 2),
        "lon": round(sum(lon) / 2, 2),
        "zoom": round(zoom, 1),
    }


def altitude_label(altitude: int | None) -> str:
    return "Nominal" if altitude is None else f"{altitude:,} m"


def ring_counts(sites: pd.DataFrame, altitude: float | None) -> tuple[int, int]:
    """(sites with a ring at ``altitude``, sites with a nominal ring)."""
    if sites.empty:
        return 0, 0
    nominal = threat_map.effective_ranges(sites, None)
    effective = threat_map.effective_ranges(sites, altitude)
    return int((effective > 0).sum()), int((nominal > 0).sum())


# ------------------------------------------------- linked selection (pure helpers)


def map_selected_sites(selection: Mapping[str, Any] | None) -> list[str]:
    """Site ids picked on the scope map (``selection["objects"]["selected-sites"]``).

    Only sites of the selected EOBs are pickable for focus; picks on the dimmed
    layer and an empty selection (``{"indices": {}, "objects": {}}``) give []."""
    objects = (selection or {}).get("objects") or {}
    picked = objects.get(threat_map.SITE_LAYER_IDS[1]) or []
    return list(dict.fromkeys(str(o["site_id"]) for o in picked if "site_id" in o))


def table_selected_sites(table: pd.DataFrame, rows: Iterable[int]) -> list[str]:
    """Site ids of the selected row positions of the sites table; stale positions
    beyond the table are ignored."""
    ids = list(table["site_id"].astype(str)) if "site_id" in table else []
    return list(dict.fromkeys(ids[r] for r in rows if 0 <= int(r) < len(ids)))


def visible_focus(focus: Sequence[str], sites: pd.DataFrame) -> list[str]:
    """The focused site ids that are still on the map (selected EOBs)."""
    present = set(sites["site_id"].astype(str)) if len(sites) else set()
    return [s for s in focus if s in present]


def focus_systems(sites: pd.DataFrame, focus: Sequence[str]) -> list[str]:
    """System ids hosted by the focused sites, in site order."""
    if not focus or sites.empty:
        return []
    hit = sites[sites["site_id"].astype(str).isin(set(focus))]
    return list(dict.fromkeys(hit["system_id"]))


def sites_table(
    sites: pd.DataFrame, altitude: float | None, focus: Sequence[str]
) -> pd.DataFrame:
    """One row per site of the selected EOBs with nominal and effective range."""
    columns = ["site_id", *SITE_COLUMNS]
    if sites.empty:
        return pd.DataFrame(columns=columns)
    frame = sites.reset_index(drop=True)
    focused = set(focus)
    return pd.DataFrame(
        {
            "site_id": frame["site_id"].astype(str),
            "focus": frame["site_id"].astype(str).isin(focused),
            "label": frame["label"],
            "designator": frame["designator"],
            "category": frame["category"],
            "nominal_km": pd.to_numeric(frame["threat_range_km"]).astype(float),
            "effective_km": threat_map.effective_ranges(frame, altitude).round(1),
            "eob_ids": frame["eob_ids"].map(" / ".join),
        }
    )[columns]


# --------------------------------------------------- linked selection (callbacks)


def on_map_select(key: str) -> None:
    event = st.session_state.get(key)
    state.set_focus_sites(map_selected_sites(getattr(event, "selection", None)))
    state.reset_selection(SITES_KEY)


def on_sites_select(key: str, table: pd.DataFrame) -> None:
    event = st.session_state.get(key)
    rows = getattr(getattr(event, "selection", None), "rows", None) or []
    state.set_focus_sites(table_selected_sites(table, rows))
    state.reset_selection(MAP_KEY)


def clear_focus() -> None:
    state.set_focus_sites([])
    state.reset_selection(MAP_KEY)
    state.reset_selection(SITES_KEY)


# ------------------------------------------------------------------------ view


def altitude_controls(sites: pd.DataFrame) -> float | None:
    left, right = st.columns([4, 1.2], gap="medium", vertical_alignment="bottom")
    with left:
        altitude = st.select_slider(
            "Target altitude",
            ALTITUDES,
            value=None,
            format_func=altitude_label,
            key=ALTITUDE_KEY,
            persist_state="session",
        )
    rings, nominal = ring_counts(sites, altitude)
    with right:
        st.metric(
            "Rings at this altitude",
            rings,
            delta=f"{rings - nominal:+d} vs nominal" if altitude is not None else None,
            delta_color="off",
            border=True,
            help=f"{nominal} sites of the selected EOBs have a nominal threat ring.",
        )
    st.caption(
        "Rings show the nominal threat range or, for a target altitude, the shorter of "
        "that range and the radar horizon (4/3 earth radius, antenna plus target "
        "height). No ring is drawn above a system's engagement ceiling. "
        "Synthetic values."
    )
    return altitude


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
        # Only seed the control once: restore_region writes its value afterwards.
        default=None if state.REGION_KEY in st.session_state else state.DEFAULT_REGION,
        format_func=lambda key: regions.label[key],
        selection_mode="single",
        key=state.REGION_KEY,
        persist_state="session",
        on_change=state.restore_region,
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
    focus = visible_focus(state.focus_sites(), sites)
    if focus != state.focus_sites():
        state.set_focus_sites(focus)
    with st.container(key="card_map"):
        panel_title(region.label, "Fictional training laydown")
        altitude = altitude_controls(sites)
        map_key = state.versioned_key(MAP_KEY)
        st.pydeck_chart(
            threat_map.threat_map(
                region_sites,
                codes,
                colors=colors,
                highlight_site_ids=focus,
                height=MAP_HEIGHT,
                view=region_view(region, region_sites),
                focus_countries=region.focus_countries,
                target_altitude_m=altitude,
            ),
            height=MAP_HEIGHT,
            on_select=partial(on_map_select, map_key),
            selection_mode="multi-object",
            key=map_key,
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
    systems = focus_systems(sites, focus)
    if systems:
        expected = expected[expected.system_id.isin(systems)]
    with st.container(key="card_emitter_register"):
        detail = f"{region.label} · {len(expected)}"
        panel_title("Expected emitters", detail + (" · focused" if systems else ""))
        if not codes:
            st.info("Select at least one EOB to see its expected emitters.")
        else:
            if systems:
                names = sites[sites.system_id.isin(systems)].designator.unique()
                st.caption(
                    f"Filtered to the systems of {len(focus)} focused "
                    f"site{'s' if len(focus) != 1 else ''}: {', '.join(names)}."
                )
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
    if codes:
        sites_card(sites, altitude, focus)


def sites_card(sites: pd.DataFrame, altitude: float | None, focus: list[str]) -> None:
    table = sites_table(sites, altitude, focus)
    with st.container(key="card_sites"):
        panel_title(
            "Sites",
            f"{len(table)} · ranges at {altitude_label(altitude).lower()}",
        )
        st.caption(
            "Select rows, or click sites on the map, to highlight them on the map and "
            "narrow the expected emitters to their systems."
        )
        key = state.versioned_key(SITES_KEY)
        st.dataframe(
            table,
            column_config=SITE_COLUMNS,
            column_order=list(SITE_COLUMNS),
            hide_index=True,
            width="stretch",
            height="content",
            on_select=partial(on_sites_select, key, table),
            selection_mode="multi-row",
            key=key,
        )
        st.button(
            "Clear selection",
            key="clear_focus_sites",
            icon=":material/deselect:",
            disabled=not focus,
            on_click=clear_focus,
        )
