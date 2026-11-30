import pandas as pd
import pytest

from radar_rebels.health import (
    PER_MODE_COLUMNS,
    HealthReport,
    data_health,
    is_low_reliability,
    parse_reliability,
)


def test_reliability_codes():
    assert parse_reliability("b2") == ("B", 2)
    assert parse_reliability("X9") is None and parse_reliability(None) is None
    assert is_low_reliability("C3") is False
    assert is_low_reliability("B2") is False
    assert is_low_reliability("D2") is True  # letter worse than C
    assert is_low_reliability("A4") is True  # digit worse than 3
    assert is_low_reliability("??") is None
    assert is_low_reliability("B3", minimum="B2") is True
    with pytest.raises(ValueError):
        is_low_reliability("B2", minimum="nope")


def test_injected_problems(health_frames):
    modes, intercepts = health_frames
    report = data_health(modes, intercepts, as_of="2026-06-11")
    assert isinstance(report, HealthReport)
    s = report.summary
    assert s["modes"] == 5
    assert s["intercepts"] == len(intercepts)
    assert s["duplicates"] == 1  # h1 / h2 same emitter + mode (case-insensitive)
    assert s["modes_below_min_intercepts"] == 2  # h3 (4) and h5 (0)
    assert s["stale"] == 1  # h2, 2023-01-15
    assert s["low_reliability"] == 1  # h2 D4; h5 '??' is unrated, not low
    assert s["sources"] == {"Register A": 3, "Register B": 2}
    assert s["as_of"] == "2026-06-11"
    assert s["estimated_outliers"] >= 8  # the injected PW outliers of h4

    per = report.per_mode.set_index("mode_id")
    assert list(report.per_mode.columns) == PER_MODE_COLUMNS
    assert per.loc["h4", "outlier_share"] >= 0.2
    assert per.loc["h1", "issues"] == ["duplicate record"]
    assert set(per.loc["h2", "issues"]) == {
        "low reliability (D4)",
        "duplicate record",
        "stale (1,243 days)",
    }
    assert per.loc["h3", "issues"] == ["only 4 intercepts"]
    assert per.loc["h3", "outlier_share"] == 0.0  # too few to judge
    assert per.loc["h5", "issues"] == ["no intercepts", "no reliability code"]
    assert per.loc["h2", "age_days"] == 1243
    assert per.loc["h4", "intercepts"] == 40

    # findings are short and ordered by severity
    issues = report.issues
    assert issues[0].startswith("1 mode without intercepts")
    assert issues[1].startswith("1 mode with fewer than 8 intercepts")
    assert issues[2] == "1 record below reliability C3"
    assert any("duplicate" in i for i in issues)
    assert any("older than 730 days" in i for i in issues)
    assert any("outliers" in i for i in issues)
    assert all(len(i) < 120 for i in issues)


def test_clean_data_has_no_findings(health_frames):
    modes, intercepts = health_frames
    clean = modes[modes.mode_id == "h1"]
    report = data_health(clean, intercepts, as_of="2026-06-11")
    assert report.issues == []
    assert report.per_mode["issues"].tolist() == [[]]


def test_degrades_without_new_columns(health_frames):
    modes, intercepts = health_frames
    old = modes.drop(columns=["last_observed", "source_reliability"])
    report = data_health(old, intercepts)
    assert report.summary["stale"] is None
    assert report.summary["low_reliability"] is None
    assert report.summary["as_of"] is None
    assert report.summary["duplicates"] == 1
    assert report.per_mode["age_days"].isna().all()
    assert (report.per_mode["source_reliability"] == "").all()
    assert "No last_observed column: record age not checked" in report.issues
    assert "No source_reliability column: reliability not checked" in report.issues
    # skipped checks sort after real findings
    assert report.issues[-1].startswith("No ")


def test_as_of_defaults_to_newest_record(health_frames):
    modes, intercepts = health_frames
    report = data_health(modes, intercepts)
    assert report.summary["as_of"] == "2026-05-20"
    assert report.summary["stale"] == 1


def test_thresholds_are_parameters(health_frames):
    modes, intercepts = health_frames
    strict = data_health(
        modes,
        intercepts,
        as_of="2026-06-11",
        min_intercepts=35,
        max_age_days=150,
        min_reliability="B2",
    )
    assert strict.summary["modes_below_min_intercepts"] == 3  # h2 has 30
    assert strict.summary["stale"] == 3  # h2, h3, h5
    assert strict.summary["low_reliability"] == 3  # D4, C3, C2


def test_empty_inputs():
    report = data_health(pd.DataFrame(columns=["mode_id"]), None)
    assert report.summary["modes"] == 0 and report.summary["intercepts"] == 0
    assert report.per_mode.empty


def test_real_dataset():
    from radar_rebels import emitter_db

    modes = emitter_db.query_modes(["EOB-N", "EOB-E"])
    intercepts = emitter_db.intercepts(modes.mode_id)
    as_of = emitter_db.dataset_info().get("as_of")
    report = data_health(modes, intercepts, as_of=as_of)
    assert report.summary["modes"] == len(modes)
    assert report.summary["duplicates"] > 0
    assert 0 < report.summary["estimated_outliers"] < len(intercepts) * 0.1
    assert report.per_mode["mode_id"].tolist() == modes["mode_id"].tolist()
