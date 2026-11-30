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
