"""Explore features of the EOB scope and Emitter query screens.

AppTest cannot click charts or maps, so the selection-to-state logic is tested
through its pure helpers, and the views through the state they render from.
"""

import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from radar_rebels import (
    app,
    emitter_db,
    pipeline,
    query_view,
    scope_view,
    spectrum_chart,
    state,
)

DEFAULT = ("EOB-N", "EOB-E")


def scope_page():
    page = AppTest.from_file(app.__file__, default_timeout=60).run()
    assert not page.exception
    return page


def query_page():
    page = scope_page()
    page.button(key="open_query").click().run()
    assert not page.exception
    return page


def decks(page):
    return [json.loads(d.proto.json) for d in page.get("deck_gl_json_chart")]


def layer(spec, layer_id):
    (found,) = [item for item in spec["layers"] if item["id"] == layer_id]
    return found


def htmls(page):
    return [h.proto.body for h in page.get("html")]


# ------------------------------------------------------------ scope: helpers


def test_map_selection_reads_only_selected_sites():
    selection = {
        "indices": {"selected-sites": [0, 2], "unselected-sites": [1]},
        "objects": {
            "selected-sites": [{"site_id": "N-01"}, {"site_id": "E-02"}],
            "unselected-sites": [{"site_id": "S-09"}],
        },
    }
    assert scope_view.map_selected_sites(selection) == ["N-01", "E-02"]
    assert scope_view.map_selected_sites({"indices": {}, "objects": {}}) == []
    assert scope_view.map_selected_sites({}) == []
    assert scope_view.map_selected_sites(None) == []


def test_table_selection_maps_rows_to_site_ids_and_skips_stale_rows():
    table = pd.DataFrame({"site_id": ["a", "b", "c"]})
    assert scope_view.table_selected_sites(table, [2, 0]) == ["c", "a"]
    assert scope_view.table_selected_sites(table, [5, 1, 1]) == ["b"]
    assert scope_view.table_selected_sites(table, []) == []


def test_focus_is_pruned_to_the_map_and_names_its_systems():
    sites = emitter_db.sites(DEFAULT)
    first, second = sites.site_id.iloc[0], sites.site_id.iloc[1]
    assert scope_view.visible_focus([first, "gone", second], sites) == [first, second]
    systems = scope_view.focus_systems(sites, [first])
    assert systems == [sites.system_id.iloc[0]]
    assert scope_view.focus_systems(sites, []) == []


def test_sites_table_has_nominal_and_effective_ranges():
    sites = emitter_db.sites(DEFAULT)
    nominal = scope_view.sites_table(sites, None, [])
    assert len(nominal) == len(sites)
    assert list(nominal.columns) == ["site_id", *scope_view.SITE_COLUMNS]
    assert (nominal.effective_km == nominal.nominal_km).all()
    high = scope_view.sites_table(sites, 20_000, [sites.site_id.iloc[0]])
    assert high.focus.sum() == 1
    above = sites.max_altitude_m.to_numpy() < 20_000
    assert (high.effective_km[above] == 0).all()
    assert (high.effective_km <= high.nominal_km).all()


def test_ring_counts_drop_with_altitude():
    sites = emitter_db.sites(DEFAULT)
    rings, nominal = scope_view.ring_counts(sites, None)
    assert rings == nominal == int((sites.threat_range_km > 0).sum())
    low, _ = scope_view.ring_counts(sites, 100)
    high, _ = scope_view.ring_counts(sites, 20_000)
    assert high < nominal and low <= nominal
    assert high == int(
        ((sites.threat_range_km > 0) & (sites.max_altitude_m >= 20_000)).sum()
    )
    assert scope_view.ring_counts(sites.iloc[0:0], 300) == (0, 0)


# ------------------------------------------------------------- scope: views


def test_altitude_changes_ring_radii_and_rings_vanish_above_ceilings():
    page = scope_page()
    assert page.select_slider(key="target_altitude").value is None
    nominal = {r["site_id"]: r for r in layer(decks(page)[0], "threat-rings")["data"]}
    assert all(r["effective_km"] == r["threat_range_km"] for r in nominal.values())

    page.select_slider(key="target_altitude").set_value(30).run()
    assert not page.exception
    low = {r["site_id"]: r for r in layer(decks(page)[0], "threat-rings")["data"]}
    assert low.keys() == nominal.keys()
    assert any(low[s]["radius_m"] < nominal[s]["radius_m"] for s in low)
    assert all(r["radius_m"] == r["effective_km"] * 1000 for r in low.values())

    page.select_slider(key="target_altitude").set_value(20_000).run()
    high = layer(decks(page)[0], "threat-rings")["data"]
    ceilings = emitter_db.sites(DEFAULT).set_index("site_id").max_altitude_m
    assert len(high) < len(nominal)
    assert all(ceilings[r["site_id"]] >= 20_000 for r in high)
    rings = [m for m in page.metric if m.label == "Rings at this altitude"]
    assert rings and int(rings[0].value) == len(high)


def test_focus_sites_highlight_the_map_and_filter_the_emitters():
    page = scope_page()
    assert page.button(key="clear_focus_sites").disabled
    sites = emitter_db.sites(DEFAULT)
    site = sites.iloc[0]
    page.session_state["focus_sites"] = [site.site_id, "not-on-the-map"]
    page.run()
    assert not page.exception
    assert page.session_state["focus_sites"] == [site.site_id]
    halo = layer(decks(page)[0], "highlight-halo")["data"]
    assert [h["site_id"] for h in halo] == [site.site_id]
    emitters = emitter_db.emitters(DEFAULT)
    expected = emitters[emitters.system_id == site.system_id]
    assert len(page.dataframe[0].value) == len(expected) < len(emitters)
    sites_table = page.dataframe[1].value
    assert sites_table.focus.sum() == 1
    assert not page.button(key="clear_focus_sites").disabled
    page.button(key="clear_focus_sites").click().run()
    assert page.session_state["focus_sites"] == []
    assert len(page.dataframe[0].value) == len(emitters)


def test_deselecting_the_active_region_keeps_the_last_region():
    page = scope_page()
    page.segmented_control(key="scope_region").set_value("romania").run()
    page.segmented_control(key="scope_region").set_value(None).run()
    assert not page.exception
    assert page.segmented_control(key="scope_region").value == "romania"
    assert page.button_group(key="scope_eobs_romania").value
    page.segmented_control(key="scope_region").set_value("germany").run()
    page.segmented_control(key="scope_region").set_value(None).run()
    assert not page.exception
    assert page.segmented_control(key="scope_region").value == "germany"


def test_region_id_falls_back_to_the_last_valid_region(monkeypatch):
    session = {}
    monkeypatch.setattr(state.st, "session_state", session)
    assert state.region_id() == state.DEFAULT_REGION
    session["scope_region"] = "baltics"
    assert state.region_id() == "baltics"
    session["scope_region"] = None
    assert state.region_id() == "baltics"
    session["scope_region"] = "atlantis"
    assert state.region_id() == "baltics"
    state.restore_region()
    assert session["scope_region"] == "atlantis"  # only None is restored
    session["scope_region"] = None
    state.restore_region()
    assert session["scope_region"] == "baltics"


def test_decks_stay_offline():
    for page in (scope_page(), query_page()):
        for deck in page.get("deck_gl_json_chart"):
            assert json.loads(deck.proto.json)["mapStyle"] == "__MAP_STYLE__"
            assert "http" not in deck.proto.json


# ------------------------------------------------------------ query: helpers


def test_chart_pick_reads_pair_and_mode_events():
    pair = {"pair_pick": [{"left_mode_id": "m2", "right_mode_id": "m1"}]}
    assert query_view.chart_pick(pair) == (("m1", "m2"), None)
    assert query_view.chart_pick({"mode_pick": [{"mode_id": "m4"}]}) == (None, "m4")
    assert query_view.chart_pick({}) == (None, None)
    assert query_view.chart_pick({"pair_pick": [], "mode_pick": []}) == (None, None)


def test_focus_pair_defaults_to_the_top_pair(chart_pairs):
    top = ("m2", "m4")  # score 0.8
    assert query_view.resolve_focus_pair(chart_pairs, None) == top
    assert query_view.resolve_focus_pair(chart_pairs, ("m2", "m1")) == ("m1", "m2")
    assert query_view.resolve_focus_pair(chart_pairs, ("m5", "m6")) == top
    assert query_view.resolve_focus_pair(chart_pairs.iloc[0:0], top) is None
    assert query_view.strongest_pair(chart_pairs, "m1") == ("m1", "m2")
    assert query_view.strongest_pair(chart_pairs, "m6") is None
    assert query_view.table_pick(chart_pairs, [2]) == ("m1", "m4")
    assert query_view.table_pick(chart_pairs, [9]) is None
    assert query_view.focus_highlight(("m1", "m2"), "m6") == ("m1", "m2", "m6")
    assert query_view.focus_highlight(None, None) == ()
    assert query_view.pair_row(chart_pairs, ("m4", "m2")).score == 0.8


def test_outside_bounds_counts_intercepts_beyond_the_box(chart_modes):
    intercepts = pd.DataFrame(
        {
            "mode_id": ["m1", "m1", "m1", "m2"],
            "rf_mhz": [8100, 8100, 9999, 8500],
            "pw_us": [1.0, 5.0, 1.0, 1.0],
            "pri_us": [200, 200, 200, 300],
        }
    )
    assert query_view.outside_bounds(chart_modes, intercepts) == {
        "m1": (2, 3),
        "m2": (0, 1),
    }


def test_reliability_and_dates_read_well():
    assert query_view.reliability_text("B2") == "B2 · usually reliable, probably true"
    assert query_view.reliability_text(None) == "unrated"
    assert query_view.date_text("2025-06-11", "2026-06-11").startswith("11 Jun 2025")
    assert "365 days" in query_view.date_text("2025-06-11", "2026-06-11")
    assert query_view.date_text(None) == "unknown"


# ------------------------------------------------------------- query: views


def test_query_shows_health_card_before_overlap():
    page = query_page()
    labels = [m.label for m in page.metric]
    for label in (
        "Duplicate records",
        "Thin modes",
        "Estimated outliers",
        "Stale records",
        "Low reliability",
    ):
        assert label in labels
    bodies = htmls(page)
    order = [
        next(i for i, b in enumerate(bodies) if f"<h2>{title}</h2>" in b)
        for title in ("Query result", "Data health", "Spectral overlap")
    ]
    assert order == sorted(order)
    assert any('class="health-issues"' in b for b in bodies)


def test_modes_table_has_provenance_columns():
    page = query_page()
    modes = page.dataframe[0].value
    assert {"last_observed", "source_reliability"} <= set(modes.columns)
    assert pd.api.types.is_datetime64_any_dtype(modes.last_observed)


def test_default_drilldown_shows_the_top_pair():
    page = query_page()
    rows = page.session_state["query_rows"]
    pairs = pipeline.overlap_pairs(rows)
    top = pairs.sort_values("score", ascending=False, kind="stable").iloc[0]
    expected = query_view.pair_key(top.left_mode_id, top.right_mode_id)
    assert page.session_state["focus_pair"] == expected
    # spectrum, overlap matrix and drill-down; the drill-down mini-map
    assert len(page.get("vega_lite_chart")) == 3
    (mini,) = decks(page)
    assert layer(mini, "mini-highlight")["data"]
    assert any("<h2>Pair drill-down</h2>" in b for b in htmls(page))
    assert any("drill-details" in b and "Outside bounds" in b for b in htmls(page))
    pair_table = page.dataframe[-1].value
    assert pair_table.Focus.iloc[0]


def test_focus_pair_from_state_drives_highlight_and_drilldown():
    page = query_page()
    pairs = pipeline.overlap_pairs(page.session_state["query_rows"])
    if len(pairs) < 2:
        pytest.skip("needs two ambiguous pairs")
    other = pairs.iloc[1]
    page.session_state["focus_pair"] = (other.left_mode_id, other.right_mode_id)
    page.run()
    assert not page.exception
    assert any(
        "<h2>Pair drill-down</h2>" in b and other.left_mode_id in b for b in htmls(page)
    )
    focus = page.dataframe[-1].value.Focus
    assert focus.iloc[1] and focus.sum() == 1


def test_drilldown_uses_the_main_chart_palette():
    """Regression: the drill-down drew SA-21 in white (SA-6's colour)."""
    page = query_page()
    rows = page.session_state["query_rows"]
    palette = spectrum_chart.system_palette(rows.designator.unique())
    specs = [json.loads(c.proto.spec) for c in page.get("vega_lite_chart")]
    drill = next(s for s in specs if "vconcat" in s)
    top = drill["vconcat"][0]["layer"][0]["encoding"]["color"]["scale"]
    pair = page.session_state["focus_pair"]
    by_id = rows.drop_duplicates("mode_id").set_index("mode_id").designator
    assert top["range"] == [palette[by_id[m]] for m in _ordered(drill, pair)]


def _ordered(drill, pair):
    domain = drill["vconcat"][0]["layer"][0]["encoding"]["color"]["scale"]["domain"]
    return [next(m for m in pair if f"({m})" in name) for name in domain]


@pytest.mark.parametrize(
    "subset", [("SA-21", "SA-11"), ("SA-21", "EW-S"), ("EW-V", "SA-6"), ("SA-20",)]
)
def test_palette_of_a_pair_matches_the_full_palette(subset):
    full = spectrum_chart.system_palette(emitter_db.sites().designator.unique())
    part = spectrum_chart.system_palette(subset)
    assert {d: part[d] for d in subset} == {d: full[d] for d in subset}
    assert full["SA-21"] == spectrum_chart.system_palette(["S-400"])["S-400"]
    assert full["SA-21"] != full["SA-6"]


def test_drilldown_honours_an_explicit_palette(chart_modes, chart_pairs):
    palette = {"SA-6": "#123456", "SA-11": "#abcdef"}
    chart = spectrum_chart.intercept_drilldown(
        chart_modes, None, chart_pairs.iloc[0], palette=palette
    ).to_dict()
    scale = chart["vconcat"][0]["layer"][0]["encoding"]["color"]["scale"]
    assert scale["range"] == ["#123456", "#abcdef"]
