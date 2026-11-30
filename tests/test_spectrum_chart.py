import json

import pandas as pd
import pytest

from radar_rebels.spectrum_chart import (
    ALERT_RED,
    AXES,
    axis_domains,
    overlap_matrix,
    pair_table,
    spectrum_chart,
    system_palette,
)


def _marks(node, out=None):
    out = [] if out is None else out
    if isinstance(node, dict):
        mark = node.get("mark")
        if mark is not None:
            out.append(mark["type"] if isinstance(mark, dict) else mark)
        for v in node.values():
            _marks(v, out)
    elif isinstance(node, list):
        for v in node:
            _marks(v, out)
    return out


def test_spec_structure(chart_modes, chart_pairs):
    spec = spectrum_chart(chart_modes, chart_pairs).to_dict()
    assert _marks(spec).count("rect") == 2
    sizes = sorted(len(v) for v in spec["datasets"].values())
    assert sizes == [len(chart_pairs), len(chart_modes)]


def test_log_scales(chart_modes, chart_pairs):
    for axis in ("pw", "pri"):
        assert AXES[axis]["scale"] == "log"
    assert AXES["rf"]["scale"] == "linear"
    spec = spectrum_chart(chart_modes, chart_pairs, x="rf", y="pri").to_dict()
    assert '"type": "log"' in json.dumps(spec)
    spec = spectrum_chart(chart_modes, chart_pairs, x="rf", y="pw").to_dict()
    assert '"type": "log"' in json.dumps(spec)


def test_axis_domains_cover_all_frames(chart_modes):
    other = chart_modes.assign(rf_max_mhz=12000, pw_min_us=0.05)
    d = axis_domains(chart_modes, other)
    assert d["x"][0] < 3000 and d["x"][1] > 12000
    assert d["y"][0] < 0.05 and d["y"][1] > 9.0
    assert axis_domains(pd.DataFrame())["y"][0] > 0


def test_palette_stable_distinct_not_red():
    names = [
        "SA-6",
        "SA-8",
        "SA-11",
        "SA-13",
        "SA-15",
        "SA-17",
        "SA-22",
        "S-300PMU2",
        "S-400",
        "EW-1",
        "EW-2",
        "X",
    ]
    pal = system_palette(names)
    assert len(set(pal.values())) == len(names)
    assert ALERT_RED not in pal.values()
    assert system_palette(reversed(names)) == pal
    assert system_palette(["SA-6"])["SA-6"] == pal["SA-6"]


def test_empty_frame_and_no_pairs(chart_modes):
    assert spectrum_chart(pd.DataFrame()).to_dict()
    assert spectrum_chart(chart_modes.iloc[0:0], None).to_dict()
    assert spectrum_chart(chart_modes, None).to_dict()


def test_tuple_columns_serialise(chart_modes, chart_pairs):
    spec = spectrum_chart(chart_modes, chart_pairs).to_dict()
    text = json.dumps(spec)
    assert "EOB-N, EOB-E" in text
    assert "m1, m4" in text


def test_no_external_urls(chart_modes, chart_pairs):
    spec = spectrum_chart(chart_modes, chart_pairs).to_dict()
    spec.pop("$schema")
    assert "http" not in json.dumps(spec)
    m = overlap_matrix(chart_pairs).to_dict()
    m.pop("$schema")
    assert "http" not in json.dumps(m)


def test_overlap_matrix_symmetric_and_empty(chart_pairs):
    spec = overlap_matrix(chart_pairs).to_dict()
    (rows,) = spec["datasets"].values()
    lookup = {(r["a"], r["b"]): r["count"] for r in rows}
    assert lookup
    for (a, b), n in lookup.items():
        assert lookup[(b, a)] == n
    assert lookup[("SA-6", "SA-11")] == 1
    assert overlap_matrix(None).to_dict()
    assert overlap_matrix(chart_pairs.iloc[0:0]).to_dict()


def test_pair_table(chart_pairs):
    t = pair_table(chart_pairs)
    assert next(iter(t["Pair"])) == "SA-6 × SA-11"
    assert t["Score %"].iloc[0] == pytest.approx(25.0)
    assert pair_table(None).empty


def test_streamlit_smoke(chart_modes, chart_pairs):
    from streamlit.testing.v1 import AppTest

    def app(chart_modes, chart_pairs):
        import streamlit as st

        from radar_rebels.spectrum_chart import spectrum_chart

        st.altair_chart(spectrum_chart(chart_modes, chart_pairs), width="stretch")

    at = AppTest.from_function(app, args=(chart_modes, chart_pairs)).run()
    assert not at.exception


# ---------------------------------------------------------------- selections


def _params(spec):
    return {p["name"]: p for p in spec.get("params", [])}


def _layer_with(spec, field):
    for layer in spec["layer"]:
        data = spec["datasets"][layer["data"]["name"]]
        if data and field in data[0]:
            return layer, data
    raise AssertionError(field)


def test_selection_params_present(chart_modes, chart_pairs):
    from radar_rebels.spectrum_chart import MODE_SELECTION, PAIR_SELECTION

    assert (PAIR_SELECTION, MODE_SELECTION) == ("pair_pick", "mode_pick")
    spec = spectrum_chart(chart_modes, chart_pairs).to_dict()
    params = _params(spec)
    assert params[PAIR_SELECTION]["select"]["type"] == "point"
    assert params[PAIR_SELECTION]["select"]["fields"] == [
        "left_mode_id",
        "right_mode_id",
    ]
    assert params[MODE_SELECTION]["select"]["fields"] == ["mode_id"]
    # the zoom/pan interval and the legend selection are still there
    kinds = {(p["select"]["type"], p.get("bind")) for p in params.values()}
    assert ("interval", "scales") in kinds and ("point", "legend") in kinds
    # each click selection lives on its own layer, whose data carries the fields
    pair_layer, pair_rows = _layer_with(spec, "left_mode_id")
    assert params[PAIR_SELECTION]["views"] == [pair_layer["name"]]
    assert {(r["left_mode_id"], r["right_mode_id"]) for r in pair_rows} == {
        ("m1", "m2"),
        ("m2", "m4"),
        ("m1", "m4"),
    }
    mode_layer, _ = _layer_with(spec, "fill_op")
    assert params[MODE_SELECTION]["views"] == [mode_layer["name"]]
    # empty pairs still yield a valid spec with both selections
    assert {PAIR_SELECTION, MODE_SELECTION} <= set(
        _params(spectrum_chart(chart_modes, None).to_dict())
    )


def test_highlight_dims_others(chart_modes, chart_pairs):
    spec = spectrum_chart(chart_modes, chart_pairs, highlight_mode_ids=["m2"]).to_dict()
    _, rows = _layer_with(spec, "fill_op")
    by_id = {r["mode_id"]: r for r in rows}
    assert by_id["m2"]["fill_op"] > 0.3 and by_id["m2"]["stroke_op"] == 1.0
    assert by_id["m2"]["stroke_width"] > 3
    for other in ("m1", "m3", "m4", "m5", "m6"):
        assert by_id[other]["fill_op"] < 0.05
        assert by_id[other]["stroke_op"] < 0.3
        assert by_id[other]["stroke_width"] < by_id["m2"]["stroke_width"]
    _, pairs = _layer_with(spec, "box_op")
    ops = {(p["left_mode_id"], p["right_mode_id"]): p["box_op"] for p in pairs}
    assert ops[("m1", "m4")] < ops[("m1", "m2")] == ops[("m2", "m4")]
    # without highlight every mode has the same, normal strength
    plain = spectrum_chart(chart_modes, chart_pairs).to_dict()
    _, rows = _layer_with(plain, "fill_op")
    assert {r["fill_op"] for r in rows} == {0.16}


def test_streamlit_on_select(chart_modes, chart_pairs):
    from streamlit.testing.v1 import AppTest

    def app(chart_modes, chart_pairs):
        import streamlit as st

        from radar_rebels.spectrum_chart import (
            MODE_SELECTION,
            PAIR_SELECTION,
            spectrum_chart,
        )

        event = st.altair_chart(
            spectrum_chart(chart_modes, chart_pairs, highlight_mode_ids=["m1"]),
            on_select="rerun",
            selection_mode=[PAIR_SELECTION, MODE_SELECTION],
            key="chart",
        )
        st.text(",".join(sorted(event.selection)))
        st.text(str(event.selection[PAIR_SELECTION]))

    at = AppTest.from_function(app, args=(chart_modes, chart_pairs)).run()
    assert not at.exception
    assert at.text[0].value == "mode_pick,pair_pick"
    assert at.text[1].value == "{}"  # nothing picked yet


# ---------------------------------------------------------------- drill-down


def _all_layers(node, out=None):
    out = [] if out is None else out
    if isinstance(node, dict):
        if "mark" in node and "data" in node:
            out.append(node)
        for v in node.values():
            _all_layers(v, out)
    elif isinstance(node, list):
        for v in node:
            _all_layers(v, out)
    return out


def _drill(chart_modes, chart_pairs, drill_intercepts, **kw):
    from radar_rebels.spectrum_chart import intercept_drilldown

    spec = intercept_drilldown(
        chart_modes, drill_intercepts, chart_pairs.iloc[0], **kw
    ).to_dict()
    layers = _all_layers(spec)
    return spec, [(layer, spec["datasets"][layer["data"]["name"]]) for layer in layers]


def test_drilldown_structure(chart_modes, chart_pairs, drill_intercepts):
    spec, layers = _drill(chart_modes, chart_pairs, drill_intercepts)
    assert "vconcat" in spec and len(spec["vconcat"]) == 2
    top, bottom = spec["vconcat"]
    assert [_mark(layer) for layer in top["layer"]] == ["rect", "rect", "circle"]
    assert len(bottom["hconcat"]) == 3  # RF, PW, PRI histograms
    for hist in bottom["hconcat"]:
        assert [_mark(layer) for layer in hist["layer"]] == ["rect", "rule", "rule"]
    titles = [h["title"] for h in bottom["hconcat"]]
    assert titles == ["RF", "Pulse width", "PRI"]
    # mode boxes and the red intersection box
    boxes = next(
        rows
        for layer, rows in layers
        if rows and "series" in rows[0] and "x0" in rows[0]
    )
    assert len(boxes) == 2
    inter = next(rows for layer, rows in layers if rows and "score_pct" in rows[0])
    assert inter == [
        {"x0": 8200.0, "x1": 8400.0, "y0": 0.8, "y1": 1.2, "score_pct": 25.0}
    ]
    # bounds as rules in each histogram (2 modes x min/max)
    rule_rows = [rows for layer, rows in layers if rows and "kind" in rows[0]]
    assert len(rule_rows) == 3 and all(len(r) == 4 for r in rule_rows)
    text = json.dumps(spec)
    assert "SA-6" in text and "SA-11" in text and ALERT_RED in text
    spec.pop("$schema")
    assert "http" not in json.dumps(spec)


def _mark(layer):
    mark = layer["mark"]
    return mark["type"] if isinstance(mark, dict) else mark


def test_drilldown_caps_points_and_keeps_outliers(
    chart_modes, chart_pairs, drill_intercepts
):
    from radar_rebels.spectrum_chart import INSIDE, MAX_DRILL_POINTS, OUTSIDE

    _, layers = _drill(chart_modes, chart_pairs, drill_intercepts)
    points = next(rows for layer, rows in layers if rows and "status" in rows[0])
    per_mode = pd.Series([r["mode_id"] for r in points]).value_counts()
    assert MAX_DRILL_POINTS == 400
    assert per_mode.to_dict() == {"m1": 400, "m2": 400}
    outside = [r for r in points if r["status"] == OUTSIDE]
    # all three injected outliers per mode survive the cap
    assert len(outside) == 6
    assert all(
        r["rf_mhz"] > 8400
        or r["rf_mhz"] < 8000
        or r["pw_us"] > 1.2
        or r["pri_us"] > 300
        for r in outside
        if r["mode_id"] == "m1"
    )
    assert {r["status"] for r in points} == {INSIDE, OUTSIDE}
    # deterministic
    _, again = _drill(chart_modes, chart_pairs, drill_intercepts)
    assert points == next(rows for layer, rows in again if rows and "status" in rows[0])
    # a lower cap is honoured
    _, small = _drill(chart_modes, chart_pairs, drill_intercepts, max_points=50)
    points = next(rows for layer, rows in small if rows and "status" in rows[0])
    assert len(points) == 100


def test_drilldown_inside_outside_encoding(chart_modes, chart_pairs, drill_intercepts):
    from radar_rebels.spectrum_chart import INSIDE, OUTSIDE

    spec, _ = _drill(chart_modes, chart_pairs, drill_intercepts)
    point_layer = spec["vconcat"][0]["layer"][2]
    enc = point_layer["encoding"]
    assert enc["fillOpacity"]["field"] == "status"
    scale = enc["fillOpacity"]["scale"]
    assert scale["domain"] == [INSIDE, OUTSIDE]
    inside_op, outside_op = scale["range"]
    assert inside_op > 0.5 and outside_op == 0  # filled vs hollow
    assert enc["stroke"]["field"] == "series"  # hollow points keep their colour
    # system colours on the points
    colour = enc["color"]["scale"]
    assert colour["range"] == [
        system_palette(["SA-6", "SA-11"])["SA-6"],
        system_palette(["SA-6", "SA-11"])["SA-11"],
    ]


def test_drilldown_histograms_count_all_intercepts(
    chart_modes, chart_pairs, drill_intercepts
):
    _, layers = _drill(chart_modes, chart_pairs, drill_intercepts)
    hists = [rows for layer, rows in layers if rows and "count" in rows[0]]
    assert len(hists) == 3
    for rows in hists:
        assert sum(r["count"] for r in rows) == len(drill_intercepts)


def test_drilldown_degrades(chart_modes, chart_pairs):
    from radar_rebels.spectrum_chart import intercept_drilldown

    pair = chart_pairs.iloc[1].to_dict()
    assert intercept_drilldown(chart_modes, None, pair).to_dict()
    assert intercept_drilldown(chart_modes, pd.DataFrame(), pair, x="rf", y="pri")
    # a mode missing from the modes frame (e.g. merged away) still renders
    assert intercept_drilldown(chart_modes.iloc[0:0], None, pair).to_dict()
