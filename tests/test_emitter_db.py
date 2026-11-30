import hashlib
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

SITE_COLUMNS = [
    "site_id", "label", "system_id", "designator", "system_name", "category",
    "lat", "lon", "threat_range_km", "eob_ids", "region_id",
    "antenna_height_m", "max_altitude_m",
]  # fmt: skip
EMITTER_COLUMNS = [
    "emitter_id", "system_id", "designator", "function", "label", "site_count", "eob_ids",
]  # fmt: skip
INTERCEPT_COLUMNS = [
    "intercept_id",
    "mode_id",
    "rf_mhz",
    "pw_us",
    "pri_us",
    "amplitude_dbm",
]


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


def test_eobs():
    frame = emitter_db.eobs("germany")
    assert list(frame["eob_id"]) == ALL_EOBS
    assert list(frame.columns) == [
        "eob_id",
        "label",
        "description",
        "site_count",
        "system_count",
        "region_id",
    ]
    assert frame["system_count"].between(4, 7).all()
    assert frame["system_count"].nunique() > 1


def test_sites_columns_and_eob_tuples():
    frame = emitter_db.sites(region_id="germany")
    assert list(frame.columns) == SITE_COLUMNS
    assert frame["site_id"].is_unique
    assert all(isinstance(t, tuple) for t in frame["eob_ids"])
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
    assert (frame["threat_range_km"] >= 0).all()
    assert (frame[frame["category"] == "Early warning"]["threat_range_km"] == 0).all()
    long_range = frame[frame["category"] == "Long-range SAM"]
    assert 1 <= len(long_range) <= 2


def test_emitters_and_modes():
    frame = emitter_db.emitters(["EOB-S", "EOB-N"])
    assert list(frame.columns) == EMITTER_COLUMNS
    assert all(set(t) <= {"EOB-S", "EOB-N"} for t in frame["eob_ids"])
    assert (frame["site_count"] >= 1).all()
    modes = emitter_db.query_modes(ALL_EOBS)
    assert list(modes.columns) == emitter_db.MODE_COLUMNS
    assert len(modes) == 56
    assert modes["eob_ids"].map(lambda t: isinstance(t, tuple)).all()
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
    assert list(points.columns) == INTERCEPT_COLUMNS
    assert set(points["mode_id"]) == set(modes["mode_id"])
    sample = emitter_db.intercepts(["SA6-FC-TRK"])
    assert 60 <= len(sample) <= 150
    assert (sample[["rf_mhz", "pw_us", "pri_us"]] > 0).all().all()


@pytest.mark.parametrize(
    "call",
    [
        lambda: emitter_db.sites([]),
        lambda: emitter_db.emitters([]),
        lambda: emitter_db.emitters(["EOB-X"]),
        lambda: emitter_db.query_modes([]),
        lambda: emitter_db.query_modes(ALL_EOBS, []),
        lambda: emitter_db.query_modes(["EOB-X"]),
        lambda: emitter_db.intercepts([]),
        lambda: emitter_db.intercepts(["nope"]),
    ],
)
def test_empty_inputs_keep_columns(call):
    frame = call()
    assert frame.empty
    assert len(frame.columns) > 0


def test_empty_frames_have_contract_columns():
    assert list(emitter_db.sites([]).columns) == SITE_COLUMNS
    assert list(emitter_db.emitters([]).columns) == EMITTER_COLUMNS
    assert list(emitter_db.query_modes([]).columns) == emitter_db.MODE_COLUMNS
    assert list(emitter_db.intercepts([]).columns) == INTERCEPT_COLUMNS


def test_bounds_include_all_intercepts_with_padding():
    modes = emitter_db.query_modes(ALL_EOBS)
    points = emitter_db.intercepts(modes["mode_id"])
    grouped = points.groupby("mode_id")
    for row in modes.itertuples():
        g = grouped.get_group(row.mode_id)
        assert row.rf_min_mhz < g["rf_mhz"].min() and row.rf_max_mhz > g["rf_mhz"].max()
        assert row.pw_min_us < g["pw_us"].min() and row.pri_max_us > g["pri_us"].max()
        assert row.rf_min_mhz < row.rf_max_mhz


def test_overlap_targets():
    modes = emitter_db.query_modes(ALL_EOBS)
    points = emitter_db.intercepts(modes["mode_id"])
    raw = ambiguous_pairs(modes)
    cleaned = ambiguous_pairs(cleaned_modes(modes, points))
    assert raw >= 20
    assert cleaned >= 3
    assert cleaned <= raw * 0.5
    for eob in ALL_EOBS:
        assert 3 <= ambiguous_pairs(emitter_db.query_modes([eob])) <= 70, eob


def test_sites_inside_conservative_germany():
    frame = emitter_db.sites(region_id="germany")
    for row in frame.itertuples():
        assert builder.point_in_polygon(row.lat, row.lon), row.site_id
    assert not builder.point_in_polygon(53.5, 6.0)  # open sea / Netherlands
    assert not builder.point_in_polygon(48.0, 2.0)  # France
    assert 20 <= len(builder.GERMANY_CORE) <= 30


def test_each_eob_has_four_systems():
    for eob in ALL_EOBS:
        assert emitter_db.sites([eob])["system_id"].nunique() >= 4, eob


def test_eob_system_sets_differ():
    sets = {e: frozenset(emitter_db.sites([e])["system_id"]) for e in ALL_EOBS}
    assert len(set(sets.values())) == len(ALL_EOBS)
    assert len({len(v) for v in sets.values()}) > 1
    assert all(4 <= len(v) <= 7 for v in sets.values())
    everything = set(emitter_db.sites(region_id="germany")["system_id"])
    assert everything == set().union(*sets.values())
    assert len(everything) == 11
    for system in ("sa20", "sa21"):
        assert sum(system in v for v in sets.values()) == 1
    assert {e for e, v in sets.items() if "ews" in v or "ewv" in v} == {
        "EOB-N",
        "EOB-E",
    }


def _recommendation_actions(eob_ids, *, stale_first=False):
    modes = emitter_db.query_modes(eob_ids)
    points = emitter_db.intercepts(modes["mode_id"])
    steps = [("dedupe", {}), ("outliers", {}), ("tighten", {}), ("ambiguity", {})]
    if stale_first:
        steps.insert(0, ("stale", {}))
    result = pipeline.run(modes, points, steps)
    recs = pipeline.spectra_recommendations(result.prepared, result.intercepts)
    return recs["action"].value_counts().to_dict()


def test_spectra_can_narrow_and_flag():
    actions = _recommendation_actions(ALL_EOBS)
    assert actions.get("narrow", 0) >= 3
    assert actions.get("flag", 0) >= 1


@pytest.mark.parametrize("eob", ALL_EOBS)
def test_each_eob_has_a_narrowable_overlap(eob):
    assert _recommendation_actions([eob]).get("narrow", 0) >= 1


NEW_EOBS = ["EOB-KG1", "EOB-KG2", "EOB-RO1", "EOB-RO2", "EOB-BA1", "EOB-BA2"]
REGION_IDS = ["germany", "kaliningrad", "romania", "baltics"]
REGION_EOBS = {
    "germany": ALL_EOBS,
    "kaliningrad": ["EOB-KG1", "EOB-KG2"],
    "romania": ["EOB-RO1", "EOB-RO2"],
    "baltics": ["EOB-BA1", "EOB-BA2"],
}


def test_regions_api():
    frame = emitter_db.regions()
    assert list(frame.columns) == [
        "region_id", "label", "center_lat", "center_lon", "zoom",
        "focus_countries", "eob_count",
    ]  # fmt: skip
    assert list(frame["region_id"]) == REGION_IDS
    assert list(frame["eob_count"]) == [5, 2, 2, 2]
    assert all(isinstance(t, tuple) for t in frame["focus_countries"])
    assert frame.set_index("region_id").loc["kaliningrad", "focus_countries"] == (
        "RUS", "POL", "LTU",
    )  # fmt: skip
    assert frame["zoom"].gt(0).all()


def test_region_filtering():
    for region, eob_ids in REGION_EOBS.items():
        assert list(emitter_db.eobs(region)["eob_id"]) == eob_ids
        frame = emitter_db.sites(region_id=region)
        assert set(frame["region_id"]) == {region}
        assert {e for t in frame["eob_ids"] for e in t} == set(eob_ids)
    assert list(emitter_db.eobs()["eob_id"]) == ALL_EOBS + NEW_EOBS
    assert emitter_db.eobs("nowhere").empty
    assert emitter_db.sites(region_id="nowhere").empty
    both = emitter_db.sites(["EOB-N", "EOB-KG1"], region_id="germany")
    assert set(both["region_id"]) == {"germany"}
    assert all(t == ("EOB-N",) for t in both["eob_ids"])
    assert emitter_db.sites(["EOB-KG1"], region_id="germany").empty
    assert set(emitter_db.sites()["region_id"]) == set(REGION_IDS)


def test_every_eob_belongs_to_exactly_one_region():
    with emitter_db.open_db() as db:
        rows = db.execute(
            "SELECT e.eob_id, count(r.region_id) FROM eobs e "
            "LEFT JOIN regions r USING (region_id) GROUP BY e.eob_id"
        ).fetchall()
        assert all(n == 1 for _, n in rows)
        assert db.execute(
            "SELECT count(*) FROM (SELECT site_id FROM eob_sites JOIN eobs USING (eob_id) "
            "GROUP BY site_id HAVING count(DISTINCT region_id) > 1)"
        ).fetchone() == (0,)
    frame = emitter_db.eobs()
    assert frame["eob_id"].is_unique
    assert frame["region_id"].isin(REGION_IDS).all()


@pytest.mark.parametrize("eob", NEW_EOBS)
def test_new_eob_targets(eob):
    sites = emitter_db.sites([eob])
    assert 6 <= len(sites) <= 10
    assert 4 <= sites["system_id"].nunique() <= 6
    modes = emitter_db.query_modes([eob])
    assert ambiguous_pairs(modes) >= 3
    assert _recommendation_actions([eob]).get("narrow", 0) >= 1


def test_new_regions_layout():
    mixes = {
        e: frozenset(emitter_db.sites([e])["system_id"]) for e in ALL_EOBS + NEW_EOBS
    }
    assert len(set(mixes.values())) == len(mixes)
    for region in REGION_IDS[1:]:
        frame = emitter_db.sites(region_id=region)
        shared = frame[frame["eob_ids"].map(len) == 2]
        assert 1 <= len(shared) <= 2
        assert (frame["category"] == "Long-range SAM").sum() <= 1


def test_sites_inside_region_polygons_and_boxes():
    for row in emitter_db.sites().itertuples():
        assert builder.in_region(row.lat, row.lon, row.region_id), row.site_id
        for eob in row.eob_ids:
            la0, la1, lo0, lo1 = builder.EOB_BOXES[eob]
            assert la0 <= row.lat <= la1 and lo0 <= row.lon <= lo1, row.site_id
    # Water that must stay out of the new regions' polygons.
    assert not builder.in_region(54.95, 20.4, "kaliningrad")  # Curonian Lagoon area
    assert not builder.in_region(57.4, 23.8, "baltics")  # Gulf of Riga
    assert not builder.in_region(58.3, 27.6, "baltics")  # Lake Peipus
    assert not builder.in_region(44.5, 29.0, "romania")  # Black Sea / delta


def test_germany_results_unchanged_by_regions():
    modes = emitter_db.query_modes(ALL_EOBS)
    assert len(modes) == 56
    assert emitter_db.eobs("germany")["site_count"].tolist() == [9, 8, 9, 10, 9]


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
    lons = [p[0] for poly in polygons for p in poly[0]]
    lats = [p[1] for poly in polygons for p in poly[0]]
    for row in emitter_db.sites().itertuples():
        if not (
            min(lons) <= row.lon <= max(lons) and min(lats) <= row.lat <= max(lats)
        ):
            pytest.skip(f"countries.geojson does not cover {row.site_id}")
        assert any(_in_polygon(poly, row.lon, row.lat) for poly in polygons), (
            f"{row.site_id} ({row.lat}, {row.lon}) is not on land"
        )


# --- Data age, source reliability and system profiles (round 3) ---------------

AS_OF = pd.Timestamp("2026-06-11")
ALL_REGION_EOBS = ALL_EOBS + NEW_EOBS
# Round 3 intentionally moved the RF centre of two modes (see MODES in the builder);
# their RF values scale with the centre and nothing else changed. MOVED maps each to
# (old centre, new centre, old raw rf_min_mhz, old raw rf_max_mhz).
MOVED = {
    "SA17-MG-GDN": (12600, 13220, 9277.437, 15112.475),
    "SA22-TA-ACQ": (4650, 6020, 3499.934, 4818.163),
}
_NOT_MOVED = "mode_id NOT IN ('SA17-MG-GDN', 'SA22-TA-ACQ')"
_ONLY_MOVED = "mode_id IN ('SA17-MG-GDN', 'SA22-TA-ACQ')"
# SHA-256 over every value that existed before round 3 (systems, mode bounds,
# intercepts, sites, EOB memberships), apart from the moved modes; and over the
# non-RF values of the moved modes and their intercepts. Both were computed on the
# dataset before round 3 and match it exactly.
LEGACY_FINGERPRINT = "8b507ae631560ecae78df3016dd9608f0d8621711d8a266aa8db50635581ad2c"
MOVED_FINGERPRINT = "5181b57a6bfcefdca34984567c2a67c581468ec986fc7e9444f6699238c72d38"
LEGACY_QUERIES = [
    (
        "SELECT system_id, designator, name, category, threat_range_km FROM systems "
        "ORDER BY system_id"
    ),
    (
        "SELECT mode_id, emitter_id, mode, source, revision, rf_min_mhz, rf_max_mhz, "
        "pw_min_us, pw_max_us, pri_min_us, pri_max_us, erp_dbw, scan FROM modes "
        f"WHERE {_NOT_MOVED} ORDER BY mode_id"
    ),
    f"SELECT * FROM intercepts WHERE {_NOT_MOVED} ORDER BY intercept_id",
    "SELECT * FROM sites ORDER BY site_id",
    "SELECT * FROM eob_sites ORDER BY eob_id, site_id",
]
MOVED_QUERIES = [
    (
        "SELECT mode_id, pw_min_us, pw_max_us, pri_min_us, pri_max_us, erp_dbw "
        f"FROM modes WHERE {_ONLY_MOVED} ORDER BY mode_id"
    ),
    (
        "SELECT intercept_id, mode_id, pw_us, pri_us, amplitude_dbm FROM intercepts "
        f"WHERE {_ONLY_MOVED} ORDER BY intercept_id"
    ),
]


def _stale(modes: pd.DataFrame) -> pd.Series:
    age = AS_OF - pd.to_datetime(modes["last_observed"])
    return age.dt.days > builder.STALE_AFTER_DAYS


def _low_reliability(modes: pd.DataFrame) -> pd.Series:
    code = modes["source_reliability"]
    return code.str[0].isin(list("DEF")) | code.str[1].isin(list("456"))


def _fingerprint(db: sqlite3.Connection, queries: list[str]) -> str:
    digest = hashlib.sha256()
    for query in queries:
        for row in db.execute(query):
            digest.update(repr(row).encode())
    return digest.hexdigest()


def test_legacy_values_unchanged():
    with emitter_db.open_db() as db:
        assert _fingerprint(db, LEGACY_QUERIES) == LEGACY_FINGERPRINT
        assert _fingerprint(db, MOVED_QUERIES) == MOVED_FINGERPRINT
        rf = {m: (lo, hi) for m, lo, hi in db.execute(
            f"SELECT mode_id, rf_min_mhz, rf_max_mhz FROM modes WHERE {_ONLY_MOVED}"
        )}  # fmt: skip
    for mode_id, (old, new, old_lo, old_hi) in MOVED.items():
        assert rf[mode_id] == pytest.approx(
            (old_lo * new / old, old_hi * new / old), rel=1e-4
        )
    centres = {f"{m[0]}-{m[1]}": m[3] for m in builder.MODES}
    assert {m: centres[m] for m in MOVED} == {m: v[1] for m, v in MOVED.items()}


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
    assert len(modes) == 56
    dates = pd.to_datetime(modes["last_observed"], format="%Y-%m-%d")
    assert (dates <= AS_OF).all()
    assert modes["source_reliability"].str.fullmatch(r"[A-F][1-6]").all()
    assert 0.05 <= _stale(modes).mean() <= 0.15
    assert 0.05 <= _low_reliability(modes).mean() <= 0.12
    assert modes["source_reliability"].isin(["B2", "C2", "C3"]).mean() >= 0.6


@pytest.mark.parametrize("eob", ALL_REGION_EOBS)
def test_every_eob_has_a_stale_and_a_low_reliability_record(eob):
    modes = emitter_db.query_modes([eob])
    assert _stale(modes).any()
    assert _low_reliability(modes).any()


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


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("source_reliability", "G2"),
        ("source_reliability", "B7"),
        ("source_reliability", "b2"),
        ("source_reliability", "B22"),
        ("last_observed", "2026-02-30"),
        ("last_observed", "11.06.2026"),
        ("last_observed", "2026-6-1"),
    ],
)
def test_check_constraints_reject_bad_provenance(column, value):
    memory = sqlite3.connect(":memory:")
    builder.build(memory)
    with pytest.raises(sqlite3.IntegrityError):
        memory.execute(
            f"UPDATE modes SET {column} = ? WHERE mode_id = 'SA6-FC-TRK'", (value,)
        )


@pytest.mark.parametrize("eob", ALL_REGION_EOBS)
def test_stale_step_first_keeps_a_narrowable_overlap(eob):
    assert _recommendation_actions([eob], stale_first=True).get("narrow", 0) >= 1


def test_stale_step_first_all_eobs():
    actions = _recommendation_actions(ALL_REGION_EOBS, stale_first=True)
    assert actions.get("narrow", 0) >= 3
    assert actions.get("flag", 0) >= 1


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
