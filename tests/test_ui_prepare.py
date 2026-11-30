"""Prepare & export (generic jobs, overrides, config and report downloads) and Replay."""

import hashlib
import json
import tomllib
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from radar_rebels import app, emitter_db, pipeline, prepare_view, replay_view, state

ROOT = Path(__file__).resolve().parents[1]
MARKING = "SYNTHETIC / UNCLASSIFIED"


@pytest.fixture(autouse=True)
def no_spectra_delay(monkeypatch):
    monkeypatch.setattr(prepare_view, "SPECTRA_DELAY_S", 0)


@pytest.fixture
def downloads(monkeypatch):
    """The data of every download button by key, from the latest script run."""
    seen: dict[str, bytes | str] = {}
    original = DeltaGenerator.download_button

    def record(self, label, data, *args, **kwargs):
        seen[kwargs.get("key")] = data
        return original(self, label, data, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "download_button", record)
    monkeypatch.setattr(
        st, "download_button", lambda *a, **k: record(st._main, *a, **k)
    )
    return seen


def at_prepare():
    page = AppTest.from_file(app.__file__, default_timeout=60).run()
    page.button(key="open_query").click().run()
    page.button(key="prepare_result").click().run()
    assert not page.exception
    return page


def prepared(page, *, spectra=True):
    if not spectra:
        page.checkbox(key="job_spectra").uncheck().run()
    page.button(key="run_jobs").click().run()
    if spectra:
        page.button(key="apply_decisions").click().run()
    assert not page.exception
    return page.session_state["result"]


def html_bodies(page) -> str:
    return "\n".join(h.proto.body for h in page.get("html"))


# ------------------------------------------------------------- generic job list


def test_every_registered_job_has_a_checkbox_with_its_version():
    page = at_prepare()
    for key, job in pipeline.JOBS.items():
        box = page.checkbox(key=f"job_{key}")
        assert job.name in box.label and f"v{job.version}" in box.label
    assert "stale" in pipeline.JOBS
    assert page.checkbox(key="job_stale").value


def test_param_controls_are_rendered_from_the_param_kinds():
    page = at_prepare()
    finder = {
        "float": page.number_input,
        "int": page.number_input,
        "bool": page.toggle,
        "choice": page.selectbox,
        "range": page.slider,
    }
    for key, job in pipeline.JOBS.items():
        for param in job.params:
            control = finder[param.kind](key=f"param_{key}_{param.key}")
            assert control.label == param.label
            assert control.help == param.help
            value = control.value
            assert (tuple(value) if param.kind == "range" else value) == param.default


def test_param_values_flow_into_the_steps_and_the_manifest(downloads):
    page = at_prepare()
    page.number_input(key="param_outliers_k").set_value(2.0).run()
    page.slider(key="param_tighten_percentiles").set_value((10.0, 90.0)).run()
    page.number_input(key="param_stale_max_age_days").set_value(365).run()
    page.selectbox(key="param_stale_min_reliability").set_value("B2").run()
    page.number_input(key="param_dedupe_rf_gap_mhz").set_value(25.0).run()
    result = prepared(page, spectra=False)
    params = {s.job: s.params for s in result.log}
    assert params["outliers"] == {"k": 2.0}
    assert params["tighten"] == {"percentiles": (10.0, 90.0)}
    assert params["stale"] == {"max_age_days": 365, "min_reliability": "B2"}
    assert params["dedupe"] == {"rf_gap_mhz": 25.0}
    assert "spectra" not in params
    manifest = json.loads(downloads["download_manifest"])
    steps = {s["job"]: s["params"] for s in manifest["config"]["steps"]}
    assert steps["tighten"] == {"percentiles": [10.0, 90.0]}
    assert manifest["config"]["spectra_accept"] == "none"


def test_invalid_params_show_an_inline_error_and_block_the_run():
    page = at_prepare()
    page.slider(key="param_tighten_percentiles").set_value((50.0, 50.0)).run()
    assert any("low must be below high" in e.value for e in page.error)
    assert page.button(key="run_jobs").disabled
    page.slider(key="param_tighten_percentiles").set_value((5.0, 95.0)).run()
    assert not page.error and not page.button(key="run_jobs").disabled


def test_unchecked_jobs_disable_their_params_and_changes_clear_the_result():
    page = at_prepare()
    page.checkbox(key="job_outliers").uncheck().run()
    assert page.number_input(key="param_outliers_k").disabled
    prepared(page, spectra=False)
    page.selectbox(key="param_stale_min_reliability").set_value("A1").run()
    assert "result" not in page.session_state


def test_the_dataset_reference_date_is_passed_as_context(monkeypatch):
    seen = []
    preview, run = pipeline.preview_recommendations, pipeline.run

    def spy_preview(*args, **kwargs):
        seen.append(("preview", kwargs.get("context")))
        return preview(*args, **kwargs)

    def spy_run(*args, **kwargs):
        seen.append(("run", kwargs.get("context")))
        return run(*args, **kwargs)

    monkeypatch.setattr(pipeline, "preview_recommendations", spy_preview)
    monkeypatch.setattr(pipeline, "run", spy_run)
    result = prepared(at_prepare())
    as_of = emitter_db.dataset_info()["as_of"]
    assert [name for name, _ in seen] == ["preview", "run"]
    assert all(context == {"as_of": as_of} for _, context in seen)
    assert result.context["as_of"] == as_of


# ------------------------------------------------------------ analyst overrides


def editor_table(rows: int = 2) -> pd.DataFrame:
    modes = emitter_db.query_modes(["EOB-N"]).head(rows)
    table = modes[["mode_id", "designator", "mode", *pipeline.BOUND_FIELDS]].copy()
    table[prepare_view.REASON] = ""
    return table


def test_overrides_from_edits_collects_changed_cells():
    table = editor_table()
    edited = table.copy()
    assert prepare_view.overrides_from_edits(table, edited) == []
    edited.loc[0, "rf_max_mhz"] = table.loc[0, "rf_max_mhz"] - 10
    edited.loc[0, "pw_min_us"] = table.loc[0, "pw_min_us"] + 0.01
    edited.loc[0, prepare_view.REASON] = "  ELINT review  "
    edited.loc[1, prepare_view.REASON] = "a reason without a change is ignored"
    found = prepare_view.overrides_from_edits(table, edited)
    mode = table.loc[0, "mode_id"]
    assert found == [
        pipeline.Override(
            mode, "rf_max_mhz", float(edited.loc[0, "rf_max_mhz"]), "ELINT review"
        ),
        pipeline.Override(
            mode, "pw_min_us", float(edited.loc[0, "pw_min_us"]), "ELINT review"
        ),
    ]


def test_overrides_from_edits_requires_a_reason_and_a_number():
    table = editor_table()
    edited = table.copy()
    edited.loc[0, "rf_min_mhz"] = table.loc[0, "rf_min_mhz"] + 5
    edited.loc[1, "pri_max_us"] = float("nan")
    edited.loc[1, prepare_view.REASON] = "cleared"
    with pytest.raises(ValueError) as error:
        prepare_view.overrides_from_edits(table, edited)
    lines = str(error.value).splitlines()
    assert any(table.loc[0, "mode_id"] in line and "reason" in line for line in lines)
    assert any(table.loc[1, "mode_id"] in line and "number" in line for line in lines)


def test_applying_overrides_reruns_with_the_same_decisions(downloads):
    page = at_prepare()
    first = prepared(page)
    row = first.prepared.iloc[0]
    value = float(row.rf_max_mhz) - 1.0
    override = pipeline.Override(row.mode_id, "rf_max_mhz", value, "Analyst check")
    page.session_state["override_request"] = [override]
    page.run()
    assert not page.exception and "override_error" not in page.session_state
    result = page.session_state["result"]
    assert result.overrides == (override,)
    assert result.accepted == first.accepted
    assert [s.job for s in result.log[:-1]] == [s.job for s in first.log]
    assert result.log[-1].name == "Analyst overrides"
    changed = result.prepared.set_index("mode_id").loc[row.mode_id, "rf_max_mhz"]
    assert changed == value
    log = next(d.value for d in page.dataframe if "Step" in d.value.columns)
    assert "Analyst overrides" in set(log.Step)
    manifest = json.loads(downloads["download_manifest"])
    assert manifest["overrides"] == [override.to_dict()]
    assert manifest["config"]["overrides"] == [override.to_dict()]
    assert manifest["steps"][-1]["job"] == "overrides"
    rep = replay_view.replay_bytes(downloads["download_manifest"])
    assert rep.match, rep.differences
    page.button(key="clear_overrides").click().run()
    assert page.session_state["result"].overrides == ()
    assert page.session_state["result"].prepared.equals(first.prepared)


def test_an_invalid_override_is_reported_and_keeps_the_result():
    page = at_prepare()
    first = prepared(page, spectra=False)
    row = first.prepared.iloc[0]
    page.session_state["override_request"] = [
        pipeline.Override(row.mode_id, "rf_max_mhz", float(row.rf_min_mhz) - 1, "x")
    ]
    page.run()
    assert "override_error" in page.session_state
    assert any("not applied" in e.value for e in page.error)
    assert page.session_state["result"] is not None
    assert page.session_state["result"].overrides == ()


def test_apply_without_edits_asks_for_a_change():
    page = at_prepare()
    prepared(page, spectra=False)
    page.button(key="apply_overrides").click().run()
    assert any("at least one bound" in i.value for i in page.info)
    assert page.session_state["result"].overrides == ()


# -------------------------------------------------------------------- downloads


def test_config_and_report_downloads(downloads):
    page = at_prepare()
    result = prepared(page)
    page.text_input(key="operator").set_value("Lt. Config").run()
    manifest = json.loads(downloads["download_manifest"])
    assert manifest["schema"] == pipeline.MANIFEST_V2
    text = downloads["download_config"].decode()
    assert tomllib.loads(text)["scope"]["eobs"] == ["EOB-N", "EOB-E"]
    config = pipeline.RunConfig.from_toml(text)
    assert config.to_dict() == manifest["config"]
    assert config.operator == "Lt. Config"
    assert config.spectra_accept == list(result.accepted)
    assert config.as_of == emitter_db.dataset_info()["as_of"]
    assert any("cli run" in c.value for c in page.caption)
    csv = downloads["download_rows"]
    assert pipeline.csv_bytes(result.prepared) == csv
    assert (
        manifest["outputs"]["prepared_csv"]["sha256"] == hashlib.sha256(csv).hexdigest()
    )
    report = downloads["download_report"].decode()
    assert MARKING in report and manifest["run_id"] in report
    assert "http" not in report.lower()


def test_config_download_reruns_headless_to_the_same_csv(downloads, tmp_path):
    from radar_rebels import cli

    page = at_prepare()
    prepared(page)
    path = tmp_path / "config.toml"
    path.write_bytes(downloads["download_config"])
    assert cli.main(["run", str(path), "--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "prepared.csv").read_bytes() == downloads[
        "download_rows"
    ]


def test_custom_sql_scope_records_emitters_and_replays(downloads):
    page = AppTest.from_file(app.__file__, default_timeout=60).run()
    page.button(key="open_query").click().run()
    page.text_area(key="sql").set_value(
        "SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz > 8000"
    )
    page.button(key="FormSubmitter:sql_form-Run SQL").click().run()
    page.button(key="prepare_result").click().run()
    prepared(page)
    manifest = json.loads(downloads["download_manifest"])
    rows = page.session_state["query_rows"]
    assert manifest["config"]["scope"]["emitter_ids"] == list(
        dict.fromkeys(rows.emitter_id)
    )
    assert replay_view.replay_bytes(downloads["download_manifest"]).match


# ----------------------------------------------------------------------- replay


@pytest.fixture(scope="module")
def app_manifest() -> bytes:
    """A manifest produced by the app's own download path."""
    seen = {}
    original = DeltaGenerator.download_button

    def record(self, label, data, *args, **kwargs):
        seen[kwargs.get("key")] = data
        return original(self, label, data, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(prepare_view, "SPECTRA_DELAY_S", 0)
        mp.setattr(DeltaGenerator, "download_button", record)
        mp.setattr(st, "download_button", lambda *a, **k: record(st._main, *a, **k))
        prepared(at_prepare())
    return seen["download_manifest"]


def tampered(data: bytes) -> bytes:
    manifest = json.loads(data)
    for step in manifest["config"]["steps"]:
        if step["job"] == "tighten":
            step["params"]["percentiles"] = [20.0, 80.0]
    return json.dumps(manifest).encode()


def test_replay_helper_matches_an_app_manifest_and_catches_tampering(app_manifest):
    rep = replay_view.replay_bytes(app_manifest)
    assert rep.match and rep.dataset_match and rep.expected_sha == rep.actual_sha
    bad = replay_view.replay_bytes(tampered(app_manifest))
    assert not bad.match and bad.differences


def test_manifest_summary_lists_the_recorded_run(app_manifest):
    manifest = json.loads(app_manifest)
    rows = dict(replay_view.manifest_summary(manifest))
    assert rows["Run"] == manifest["run_id"]
    assert rows["Region"] == "Germany" and rows["EOBs"] == "EOB-N, EOB-E"
    assert "same as the current dataset" in rows["Dataset SHA-256"]
    assert "v2" in rows["Steps"]  # dedupe is version 2


def manifest_app(data: bytes) -> None:
    from radar_rebels import replay_view

    replay_view.manifest_panel(data)


def config_app(data: bytes) -> None:
    from radar_rebels import replay_view

    replay_view.config_panel(data, "test.toml")


def panel(script, data: bytes) -> AppTest:
    page = AppTest.from_function(script, args=(data,), default_timeout=60).run()
    assert not page.exception
    return page


@pytest.mark.parametrize("tamper", [False, True])
def test_replay_panel_shows_the_verdict(app_manifest, tamper):
    data = tampered(app_manifest) if tamper else app_manifest
    page = panel(manifest_app, data)
    assert json.loads(data)["run_id"] in html_bodies(page)
    page.button(key="replay_run").click().run()
    assert not page.exception and not page.error
    body = html_bodies(page)
    if tamper:
        assert "rr-verdict-mismatch" in body and ">MISMATCH<" in body
        assert any("Differences" in m.value for m in page.markdown)
    else:
        assert "rr-verdict-match" in body and ">MATCH<" in body
    keys = {b.proto.id for b in page.get("download_button")}
    assert any("download_replay_csv" in k for k in keys)


@pytest.mark.parametrize(
    "data",
    [
        b"\xff\xfe not text",
        b"not json",
        b"[1, 2, 3]",
        b'{"schema": "something/else"}',
    ],
)
def test_invalid_manifest_uploads_show_an_error(data):
    page = panel(manifest_app, data)
    assert page.error and not page.button


def test_a_manifest_that_cannot_be_replayed_shows_an_error(app_manifest):
    manifest = json.loads(app_manifest)
    del manifest["outputs"]
    page = panel(manifest_app, json.dumps(manifest).encode())
    page.button(key="replay_run").click().run()
    assert not page.exception
    assert any("Replay failed" in e.value for e in page.error)
    broken = json.loads(app_manifest)
    broken["steps"] = "not a list"
    page = panel(manifest_app, json.dumps(broken).encode())
    page.button(key="replay_run").click().run()
    assert not page.exception


# ---------------------------------------------------------------- config upload


def test_config_helper_runs_the_example_and_replays():
    run = replay_view.run_config_bytes((ROOT / "pipelines/example.toml").read_bytes())
    assert run.manifest["outputs"]["prepared_csv"]["rows"] == len(run.result.prepared)
    assert run.manifest["scope"]["region_id"] == "germany"
    rep = replay_view.replay_bytes(pipeline.manifest_bytes(run.manifest))
    assert rep.match


def test_config_panel_runs_and_offers_downloads():
    page = panel(config_app, (ROOT / "pipelines/example.toml").read_bytes())
    assert "EOB-N" in html_bodies(page)
    page.button(key="config_run").click().run()
    assert not page.exception and not page.error
    keys = {b.proto.id for b in page.get("download_button")}
    assert any("download_config_manifest" in k for k in keys)
    assert any("download_config_csv" in k for k in keys)


@pytest.mark.parametrize(
    "text",
    [
        b"\xff",
        b"[[[ not toml",
        b'[scope]\neobs = ["EOB-N"]\n[[steps]]\njob = "no_such_job"\n',
        b"[scope]\neobs = []\n",
        b'[scope]\neobs = ["EOB-N"]\n[[steps]]\njob = "outliers"\nk = -1\n',
    ],
)
def test_invalid_config_uploads_show_an_error(text):
    page = panel(config_app, text)
    assert page.error and not page.button


def test_a_config_with_unknown_eobs_fails_when_run():
    page = panel(config_app, b'[scope]\neobs = ["EOB-NOPE"]\n')
    page.button(key="config_run").click().run()
    assert not page.exception
    assert any("EOB-NOPE" in e.value for e in page.error)


def test_replay_page_is_always_reachable():
    page = AppTest.from_file(app.__file__, default_timeout=60).run()
    assert not page.sidebar.button(key="nav_replay").disabled
    page.sidebar.button(key="nav_replay").click().run()
    assert not page.exception
    assert page.session_state["view"] == "replay"
    assert "query_rows" not in page.session_state
    assert [t.label for t in page.tabs] == [
        "Replay a manifest",
        "Run a pipeline config",
    ]
    assert state.NAVIGATION["replay"] == ("Replay & verify", "verified")
