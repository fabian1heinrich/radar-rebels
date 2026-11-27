"""Local synthetic weather observations and the Feldatlas snapshot format."""

import hashlib
import hmac
import json
import math
import zlib
from collections.abc import Iterable
from itertools import combinations

import pandas as pd

PLANS = {
    "NORTH": "North Sea coast",
    "RHINE": "Rhine valley",
    "ALPINE": "Alpine foreland",
    "ELBE": "Elbe basin",
}
JOBS = {
    "calibrate": "Correct humidity bias",
    "trim": "Trim range outliers",
    "flag": "Flag shared ranges",
    "cirrus": "Cirrus Lens · simulated AI",
}
JOB_DETAILS = {
    "calibrate": "Subtract each probe’s synthetic calibration offset and bound humidity to 0–100%.",
    "trim": "Use the 10th and 90th percentiles of each station’s observations as display bounds.",
    "flag": "List peer stations whose temperature and humidity ranges both intersect.",
    "cirrus": "Generate a simulated quality note from the prepared humidity range using fixed rules.",
}

# Fictional sites and their fixture parameters: (ID, name, plan, latitude,
# longitude, relative-humidity offset, central air temperature, central RH).
_SITES = (
    ("NS-01", "Sylt dune", "NORTH", 54.90, 8.34, 1.5, 12.0, 84),
    ("NS-02", "Husum marsh", "NORTH", 54.47, 9.06, -1.0, 12.9, 82),
    ("NS-03", "Jade shore", "NORTH", 53.50, 8.14, 2.0, 15.0, 72),
    ("NS-04", "Emden polder", "NORTH", 53.36, 7.22, 0.5, 15.8, 70),
    ("RH-01", "Bonn meadow", "RHINE", 50.72, 7.11, -1.0, 17.5, 66),
    ("RH-02", "Koblenz terrace", "RHINE", 50.35, 7.60, 2.5, 18.8, 63),
    ("RH-03", "Mainz vineyard", "RHINE", 49.99, 8.22, 1.0, 20.5, 56),
    ("RH-04", "Speyer floodplain", "RHINE", 49.31, 8.47, -1.5, 19.2, 70),
    ("AF-01", "Kempten pasture", "ALPINE", 47.73, 10.30, 2.0, 12.8, 73),
    ("AF-02", "Murnau fen", "ALPINE", 47.66, 11.18, -2.0, 13.5, 77),
    ("AF-03", "Tegernsee shore", "ALPINE", 47.71, 11.75, 1.0, 11.8, 83),
    ("AF-04", "Chiemgau orchard", "ALPINE", 47.88, 12.43, 0.5, 15.6, 70),
    ("EB-01", "Dresden garden", "ELBE", 51.05, 13.78, -1.5, 19.2, 60),
    ("EB-02", "Dessau meadow", "ELBE", 51.84, 12.24, 1.5, 17.7, 65),
    ("EB-03", "Magdeburg levee", "ELBE", 52.14, 11.68, 2.0, 18.6, 61),
    ("EB-04", "Lauenburg bank", "ELBE", 53.37, 10.56, -0.5, 15.1, 74),
)

_SITE_COLUMNS = [
    "station_id",
    "station",
    "plan_id",
    "latitude",
    "longitude",
    "humidity_bias_pct",
]
_OBS_COLUMNS = [*_SITE_COLUMNS, "observed_at", "temperature_c", "humidity_pct"]
_RANGE_COLUMNS = [
    *_SITE_COLUMNS[:5],
    "sample_count",
    "temp_min",
    "temp_max",
    "humidity_min",
    "humidity_max",
    "overlap_with",
    "quality_note",
]
_DATASET = "feldatlas.synthetic-weather.2026-05.v1"
_MAGIC = b"WXOBS\x01"
_MAX_DOCUMENT_BYTES = 256_000


def _ordered(ids: Iterable[str], options: dict[str, str]) -> list[str]:
    selected = {ids} if isinstance(ids, str) else set(ids)
    if unknown := selected.difference(options):
        raise ValueError(f"Unknown selection: {', '.join(sorted(unknown))}")
    return [key for key in options if key in selected]


def catalog() -> pd.DataFrame:
    """Return an independent copy of the bundled station directory."""
    return pd.DataFrame([site[:6] for site in _SITES], columns=_SITE_COLUMNS)


def query(plan_ids: Iterable[str]) -> pd.DataFrame:
    """Read 48 deterministic, hourly spring observations per selected station."""
    selected = _ordered(plan_ids, PLANS)
    hours = pd.date_range("2026-05-12", periods=48, freq="h", tz="UTC")
    rows = []
    for index, site in enumerate(_SITES):
        if site[2] not in selected:
            continue
        bias, temperature, humidity = site[-3:]
        for hour, observed_at in enumerate(hours):
            cycle = math.sin(math.tau * (hour - 8) / 24)
            local = math.cos(math.tau * (hour + index) / 7)
            # Two transient samples make full and central ranges visibly different.
            transient = {5: -1, 38: 1}.get(hour, 0)
            air_c = temperature + 2.5 * cycle + 0.5 * local + 6 * transient
            rh_pct = humidity + bias - 5 * cycle + local - 13 * transient
            rows.append(
                (
                    *site[:6],
                    observed_at,
                    round(air_c, 1),
                    round(min(100, max(0, rh_pct)), 1),
                )
            )
    return pd.DataFrame(rows, columns=_OBS_COLUMNS)


def overlap_pairs(ranges: pd.DataFrame) -> list[tuple[str, str]]:
    """Find pairs whose rectangles share positive area on both weather axes."""
    pairs = []
    for a, b in combinations(
        ranges.sort_values("station_id").itertuples(index=False), 2
    ):
        if max(a.temp_min, b.temp_min) < min(a.temp_max, b.temp_max) and max(
            a.humidity_min, b.humidity_min
        ) < min(a.humidity_max, b.humidity_max):
            pairs.append((a.station_id, b.station_id))
    return pairs


def summarize(readings: pd.DataFrame, jobs: Iterable[str] = ()) -> pd.DataFrame:
    """Prepare weather display ranges without altering the source observations."""
    selected = _ordered(jobs, JOBS)
    lo, hi = (0.1, 0.9) if "trim" in selected else (0.0, 1.0)
    rows = []
    for _, group in readings.groupby("station_id", sort=False):
        humidity = group["humidity_pct"]
        if "calibrate" in selected:
            humidity = (humidity - group["humidity_bias_pct"]).clip(0, 100)
        temp_min, temp_max = group["temperature_c"].quantile([lo, hi])
        hum_min, hum_max = humidity.quantile([lo, hi])
        note = ""
        if "cirrus" in selected:
            if hum_max >= 90:
                note = "Upper range reaches 90% RH."
            elif hum_max - hum_min >= 20:
                note = "Humidity spread reaches 20 percentage points."
            else:
                note = "Humidity stays within a 20-point band."
        rows.append(
            (
                *group.iloc[0][_SITE_COLUMNS[:5]],
                len(group),
                round(temp_min, 2),
                round(temp_max, 2),
                round(hum_min, 2),
                round(hum_max, 2),
                "",
                note,
            )
        )
    result = pd.DataFrame(rows, columns=_RANGE_COLUMNS)
    if "flag" in selected:
        peers = {station_id: [] for station_id in result["station_id"]}
        for a, b in overlap_pairs(result):
            peers[a].append(b)
            peers[b].append(a)
        result["overlap_with"] = [
            ", ".join(peers[station_id]) for station_id in result["station_id"]
        ]
    result.attrs["jobs"] = selected
    result.attrs["coverage_utc"] = (
        [
            readings["observed_at"].min().isoformat(),
            readings["observed_at"].max().isoformat(),
        ]
        if not readings.empty
        else []
    )
    return result


def export_snapshot(
    plan_ids: Iterable[str], jobs: Iterable[str], ranges: pd.DataFrame
) -> bytes:
    """Encode the prepared station summaries into a versioned WXOBS desktop snapshot."""
    plans = _ordered(plan_ids, PLANS)
    selected_jobs = _ordered(jobs, JOBS)
    if not plans or ranges.empty:
        raise ValueError("Select and query at least one collection plan before export.")
    expected_ids = {site[0] for site in _SITES if site[2] in plans}
    if (
        set(ranges["station_id"]) != expected_ids
        or ranges["station_id"].duplicated().any()
    ):
        raise ValueError(
            "Prepared weather stations do not match the selected collection plans."
        )
    if ranges.attrs.get("jobs") != selected_jobs:
        raise ValueError("Run the selected jobs before exporting their results.")
    document = {
        "format": "WXOBS",
        "version": 1,
        "dataset": _DATASET,
        "source": "Synthetic hourly German weather observations.",
        "coverage_utc": ranges.attrs["coverage_utc"],
        "units": {
            "temperature": "°C",
            "humidity": "% RH",
            "latitude": "°N",
            "longitude": "°E",
        },
        "plans": [{"id": p, "name": PLANS[p]} for p in plans],
        "jobs": [
            {"id": j, "name": JOBS[j], "method": JOB_DETAILS[j]} for j in selected_jobs
        ],
        "stations": ranges[_RANGE_COLUMNS]
        .sort_values("station_id")
        .to_dict(orient="records"),
    }
    raw = json.dumps(
        document, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    compressed = zlib.compress(raw, level=9)
    return _MAGIC + hashlib.sha256(compressed).digest() + compressed


def read_snapshot(data: bytes) -> dict:
    """Read a WXOBS v1 snapshot and validate its envelope and integrity digest."""
    offset = len(_MAGIC) + hashlib.sha256().digest_size
    if not data.startswith(_MAGIC) or len(data) <= offset:
        raise ValueError("Unrecognized WXOBS file or version.")
    digest = data[len(_MAGIC) : offset]
    compressed = data[offset:]
    if not hmac.compare_digest(digest, hashlib.sha256(compressed).digest()):
        raise ValueError("WXOBS checksum mismatch.")
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, max_length=_MAX_DOCUMENT_BYTES)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid or oversized WXOBS document.")
        document = json.loads(raw)
    except (zlib.error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Unreadable WXOBS document.") from exc
    if (
        not isinstance(document, dict)
        or document.get("format") != "WXOBS"
        or document.get("version") != 1
    ):
        raise ValueError("Invalid WXOBS document header.")
    return document
