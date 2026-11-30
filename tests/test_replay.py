import copy
import json
from datetime import UTC, datetime

import pandas as pd
import pytest
from test_pipeline import QUALITY, make_intercepts, mode_row, quality

from radar_rebels import pipeline as pl
from radar_rebels.pipeline import Override, RunConfig, Scope

DATASET = {"dataset_version": "t", "sha256": "a" * 64, "as_of": "2026-06-11"}
NOW = datetime(2026, 1, 2, tzinfo=UTC)


class FakeDB:
    """Stands in for emitter_db: EOB-N holds every emitter of the fixture."""

    def __init__(self, dataset=DATASET):
        rows = [
            mode_row("M01", "S1", "E1", "Search", (1000, 1100)),
            mode_row("M02", "S1", "E1", "Search", (1005, 1110), rev=2, source="B"),
            mode_row("M03", "S2", "E2", "Track", (1090, 1200)),
            mode_row("M04", "S3", "E3", "Search", (3000, 3100)),
            mode_row("M05", "S4", "E4", "Search", (3050, 3150)),
            mode_row("M07", "S4", "E4", "Track", (12000, 12100)),
        ]
        self.modes = quality(pd.DataFrame(rows), QUALITY)
        self.intercepts = make_intercepts(rows)
        self.dataset = dict(dataset)
        self.calls = []

    def __call__(self, eob_ids, emitter_ids=None):
        self.calls.append(
            (list(eob_ids), None if emitter_ids is None else list(emitter_ids))
        )
        modes = self.modes
        if emitter_ids is not None:
            modes = modes[modes["emitter_id"].isin(emitter_ids)]
        inter = self.intercepts[self.intercepts["mode_id"].isin(modes["mode_id"])]
        return modes.reset_index(drop=True), inter.reset_index(drop=True), self.dataset


def record(db, config):
    """Run a config the way the CLI does and return its manifest."""
    modes, inter, dataset = db(config.scope.eob_ids, config.scope.emitter_ids)
    modes = pl.order_by_emitters(modes, config.scope.emitter_ids)
    result = pl.run_config(modes, inter, config, dataset=dataset, clock=lambda: 0.0)
    csv = pl.csv_bytes(result.prepared)
    manifest = pl.build_manifest(
        dataset=dataset,
        result=result,
        prepared_csv=csv,
        app_version="t",
        now=NOW,
        config=config,
    )
    return json.loads(pl.manifest_bytes(manifest)), csv


def config(**kw):
    base = dict(  # noqa: C408
        scope=Scope(eob_ids=["EOB-N"], query_origin="test"),
        steps=[
            ("stale", {}),
            ("dedupe", {}),
            ("outliers", {}),
            ("tighten", {"percentiles": [10, 90]}),
            ("ambiguity", {}),
            ("spectra", {}),
        ],
        spectra_accept={"min_confidence": 0.0},
        overrides=[Override("M04", "rf_max_mhz", 3090.0, "Analyst review")],
        operator="Ada",
    )
    return RunConfig(**{**base, **kw})


def test_manifest_v2_content_and_determinism():
    db = FakeDB()
    manifest, csv = record(db, config())
    assert manifest["schema"] == "radar-rebels/manifest/v2"
    assert manifest["source"] == DATASET and manifest["dataset"] == DATASET
    assert manifest["config"]["as_of"] == "2026-06-11"
    assert manifest["config"]["spectra_accept"] == {"min_confidence": 0.0}
    assert manifest["ai"]["accepted"] and not manifest["ai"]["rejected"]
    assert [s["version"] for s in manifest["steps"]] == [
        "1",
        "2",
        "1",
        "1",
        "1",
        "1",
        "1",
    ]
    assert manifest["steps"][-1]["job"] == "overrides"
    assert manifest["overrides"][0]["mode_id"] == "M04"
    assert manifest["operator"] == "Ada" and manifest["config"]["operator"] == "Ada"
    assert "emitter_ids" not in manifest["scope"]
    again, csv2 = record(FakeDB(), config())
    assert csv2 == csv
    assert pl.manifest_bytes(again) == pl.manifest_bytes(manifest)


def test_replay_match():
    db = FakeDB()
    manifest, csv = record(db, config())
    rep = pl.replay(manifest, load=db, now=NOW, app_version="t")
    assert rep.match and rep.dataset_match and rep.differences == []
    assert (
        rep.expected_sha
        == rep.actual_sha
        == manifest["outputs"]["prepared_csv"]["sha256"]
    )
    assert rep.csv == csv
    assert rep.result.accepted == tuple(manifest["ai"]["accepted"])
    assert rep.result.overrides == (
        Override("M04", "rf_max_mhz", 3090.0, "Analyst review"),
    )
    assert rep.config.spectra_accept == manifest["ai"]["accepted"]  # pinned decision
    assert db.calls[-1] == (["EOB-N"], None)
    assert rep.manifest["outputs"] == manifest["outputs"]
    assert rep.manifest["run_id"] == manifest["run_id"]


def test_replay_reports_tampered_hash():
    db = FakeDB()
    manifest, csv = record(db, config())
    bad = copy.deepcopy(manifest)
    bad["outputs"]["prepared_csv"]["sha256"] = "0" * 64
    rep = pl.replay(bad, load=db)
    assert not rep.match and rep.dataset_match
    assert rep.expected_sha == "0" * 64
    assert rep.differences[0].startswith("prepared CSV sha256")
    edited = csv.replace(b"Analyst review", b"Someone else", 1)
    rep = pl.replay(bad, load=db, expected_csv=edited)
    assert any(d.startswith("CSV row") for d in rep.differences)


def test_replay_reports_dataset_change_without_failing():
    manifest, _ = record(FakeDB(), config())
    changed = FakeDB({**DATASET, "sha256": "b" * 64, "dataset_version": "t2"})
    rep = pl.replay(manifest, load=changed)
    assert rep.match and not rep.dataset_match
    assert any("sha256 differs" in d for d in rep.differences)
    assert any("dataset_version differs" in d for d in rep.differences)


def test_replay_reports_changed_data_as_mismatch():
    manifest, _ = record(FakeDB(), config())
    changed = FakeDB({**DATASET, "sha256": "c" * 64})
    changed.modes.loc[changed.modes["mode_id"] == "M03", "rf_max_mhz"] = 1300.0
    changed.modes = changed.modes[changed.modes["mode_id"] != "M04"]
    rep = pl.replay(manifest, load=changed)
    assert not rep.match and not rep.dataset_match
    assert any("override(s) skipped" in d for d in rep.differences)
    assert any(d.startswith("rows ") for d in rep.differences)


def test_replay_custom_sql_scope_uses_recorded_emitters():
    db = FakeDB()
    sql_scope = Scope(
        eob_ids=["EOB-N"],
        emitter_ids=["E4", "E1", "E2"],
        custom_sql="SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz < 4000",
        query_origin="Custom SQL",
    )
    manifest, _ = record(db, config(scope=sql_scope, overrides=[]))
    assert manifest["scope"]["emitter_ids"] == ["E4", "E1", "E2"]
    assert manifest["scope"]["custom_sql"].startswith("SELECT")
    db.calls.clear()
    rep = pl.replay(manifest, load=db)
    assert rep.match, rep.differences
    assert db.calls == [(["EOB-N"], ["E4", "E1", "E2"])]
    assert list(dict.fromkeys(rep.result.prepared["emitter_id"])) == ["E4", "E1", "E2"]


def test_replay_ui_style_manifest_with_derived_emitters():
    """The app builds manifests without a config; custom SQL still replays."""
    db = FakeDB()
    modes, inter, dataset = db(["EOB-N"], ["E2", "E1"])
    steps = [("dedupe", {}), ("ambiguity", {}), ("spectra", {})]
    result = pl.run(modes, inter, steps, accept="all")
    csv = pl.csv_bytes(result.prepared)
    manifest = pl.build_manifest(
        dataset=dataset,
        scope={"eob_ids": ["EOB-N"], "query_origin": "Custom SQL", "custom_sql": "S"},
        result=result,
        prepared_csv=csv,
        app_version="t",
    )
    assert manifest["scope"]["emitter_ids"] == ["E1", "E2"]
    rep = pl.replay(json.loads(pl.manifest_bytes(manifest)), load=db)
    assert rep.match, rep.differences


def test_replay_v1_best_effort_and_invalid_inputs():
    db = FakeDB()
    cfg = config(steps=[("dedupe", {}), ("ambiguity", {})], overrides=[])
    manifest, _ = record(db, cfg)
    v1 = {k: v for k, v in manifest.items() if k not in ("config", "overrides")}
    v1["schema"] = "radar-rebels/manifest/v1"
    rep = pl.replay(v1, load=db)
    assert rep.match and rep.notes and "v1" in rep.notes[0]
    with pytest.raises(pl.ReplayError, match="schema"):
        pl.replay({**manifest, "schema": "radar-rebels/manifest/v9"}, load=db)
    with pytest.raises(pl.ReplayError, match="sha256"):
        pl.replay({**manifest, "outputs": {}}, load=db)
    sql_v1 = {**v1, "scope": {**v1["scope"], "custom_sql": "SELECT 1"}}
    with pytest.raises(pl.ReplayError, match="emitter ids"):
        pl.replay(sql_v1, load=db)
    unknown = copy.deepcopy(manifest)
    unknown["config"]["steps"].append({"job": "not_installed", "params": {}})
    with pytest.raises(pl.ReplayError, match="not_installed"):
        pl.replay(unknown, load=db)
    with pytest.raises(pl.ReplayError):
        pl.replay(["not", "a", "manifest"], load=db)
