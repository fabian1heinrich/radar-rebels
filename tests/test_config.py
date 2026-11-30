import tomllib
from pathlib import Path

import pytest

from radar_rebels import pipeline as pl
from radar_rebels.pipeline import ConfigError, Override, RunConfig, Scope

EXAMPLE = Path(__file__).resolve().parent.parent / "pipelines" / "example.toml"


def full_config():
    return RunConfig(
        scope=Scope(
            eob_ids=["EOB-N", "EOB-E"],
            region_id="germany",
            emitter_ids=["E-002", "E-001"],
            custom_sql='SELECT DISTINCT emitter_id\nFROM modes WHERE label LIKE "%\\x%"\t',
            query_origin="Custom SQL",
        ),
        steps=[
            ("tighten", {"percentiles": [10, 90]}),
            ("stale", {"max_age_days": 365, "min_reliability": "B2"}),
            ("dedupe", {}),
            ("spectra", {"threshold": 0.05}),
            ("ambiguity", {"threshold": 0.05}),
        ],
        spectra_accept=["R02", "R01", "R02"],
        overrides=[
            Override("M-1", "rf_max_mhz", 9050.0, 'Analyst "A"\nreview'),
            {"mode_id": "M-2", "field": "pw_min_us", "value": 1, "reason": "ok"},
        ],
        operator="Capt. Ünal",
        as_of="2026-06-11",
    )


def test_example_toml_parses():
    cfg = RunConfig.from_toml(EXAMPLE.read_text())
    assert cfg.scope.eob_ids == ["EOB-N", "EOB-E"]
    assert cfg.job_keys == ["dedupe", "outliers", "tighten", "ambiguity", "spectra"]
    assert dict(cfg.steps)["tighten"] == {"percentiles": (5.0, 95.0)}
    assert cfg.spectra_accept == {"min_confidence": 0.75}
    assert cfg.overrides == [] and cfg.operator is None


def test_normalises_steps_params_and_accept():
    cfg = full_config()
    assert cfg.job_keys == ["stale", "dedupe", "tighten", "ambiguity", "spectra"]
    assert dict(cfg.steps)["tighten"] == {"percentiles": (10.0, 90.0)}
    assert dict(cfg.steps)["dedupe"] == {"rf_gap_mhz": 50.0}
    assert cfg.spectra_accept == ["R02", "R01"]
    assert cfg.overrides[1] == Override("M-2", "pw_min_us", 1.0, "ok")


def test_toml_round_trip():
    cfg = full_config()
    text = cfg.to_toml()
    doc = tomllib.loads(text)  # valid TOML for the stdlib parser
    assert doc["scope"]["custom_sql"] == cfg.scope.custom_sql
    assert doc["spectra"]["accept"] == ["R02", "R01"]
    assert doc["overrides"][0]["reason"] == 'Analyst "A"\nreview'
    assert RunConfig.from_toml(text) == cfg
    assert RunConfig.from_toml(text).to_toml() == text
    assert RunConfig.from_dict(cfg.to_dict()) == cfg


@pytest.mark.parametrize(
    "accept", ["none", "all", {"min_confidence": 0.5}, {"min_confidence": 2}]
)
def test_toml_round_trip_accept_modes(accept):
    cfg = RunConfig(
        scope=Scope(["EOB-N"]), steps=[("spectra", {})], spectra_accept=accept
    )
    assert RunConfig.from_toml(cfg.to_toml()) == cfg


def test_spectra_disabled_and_steps_entry():
    off = RunConfig.from_toml('[scope]\neobs=["A"]\n[spectra]\naccept="all"\n')
    assert not off.spectra_enabled and off.spectra_accept == "all"
    assert RunConfig.from_toml(off.to_toml()) == off
    via_steps = RunConfig.from_toml(
        '[scope]\neobs=["A"]\n[[steps]]\njob="spectra"\n[spectra]\nthreshold=0.2\n'
    )
    assert via_steps.steps == [("spectra", {"threshold": 0.2})]
    default_min = RunConfig.from_toml(
        '[scope]\neobs=["A"]\n[spectra]\nenabled=true\naccept="min_confidence"\n'
    )
    assert default_min.spectra_accept == {"min_confidence": 0.8}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[scope]\neobs = []\n", "non-empty"),
        ("eobs = ['A']\n", "unknown key"),
        ("not toml ===", "invalid TOML"),
        ('[scope]\neobs=["a"]\nregion=1\n', "region_id"),
        ('[scope]\neobs=["a"]\nfoo=1\n', r"unknown key\(s\) in \[scope\]"),
        ('[scope]\neobs=["a"]\n[[steps]]\njob="nope"\n', "unknown job"),
        ('[scope]\neobs=["a"]\n[[steps]]\njob="tighten"\nbogus=1\n', "unknown param"),
        ('[scope]\neobs=["a"]\n[[steps]]\njob="dedupe"\n[[steps]]\njob="dedupe"\n', "more than once"),
        ('[scope]\neobs=["a"]\n[spectra]\naccept="maybe"\n', "accept"),
        ('[scope]\neobs=["a"]\n[spectra]\naccept=[1]\n', "accept"),
        ('[scope]\neobs=["a"]\n[spectra]\nenabled="yes"\n', "enabled"),
        ('as_of="soon"\n[scope]\neobs=["a"]\n', "as_of"),
        ('[scope]\neobs=["a"]\n[[overrides]]\nmode_id="M"\nfield="rf_min_mhz"\nvalue=1\n', "reason"),
        ('[scope]\neobs=["a"]\n[[overrides]]\nmode_id="M"\nfield="x"\nvalue=1\nreason="r"\n', "field"),
    ],
)  # fmt: skip
def test_toml_errors(text, message):
    with pytest.raises(ConfigError, match=message):
        RunConfig.from_toml(text)


def test_from_manifest_pins_accepted_ids():
    cfg = full_config()
    manifest = {
        "schema": pl.MANIFEST_V2,
        "config": {**cfg.to_dict(), "spectra_accept": {"min_confidence": 0.7}},
        "ai": {"accepted": ["R03"]},
    }
    assert RunConfig.from_manifest(manifest).spectra_accept == ["R03"]
    unpinned = RunConfig.from_manifest(manifest, pin_decisions=False)
    assert unpinned.spectra_accept == {"min_confidence": 0.7}
    with pytest.raises(ConfigError, match="schema"):
        RunConfig.from_manifest({"schema": "other"})


def test_from_v1_manifest_best_effort():
    v1 = {
        "schema": pl.MANIFEST_V1,
        "operator": "op",
        "scope": {"region_id": "germany", "eob_ids": ["EOB-N"], "custom_sql": None},
        "steps": [
            {"job": "dedupe", "params": {"rf_gap_mhz": 50.0}},
            {"job": "tighten", "params": {"lower": 5.0, "upper": 95.0}},
            {"job": "spectra", "params": {"threshold": 0.0}},
        ],
        "ai": {"accepted": ["R01"]},
    }
    cfg = RunConfig.from_manifest(v1)
    assert cfg.job_keys == ["dedupe", "tighten", "spectra"]
    assert dict(cfg.steps)["tighten"] == {"percentiles": (5.0, 95.0)}
    assert cfg.spectra_accept == ["R01"] and cfg.operator == "op"
    sql = {**v1, "scope": {"eob_ids": ["EOB-N"], "custom_sql": "SELECT 1"}}
    with pytest.raises(ConfigError, match="emitter ids"):
        RunConfig.from_manifest(sql)
