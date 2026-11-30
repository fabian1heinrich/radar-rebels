import hashlib
import json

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
    assert [b.label for b in page.sidebar.button] == [
        "EOB scope",
        "Emitter query",
        "Prepare & export",
        "Replay & verify",
    ]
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


def test_full_workflow_exports_csv_and_matching_manifest(monkeypatch):
    exports = []
    serialize = pipeline.csv_bytes

    def capture(frame):
        exports.append(serialize(frame))
        return exports[-1]

    monkeypatch.setattr(pipeline, "csv_bytes", capture)
    page = at_prepare()
    assert not page.get("download_button")
    page.button(key="run_jobs").click().run()
    assert page.session_state["review"]["recs"] is not None
    assert not page.get("download_button")
    page.button(key="apply_decisions").click().run()
    assert not page.exception
    result = page.session_state["result"]
    pairs = metric(page, "Ambiguous pairs")
    assert int(pairs.value) == result.metrics_after["ambiguous_pairs"]
    assert (
        result.metrics_after["ambiguous_pairs"]
        < result.metrics_before["ambiguous_pairs"]
    )
    assert pairs.delta.startswith("-")
    assert len(page.get("vega_lite_chart")) == 2
    labels = [b.proto.label for b in page.get("download_button")]
    assert labels == [
        "Download prepared CSV",
        "Download manifest (JSON)",
        "Download run config (TOML)",
        "Download run report (HTML)",
        "Download mock MDF binary (placeholder)",
    ]
    manifest = pipeline.build_manifest(
        dataset=emitter_db.dataset_info(),
        scope={"eob_ids": DEFAULT, "query_origin": "EOB selection"},
        result=result,
        prepared_csv=exports[-1],
        app_version="x",
    )
    sha = hashlib.sha256(exports[-1]).hexdigest()
    assert manifest["outputs"]["prepared_csv"]["sha256"] == sha
    assert any(sha[:12] in c.value for c in page.caption)


def test_manifest_download_matches_csv_hash(monkeypatch):
    seen = {}
    original = pipeline.manifest_bytes

    def capture(manifest):
        seen["manifest"] = manifest
        return original(manifest)

    monkeypatch.setattr(pipeline, "manifest_bytes", capture)
    page = at_prepare()
    page.button(key="run_jobs").click().run()
    page.button(key="apply_decisions").click().run()
    page.text_input(key="operator").set_value("Capt. Test").run()
    manifest = json.loads(original(seen["manifest"]))
    csv = pipeline.csv_bytes(page.session_state["result"].prepared)
    assert (
        manifest["outputs"]["prepared_csv"]["sha256"] == hashlib.sha256(csv).hexdigest()
    )
    assert manifest["operator"] == "Capt. Test"
    assert manifest["scope"] == {
        "region_id": "germany",
        "eob_ids": DEFAULT,
        "query_origin": "EOB selection",
        "custom_sql": None,
    }
    assert manifest["dataset"] == emitter_db.dataset_info()
    page.checkbox(key="compress_export").check().run()
    assert page.get("download_button")[0].proto.label == "Download compressed CSV"
    for aircraft in prepare_view.AIRCRAFT:
        page.selectbox(key="export_aircraft").set_value(aircraft).run()
        assert not page.exception


def test_changing_a_job_clears_the_result():
    page = at_prepare()
    page.checkbox(key="job_spectra").uncheck().run()
    page.button(key="run_jobs").click().run()
    assert "result" in page.session_state and page.get("download_button")
    page.checkbox(key="job_tighten").uncheck().run()
    assert "result" not in page.session_state and not page.get("download_button")
    page.button(key="run_jobs").click().run()
    assert "result" in page.session_state
    page.number_input(key="param_ambiguity_threshold").set_value(0.2).run()
    assert "result" not in page.session_state


def test_rejecting_every_recommendation_matches_the_run_without_spectra(monkeypatch):
    monkeypatch.setattr(prepare_view, "ACCEPT_CONFIDENCE", 2.0)
    page = at_prepare()
    page.button(key="run_jobs").click().run()
    page.button(key="apply_decisions").click().run()
    rejected = page.session_state["result"]
    assert rejected.accepted == ()
    page.checkbox(key="job_spectra").uncheck().run()
    page.button(key="run_jobs").click().run()
    plain = page.session_state["result"]
    assert rejected.prepared.drop(columns="analyst_flag", errors="ignore").equals(
        plain.prepared.drop(columns="analyst_flag", errors="ignore")
    )


def test_spectra_review_lists_recommendations():
    page = at_prepare()
    page.button(key="run_jobs").click().run()
    recs = page.session_state["review"]["recs"]
    assert len(recs) > 0 and page.get("data_editor") is not None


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


def test_custom_sql_scope_is_recorded_in_the_manifest(monkeypatch):
    seen = {}
    original = pipeline.manifest_bytes
    monkeypatch.setattr(
        pipeline, "manifest_bytes", lambda m: seen.update(m=m) or original(m)
    )
    page = workspace()
    page.button(key="open_query").click().run()
    text = "SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz > 8000"
    sql(page, text, "Replace list")
    page.button(key="prepare_result").click().run()
    page.button(key="run_jobs").click().run()
    page.button(key="apply_decisions").click().run()
    scope = seen["m"]["scope"]
    assert scope["query_origin"] == "Custom SQL" and scope["custom_sql"] == text


REGION_EOBS = {
    "germany": ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"],
    "kaliningrad": ["EOB-KG1", "EOB-KG2"],
    "romania": ["EOB-RO1", "EOB-RO2"],
    "baltics": ["EOB-BA1", "EOB-BA2"],
}


def deck_json(page):
    return json.loads(page.get("deck_gl_json_chart")[0].proto.json)


@pytest.mark.parametrize("region", REGION_EOBS)
def test_every_region_renders_an_offline_map(region):
    page = workspace()
    page.segmented_control(key="scope_region").set_value(region).run()
    assert not page.exception
    deck = deck_json(page)
    assert deck["mapStyle"] == "__MAP_STYLE__"
    assert "http" not in json.dumps(deck)
    pills = page.button_group(key=f"scope_eobs_{region}")
    assert pills.options == [
        f"{code} · {emitter_db.eobs(region_id=region).set_index('eob_id').label[code]}"
        for code in REGION_EOBS[region]
    ]
    expected = DEFAULT if region == "germany" else REGION_EOBS[region]
    assert pills.value == expected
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


def test_full_workflow_in_another_region(monkeypatch):
    seen = {}
    original = pipeline.manifest_bytes
    monkeypatch.setattr(
        pipeline, "manifest_bytes", lambda m: seen.update(m=m) or original(m)
    )
    page = workspace()
    page.segmented_control(key="scope_region").set_value("kaliningrad").run()
    page.button(key="open_query").click().run()
    page.button(key="prepare_result").click().run()
    page.button(key="run_jobs").click().run()
    page.button(key="apply_decisions").click().run()
    assert not page.exception
    assert len(page.get("download_button")) == 5
    scope = seen["m"]["scope"]
    assert scope["region_id"] == "kaliningrad"
    assert scope["eob_ids"] == REGION_EOBS["kaliningrad"]
