import importlib.util
import json
import sqlite3
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from radar_rebels import emitter_db, pipeline

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_emitter_db", ROOT / "tools" / "build_emitter_db.py"
)
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)

ALL_EOBS = ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"]
NEW_EOBS = ["EOB-KG1", "EOB-KG2", "EOB-RO1", "EOB-RO2", "EOB-BA1", "EOB-BA2"]
ALL_REGION_EOBS = ALL_EOBS + NEW_EOBS
REGION_IDS = ["germany", "kaliningrad", "romania", "baltics"]
REGION_EOBS = {
    "germany": ALL_EOBS,
    "kaliningrad": ["EOB-KG1", "EOB-KG2"],
    "romania": ["EOB-RO1", "EOB-RO2"],
    "baltics": ["EOB-BA1", "EOB-BA2"],
}
AS_OF = pd.Timestamp("2026-06-11")


def _overlap(a0, a1, b0, b1):
    inter = min(a1, b1) - max(a0, b0)
    shorter = min(a1 - a0, b1 - b0)
    return max(inter, 0.0) / shorter


def ambiguous_pairs(modes: pd.DataFrame) -> int:
    """Pairs of different systems whose RF, PW and PRI intervals all overlap."""
    count = 0
    rows = list(modes.itertuples())
    for a, b in combinations(rows, 2):
        if a.system_id == b.system_id:
            continue
        score = (
            _overlap(a.rf_min_mhz, a.rf_max_mhz, b.rf_min_mhz, b.rf_max_mhz)
            * _overlap(a.pw_min_us, a.pw_max_us, b.pw_min_us, b.pw_max_us)
            * _overlap(a.pri_min_us, a.pri_max_us, b.pri_min_us, b.pri_max_us)
        )
        count += score > 0
    return count


def cleaned_modes(modes: pd.DataFrame, points: pd.DataFrame) -> pd.DataFrame:
    """Merge duplicates, drop IQR outliers, recompute bounds as P5-P95."""
    points = points.merge(modes[["mode_id", "emitter_id", "mode"]], on="mode_id")
    out = []
    for (emitter_id, mode), group in modes.groupby(["emitter_id", "mode"]):
        pts = points[(points["emitter_id"] == emitter_id) & (points["mode"] == mode)]
        keep = pd.Series(True, index=pts.index)
        for col in ("rf_mhz", "pw_us", "pri_us"):
            q1, q3 = pts[col].quantile([0.25, 0.75])
            iqr = q3 - q1
            keep &= pts[col].between(q1 - 1.5 * iqr, q3 + 1.5 * iqr)
        pts = pts[keep]
        row = group.iloc[0].to_dict()
        for dim, col in (("rf", "rf_mhz"), ("pw", "pw_us"), ("pri", "pri_us")):
            lo, hi = np.percentile(pts[col], [5, 95])
            row[f"{dim}_min_{'mhz' if dim == 'rf' else 'us'}"] = lo
            row[f"{dim}_max_{'mhz' if dim == 'rf' else 'us'}"] = hi
        out.append(row)
    return pd.DataFrame(out)


def _stale(modes: pd.DataFrame) -> pd.Series:
    age = AS_OF - pd.to_datetime(modes["last_observed"])
    return age.dt.days > builder.STALE_AFTER_DAYS


def _low_reliability(modes: pd.DataFrame) -> pd.Series:
    code = modes["source_reliability"]
    return code.str[0].isin(list("DEF")) | code.str[1].isin(list("456"))


def _recommendation_actions(eob_ids, *, stale_first=False):
    modes = emitter_db.query_modes(eob_ids)
    points = emitter_db.intercepts(modes["mode_id"])
    steps = [("dedupe", {}), ("outliers", {}), ("tighten", {}), ("ambiguity", {})]
    if stale_first:
        steps.insert(0, ("stale", {}))
    result = pipeline.run(modes, points, steps)
    recs = pipeline.spectra_recommendations(result.prepared, result.intercepts)
    return recs["action"].value_counts().to_dict()


# --- the shipped database --------------------------------------------------------


def test_rebuild_matches_shipped_file():
    memory = sqlite3.connect(":memory:")
    builder.build(memory)
    with emitter_db.open_db() as shipped:
        assert list(memory.iterdump()) == list(shipped.iterdump())


def test_integrity_and_meta():
    with emitter_db.open_db() as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    info = emitter_db.dataset_info()
    assert info["classification"] == "SYNTHETIC / UNCLASSIFIED"
    assert len(info["sha256"]) == 64
    assert {"dataset_version", "seed", "generator", "generated_on"} <= set(info)
    assert info["as_of"] == "2026-06-11"


def test_database_is_read_only():
    with emitter_db.open_db() as db, pytest.raises(sqlite3.OperationalError):
        db.execute("UPDATE meta SET value = 'x'")


def test_check_constraints_reject_bad_provenance():
    memory = sqlite3.connect(":memory:")
    builder.build(memory)
    bad = [
        ("source_reliability", "G2"),
        ("source_reliability", "B7"),
        ("source_reliability", "b2"),  # GLOB is case-sensitive
        ("source_reliability", "B22"),
        ("last_observed", "2026-02-30"),  # calendar check
        ("last_observed", "11.06.2026"),
        ("last_observed", "2026-6-1"),
    ]
    for column, value in bad:
        with pytest.raises(sqlite3.IntegrityError):
            memory.execute(
                f"UPDATE modes SET {column} = ? WHERE mode_id = 'SA6-FC-TRK'", (value,)
            )


def test_dataset_size():
    with emitter_db.open_db() as db:
        count = lambda t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        assert count("systems") == 11
        assert 22 <= count("emitters") <= 28
        assert 45 <= count("modes") <= 65
        assert count("modes") - count("modes WHERE source = 'Register A'") == 6
        assert 60 <= count("sites") <= 90
        assert count("regions") == 4
        assert db.execute(
            "SELECT min(c), max(c) FROM (SELECT count(*) c FROM intercepts GROUP BY mode_id)"
        ).fetchone() >= (60, 60)


# --- the facade's filters ----------------------------------------------------------


def test_sites_filter_by_eob():
    frame = emitter_db.sites(region_id="germany")
    assert frame["site_id"].is_unique
    shared = frame[frame["eob_ids"].map(len) == 2]
    assert 4 <= len(shared) <= 8
    only = emitter_db.sites(["EOB-N"])
    assert set(only["site_id"]) == {
        s for s, e in zip(frame["site_id"], frame["eob_ids"]) if "EOB-N" in e
    }
    assert all(t == ("EOB-N",) for t in only["eob_ids"])
    both = emitter_db.sites(["EOB-W", "EOB-N"])
    assert {("EOB-N", "EOB-W"), ("EOB-W", "EOB-N")} & set(both["eob_ids"]) == {
        ("EOB-N", "EOB-W")
    }
    long_range = frame[frame["category"] == "Long-range SAM"]
    assert 1 <= len(long_range) <= 2


def test_emitters_and_modes_filter_by_eob():
    frame = emitter_db.emitters(["EOB-S", "EOB-N"])
    assert all(set(t) <= {"EOB-S", "EOB-N"} for t in frame["eob_ids"])
    assert (frame["site_count"] >= 1).all()
    modes = emitter_db.query_modes(ALL_EOBS)
    assert len(modes) == 56
    assert modes.equals(emitter_db.query_modes(ALL_EOBS))
    some = emitter_db.query_modes(["EOB-C"], ["SA6-FC", "nope"])
    assert set(some["emitter_id"]) <= {"SA6-FC"}
    assert all(t == ("EOB-C",) for t in some["eob_ids"])
    assert emitter_db.query_modes(ALL_EOBS, ["SA6-FC"])["mode_id"].tolist() == [
        "SA6-FC-ILL",
        "SA6-FC-TRK",
        "SA6-FC-TRK-B",
    ]
    assert set(modes["source"]) == {"Register A", "Register B"}


def test_intercepts():
    modes = emitter_db.query_modes(ALL_EOBS)
    points = emitter_db.intercepts(modes["mode_id"])
    assert set(points["mode_id"]) == set(modes["mode_id"])
    assert 60 <= len(emitter_db.intercepts(["SA6-FC-TRK"])) <= 150


def test_empty_inputs_keep_the_contract_columns():
    calls = [
        (lambda: emitter_db.sites([]), emitter_db.SITE_COLUMNS),
        (lambda: emitter_db.emitters([]), emitter_db.EMITTER_COLUMNS),
        (lambda: emitter_db.emitters(["EOB-X"]), emitter_db.EMITTER_COLUMNS),
        (lambda: emitter_db.query_modes([]), emitter_db.MODE_COLUMNS),
        (lambda: emitter_db.query_modes(ALL_EOBS, []), emitter_db.MODE_COLUMNS),
        (lambda: emitter_db.query_modes(["EOB-X"]), emitter_db.MODE_COLUMNS),
        (lambda: emitter_db.intercepts([]), emitter_db.INTERCEPT_COLUMNS),
        (lambda: emitter_db.intercepts(["nope"]), emitter_db.INTERCEPT_COLUMNS),
    ]
    for call, columns in calls:
        frame = call()
        assert frame.empty
        assert list(frame.columns) == columns


def test_region_filtering():
    assert list(emitter_db.regions()["region_id"]) == REGION_IDS
    assert list(emitter_db.regions()["eob_count"]) == [5, 2, 2, 2]
    for region, eob_ids in REGION_EOBS.items():
        assert list(emitter_db.eobs(region)["eob_id"]) == eob_ids
        frame = emitter_db.sites(region_id=region)
        assert set(frame["region_id"]) == {region}
        assert {e for t in frame["eob_ids"] for e in t} == set(eob_ids)
    assert list(emitter_db.eobs()["eob_id"]) == ALL_REGION_EOBS
    assert emitter_db.eobs("nowhere").empty
    assert emitter_db.sites(region_id="nowhere").empty
    both = emitter_db.sites(["EOB-N", "EOB-KG1"], region_id="germany")
    assert set(both["region_id"]) == {"germany"}
    assert all(t == ("EOB-N",) for t in both["eob_ids"])
    assert emitter_db.sites(["EOB-KG1"], region_id="germany").empty
    assert set(emitter_db.sites()["region_id"]) == set(REGION_IDS)


# --- data design the demo relies on ----------------------------------------------


def test_bounds_include_all_intercepts_with_padding():
    modes = emitter_db.query_modes(ALL_EOBS)
    points = emitter_db.intercepts(modes["mode_id"])
    grouped = points.groupby("mode_id")
    for row in modes.itertuples():
        g = grouped.get_group(row.mode_id)
        assert row.rf_min_mhz < g["rf_mhz"].min() and row.rf_max_mhz > g["rf_mhz"].max()
        assert row.pw_min_us < g["pw_us"].min() and row.pri_max_us > g["pri_us"].max()


def test_cleaning_reduces_the_raw_overlap():
    modes = emitter_db.query_modes(ALL_EOBS)
    points = emitter_db.intercepts(modes["mode_id"])
    raw = ambiguous_pairs(modes)
    cleaned = ambiguous_pairs(cleaned_modes(modes, points))
    assert raw >= 20
    assert cleaned >= 3
    assert cleaned <= raw * 0.5


def test_every_eob_supports_the_demo():
    """Per EOB: the provenance, overlap and SPECTRA cases the demo walks through."""
    problems = []
    for eob in ALL_REGION_EOBS:
        sites = emitter_db.sites([eob])
        modes = emitter_db.query_modes([eob])
        pairs = ambiguous_pairs(modes)
        checks = {
            "6-10 sites": 6 <= len(sites) <= 10,
            "4-7 systems": 4 <= sites["system_id"].nunique() <= 7,
            "a stale record": _stale(modes).any(),
            "a low-reliability record": _low_reliability(modes).any(),
            "at least 3 ambiguous pairs": pairs >= 3,
            "at most 70 ambiguous pairs (Germany)": eob not in ALL_EOBS or pairs <= 70,
            "a narrowable overlap": _recommendation_actions([eob]).get("narrow", 0)
            >= 1,
            "a narrowable overlap with the stale step first": _recommendation_actions(
                [eob], stale_first=True
            ).get("narrow", 0)
            >= 1,
        }
        problems += [f"{eob} lacks {name}" for name, ok in checks.items() if not ok]
    assert problems == []


def test_spectra_can_narrow_and_flag():
    for eob_ids, stale_first in ((ALL_EOBS, False), (ALL_REGION_EOBS, True)):
        actions = _recommendation_actions(eob_ids, stale_first=stale_first)
        assert actions.get("narrow", 0) >= 3, (eob_ids, stale_first)
        assert actions.get("flag", 0) >= 1, (eob_ids, stale_first)


def test_eob_system_mixes_differ():
    mixes = {e: frozenset(emitter_db.sites([e])["system_id"]) for e in ALL_REGION_EOBS}
    assert len(set(mixes.values())) == len(mixes)
    germany = [mixes[e] for e in ALL_EOBS]
    assert len({len(v) for v in germany}) > 1
    for system in ("sa20", "sa21"):
        assert sum(system in v for v in germany) == 1
    assert {e for e in ALL_EOBS if {"ews", "ewv"} & mixes[e]} == {"EOB-N", "EOB-E"}
    for region in REGION_IDS[1:]:
        frame = emitter_db.sites(region_id=region)
        shared = frame[frame["eob_ids"].map(len) == 2]
        assert 1 <= len(shared) <= 2, region
        assert (frame["category"] == "Long-range SAM").sum() <= 1, region


def test_sites_inside_region_polygons_and_boxes():
    for row in emitter_db.sites().itertuples():
        assert builder.in_region(row.lat, row.lon, row.region_id), row.site_id
        for eob in row.eob_ids:
            la0, la1, lo0, lo1 = builder.EOB_BOXES[eob]
            assert la0 <= row.lat <= la1 and lo0 <= row.lon <= lo1, row.site_id
    # Places that must stay out of the regions' polygons.
    assert not builder.in_region(53.5, 6.0, "germany")  # open sea / Netherlands
    assert not builder.in_region(48.0, 2.0, "germany")  # France
    assert not builder.in_region(54.95, 20.4, "kaliningrad")  # Curonian Lagoon area
    assert not builder.in_region(57.4, 23.8, "baltics")  # Gulf of Riga
    assert not builder.in_region(58.3, 27.6, "baltics")  # Lake Peipus
    assert not builder.in_region(44.5, 29.0, "romania")  # Black Sea / delta


GEO = ROOT / "src" / "radar_rebels" / "assets" / "geo" / "countries.geojson"


def point_in_ring(ring, lon, lat):
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _in_polygon(rings, lon, lat):
    outer, *holes = rings
    return point_in_ring(outer, lon, lat) and not any(
        point_in_ring(h, lon, lat) for h in holes
    )


def _country_polygons():
    data = json.loads(GEO.read_text())
    for feature in data["features"]:
        geometry = feature["geometry"]
        if geometry["type"] == "Polygon":
            yield [[tuple(p[:2]) for p in r] for r in geometry["coordinates"]]
        elif geometry["type"] == "MultiPolygon":
            for polygon in geometry["coordinates"]:
                yield [[tuple(p[:2]) for p in r] for r in polygon]


def test_all_sites_on_land():
    polygons = list(_country_polygons())
    for row in emitter_db.sites().itertuples():
        assert any(_in_polygon(poly, row.lon, row.lat) for poly in polygons), (
            f"{row.site_id} ({row.lat}, {row.lon}) is not on land"
        )


def test_system_profiles():
    frame = emitter_db.sites()
    systems = frame.drop_duplicates("system_id").set_index("system_id")
    assert len(systems) == 11
    assert systems["antenna_height_m"].between(4, 35).all()
    ceilings = {
        "SHORAD": (3000, 6000),
        "Medium-range SAM": (12000, 22000),
        "Long-range SAM": (25000, 30000),
        "Early warning": (30000, 30000),
    }
    for row in systems.itertuples():
        lo, hi = ceilings[row.category]
        assert lo <= row.max_altitude_m <= hi, row.Index
    early = systems[systems["category"] == "Early warning"]
    assert (early["threat_range_km"] == 0).all()
    # Profiles are per system: every site of a system carries the same values.
    assert frame.groupby("system_id")["max_altitude_m"].nunique().eq(1).all()


def test_mode_provenance_mix():
    modes = emitter_db.query_modes(ALL_REGION_EOBS)
    assert (pd.to_datetime(modes["last_observed"]) <= AS_OF).all()
    assert 0.05 <= _stale(modes).mean() <= 0.15
    assert 0.05 <= _low_reliability(modes).mean() <= 0.12
    assert modes["source_reliability"].isin(["B2", "C2", "C3"]).mean() >= 0.6


def test_duplicate_pairs_differ_in_reliability_or_recency():
    modes = emitter_db.query_modes(ALL_REGION_EOBS).set_index("mode_id")
    b_ids = [m for m in modes.index if modes.at[m, "source"] == "Register B"]
    assert len(b_ids) == 6
    outcomes = set()
    for b_id in b_ids:
        a, b = modes.loc[b_id.removesuffix("-B")], modes.loc[b_id]
        assert (a["emitter_id"], a["mode"]) == (b["emitter_id"], b["mode"])
        assert a["source"] == "Register A"
        better = b["source_reliability"] < a["source_reliability"]
        newer = b["last_observed"] > a["last_observed"]
        assert b["source_reliability"] != a["source_reliability"]
        assert b["last_observed"] != a["last_observed"]
        outcomes.add((better, newer))
    # Some B records win on both counts, some lose on both, some trade one for the other.
    assert outcomes == {(True, True), (False, False), (True, False), (False, True)}


def test_dedupe_prefers_clear_winners_and_unions_the_rest():
    modes = emitter_db.query_modes(ALL_REGION_EOBS)
    out = pipeline.dedupe(modes, emitter_db.intercepts(modes["mode_id"]))
    basis = out.modes.set_index("mode_id")["merge_basis"]
    basis = basis[basis != ""]
    assert len(basis) == 6
    assert (basis == "union").sum() == 2
    assert basis.str.startswith("preferred").sum() == 4
    # Register B wins twice and loses twice among the clear choices.
    preferred = basis[basis.str.startswith("preferred")].index
    assert sum(m.endswith("-B") for m in preferred) == 2
