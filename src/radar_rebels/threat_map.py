"""Offline pydeck map of emitter sites, coloured by EOB, with threat rings.

No basemap and no external URL is used: the Deck is created with
``map_provider=None`` and no ``map_style`` so Streamlit renders only the bundled
GeoJSON layers.
"""

import json
from collections.abc import Mapping, Sequence
from functools import cache, lru_cache
from html import escape
from pathlib import Path

import pandas as pd
import pydeck as pdk

GEO_DIR = Path(__file__).parent / "assets" / "geo"
DEFAULT_VIEW = {"lat": 51.2, "lon": 10.4, "zoom": 5.3}
# The bundled geography spans ~30 degrees of longitude; stay inside it.
MIN_ZOOM = 4.3
BACKGROUND = [13, 17, 23]
SHARED_OUTLINE = [255, 255, 255, 255]
DIM_GREY = [110, 118, 128, 170]
LABEL_COLOR = [232, 237, 242, 255]

# Distinct on #0d1117 and clear of amber (#ffb653) and alert red.
_KNOWN = {
    "EOB-N": [86, 180, 233],  # sky blue
    "EOB-E": [176, 132, 255],  # violet
    "EOB-C": [88, 200, 110],  # green
    "EOB-W": [236, 112, 190],  # magenta
    "EOB-S": [32, 214, 200],  # teal
    # Regions are shown one at a time, so colours repeat across regions only.
    "EOB-KG1": [86, 180, 233],  # sky blue
    "EOB-KG2": [236, 112, 190],  # magenta
    "EOB-RO1": [88, 200, 110],  # green
    "EOB-RO2": [176, 132, 255],  # violet
    "EOB-BA1": [32, 214, 200],  # teal
    "EOB-BA2": [236, 112, 190],  # magenta
}
_FALLBACK = [[150, 160, 255], [190, 220, 120], [220, 150, 230], [120, 220, 240]]


def eob_colors(eob_ids: Sequence[str]) -> dict[str, list[int]]:
    """Stable RGB colour per EOB id; known ids always get the same colour."""
    colors: dict[str, list[int]] = {}
    extra = 0
    for eob_id in eob_ids:
        if eob_id in _KNOWN:
            colors[eob_id] = list(_KNOWN[eob_id])
        else:
            colors[eob_id] = list(_FALLBACK[extra % len(_FALLBACK)])
            extra += 1
    return colors


@cache
def _geo(name: str) -> dict:
    return json.loads((GEO_DIR / f"{name}.geojson").read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _country_layers(focus: tuple[str, ...]) -> tuple[dict, dict]:
    countries = _geo("countries")["features"]
    germany = [f for f in countries if f["properties"]["ADM0_A3"] in focus]
    others = [f for f in countries if f["properties"]["ADM0_A3"] not in focus]
    collection = lambda features: {"type": "FeatureCollection", "features": features}
    return collection(germany), collection(others)


def _geo_layers(focus: tuple[str, ...]) -> list[pdk.Layer]:
    germany, others = _country_layers(focus)
    common = {
        "stroked": True,
        "filled": True,
        "pickable": False,
        "line_width_units": "'pixels'",
    }
    layers = [
        pdk.Layer(
            "GeoJsonLayer",
            id="neighbours",
            data=others,
            get_fill_color=[24, 31, 40, 255],
            get_line_color=[62, 74, 88, 255],
            get_line_width=1,
            **common,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="focus",
            data=germany,
            get_fill_color=[33, 43, 55, 255],
            get_line_color=[96, 110, 126, 255],
            get_line_width=1.5,
            **common,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="lakes",
            data=_geo("lakes"),
            get_fill_color=BACKGROUND + [255],
            stroked=False,
            filled=True,
            pickable=False,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="rivers",
            data=_geo("rivers"),
            get_line_color=[44, 62, 82, 255],
            get_line_width=1,
            line_width_units="'pixels'",
            stroked=True,
            filled=False,
            pickable=False,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="states",
            data=_geo("germany_states"),
            get_line_color=[70, 82, 96, 140],
            get_line_width=0.75,
            line_width_units="'pixels'",
            stroked=True,
            filled=False,
            pickable=False,
        ),
    ]
    return layers


def _range_text(site: pd.Series) -> str:
    km = float(site["threat_range_km"])
    return f"{km:g} km" if km > 0 else "none (early warning)"


def _prepare(
    sites: pd.DataFrame, selected: Sequence[str], colors: Mapping[str, Sequence[int]]
):
    chosen = list(selected)
    frame = sites.copy()
    eob_ids = frame["eob_ids"].map(lambda ids: tuple(ids))
    picked = eob_ids.map(lambda ids: [e for e in chosen if e in ids])
    frame["selected"] = picked.map(bool)
    frame["shared"] = picked.map(lambda p: len(p) >= 2)
    frame["position"] = frame.apply(
        lambda r: [float(r["lon"]), float(r["lat"])], axis=1
    )
    frame["radius_m"] = frame["threat_range_km"].astype(float) * 1000.0
    rgb = picked.map(
        lambda p: list(colors.get(p[0], [200, 200, 200])) if p else DIM_GREY[:3]
    )
    frame["marker_color"] = rgb.map(lambda c: [*c[:3], 255])
    frame["ring_fill"] = rgb.map(lambda c: [*c[:3], 28])
    frame["ring_line"] = rgb.map(lambda c: [*c[:3], 200])
    frame["tip_label"] = frame["label"].map(lambda v: escape(str(v)))
    frame["tip_system"] = [
        escape(f"{d} · {n}") for d, n in zip(frame["designator"], frame["system_name"])
    ]
    frame["tip_category"] = frame["category"].map(lambda v: escape(str(v)))
    frame["tip_range"] = frame.apply(lambda r: escape(_range_text(r)), axis=1)
    frame["tip_eobs"] = eob_ids.map(lambda ids: escape(", ".join(ids)))
    return frame


def threat_map(
    sites: pd.DataFrame,
    selected_eob_ids: Sequence[str],
    *,
    colors: Mapping[str, Sequence[int]] | None = None,
    highlight_site_ids: Sequence[str] = (),
    height: int = 560,
    view: Mapping[str, float] | None = None,
    focus_countries: Sequence[str] = ("DEU",),
) -> pdk.Deck:
    """Build the offline Deck for the sites frame and the selected EOBs."""
    selected_eob_ids = list(selected_eob_ids)
    palette = colors if colors is not None else eob_colors(selected_eob_ids)
    frame = _prepare(sites, selected_eob_ids, palette)
    highlight = set(highlight_site_ids)
    frame["highlight"] = frame["site_id"].isin(highlight)

    tooltip_cols = [
        "site_id",
        "position",
        "marker_color",
        "tip_label",
        "tip_system",
        "tip_category",
        "tip_range",
        "tip_eobs",
        "designator",
    ]
    unselected = frame.loc[~frame["selected"], tooltip_cols]
    chosen = frame.loc[
        frame["selected"], [*tooltip_cols, "radius_m", "ring_fill", "ring_line"]
    ]
    shared = chosen.loc[frame["shared"]]
    ringed = chosen.loc[chosen["radius_m"] > 0]
    marked = frame.loc[frame["highlight"] & frame["selected"], ["site_id", "position"]]

    layers = _geo_layers(tuple(focus_countries))
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            id="unselected-sites",
            data=unselected,
            get_position="position",
            get_fill_color=DIM_GREY,
            get_radius=3,
            radius_units="'pixels'",
            pickable=True,
        )
    )
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            id="threat-rings",
            data=ringed,
            get_position="position",
            get_radius="radius_m",
            radius_units="'meters'",
            get_fill_color="ring_fill",
            get_line_color="ring_line",
            get_line_width=1.5,
            line_width_units="'pixels'",
            stroked=True,
            filled=True,
            pickable=False,
        )
    )
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            id="highlight-halo",
            data=marked,
            get_position="position",
            get_fill_color=[255, 182, 83, 90],
            get_radius=16,
            radius_units="'pixels'",
            pickable=False,
        )
    )
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            id="shared-outline",
            data=shared,
            get_position="position",
            get_fill_color=SHARED_OUTLINE,
            get_radius=9,
            radius_units="'pixels'",
            pickable=False,
        )
    )
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            id="selected-sites",
            data=chosen,
            get_position="position",
            get_fill_color="marker_color",
            get_radius=6,
            radius_units="'pixels'",
            pickable=True,
        )
    )
    layers.append(
        pdk.Layer(
            "TextLayer",
            id="designators",
            data=chosen,
            get_position="position",
            get_text="designator",
            get_size=12,
            get_color=LABEL_COLOR,
            get_pixel_offset=[0, -16],
            get_text_anchor="'middle'",
            get_alignment_baseline="'bottom'",
            pickable=False,
        )
    )

    tooltip = {
        "html": (
            "<b>{tip_label}</b><br/>{tip_system}<br/>{tip_category}"
            "<br/>Threat range: {tip_range}<br/>EOB: {tip_eobs}"
        ),
        "style": {
            "backgroundColor": "#19222c",
            "color": "#e8edf2",
            "border": "1px solid #34404d",
            "fontSize": "12px",
        },
    }
    start = {**DEFAULT_VIEW, **(view or {})}
    return pdk.Deck(
        layers=layers,
        initial_view_state=pdk.ViewState(
            latitude=float(start["lat"]),
            longitude=float(start["lon"]),
            zoom=float(start["zoom"]),
            min_zoom=MIN_ZOOM,
            max_zoom=10,
            pitch=0,
            bearing=0,
        ),
        map_provider=None,
        views=[pdk.View(type="MapView", controller=True)],
        tooltip=tooltip,
        height=height,
    )


def legend_html(
    selected_eob_ids: Sequence[str],
    labels: Mapping[str, str],
    colors: Mapping[str, Sequence[int]],
) -> str:
    """Small escaped HTML legend; style the ``tm-`` classes in the page CSS."""

    items = []
    for eob_id in selected_eob_ids:
        r, g, b = (int(v) for v in colors.get(eob_id, (200, 200, 200))[:3])
        text = escape(str(labels.get(eob_id, eob_id)))
        items.append(
            '<span class="tm-item"><span class="tm-swatch" '
            f'style="background:rgb({r},{g},{b})"></span>{text}</span>'
        )
    items.append(
        '<span class="tm-item"><span class="tm-swatch tm-shared"></span>shared site</span>'
    )
    items.append(
        '<span class="tm-item"><span class="tm-swatch tm-ring"></span>threat ring</span>'
    )
    return '<div class="tm-legend">' + "".join(items) + "</div>"
