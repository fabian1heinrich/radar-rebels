"""Offline pydeck map of emitter sites, coloured by EOB, with threat rings.

No basemap and no external URL is used: the Deck is created with
``map_provider=None`` and no ``map_style`` so Streamlit renders only the bundled
GeoJSON layers.

Rings can be altitude-aware: for a target altitude the ring radius is the
nominal threat range capped by the 4/3-earth radar horizon of the site, and no
ring is drawn above the system's engagement ceiling (see ``effective_ranges``).

The site layers (``SITE_LAYER_IDS``) are pickable and every object carries
``site_id``, so ``st.pydeck_chart(on_select="rerun",
selection_mode="multi-object")`` reports the clicked sites.
"""

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from functools import cache, lru_cache
from html import escape
from pathlib import Path

import pandas as pd
import pydeck as pdk

GEO_DIR = Path(__file__).parent / "assets" / "geo"
DEFAULT_VIEW = {"lat": 51.2, "lon": 10.4, "zoom": 5.3}
# deck.gl's Web Mercator world is 512 px wide at zoom 0 (not the 256 px of raster tiles).
TILE_SIZE = 512
# The bundled geography spans ~30 degrees of longitude; stay inside it.
MIN_ZOOM = 4.3
BACKGROUND = [13, 17, 23]
SHARED_OUTLINE = [255, 255, 255, 255]
DIM_GREY = [110, 118, 128, 170]
LABEL_COLOR = [232, 237, 242, 255]
HALO_COLOR = [255, 182, 83, 90]
# Pickable site layers, in the order they are stacked.
SITE_LAYER_IDS = ("unselected-sites", "selected-sites")
# 4/3-earth radar horizon: d_km = 4.12 * (sqrt(h_radar_m) + sqrt(h_target_m)).
HORIZON_K = 4.12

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


def radar_horizon_km(h_radar_m: float, h_target_m: float) -> float:
    """Radar horizon (4/3 earth radius) between an antenna and a target, in km."""
    return HORIZON_K * (
        math.sqrt(max(float(h_radar_m), 0.0)) + math.sqrt(max(float(h_target_m), 0.0))
    )


def effective_ranges(
    sites: pd.DataFrame, target_altitude_m: float | None = None
) -> pd.Series:
    """Ring radius in km per site for a target altitude (index aligned to ``sites``).

    ``min(threat_range_km, radar_horizon_km(antenna_height_m, target_altitude_m))``,
    0 when the target flies above ``max_altitude_m`` or the system has no
    engagement range. ``None``, or a frame without ``antenna_height_m`` /
    ``max_altitude_m``, gives the nominal ranges; a missing value in one row
    leaves that limit out for that row.
    """
    nominal = pd.to_numeric(sites["threat_range_km"], errors="coerce").fillna(0.0)
    nominal = nominal.clip(lower=0.0).astype(float)
    if target_altitude_m is None or not {"antenna_height_m", "max_altitude_m"} <= set(
        sites.columns
    ):
        return nominal
    alt_m = max(float(target_altitude_m), 0.0)
    antenna = pd.to_numeric(sites["antenna_height_m"], errors="coerce")
    ceiling = pd.to_numeric(sites["max_altitude_m"], errors="coerce")
    horizon = HORIZON_K * (antenna.clip(lower=0.0) ** 0.5 + math.sqrt(alt_m))
    out = nominal.where(horizon.isna() | (nominal <= horizon), horizon)
    out = out.where(~(ceiling < alt_m), 0.0)
    return out.where(nominal > 0, 0.0).astype(float)


def _km(value: float) -> str:
    return f"{value:,.0f} km" if value >= 10 else f"{value:,.1f} km"


def _range_text(site: pd.Series) -> str:
    km = float(site["threat_range_km"])
    if km <= 0:
        return "none (early warning)"
    nominal = f"{km:g} km"
    if "effective_km" not in site or pd.isna(site.get("target_altitude_m")):
        return nominal
    eff = float(site["effective_km"])
    altitude = f"{float(site['target_altitude_m']):,.0f} m"
    if eff <= 0:
        return f"{nominal} nominal · none at {altitude} (above ceiling)"
    return f"{nominal} nominal · {_km(eff)} at {altitude}"


def _prepare(
    sites: pd.DataFrame,
    selected: Sequence[str],
    colors: Mapping[str, Sequence[int]],
    target_altitude_m: float | None = None,
):
    chosen = list(selected)
    frame = sites.copy()
    frame["effective_km"] = effective_ranges(frame, target_altitude_m)
    altitude_aware = target_altitude_m is not None and {
        "antenna_height_m",
        "max_altitude_m",
    } <= set(frame.columns)
    frame["target_altitude_m"] = (
        float(target_altitude_m) if altitude_aware else float("nan")
    )
    eob_ids = frame["eob_ids"].map(lambda ids: tuple(ids))
    picked = eob_ids.map(lambda ids: [e for e in chosen if e in ids])
    frame["selected"] = picked.map(bool)
    frame["shared"] = picked.map(lambda p: len(p) >= 2)
    frame["position"] = frame.apply(
        lambda r: [float(r["lon"]), float(r["lat"])], axis=1
    )
    frame["radius_m"] = frame["effective_km"].astype(float) * 1000.0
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


TOOLTIP = {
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


def threat_map(
    sites: pd.DataFrame,
    selected_eob_ids: Sequence[str],
    *,
    colors: Mapping[str, Sequence[int]] | None = None,
    highlight_site_ids: Sequence[str] = (),
    height: int = 560,
    view: Mapping[str, float] | None = None,
    focus_countries: Sequence[str] = ("DEU",),
    target_altitude_m: float | None = None,
) -> pdk.Deck:
    """Build the offline Deck for the sites frame and the selected EOBs.

    ``target_altitude_m`` switches the rings to the effective radius at that
    altitude (see ``effective_ranges``); ``None`` draws nominal rings.
    """
    selected_eob_ids = list(selected_eob_ids)
    palette = colors if colors is not None else eob_colors(selected_eob_ids)
    frame = _prepare(sites, selected_eob_ids, palette, target_altitude_m)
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
        "threat_range_km",
        "effective_km",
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
            id=SITE_LAYER_IDS[0],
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
            get_fill_color=HALO_COLOR,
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
            id=SITE_LAYER_IDS[1],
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
        tooltip=TOOLTIP,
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


MINI_LAYER_IDS = ("mini-sites", "mini-highlight")
KM_PER_DEG_LAT = 110.574


def fit_view(
    bounds: tuple[float, float, float, float],
    *,
    width_px: int,
    height_px: int,
    max_zoom: float = 9.0,
) -> dict[str, float]:
    """Centre and Web-Mercator zoom that show ``(lat_lo, lat_hi, lon_lo, lon_hi)``."""
    lat_lo, lat_hi, lon_lo, lon_hi = bounds
    lat_c = (lat_lo + lat_hi) / 2
    lon_span = max(lon_hi - lon_lo, 0.05)
    lat_span = max(lat_hi - lat_lo, 0.05) / math.cos(math.radians(lat_c))
    zoom = min(
        math.log2(360 * width_px / (TILE_SIZE * lon_span)),
        math.log2(360 * height_px / (TILE_SIZE * lat_span)),
        max_zoom,
    )
    return {
        "lat": round(lat_c, 4),
        "lon": round((lon_lo + lon_hi) / 2, 4),
        "zoom": round(max(zoom, MIN_ZOOM), 2),
    }


def site_bounds(
    sites: pd.DataFrame,
    radii_km: Iterable[float] | None = None,
    padding_deg: float = 0.0,
) -> tuple[float, float, float, float]:
    """``(lat_lo, lat_hi, lon_lo, lon_hi)`` around the sites and their rings."""
    lat = pd.to_numeric(sites["lat"], errors="coerce").to_numpy(dtype=float)
    lon = pd.to_numeric(sites["lon"], errors="coerce").to_numpy(dtype=float)
    r = (
        pd.Series(list(radii_km), dtype=float).fillna(0.0).to_numpy()
        if radii_km is not None
        else pd.Series(0.0, index=range(len(lat))).to_numpy()
    )
    dlat = r / KM_PER_DEG_LAT
    dlon = r / (KM_PER_DEG_LAT * pd.Series(lat).map(math.radians).map(math.cos))
    dlon = dlon.to_numpy(dtype=float)
    return (
        float((lat - dlat).min()) - padding_deg,
        float((lat + dlat).max()) + padding_deg,
        float((lon - dlon).min()) - padding_deg,
        float((lon + dlon).max()) + padding_deg,
    )


def _points(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for item in coords:
            yield from _points(item)


@cache
def _bbox(name: str) -> tuple[tuple[float, float, float, float], ...]:
    """(lon_lo, lat_lo, lon_hi, lat_hi) per feature of a bundled collection."""
    out = []
    for feature in _geo(name)["features"]:
        pts = list(_points(feature["geometry"]["coordinates"]))
        lons = [p[0] for p in pts]
        lats = [p[1] for p in pts]
        out.append((min(lons), min(lats), max(lons), max(lats)))
    return tuple(out)


def _view_window(
    view: Mapping[str, float], width_px: int, height_px: int, margin: float = 1.0
) -> tuple[float, float, float, float]:
    """Approximate (lon_lo, lat_lo, lon_hi, lat_hi) visible at a view, times margin."""
    lon_span = 360 * width_px / (TILE_SIZE * 2 ** float(view["zoom"])) * margin
    lat_span = (
        lon_span * height_px / width_px * math.cos(math.radians(float(view["lat"])))
    )
    lon, lat = float(view["lon"]), float(view["lat"])
    return (
        lon - lon_span / 2,
        lat - lat_span / 2,
        lon + lon_span / 2,
        lat + lat_span / 2,
    )


def _clip_collection(collection: dict, window) -> dict:
    """Only the features whose bounding box meets the window."""
    lo_x, lo_y, hi_x, hi_y = window
    boxes = {}
    for name in ("countries", "lakes", "rivers", "germany_states"):
        for feature, box in zip(_geo(name)["features"], _bbox(name), strict=True):
            boxes[id(feature)] = box
    kept = []
    for feature in collection["features"]:
        box = boxes.get(id(feature))
        if box is None or (
            box[0] <= hi_x and box[2] >= lo_x and box[1] <= hi_y and box[3] >= lo_y
        ):
            kept.append(feature)
    return {"type": "FeatureCollection", "features": kept}


def mini_map(
    sites: pd.DataFrame,
    highlight_site_ids: Sequence[str],
    *,
    colors: Mapping[str, Sequence[int]] | None = None,
    height: int = 260,
    focus_countries: Sequence[str] = (),
    padding_deg: float = 0.4,
    width_px: int = 420,
    target_altitude_m: float | None = None,
) -> pdk.Deck:
    """Compact offline map fitted to the highlighted sites (or all sites).

    Every site is a small dot coloured by its first EOB (``colors``, default
    ``eob_colors``); only highlighted sites get a halo, a designator label and
    a ring (nominal, or effective at ``target_altitude_m``). The fit includes
    those rings plus ``padding_deg``; ``width_px`` is the expected rendered
    width used to pick the zoom.
    """
    frame = sites.copy().reset_index(drop=True)
    if "eob_ids" not in frame:
        frame["eob_ids"] = [()] * len(frame)
    eob_ids = frame["eob_ids"].map(lambda ids: tuple(ids))
    all_eobs = list(dict.fromkeys(e for ids in eob_ids for e in ids))
    palette = colors if colors is not None else eob_colors(all_eobs)
    frame = _prepare(frame, all_eobs, palette, target_altitude_m)
    chosen = {str(s) for s in highlight_site_ids}
    hit = frame["site_id"].astype(str).isin(chosen)
    cols = [
        "site_id",
        "position",
        "marker_color",
        "tip_label",
        "tip_system",
        "tip_category",
        "tip_range",
        "tip_eobs",
        "designator",
        "threat_range_km",
        "effective_km",
    ]
    marked = frame.loc[hit, [*cols, "radius_m", "ring_fill", "ring_line"]]
    others = frame.loc[~hit, cols]
    fit_frame = frame.loc[hit] if hit.any() else frame
    if len(fit_frame):
        bounds = site_bounds(
            fit_frame,
            fit_frame["radius_m"] / 1000.0 if hit.any() else None,
            padding_deg,
        )
        start = fit_view(bounds, width_px=width_px, height_px=height)
    else:
        start = dict(DEFAULT_VIEW)

    window = _view_window(start, width_px, height, margin=1.6)
    germany, rest = (
        _clip_collection(c, window) for c in _country_layers(tuple(focus_countries))
    )
    lakes = _clip_collection(_geo("lakes"), window)
    lines = {n: _clip_collection(_geo(n), window) for n in ("rivers", "germany_states")}
    geo = [
        pdk.Layer(
            "GeoJsonLayer",
            id="mini-neighbours",
            data=rest,
            get_fill_color=[24, 31, 40, 255],
            get_line_color=[62, 74, 88, 255],
            get_line_width=1,
            line_width_units="'pixels'",
            stroked=True,
            filled=True,
            pickable=False,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="mini-focus",
            data=germany,
            get_fill_color=[33, 43, 55, 255],
            get_line_color=[96, 110, 126, 255],
            get_line_width=1.2,
            line_width_units="'pixels'",
            stroked=True,
            filled=True,
            pickable=False,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="mini-lakes",
            data=lakes,
            get_fill_color=BACKGROUND + [255],
            stroked=False,
            filled=True,
            pickable=False,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="mini-rivers",
            data=lines["rivers"],
            get_line_color=[44, 62, 82, 255],
            get_line_width=1,
            line_width_units="'pixels'",
            stroked=True,
            filled=False,
            pickable=False,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            id="mini-states",
            data=lines["germany_states"],
            get_line_color=[70, 82, 96, 140],
            get_line_width=0.75,
            line_width_units="'pixels'",
            stroked=True,
            filled=False,
            pickable=False,
        ),
    ]
    layers = [
        *geo,
        pdk.Layer(
            "ScatterplotLayer",
            id="mini-rings",
            data=marked.loc[marked["radius_m"] > 0],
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
        ),
        pdk.Layer(
            "ScatterplotLayer",
            id=MINI_LAYER_IDS[0],
            data=others,
            get_position="position",
            get_fill_color=DIM_GREY,
            get_radius=3,
            radius_units="'pixels'",
            pickable=True,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            id="mini-halo",
            data=marked[["site_id", "position"]],
            get_position="position",
            get_fill_color=HALO_COLOR,
            get_radius=13,
            radius_units="'pixels'",
            pickable=False,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            id=MINI_LAYER_IDS[1],
            data=marked,
            get_position="position",
            get_fill_color="marker_color",
            get_radius=6,
            radius_units="'pixels'",
            pickable=True,
        ),
        pdk.Layer(
            "TextLayer",
            id="mini-designators",
            data=marked[["site_id", "position", "designator"]],
            get_position="position",
            get_text="designator",
            get_size=11,
            get_color=LABEL_COLOR,
            get_pixel_offset=[0, -14],
            get_text_anchor="'middle'",
            get_alignment_baseline="'bottom'",
            pickable=False,
        ),
    ]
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
        tooltip=TOOLTIP,
        height=height,
    )
