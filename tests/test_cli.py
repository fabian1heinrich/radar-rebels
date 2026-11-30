import json
from pathlib import Path

import pandas as pd
import pytest
from test_pipeline import make_intercepts, mode_row

from radar_rebels import cli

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

    def load(eobs):
        calls.append(eobs)
        return (
            pd.DataFrame(rows),
            make_intercepts(rows),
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
