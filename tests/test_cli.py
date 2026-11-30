import json
from pathlib import Path

import pandas as pd
import pytest
from test_pipeline import make_intercepts, mode_row

from radar_rebels import cli, pipeline

CONFIG = """
[scope]
eobs = ["EOB-N"]
[[steps]]
job = "dedupe"
[[steps]]
job = "outliers"
k = 1.5
[[steps]]
job = "ambiguity"
[spectra]
enabled = true
accept = "all"
"""


@pytest.fixture
def fake_loader(monkeypatch):
    rows = [
        mode_row("M01", "S1", "E1", "Search", (1000, 1100)),
        mode_row("M02", "S1", "E1", "Search", (1005, 1110), rev=2, source="Register B"),
        mode_row("M03", "S2", "E2", "Track", (1090, 1200)),
    ]
    calls = []

    def load(eobs, emitter_ids=None):
        calls.append(eobs if emitter_ids is None else (eobs, emitter_ids))
        modes = pd.DataFrame(rows)
        if emitter_ids is not None:
            modes = modes[modes["emitter_id"].isin(emitter_ids)]
        inter = make_intercepts(rows)
        return (
            modes.reset_index(drop=True),
            inter[inter["mode_id"].isin(modes["mode_id"])].reset_index(drop=True),
            {"dataset_version": "t", "sha256": "x"},
        )

    monkeypatch.setattr(cli, "load_data", load)
    return calls


def test_cli_writes_files(tmp_path, fake_loader, capsys):
    cfg = tmp_path / "c.toml"
    cfg.write_text(CONFIG)
    out = tmp_path / "out"
    assert cli.main(["run", str(cfg), "--out", str(out), "--operator", "Ada"]) == 0
    assert fake_loader == [["EOB-N"]]
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["operator"] == "Ada"
    assert [s["job"] for s in manifest["steps"]] == [
        "dedupe",
        "outliers",
        "ambiguity",
        "spectra",
    ]
    assert (out / "prepared.csv").stat().st_size == manifest["outputs"]["prepared_csv"][
        "bytes"
    ]
    assert "SYNTHETIC / UNCLASSIFIED" in capsys.readouterr().out


def test_cli_min_confidence(tmp_path, fake_loader):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        CONFIG.replace(
            'accept = "all"', 'accept = "min_confidence"\nmin_confidence = 2.0'
        )
    )
    assert cli.main(["run", str(cfg), "--out", str(tmp_path / "o")]) == 0
    manifest = json.loads((tmp_path / "o" / "manifest.json").read_text())
    assert manifest["ai"]["accepted"] == []


@pytest.mark.parametrize(
    "text",
    [
        "[scope]\neobs = []\n",
        "not toml ===",
        '[scope]\neobs=["a"]\n[[steps]]\njob="nope"\n',
        '[scope]\neobs=["a"]\n[[steps]]\njob="tighten"\nbogus=1\n',
        '[scope]\neobs=["a"]\n[spectra]\naccept="maybe"\n',
        '[scope]\neobs=["a"]\n[[overrides]]\nmode_id="M01"\nfield="rf_min_mhz"\nvalue=1\n',
    ],
)
def test_cli_config_errors_exit_2(tmp_path, fake_loader, text):
    cfg = tmp_path / "c.toml"
    cfg.write_text(text)
    assert cli.main(["run", str(cfg), "--out", str(tmp_path / "o")]) == 2
    assert (
        cli.main(["run", str(tmp_path / "missing.toml"), "--out", str(tmp_path / "o")])
        == 2
    )


def test_cli_run_writes_v2_manifest_and_config(tmp_path, fake_loader):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        CONFIG
        + '[[overrides]]\nmode_id = "M03"\nfield = "rf_max_mhz"\nvalue = 1150.0\n'
        + 'reason = "Analyst review"\n'
    )
    out, normal = tmp_path / "out", tmp_path / "norm" / "c.toml"
    argv = ["run", str(cfg), "--out", str(out), "--config-out", str(normal)]
    assert cli.main(argv) == 0
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["schema"] == "radar-rebels/manifest/v2"
    assert manifest["scope"]["query_origin"] == "cli:c.toml"
    assert manifest["config"]["spectra_accept"] == "all"
    assert manifest["overrides"][0]["mode_id"] == "M03"
    assert manifest["steps"][-1]["job"] == "overrides"
    again = pipeline.RunConfig.from_toml(normal.read_text())
    assert again.job_keys == ["dedupe", "outliers", "ambiguity", "spectra"]
    assert again.overrides[0].value == 1150.0
    assert again.scope.query_origin == "cli:c.toml"


def test_cli_custom_sql_scope(tmp_path, fake_loader):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        CONFIG.replace(
            'eobs = ["EOB-N"]',
            'eobs = ["EOB-N"]\nemitter_ids = ["E2"]\ncustom_sql = "SELECT 1"',
        )
    )
    assert cli.main(["run", str(cfg), "--out", str(tmp_path / "o")]) == 0
    assert fake_loader == [(["EOB-N"], ["E2"])]
    manifest = json.loads((tmp_path / "o" / "manifest.json").read_text())
    assert manifest["scope"]["emitter_ids"] == ["E2"]
    assert manifest["outputs"]["prepared_csv"]["rows"] == 1


def test_cli_replay_exit_codes(tmp_path, fake_loader, capsys):
    cfg = tmp_path / "c.toml"
    cfg.write_text(CONFIG)
    out = tmp_path / "out"
    assert cli.main(["run", str(cfg), "--out", str(out)]) == 0
    path = out / "manifest.json"
    capsys.readouterr()
    again = tmp_path / "again"
    argv = [
        "replay",
        str(path),
        "--out",
        str(again),
        "--csv",
        str(out / "prepared.csv"),
    ]
    assert cli.main(argv) == 0
    text = capsys.readouterr().out
    assert "MATCH" in text and "SYNTHETIC / UNCLASSIFIED" in text
    manifest = json.loads(path.read_text())
    sha = manifest["outputs"]["prepared_csv"]["sha256"]
    assert sha in text
    assert (again / "prepared.csv").read_bytes() == (out / "prepared.csv").read_bytes()
    manifest["outputs"]["prepared_csv"]["sha256"] = "f" * 64
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(manifest))
    assert cli.main(["replay", str(tampered)]) == 1
    text = capsys.readouterr().out
    assert "MISMATCH" in text and "f" * 64 in text and "prepared CSV sha256" in text
    (tmp_path / "bad.json").write_text("{not json")
    assert cli.main(["replay", str(tmp_path / "bad.json")]) == 2
    manifest["schema"] = "something/else"
    (tmp_path / "v9.json").write_text(json.dumps(manifest))
    assert cli.main(["replay", str(tmp_path / "v9.json")]) == 2
    assert cli.main(["replay", str(tmp_path / "missing.json")]) == 2
    assert "replay error" in capsys.readouterr().err


def test_cli_jobs_lists_registry(capsys):
    assert cli.main(["jobs"]) == 0
    text = capsys.readouterr().out
    for key in pipeline.JOBS:
        assert key in text
    assert "max_age_days (int) = 730" in text and "v2" in text
    assert cli.main(["jobs", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [j["key"] for j in data] == list(pipeline.JOBS)
    tighten = next(j for j in data if j["key"] == "tighten")
    assert tighten["params"][0] == {
        "key": "percentiles",
        "kind": "range",
        "default": [5.0, 95.0],
        "label": "Tighten percentiles",
        "help": tighten["params"][0]["help"],
        "min": 0.0,
        "max": 100.0,
        "step": 1.0,
        "choices": None,
    }


def _real_db_available() -> bool:
    try:
        from radar_rebels import emitter_db

        return Path(emitter_db.DATABASE).exists()
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(
    not _real_db_available(), reason="emitter_db or its database file missing"
)
def test_cli_end_to_end_real_db(tmp_path):
    example = Path(__file__).resolve().parent.parent / "pipelines" / "example.toml"
    out = tmp_path / "run"
    assert cli.main(["run", str(example), "--out", str(out)]) == 0
    manifest = json.loads((out / "manifest.json").read_text())
    m = manifest["metrics"]
    assert m["after"]["ambiguous_pairs"] <= m["before"]["ambiguous_pairs"]
    assert (out / "prepared.csv").exists()
    replayed = cli.main(["replay", str(out / "manifest.json")])
    assert replayed == 0
