import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from radar_rebels import app, emitter_db, pipeline, prepare_view

DEFAULT = ["EOB-N", "EOB-E"]


@pytest.fixture(autouse=True)
def no_spectra_delay(monkeypatch):
    monkeypatch.setattr(prepare_view, "SPECTRA_DELAY_S", 0)


def workspace():
    page = AppTest.from_file(app.__file__, default_timeout=60).run()
    assert not page.exception
    return page


def at_prepare(page=None):
    page = page or workspace()
    page.button(key="open_query").click().run()
    page.button(key="prepare_result").click().run()
    assert not page.exception
    return page


def metric(page, label):
    (found,) = [m for m in page.metric if m.label == label]
    return found


def test_default_scope_shows_map_and_pills():
    page = workspace()
    assert page.sidebar.button(key="nav_jobs").disabled
    assert not page.sidebar.button(key="nav_replay").disabled
    assert len(page.get("deck_gl_json_chart")) == 1
    assert page.button_group(key="scope_eobs_germany").value == DEFAULT
    # the explore screen may add metrics (altitude rings); these four stay
    assert {"Sites", "Systems", "Emitters", "Shared sites"} <= {
        m.label for m in page.metric
    }
    expected = emitter_db.emitters(DEFAULT)
    assert len(page.dataframe[0].value) == len(expected)
    assert not page.button(key="open_query").disabled
    assert any("SYNTHETIC / UNCLASSIFIED" in h.proto.body for h in page.get("html"))


def test_empty_selection_disables_query():
    page = workspace()
    page.button_group(key="scope_eobs_germany").set_value([]).run()
    assert page.button(key="open_query").disabled
    assert page.info and not page.exception


def test_query_lists_modes_of_the_selected_eobs():
    page = workspace()
    page.button(key="open_query").click().run()
    modes = emitter_db.query_modes(DEFAULT)
    assert len(page.dataframe[0].value) == len(modes)
    assert page.get("vega_lite_chart")
    assert metric(page, "Modes").value == str(len(modes))
    assert metric(page, "Ambiguous pairs").value == str(
        pipeline.metrics(modes)["ambiguous_pairs"]
    )
    for label in ("Duplicate records", "Stale records", "Low reliability"):
        assert metric(page, label)
    table = page.dataframe[0].value
    assert pd.api.types.is_datetime64_any_dtype(table.last_observed)
    assert "source_reliability" in table
    assert not page.sidebar.button(key="nav_jobs").disabled
    page.segmented_control(key="axes_query").set_value("PRI × PW").run()
    assert not page.exception


def test_scope_change_invalidates_query_and_preparation():
    page = at_prepare()
    page.button(key="run_jobs").click().run()
    assert "result" in page.session_state or "review" in page.session_state
    page.button(key="nav_scope").click().run()
    page.button_group(key="scope_eobs_germany").set_value(["EOB-S"]).run()
    assert "result" not in page.session_state and "review" not in page.session_state
    assert "query_rows" not in page.session_state
    page.button(key="nav_query").click().run()
    modes = emitter_db.query_modes(["EOB-S"])
    assert len(page.dataframe[0].value) == len(modes)


def sql(page, text, mode):
    page.text_area(key="sql").set_value(text)
    page.radio(key="sql_mode").set_value(mode)
    page.button(key="FormSubmitter:sql_form-Run SQL").click().run()
    assert not page.exception


def test_custom_sql_replace_add_restore_and_errors():
    page = workspace()
    page.button(key="open_query").click().run()
    full = emitter_db.query_modes(DEFAULT)
    sql(
        page,
        "SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz > 8000",
        "Replace list",
    )
    first = emitter_db.emitters(DEFAULT)
    assert page.session_state["query_origin"] == "Custom SQL"
    replaced = page.dataframe[0].value
    assert 0 < len(replaced) < len(full)
    found = set(page.session_state["query_rows"].emitter_id)
    other = min(set(first.emitter_id) - found)
    sql(
        page,
        f"SELECT emitter_id FROM emitters WHERE emitter_id = '{other}'",
        "Add to list",
    )
    assert other in set(page.session_state["query_rows"].emitter_id)
    assert found < set(page.session_state["query_rows"].emitter_id)
    rows = page.session_state["query_rows"].copy()
    sql(page, "invalid SQL", "Replace list")
    assert page.error
    assert page.session_state["query_rows"].equals(rows)
    sql(page, "SELECT emitter_id FROM systems", "Replace list")
    assert page.error
    sql(page, "SELECT emitter_id FROM emitters WHERE 0", "Replace list")
    assert page.session_state["query_rows"].empty
    assert page.sidebar.button(key="nav_jobs").disabled
    page.button(key="restore_query").click().run()
    assert len(page.dataframe[0].value) == len(full)
    assert page.session_state["query_origin"] == "EOB selection"
    assert not page.exception


REGION_EOBS = {
    "germany": ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"],
    "kaliningrad": ["EOB-KG1", "EOB-KG2"],
    "romania": ["EOB-RO1", "EOB-RO2"],
    "baltics": ["EOB-BA1", "EOB-BA2"],
}


def deck_json(page):
    return json.loads(page.get("deck_gl_json_chart")[0].proto.json)


def test_every_region_renders_an_offline_map():
    page = workspace()
    for region, eob_ids in REGION_EOBS.items():
        page.segmented_control(key="scope_region").set_value(region).run()
        assert not page.exception, region
        deck = deck_json(page)
        assert deck["mapStyle"] == "__MAP_STYLE__", region
        assert "http" not in json.dumps(deck), region
        pills = page.button_group(key=f"scope_eobs_{region}")
        assert [o.split(" · ")[0] for o in pills.options] == eob_ids
        expected = DEFAULT if region == "germany" else eob_ids
        assert pills.value == expected, region
        assert len(page.dataframe[0].value) == len(emitter_db.emitters(expected))


def test_romania_query_and_region_switch_clears_it():
    page = workspace()
    page.segmented_control(key="scope_region").set_value("romania").run()
    page.button(key="open_query").click().run()
    modes = emitter_db.query_modes(["EOB-RO1", "EOB-RO2"])
    assert len(page.dataframe[0].value) == len(modes)
    page.button(key="nav_scope").click().run()
    page.segmented_control(key="scope_region").set_value("baltics").run()
    assert "query_rows" not in page.session_state
    page.segmented_control(key="scope_region").set_value("romania").run()
    assert page.button_group(key="scope_eobs_romania").value == REGION_EOBS["romania"]
