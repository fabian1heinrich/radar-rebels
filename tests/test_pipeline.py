import hashlib
import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from radar_rebels import pipeline as pl

BOUNDS = [
    "rf_min_mhz",
    "rf_max_mhz",
    "pw_min_us",
    "pw_max_us",
    "pri_min_us",
    "pri_max_us",
]


def mode_row(
    mode_id,
    system,
    emitter,
    name,
    rf,
    pw=(1.0, 2.0),
    pri=(100.0, 200.0),
    rev=1,
    source="Register A",
):
    return {
        "mode_id": mode_id,
        "emitter_id": emitter,
        "system_id": system,
        "designator": {"S1": "SA-6", "S2": "SA-8", "S3": "SA-11", "S4": "SA-15"}[
            system
        ],
        "label": f"{system} radar",
        "function": "Fire control",
        "mode": name,
        "source": source,
        "revision": rev,
        "rf_min_mhz": float(rf[0]),
        "rf_max_mhz": float(rf[1]),
        "pw_min_us": pw[0],
        "pw_max_us": pw[1],
        "pri_min_us": pri[0],
        "pri_max_us": pri[1],
    }


def make_intercepts(rows, seed=7, n=60):
    """Intercepts uniform inside each mode's bounds, with 1 spurious outlier for M04."""
    rng = np.random.default_rng(seed)
    out = []
    for r in rows:
        rf_hi = r["rf_max_mhz"]
        if r["mode_id"] == "M01":  # a few intercepts reach the register maximum
            rf = np.append(rng.uniform(1000, 1080, n - 2), [1100.0, 1100.0])
        else:
            rf = rng.uniform(r["rf_min_mhz"], rf_hi, n)
        pw = rng.uniform(r["pw_min_us"], r["pw_max_us"], n)
        pri = rng.uniform(r["pri_min_us"], r["pri_max_us"], n)
        for a, b, c in zip(rf, pw, pri, strict=True):
            out.append(
                {
                    "mode_id": r["mode_id"],
                    "rf_mhz": a,
                    "pw_us": b,
                    "pri_us": c,
                    "amplitude_dbm": -50.0,
                }
            )
    df = pd.DataFrame(out)
    df.insert(0, "intercept_id", range(len(df)))
    return df


@pytest.fixture
def fixture():
    rows = [
        mode_row("M01", "S1", "E1", "Search", (1000, 1100), rev=1, source="Register A"),
        mode_row("M02", "S1", "E1", "Search", (1005, 1110), rev=2, source="Register B"),
        mode_row("M03", "S2", "E2", "Track", (1090, 1200)),
        mode_row("M04", "S3", "E3", "Search", (3000, 3100)),
        mode_row("M05", "S4", "E4", "Search", (3050, 3150)),
        mode_row("M06", "S1", "E5", "Track", (1000, 1100)),  # same system as M01/M02
        mode_row("M07", "S4", "E4", "Track", (12000, 12100)),
    ]
    modes = pd.DataFrame(rows)
    inter = make_intercepts(rows)
    # inject one spurious outlier into M04 and widen its register bounds to include it
    inter.loc[inter["mode_id"].eq("M04").idxmax(), "rf_mhz"] = 9000.0
    modes.loc[modes["mode_id"] == "M04", "rf_max_mhz"] = 9000.0
    return modes, inter


def test_overlap_math_hand_computed():
    modes = pd.DataFrame(
        [
            mode_row("A", "S1", "E1", "x", (1000, 1100), pw=(1, 3), pri=(100, 200)),
            mode_row("B", "S2", "E2", "x", (1090, 1200), pw=(2, 4), pri=(150, 400)),
        ]
    )
    p = pl.overlap_pairs(modes)
    assert len(p) == 1
    r = p.iloc[0]
    assert r["left_mode_id"] == "A" and r["right_mode_id"] == "B"
    assert r["rf_overlap"] == pytest.approx(10 / 100)
    assert r["pw_overlap"] == pytest.approx(1 / 2)
    assert r["pri_overlap"] == pytest.approx(50 / 100)
    assert r["score"] == pytest.approx(0.1 * 0.5 * 0.5)
    assert (r["rf_min_mhz"], r["rf_max_mhz"]) == (1090, 1100)
    assert (r["pw_min_us"], r["pw_max_us"]) == (2, 3)
    assert (r["pri_min_us"], r["pri_max_us"]) == (150, 200)
    assert pl.overlap_pairs(modes, threshold=0.05).empty


def test_same_system_pairs_ignored(fixture):
    modes, _ = fixture
    p = pl.overlap_pairs(modes)
    systems = dict(zip(modes["mode_id"], modes["system_id"], strict=True))
    assert len(p)
    assert all(
        systems[a] != systems[b]
        for a, b in zip(p["left_mode_id"], p["right_mode_id"], strict=True)
    )
    assert not ((p["left_mode_id"] == "M01") & (p["right_mode_id"] == "M06")).any()
    assert (p["left_mode_id"] < p["right_mode_id"]).all()
    assert p["score"].is_monotonic_decreasing


def test_metrics_plain_types(fixture):
    m = pl.metrics(fixture[0])
    assert m["modes"] == 7 and m["systems"] == 4 and m["emitters"] == 5
    assert all(type(v) in (int, float) for v in m.values())
    assert m["systems_in_conflict"] == 4


def test_dedupe_merges_and_remaps(fixture):
    modes, inter = fixture
    out = pl.dedupe(modes, inter)
    assert len(out.modes) == 6
    kept = out.modes.set_index("mode_id").loc["M02"]
    assert "M01" not in set(out.modes["mode_id"])
    assert (kept["rf_min_mhz"], kept["rf_max_mhz"]) == (1000, 1110)
    assert kept["source"] == "Register A + Register B"
    assert kept["merged_from"] == ("M01",)
    assert out.modes.set_index("mode_id").loc["M03", "merged_from"] == ()
    assert "M01" not in set(out.intercepts["mode_id"])
    assert (out.intercepts["mode_id"] == "M02").sum() == 120
    assert len(out.intercepts) == len(inter)
    assert len(out.details) == 1


def test_dedupe_respects_rf_gap(fixture):
    modes, inter = fixture
    far = modes.copy()
    far.loc[far["mode_id"] == "M02", ["rf_min_mhz", "rf_max_mhz"]] = [2000, 2100]
    assert len(pl.dedupe(far, inter, rf_gap_mhz=50).modes) == 7
    assert len(pl.dedupe(far, inter, rf_gap_mhz=5000).modes) == 6


def test_outliers_removed_and_bounds_shrink(fixture):
    modes, inter = fixture
    out = pl.outliers(modes, inter)
    m = out.modes.set_index("mode_id")
    assert m.loc["M04", "rf_max_mhz"] < 3200
    assert m.loc["M04", "intercepts_removed"] >= 1
    assert len(out.intercepts) < len(inter)
    assert (out.intercepts["rf_mhz"] != 9000.0).all()
    kept = out.intercepts[out.intercepts["mode_id"] == "M04"]
    assert m.loc["M04", "rf_max_mhz"] == pytest.approx(kept["rf_mhz"].max(), abs=1e-3)
    assert m.loc["M04", "intercepts_kept"] == len(kept)
    assert "Removed" in out.summary


def test_few_intercepts_keep_register_bounds(fixture):
    modes, inter = fixture
    inter = inter[~((inter["mode_id"] == "M05") & (inter["intercept_id"] % 60 > 3))]
    for job in (pl.outliers, pl.tighten):
        out = job(modes, inter)
        m5 = out.modes.set_index("mode_id").loc["M05"]
        assert (m5["rf_min_mhz"], m5["rf_max_mhz"]) == (3050, 3150)
        assert "register bounds kept" in " ".join(out.details["note"])


def test_tighten_percentiles(fixture):
    modes, inter = fixture
    out = pl.tighten(modes, inter, lower=10, upper=90)
    x = inter.loc[inter["mode_id"] == "M03", "rf_mhz"]
    m3 = out.modes.set_index("mode_id").loc["M03"]
    assert m3["rf_min_mhz"] == pytest.approx(np.percentile(x, 10))
    assert m3["rf_max_mhz"] == pytest.approx(np.percentile(x, 90))
    assert m3["rf_max_mhz"] - m3["rf_min_mhz"] < 110 * 0.9
    with pytest.raises(ValueError):
        pl.tighten(modes, inter, lower=90, upper=10)


def test_ambiguity_columns(fixture):
    modes, inter = fixture
    out = pl.ambiguity(modes, inter)
    m = out.modes.set_index("mode_id")
    assert m.loc["M01", "ambiguous"]
    assert "M03" in m.loc["M01", "ambiguous_with"]
    assert m.loc["M01", "ambiguity_score"] == pytest.approx(0.1)
    assert not m.loc["M07", "ambiguous"] and m.loc["M07", "ambiguous_with"] == ()
    assert out.modes[BOUNDS].equals(modes[BOUNDS])


@pytest.fixture
def narrow_case():
    rows = [
        mode_row("M01", "S1", "E1", "Search", (1000, 1100)),
        mode_row("M03", "S2", "E2", "Track", (1090, 1200)),
        mode_row("M04", "S3", "E3", "Search", (3000, 3100)),
    ]
    return pd.DataFrame(rows), make_intercepts(rows)


def test_recommendations_deterministic_and_shape(narrow_case):
    modes, inter = narrow_case
    a = pl.spectra_recommendations(modes, inter)
    b = pl.spectra_recommendations(modes, inter)
    pd.testing.assert_frame_equal(a, b)
    assert (a["expected_effect"].str.len() > 0).all()
    assert list(a.columns[:7]) == [
        "rec_id",
        "action",
        "mode_ids",
        "title",
        "rationale",
        "confidence",
        "pairs_resolved",
    ]
    assert list(a["rec_id"]) == [f"R{i:02d}" for i in range(1, len(a) + 1)]
    assert a["confidence"].is_monotonic_decreasing
    assert a["confidence"].between(0, 1).all()
    assert (a["action"] == "narrow").any()
    assert "SA-" in a.iloc[0]["rationale"]


def test_accept_narrow_reduces_pairs_reject_changes_nothing(narrow_case):
    modes, inter = narrow_case
    recs = pl.spectra_recommendations(modes, inter)
    rid = recs.loc[recs["action"] == "narrow", "rec_id"].iloc[0]
    before = len(pl.overlap_pairs(modes))
    accepted = pl.apply_recommendations(modes, inter, recs, [rid])
    assert len(pl.overlap_pairs(accepted.modes)) < before
    rejected = pl.apply_recommendations(modes, inter, recs, [])
    pd.testing.assert_frame_equal(rejected.modes, modes)
    with pytest.raises(ValueError):
        pl.apply_recommendations(modes, inter, recs, ["R99"])


def test_flag_sets_analyst_flag():
    rows = [
        mode_row("M01", "S1", "E1", "Search", (1000, 1100)),
        mode_row("M03", "S2", "E2", "Track", (1000, 1100)),
    ]
    modes, inter = pd.DataFrame(rows), make_intercepts(rows)
    recs = pl.spectra_recommendations(modes, inter)
    assert list(recs["action"]) == ["flag"]
    assert recs.iloc[0]["confidence"] == pytest.approx(0.95)
    assert recs.iloc[0]["expected_effect"].startswith("Kept as residual")
    out = pl.apply_recommendations(modes, inter, recs, ["R01"])
    assert out.modes["analyst_flag"].str.contains("Residual overlap").all()
    assert len(pl.overlap_pairs(out.modes)) == 1


def test_run_orders_steps_and_validates(fixture):
    modes, inter = fixture
    steps = [
        ("ambiguity", {}),
        ("tighten", {"lower": 10}),
        ("dedupe", {}),
        ("spectra", {}),
    ]
    res = pl.run(modes, inter, steps, accept="all", clock=lambda: 1.0)
    assert [s.job for s in res.log] == ["dedupe", "tighten", "ambiguity", "spectra"]
    assert res.log[1].params == {"percentiles": (10.0, 95.0)}  # legacy lower alias
    assert res.log[0].before["modes"] == 7 and res.log[0].after["modes"] == 6
    assert res.metrics_before["modes"] == 7 and res.metrics_after["modes"] == 6
    assert res.log[0].duration_ms == 0.0
    assert res.accepted == tuple(res.recommendations["rec_id"])
    assert res.metrics_after["ambiguous_pairs"] <= res.metrics_before["ambiguous_pairs"]
    assert len(res.pairs_after) == res.metrics_after["ambiguous_pairs"]
    with pytest.raises(ValueError, match="unknown job"):
        pl.run(modes, inter, [("nope", {})])
    with pytest.raises(ValueError, match="unknown parameter"):
        pl.run(modes, inter, [("tighten", {"bogus": 1})])
    with pytest.raises(ValueError):
        pl.run(modes, inter, [("spectra", {})], accept=["R99"])


def test_run_accept_none_changes_nothing_and_preview_matches(narrow_case):
    modes, inter = narrow_case
    steps = [("ambiguity", {}), ("spectra", {})]
    res = pl.run(modes, inter, steps)
    assert res.accepted == ()
    assert res.metrics_after["ambiguous_pairs"] == res.metrics_before["ambiguous_pairs"]
    prev = pl.preview_recommendations(modes, inter, steps)
    pd.testing.assert_frame_equal(prev, res.recommendations)
    done = pl.run(modes, inter, steps, accept=[prev["rec_id"].iloc[0]])
    assert (
        done.metrics_after["ambiguous_pairs"] < done.metrics_before["ambiguous_pairs"]
    )
    assert done.prepared["ambiguous"].sum() < res.prepared["ambiguous"].sum()


def test_manifest_hash_and_determinism(fixture):
    modes, inter = fixture
    res = pl.run(
        modes, inter, [("dedupe", {}), ("ambiguity", {}), ("spectra", {})], accept="all"
    )
    csv = pl.csv_bytes(res.prepared)
    assert csv == pl.csv_bytes(res.prepared)
    assert b" / " in csv or "merged_from" in csv.decode()
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    kw = dict(  # noqa: C408
        dataset={"dataset_version": "t1", "sha256": "abc"},
        scope={"eob_ids": ["EOB-N"]},
        result=res,
        prepared_csv=csv,
        operator="op",
        app_version="0.1.0",
        now=now,
    )
    m = pl.build_manifest(run_id="RUN1", **kw)
    assert m["schema"] == "radar-rebels/manifest/v2"
    assert m["classification"] == "SYNTHETIC / UNCLASSIFIED"
    assert m["created_utc"] == "2026-01-02T03:04:05Z"
    assert m["outputs"]["prepared_csv"]["sha256"] == hashlib.sha256(csv).hexdigest()
    assert m["outputs"]["prepared_csv"]["bytes"] == len(csv)
    assert m["outputs"]["prepared_csv"]["rows"] == len(res.prepared)
    assert m["scope"] == {
        "region_id": None,
        "eob_ids": ["EOB-N"],
        "query_origin": "selection",
        "custom_sql": None,
    }
    assert [s["job"] for s in m["steps"]] == ["dedupe", "ambiguity", "spectra"]
    assert [s["version"] for s in m["steps"]] == ["2", "1", "1"]
    assert m["ai"]["engine"] == "SPECTRA (simulated)"
    assert m["ai"]["accepted"] == list(res.accepted) and m["ai"]["rejected"] == []
    assert m["source"] == {"dataset_version": "t1", "sha256": "abc"}
    assert m["overrides"] == []
    cfg = m["config"]
    assert [s["job"] for s in cfg["steps"]] == ["dedupe", "ambiguity", "spectra"]
    assert cfg["spectra_accept"] == list(res.accepted)
    assert cfg["operator"] == "op" and cfg["scope"]["eob_ids"] == ["EOB-N"]
    b1 = pl.manifest_bytes(m)
    assert b1 == pl.manifest_bytes(pl.build_manifest(run_id="RUN1", **kw))
    assert b1.endswith(b"\n") and json.loads(b1)["run_id"] == "RUN1"
    auto1 = pl.build_manifest(**kw)["run_id"]
    assert auto1 == pl.build_manifest(**kw)["run_id"]
    assert (
        auto1
        != pl.build_manifest(**{**kw, "now": datetime(2027, 1, 1, tzinfo=UTC)})[
            "run_id"
        ]
    )


def test_overlap_fast_for_100_modes():
    rng = np.random.default_rng(1)
    rows = []
    for i in range(100):
        lo = rng.uniform(1000, 2000)
        rows.append(
            mode_row(
                f"M{i:03d}", "S1" if i % 4 == 0 else "S2", f"E{i}", "x", (lo, lo + 200)
            )
        )
    assert len(pl.overlap_pairs(pd.DataFrame(rows))) > 0


def test_preview_then_run_accept_subset_same_ids(fixture):
    modes, inter = fixture
    steps = [("dedupe", {}), ("outliers", {}), ("ambiguity", {}), ("spectra", {})]
    prev = pl.preview_recommendations(modes, inter, steps)
    assert len(prev)
    pick = list(prev["rec_id"][::2])
    res = pl.run(modes, inter, list(reversed(steps)), accept=pick)
    assert list(res.recommendations["rec_id"]) == list(prev["rec_id"])
    assert res.accepted == tuple(pick)


# ------------------------------------------------- v2: stale, dedupe, overrides


def quality(modes, values):
    """Add last_observed / source_reliability columns: {mode_id: (date, code)}."""
    out = modes.copy()
    out["last_observed"] = out["mode_id"].map(lambda m: values[m][0])
    out["source_reliability"] = out["mode_id"].map(lambda m: values[m][1])
    return out


QUALITY = {
    "M01": ("2026-05-01", "B2"),
    "M02": ("2023-01-10", "D2"),  # stale and low reliability
    "M03": ("2026-01-01", "C4"),  # digit worse than 3
    "M04": ("2025-06-11", "A1"),
    "M05": (None, "C3"),
    "M06": ("2024-06-12", "c3"),  # 729 days: not stale; lower-case code is fine
    "M07": ("2026-06-01", "ZZ"),  # invalid code
}


def test_stale_flags_age_and_reliability(fixture):
    modes, inter = fixture
    modes = quality(modes, QUALITY)
    out = pl.stale(modes, inter, context={"as_of": "2026-06-11"})
    m = out.modes.set_index("mode_id")
    assert m.loc["M01", "age_days"] == 41 and not m.loc["M01", "stale"]
    assert m.loc["M02", "stale"] and m.loc["M02", "low_reliability"]
    assert m.loc["M06", "age_days"] == 729 and not m.loc["M06", "stale"]
    assert pd.isna(m.loc["M05", "age_days"]) and not m.loc["M05", "stale"]
    assert m.loc["M03", "low_reliability"] and not m.loc["M04", "low_reliability"]
    assert not m.loc["M06", "low_reliability"]
    assert m.loc["M07", "low_reliability"]
    assert "stale" in m.loc["M02", "quality_flag"]
    assert "D2 worse than C3" in m.loc["M02", "quality_flag"]
    assert m.loc["M04", "quality_flag"] == ""
    assert set(out.details["mode_id"]) == {"M02", "M03", "M07"}
    assert "2026-06-11" in out.summary
    strict = pl.stale(modes, inter, max_age_days=30, min_reliability="A1")
    # as_of defaults to the newest last_observed (2026-06-01)
    assert strict.modes.set_index("mode_id").loc["M01", "age_days"] == 31
    assert strict.modes["low_reliability"].sum() == 6


def test_stale_without_columns_degrades(fixture):
    modes, inter = fixture
    out = pl.stale(modes, inter)
    assert not out.modes["stale"].any() and not out.modes["low_reliability"].any()
    assert (out.modes["quality_flag"] == "").all()
    assert "no last_observed column" in out.summary
    assert "no source_reliability column" in out.summary
    assert out.details.empty
    res = pl.run(modes, inter, [("stale", {}), ("dedupe", {})])
    assert [s.job for s in res.log] == ["stale", "dedupe"]
    assert res.context == {"as_of": None}


def test_dedupe_prefers_clearly_better_record(fixture):
    modes, inter = fixture
    modes = quality(
        modes, {**QUALITY, "M01": ("2026-01-01", "B2"), "M02": ("2026-02-01", "C2")}
    )
    out = pl.dedupe(modes, inter)
    m = out.modes.set_index("mode_id")
    assert "M02" not in m.index  # M01 wins on the reliability letter despite revision
    assert (m.loc["M01", "rf_min_mhz"], m.loc["M01", "rf_max_mhz"]) == (1000, 1100)
    assert m.loc["M01", "merged_from"] == ("M02",)
    assert m.loc["M01", "merge_basis"].startswith("preferred M01: better source")
    assert m.loc["M01", "source"] == "Register A"
    assert m.loc["M03", "merge_basis"] == ""
    assert "M02" not in set(out.intercepts["mode_id"])
    assert (out.intercepts["mode_id"] == "M01").sum() == 60
    assert len(out.intercepts) == len(inter) - 60
    assert out.details.loc[0, "intercepts_dropped"] == 60
    assert "clearly better" in out.summary


def test_dedupe_same_letter_prefers_newer_and_unions(fixture):
    modes, inter = fixture
    modes = quality(
        modes, {**QUALITY, "M01": ("2026-03-01", "B3"), "M02": ("2025-01-01", "B2")}
    )
    out = pl.dedupe(modes, inter)
    m = out.modes.set_index("mode_id")
    assert "M01" not in m.index  # same letter: B2 beats B3 on the digit
    assert m.loc["M02", "merge_basis"] == "union"
    assert (m.loc["M02", "rf_min_mhz"], m.loc["M02", "rf_max_mhz"]) == (1000, 1110)
    assert len(out.intercepts) == len(inter)
    same = quality(
        modes, {**QUALITY, "M01": ("2026-03-01", "B2"), "M02": ("2025-01-01", "B2")}
    )
    assert "M01" in set(pl.dedupe(same, inter).modes["mode_id"])  # newer wins


def test_dedupe_drops_stale_duplicate_after_stale_job(fixture):
    modes, inter = fixture
    modes = quality(
        modes, {**QUALITY, "M01": ("2020-01-01", "B2"), "M02": ("2026-06-01", "B2")}
    )
    res = pl.run(modes, inter, [("dedupe", {}), ("stale", {})])
    kept = res.prepared.set_index("mode_id").loc["M02"]
    assert kept["merge_basis"] == "preferred M02: M01 is stale"
    assert (kept["rf_min_mhz"], kept["rf_max_mhz"]) == (1005, 1110)
    assert res.context["as_of"] == "2026-06-01"


def test_overrides_apply_and_recompute_ambiguity(fixture):
    modes, inter = fixture
    amb = pl.ambiguity(modes, inter).modes
    assert amb.set_index("mode_id").loc["M01", "ambiguous"]
    ovs = [
        pl.Override("M03", "rf_min_mhz", 1150.0, "Analyst review"),
        pl.Override("M02", "rf_max_mhz", 1080, "Analyst review"),
        pl.Override("M01", "rf_max_mhz", 1080, "Re-measured"),
    ]
    out = pl.apply_overrides(amb, inter, ovs)
    m = out.modes.set_index("mode_id")
    assert m.loc["M03", "rf_min_mhz"] == 1150.0
    assert not m.loc["M03", "ambiguous"] and m.loc["M03", "ambiguous_with"] == ()
    assert m.loc["M01", "analyst_override"] == "rf_max_mhz 1100 → 1080 (Re-measured)"
    assert m.loc["M07", "analyst_override"] == ""
    assert list(out.details.columns) == [
        "mode_id",
        "field",
        "before",
        "after",
        "reason",
    ]
    assert len(out.details) == 3 and "3 analyst overrides" in out.summary


@pytest.mark.parametrize(
    ("override", "message"),
    [
        (("M99", "rf_min_mhz", 1.0, "x"), "unknown mode"),
        (("M01", "rf_min_mhz", 2000.0, "x"), ">="),
        (("M01", "rf_min_mhz", 1.0, "  "), "reason"),
        (("M01", "erp_dbw", 1.0, "x"), "must be one of"),
        (("M01", "rf_min_mhz", float("nan"), "x"), "finite"),
    ],
)
def test_override_validation(fixture, override, message):
    modes, inter = fixture
    with pytest.raises(ValueError, match=message):
        pl.apply_overrides(modes, inter, [dict(zip(OV_KEYS, override, strict=True))])


OV_KEYS = ("mode_id", "field", "value", "reason")


def test_run_applies_overrides_last_and_records_them(fixture):
    modes, inter = fixture
    ov = pl.Override("M02", "pw_max_us", 1.5, "Analyst review")
    steps = [("dedupe", {}), ("ambiguity", {})]
    res = pl.run(modes, inter, steps, overrides=[ov], clock=lambda: 1.0)
    assert [s.job for s in res.log] == ["dedupe", "ambiguity", "overrides"]
    last = res.log[-1]
    assert last.name == "Analyst overrides" and last.version == "1"
    assert last.before == res.log[-2].after
    assert res.prepared.set_index("mode_id").loc["M02", "pw_max_us"] == 1.5
    assert res.overrides == (ov,)
    with pytest.raises(ValueError, match="unknown mode"):
        pl.run(
            modes, inter, steps, overrides=[pl.Override("M01", "pw_max_us", 1.5, "x")]
        )
    skipped = pl.run(
        modes,
        inter,
        steps,
        overrides=[pl.Override("M01", "pw_max_us", 1.5, "x"), ov],
        missing_overrides="skip",
    )
    assert skipped.overrides == (ov,)
    csv = pl.csv_bytes(res.prepared)
    m = pl.build_manifest(
        dataset={"sha256": "abc"},
        scope={"eob_ids": ["EOB-N"]},
        result=res,
        prepared_csv=csv,
        app_version="t",
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert m["overrides"] == [
        {
            "mode_id": "M02",
            "field": "pw_max_us",
            "value": 1.5,
            "reason": "Analyst review",
        }
    ]
    assert m["config"]["overrides"] == m["overrides"]
    assert m["steps"][-1]["job"] == "overrides"


def test_manifest_records_emitter_ids_for_custom_sql(fixture):
    modes, inter = fixture
    res = pl.run(modes.iloc[::-1], inter, [("ambiguity", {})])
    kw = dict(  # noqa: C408
        dataset={"sha256": "abc"},
        result=res,
        prepared_csv=pl.csv_bytes(res.prepared),
        app_version="t",
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    sql = pl.build_manifest(
        scope={"eob_ids": ["EOB-N"], "query_origin": "Custom SQL", "custom_sql": "S"},
        **kw,
    )
    assert sql["scope"]["emitter_ids"] == ["E4", "E5", "E3", "E2", "E1"]
    assert sql["config"]["scope"]["emitter_ids"] == sql["scope"]["emitter_ids"]
    explicit = pl.build_manifest(scope={"eob_ids": ["N"], "emitter_ids": ["E1"]}, **kw)
    assert explicit["scope"]["emitter_ids"] == ["E1"]
    with pytest.raises(TypeError):
        pl.build_manifest(**kw)
