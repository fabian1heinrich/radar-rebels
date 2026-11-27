import json
import zlib
from hashlib import sha256

import pandas as pd
import pytest

from radar_rebels import weather


def test_plan_selection_returns_a_union_of_reproducible_hourly_observations():
    catalog = weather.catalog()
    assert catalog.station_id.is_unique
    assert catalog.groupby("plan_id").size().to_dict() == dict.fromkeys(
        weather.PLANS, 4
    )
    readings = weather.query(["NORTH", "RHINE", "NORTH"])
    assert len(readings) == 8 * 48
    assert readings.groupby("station_id").observed_at.nunique().eq(48).all()
    assert set(readings.plan_id) == {"NORTH", "RHINE"}
    assert readings.humidity_pct.between(0, 100).all()
    pd.testing.assert_frame_equal(readings, weather.query(["RHINE", "NORTH"]))
    assert weather.summarize(weather.query([])).empty
    with pytest.raises(ValueError, match="Unknown selection"):
        weather.query(["unknown"])


def test_jobs_preserve_sources_and_flag_only_prepared_overlaps():
    readings = weather.query(["NORTH", "RHINE"])
    original = readings.copy(deep=True)
    baseline = weather.summarize(readings)
    prepared = weather.summarize(readings, reversed(weather.JOBS))
    assert len(weather.overlap_pairs(prepared)) < len(weather.overlap_pairs(baseline))
    assert baseline.quality_note.eq("").all() and baseline.overlap_with.eq("").all()
    assert prepared.quality_note.ne("").all()
    pairs = weather.overlap_pairs(prepared)
    for row in prepared.itertuples():
        peers = {
            b if row.station_id == a else a
            for a, b in pairs
            if row.station_id in (a, b)
        }
        assert set(filter(None, row.overlap_with.split(", "))) == peers
    pd.testing.assert_frame_equal(original, readings)

    # Bounding rectangles that only touch have no shared area.
    touching = baseline.iloc[:2].copy()
    touching.loc[touching.index[1], "temp_min"] = touching.iloc[0].temp_max
    assert weather.overlap_pairs(touching) == []


def test_calibration_and_central_ranges_apply_to_observations_in_order():
    readings = weather.query(["NORTH"])
    readings = readings[readings.station_id == "NS-02"].copy()
    readings["humidity_pct"] = [99.9] * 48
    readings["humidity_bias_pct"] = -2
    readings["temperature_c"] = range(48)
    row = weather.summarize(readings, ["trim", "calibrate"]).iloc[0]
    assert (row.humidity_min, row.humidity_max) == (100, 100)
    assert (row.temp_min, row.temp_max) == (4.7, 42.3)
    assert row.sample_count == 48


def test_snapshot_is_deterministic_and_contains_reproducible_provenance():
    plans, jobs = ["NORTH", "RHINE"], ["trim", "flag"]
    ranges = weather.summarize(weather.query(plans), jobs)
    snapshot = weather.export_snapshot(plans, jobs, ranges)
    assert snapshot == weather.export_snapshot(
        reversed(plans), reversed(jobs), ranges.iloc[::-1]
    )
    doc = weather.read_snapshot(snapshot)
    assert doc["format"] == "WXOBS"
    assert doc["version"] == 1
    assert doc["units"]["temperature"] == "°C"
    assert doc["coverage_utc"] == [
        "2026-05-12T00:00:00+00:00",
        "2026-05-13T23:00:00+00:00",
    ]
    assert [j["id"] for j in doc["jobs"]] == jobs
    assert len(doc["stations"]) == 8 and doc["stations"][0]["overlap_with"]
    with pytest.raises(ValueError, match="checksum"):
        weather.read_snapshot(snapshot[:-1] + bytes([snapshot[-1] ^ 1]))
    with pytest.raises(ValueError, match="version"):
        weather.read_snapshot(b"")
    with pytest.raises(ValueError, match="plans"):
        weather.export_snapshot(["NORTH"], jobs, ranges)
    with pytest.raises(ValueError, match="jobs"):
        weather.export_snapshot(plans, ["cirrus"], ranges)


@pytest.mark.parametrize(
    "compressed",
    [
        zlib.compress(json.dumps({"version": 1}).encode()),
        zlib.compress(b" " * 256_001),
        zlib.compress(b"{}") + b"leftover",
        b"broken",
    ],
)
def test_reader_rejects_invalid_snapshot_payloads(compressed):
    envelope = b"WXOBS\x01" + sha256(compressed).digest() + compressed
    with pytest.raises(ValueError):
        weather.read_snapshot(envelope)
