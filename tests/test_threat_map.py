import json
from pathlib import Path

import pandas as pd
import pytest

from radar_rebels.threat_map import GEO_DIR, eob_colors, legend_html, threat_map


def _site(site_id, designator, lat, lon, km, eobs, label=None):
    return {
        "site_id": site_id,
        "label": label or f"{designator} site {site_id}",
        "system_id": f"SYS-{designator}",
        "designator": designator,
        "system_name": f"{designator} system",
        "category": "SAM",
        "lat": lat,
        "lon": lon,
        "threat_range_km": km,
        "eob_ids": tuple(eobs),
    }


@pytest.fixture
def sites():
    return pd.DataFrame(
        [
            _site("s1", "SA-6", 53.0, 9.0, 24.0, ["EOB-N"]),
            _site("s2", "SA-11", 52.4, 13.0, 35.0, ["EOB-N", "EOB-E"]),  # shared
            _site("s3", "EW-1", 51.0, 10.0, 0.0, ["EOB-E"]),  # early warning, no ring
            _site("s4", "SA-20", 50.0, 8.0, 150.0, ["EOB-W"]),  # unselected
            _site("s5", "SA-15", 48.5, 11.5, 12.0, ["EOB-S"]),  # unselected
            _site("s6", "SA-8", 51.3, 9.5, 15.0, ["EOB-C", "EOB-E"]),
        ]
    )


def layers(deck):
    return {layer["id"]: layer for layer in json.loads(deck.to_json())["layers"]}


def ids(layer):
    return {row["site_id"] for row in layer["data"]}


def test_selected_and_unselected_styling(sites):
    deck = threat_map(sites, ["EOB-N", "EOB-E"])
    by_id = layers(deck)
    assert ids(by_id["selected-sites"]) == {"s1", "s2", "s3", "s6"}
    assert ids(by_id["unselected-sites"]) == {"s4", "s5"}
    colors = eob_colors(["EOB-N", "EOB-E"])
    marker = {
        r["site_id"]: r["marker_color"][:3] for r in by_id["selected-sites"]["data"]
    }
    assert marker["s1"] == colors["EOB-N"]
    assert marker["s3"] == colors["EOB-E"]
    assert marker["s2"] == colors["EOB-N"]  # first selected EOB
    assert by_id["unselected-sites"]["getRadius"] < by_id["selected-sites"]["getRadius"]
    assert {r["designator"] for r in by_id["designators"]["data"]} == {
        "SA-6",
        "SA-11",
        "EW-1",
        "SA-8",
    }


def test_rings_skip_zero_range_and_unselected(sites):
    by_id = layers(threat_map(sites, ["EOB-N", "EOB-E"]))
    ring = by_id["threat-rings"]
    assert ids(ring) == {"s1", "s2", "s6"}
    assert ring["radiusUnits"] == "meters"
    assert {r["site_id"]: r["radius_m"] for r in ring["data"]}["s1"] == 24000.0
    assert all(r["ring_fill"][3] < 80 for r in ring["data"])


def test_no_selection_has_no_rings(sites):
    by_id = layers(threat_map(sites, []))
    assert by_id["threat-rings"]["data"] == []
    assert len(by_id["unselected-sites"]["data"]) == len(sites)


def test_shared_site_treatment(sites):
    by_id = layers(threat_map(sites, ["EOB-N", "EOB-E"]))
    assert ids(by_id["shared-outline"]) == {"s2"}
    assert by_id["shared-outline"]["getRadius"] > by_id["selected-sites"]["getRadius"]
    only_n = layers(threat_map(sites, ["EOB-N"]))
    assert only_n["shared-outline"]["data"] == []


def test_highlight(sites):
    by_id = layers(threat_map(sites, ["EOB-N"], highlight_site_ids=["s1", "s4"]))
    assert ids(by_id["highlight-halo"]) == {"s1"}


def test_palette_distinct_stable():
    eobs = ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"]
    colors = eob_colors(eobs)
    assert len({tuple(c) for c in colors.values()}) == 5
    assert colors["EOB-C"] == eob_colors(["EOB-C"])["EOB-C"]
    for r, g, b in colors.values():
        assert max(r, g, b) >= 150  # readable on #0d1117
        assert (r, g, b) != (255, 182, 83)
        assert not (r > 200 and g < 90 and b < 90)  # not alert red


def test_legend_escapes():
    html = legend_html(
        ["EOB-N", "X"],
        {"EOB-N": "<b>North</b> & co"},
        {"EOB-N": [1, 2, 3], "X": [4, 5, 6]},
    )
    assert "<b>North</b>" not in html
    assert "&lt;b&gt;North&lt;/b&gt; &amp; co" in html
    assert "shared site" in html and "threat ring" in html
    assert "rgb(1,2,3)" in html and ">X<" in html


def test_offline_only(sites):
    deck = threat_map(sites, ["EOB-N", "EOB-E"])
    text = deck.to_json()
    assert json.loads(text)["mapStyle"] == "__MAP_STYLE__"
    assert "http" not in text


def test_geo_assets():
    total = 0
    for name in ("countries", "germany_states", "rivers", "lakes"):
        path = GEO_DIR / f"{name}.geojson"
        total += path.stat().st_size
        assert json.loads(path.read_text())["type"] == "FeatureCollection"
    assert total < 1_500_000
    countries = json.loads((GEO_DIR / "countries.geojson").read_text())
    assert "DEU" in {f["properties"]["ADM0_A3"] for f in countries["features"]}


def test_streamlit_accepts_deck(sites):
    from streamlit.testing.v1 import AppTest

    def script():
        import pandas as pd
        import streamlit as st

        from radar_rebels.threat_map import threat_map

        frame = pd.DataFrame(
            [
                {
                    "site_id": "a",
                    "label": "A",
                    "system_id": "s",
                    "designator": "SA-6",
                    "system_name": "Kub",
                    "category": "SAM",
                    "lat": 51.0,
                    "lon": 10.0,
                    "threat_range_km": 20.0,
                    "eob_ids": ("EOB-N",),
                }
            ]
        )
        st.pydeck_chart(threat_map(frame, ["EOB-N"]), height=400)

    app = AppTest.from_function(script).run()
    assert not app.exception


def test_real_sites_inside_germany():
    emitter_db = pytest.importorskip("radar_rebels.emitter_db")
    if not Path(emitter_db.DATABASE).exists():
        pytest.skip("emitter database not built")
    frame = emitter_db.sites(region_id="germany")
    assert len(frame)
    assert frame["lat"].between(47.2, 55.1).all()
    assert frame["lon"].between(5.8, 15.1).all()
    deck = threat_map(frame, ["EOB-N", "EOB-S"])
    assert json.loads(deck.to_json())["mapStyle"] == "__MAP_STYLE__"


REGION_BOUNDS = {  # (lat_min, lat_max, lon_min, lon_max): region plus neighbours
    "germany": (47.2, 55.1, 5.8, 15.1),
    "kaliningrad": (53.5, 55.5, 19.5, 24.0),
    "romania": (43.5, 48.3, 20.2, 29.7),
    "baltics": (55.5, 59.7, 21.5, 28.3),
}


@pytest.mark.parametrize("region", REGION_BOUNDS)
def test_region_sites_inside_bounds(region):
    from radar_rebels import emitter_db

    frame = emitter_db.sites(region_id=region)
    lat_lo, lat_hi, lon_lo, lon_hi = REGION_BOUNDS[region]
    assert len(frame)
    assert frame["lat"].between(lat_lo, lat_hi).all()
    assert frame["lon"].between(lon_lo, lon_hi).all()
    deck = threat_map(frame, list(emitter_db.eobs(region_id=region).eob_id))
    assert json.loads(deck.to_json())["mapStyle"] == "__MAP_STYLE__"


REGION_VIEWS = {
    "germany": (51.2, 10.4, ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"]),
    "kaliningrad": (54.6, 21.3, ["EOB-KG1", "EOB-KG2"]),
    "romania": (45.9, 25.0, ["EOB-RO1", "EOB-RO2"]),
    "baltics": (57.4, 26.0, ["EOB-BA1", "EOB-BA2"]),
}


def test_geo_countries_and_bounds():
    countries = json.loads((GEO_DIR / "countries.geojson").read_text())
    codes = {f["properties"]["ADM0_A3"] for f in countries["features"]}
    assert {
        "DEU",
        "POL",
        "LTU",
        "LVA",
        "EST",
        "RUS",
        "BLR",
        "UKR",
        "MDA",
        "ROU",
    } <= codes

    def points(c):
        if isinstance(c[0], (int, float)):
            yield c
        else:
            for item in c:
                yield from points(item)

    pts = [
        p for f in countries["features"] for p in points(f["geometry"]["coordinates"])
    ]
    lon_lo, lon_hi = min(p[0] for p in pts), max(p[0] for p in pts)
    lat_lo, lat_hi = min(p[1] for p in pts), max(p[1] for p in pts)
    for lat, lon, _ in REGION_VIEWS.values():
        assert lon_lo < lon - 3 and lon + 3 < lon_hi
        assert lat_lo < lat - 2 and lat + 2 < lat_hi


def test_view_and_focus_parameters(sites):
    default = json.loads(threat_map(sites, []).to_json())
    assert default["initialViewState"]["latitude"] == 51.2
    deck = threat_map(
        sites,
        [],
        view={"lat": 54.6, "lon": 21.3, "zoom": 6.6},
        focus_countries=("RUS", "POL"),
    )
    state = json.loads(deck.to_json())["initialViewState"]
    assert (state["latitude"], state["longitude"], state["zoom"]) == (54.6, 21.3, 6.6)
    assert state["minZoom"] >= 4
    by_id = layers(deck)
    assert "germany" not in by_id
    focus = {f["properties"]["ADM0_A3"] for f in by_id["focus"]["data"]["features"]}
    neighbours = {
        f["properties"]["ADM0_A3"] for f in by_id["neighbours"]["data"]["features"]
    }
    assert focus == {"RUS", "POL"}
    assert "DEU" in neighbours and not focus & neighbours


@pytest.mark.parametrize("region", REGION_VIEWS)
def test_region_colours_distinct(region):
    eobs = REGION_VIEWS[region][2]
    colors = eob_colors(eobs)
    assert len({tuple(c) for c in colors.values()}) == len(eobs)
    assert set(eob_colors([e for v in REGION_VIEWS.values() for e in v[2]])) >= set(
        eobs
    )


def test_geo_dir_guard():
    for path in GEO_DIR.iterdir():
        assert path.suffix in {".geojson", ".md"}, path
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".geojson":
            json.loads(text)
            assert "http" not in text


# ---------------------------------------------------------------- altitude rings


@pytest.fixture
def alt_sites(sites):
    """The sites fixture plus antenna heights and engagement ceilings."""
    frame = sites.copy()
    frame["antenna_height_m"] = [10.0, 20.0, 30.0, 25.0, 6.0, 8.0]
    frame["max_altitude_m"] = [12000.0, 22000.0, 30000.0, 27000.0, 6000.0, 5000.0]
    return frame


def test_radar_horizon_numbers():
    from radar_rebels.threat_map import radar_horizon_km

    assert radar_horizon_km(10, 100) == pytest.approx(54.23, abs=0.05)
    assert radar_horizon_km(10, 0) == pytest.approx(4.12 * 10**0.5)
    assert radar_horizon_km(0, 10000) == pytest.approx(412.0)
    assert radar_horizon_km(-5, -5) == 0.0


def test_effective_ranges(alt_sites):
    from radar_rebels.threat_map import effective_ranges, radar_horizon_km

    nominal = effective_ranges(alt_sites, None)
    assert list(nominal) == list(alt_sites["threat_range_km"])
    low = effective_ranges(alt_sites, 50.0).tolist()
    # s1: 24 km nominal, horizon(10 m, 50 m) = 42.1 km -> 24 nominal holds
    assert low[0] == 24.0
    # s2: 35 km nominal vs horizon(20 m, 50 m) = 47.6 -> 35
    assert low[1] == 35.0
    assert low[2] == 0.0  # early warning: no ring at any altitude
    # s4: 150 km long range, horizon(25 m, 50 m) = 49.7 km caps it
    assert low[3] == pytest.approx(radar_horizon_km(25, 50))
    # above the ceiling the ring vanishes (s5 6,000 m, s6 5,000 m)
    high = effective_ranges(alt_sites, 7000.0)
    assert high.iloc[4] == 0.0 and high.iloc[5] == 0.0
    assert high.iloc[3] == 150.0  # horizon at 7 km altitude no longer limits
    assert effective_ranges(alt_sites, 7000.0).index.equals(alt_sites.index)


def test_effective_ranges_fall_back_without_columns(sites):
    from radar_rebels.threat_map import effective_ranges

    assert list(effective_ranges(sites, 5000.0)) == list(sites["threat_range_km"])
    by_id = layers(threat_map(sites, ["EOB-N", "EOB-E"], target_altitude_m=50000))
    assert {r["site_id"]: r["radius_m"] for r in by_id["threat-rings"]["data"]} == {
        "s1": 24000.0,
        "s2": 35000.0,
        "s6": 15000.0,
    }


def test_rings_altitude_aware(alt_sites):
    eobs = ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"]
    nominal = layers(threat_map(alt_sites, eobs))["threat-rings"]["data"]
    assert {r["site_id"]: r["radius_m"] for r in nominal} == {
        "s1": 24000.0,
        "s2": 35000.0,
        "s4": 150000.0,
        "s5": 12000.0,
        "s6": 15000.0,
    }
    by_id = layers(threat_map(alt_sites, eobs, target_altitude_m=5500))
    ring = {r["site_id"]: r["radius_m"] for r in by_id["threat-rings"]["data"]}
    assert set(ring) == {"s1", "s2", "s4", "s5"}  # s6 ceiling 5,000 m
    assert ring["s4"] == 150000.0
    above = layers(threat_map(alt_sites, eobs, target_altitude_m=31000))
    assert above["threat-rings"]["data"] == []
    tips = {r["site_id"]: r["tip_range"] for r in by_id["selected-sites"]["data"]}
    assert "nominal" in tips["s1"] and "5,500 m" in tips["s1"]
    assert "above ceiling" in tips["s6"]
    assert tips["s3"] == "none (early warning)"
    rows = {r["site_id"]: r for r in by_id["selected-sites"]["data"]}
    assert rows["s6"]["threat_range_km"] == 15.0 and rows["s6"]["effective_km"] == 0.0


# ---------------------------------------------------------------- picking


def test_pickable_site_layers(sites):
    from radar_rebels.threat_map import SITE_LAYER_IDS

    by_id = layers(threat_map(sites, ["EOB-N"]))
    assert set(SITE_LAYER_IDS) == {"selected-sites", "unselected-sites"}
    for layer_id in SITE_LAYER_IDS:
        assert by_id[layer_id]["pickable"] is True
        assert all("site_id" in row for row in by_id[layer_id]["data"])
    picked = [lid for lid, layer in by_id.items() if layer.get("pickable")]
    assert sorted(picked) == sorted(SITE_LAYER_IDS)


def test_streamlit_pydeck_selection(sites):
    from streamlit.testing.v1 import AppTest

    def script(frame):
        import streamlit as st

        from radar_rebels.threat_map import threat_map

        event = st.pydeck_chart(
            threat_map(frame, ["EOB-N"]),
            on_select="rerun",
            selection_mode="multi-object",
            key="map",
        )
        st.text(str(dict(event.selection)))

    app = AppTest.from_function(script, args=(sites,)).run()
    assert not app.exception
    assert app.text[0].value == "{'indices': {}, 'objects': {}}"


# ---------------------------------------------------------------- mini map


def test_mini_map_fits_highlight(alt_sites):
    from radar_rebels.threat_map import mini_map

    deck = mini_map(alt_sites, ["s1", "s6"], target_altitude_m=None)
    spec = json.loads(deck.to_json())
    view = spec["initialViewState"]
    lats, lons = (53.0, 51.3), (9.0, 9.5)
    assert min(lats) < view["latitude"] < max(lats)
    assert min(lons) < view["longitude"] < max(lons)
    # tight pair -> zoomed in further than the whole-country map; the 1.7 deg
    # lat extent plus the rings must still fit 260 px
    assert 5.0 < view["zoom"] < 7.5
    span_deg = 360 * 260 / (512 * 2 ** view["zoom"])
    assert span_deg > (53.0 + 24 / 110.6) - (51.3 - 15 / 110.6)
    by_id = layers(deck)
    assert ids(by_id["mini-highlight"]) == {"s1", "s6"}
    assert ids(by_id["mini-rings"]) == {"s1", "s6"}
    assert {r["designator"] for r in by_id["mini-designators"]["data"]} == {
        "SA-6",
        "SA-8",
    }
    assert ids(by_id["mini-sites"]) == {"s2", "s3", "s4", "s5"}
    assert "designators" not in by_id and "threat-rings" not in by_id
    # all sites when nothing is highlighted: wider view, no rings, no labels
    wide = json.loads(mini_map(alt_sites, []).to_json())
    assert wide["initialViewState"]["zoom"] < view["zoom"]
    wide_layers = {layer["id"]: layer for layer in wide["layers"]}
    assert wide_layers["mini-rings"]["data"] == []
    assert wide_layers["mini-designators"]["data"] == []
    # altitude above the s6 ceiling drops its ring
    high = layers(mini_map(alt_sites, ["s1", "s6"], target_altitude_m=5500))
    assert ids(high["mini-rings"]) == {"s1"}


def test_mini_map_offline_and_compact(alt_sites):
    from radar_rebels.threat_map import mini_map

    deck = mini_map(alt_sites, ["s1"], height=240)
    text = deck.to_json()
    spec = json.loads(text)
    assert spec["mapStyle"] == "__MAP_STYLE__"
    assert "http" not in text
    # geography is cropped to the view: far-away countries are dropped
    countries = {
        f["properties"]["ADM0_A3"]
        for f in {layer["id"]: layer for layer in spec["layers"]}["mini-neighbours"][
            "data"
        ]["features"]
    }
    assert "DEU" in countries and "ROU" not in countries
    full = threat_map(alt_sites, ["EOB-N"]).to_json()
    assert len(text) < len(full) / 2
