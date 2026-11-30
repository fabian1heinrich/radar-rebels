"""Shared test fixtures."""

import pandas as pd
import pytest

_MODES = pd.DataFrame(
    [
        ("m1", "SA-6", "SA-6 fire control", "Track", "Register A", 8000, 8400, 0.5, 1.2, 100, 300),
        ("m2", "SA-11", "SA-11 acquisition", "Search", "Register A", 8200, 8800, 0.8, 2.0, 200, 500),
        ("m3", "SA-11", "SA-11 guidance", "Track", "Register B", 9000, 9300, 0.3, 0.6, 50, 90),
        ("m4", "SA-8", "SA-8 acquisition", "Search", "Register A", 8300, 8500, 1.0, 1.5, 250, 400),
        ("m5", "SA-8", "SA-8 track", "Track", "Register B", 9500, 9800, 0.2, 0.4, 40, 80),
        ("m6", "SA-17", "SA-17 radar", "Search", "Register A", 3000, 3500, 5.0, 9.0, 800, 1200),
    ],
    columns=[
        "mode_id", "designator", "label", "mode", "source",
        "rf_min_mhz", "rf_max_mhz", "pw_min_us", "pw_max_us", "pri_min_us", "pri_max_us",
    ],
)  # fmt: skip
_MODES["eob_ids"] = [("EOB-N", "EOB-E")] * 6
_MODES["ambiguous_with"] = [("m2",), ("m1", "m4"), (), ("m2",), (), ()]

_PAIRS = pd.DataFrame(
    [
        ("m1", "m2", "SA-6", "SA-11", 1.0, 0.5, 0.5, 0.25, 8200, 8400, 0.8, 1.2, 200, 300),
        ("m2", "m4", "SA-11", "SA-8", 1.0, 0.8, 1.0, 0.8, 8300, 8500, 1.0, 1.5, 250, 400),
        ("m1", "m4", "SA-6", "SA-8", 0.5, 0.4, 0.3, 0.06, 8300, 8400, 1.0, 1.2, 250, 300),
    ],
    columns=[
        "left_mode_id", "right_mode_id", "left_designator", "right_designator",
        "rf_overlap", "pw_overlap", "pri_overlap", "score",
        "rf_min_mhz", "rf_max_mhz", "pw_min_us", "pw_max_us", "pri_min_us", "pri_max_us",
    ],
)  # fmt: skip


@pytest.fixture
def chart_modes():
    return _MODES.copy()


@pytest.fixture
def chart_pairs():
    return _PAIRS.copy()


def _drill_intercepts() -> pd.DataFrame:
    """Deterministic intercepts for m1 / m2: 450 inside the bounds each plus a few
    far outside (as if dropped by outlier removal)."""
    import numpy as np

    rng = np.random.default_rng(7)
    rows = []
    for mode_id, (rf, pw, pri) in {
        "m1": ((8000, 8400), (0.5, 1.2), (100, 300)),
        "m2": ((8200, 8800), (0.8, 2.0), (200, 500)),
    }.items():
        n = 450
        rows.append(
            pd.DataFrame(
                {
                    "mode_id": mode_id,
                    "rf_mhz": rng.uniform(*rf, n),
                    "pw_us": np.exp(rng.uniform(np.log(pw[0]), np.log(pw[1]), n)),
                    "pri_us": np.exp(rng.uniform(np.log(pri[0]), np.log(pri[1]), n)),
                    "amplitude_dbm": -60.0,
                }
            )
        )
        rows.append(
            pd.DataFrame(
                {
                    "mode_id": mode_id,
                    "rf_mhz": [rf[1] + 900.0, rf[0] - 700.0, rf[1] + 50.0],
                    "pw_us": [pw[1] * 4, pw[0] / 3, pw[1] * 1.0],
                    "pri_us": [pri[1] * 1.0, pri[0] * 1.0, pri[1] * 6],
                    "amplitude_dbm": -60.0,
                }
            )
        )
    out = pd.concat(rows, ignore_index=True)
    out.insert(0, "intercept_id", range(1, len(out) + 1))
    return out


@pytest.fixture
def drill_intercepts():
    return _drill_intercepts()


def _health_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Modes with injected problems and matching intercepts.

    h1: clean, h2: duplicate of h1 (Register B, stale, low reliability),
    h3: only 4 intercepts, h4: 20 % gross PW outliers, h5: no intercepts and
    an unreadable reliability code.
    """
    import numpy as np

    modes = pd.DataFrame(
        [
            ("h1", "E1", "SYS-A", "SA-6", "SA-6 fire control", "Track", "Register A", "2026-03-01", "B2"),
            ("h2", "E1", "SYS-A", "SA-6", "SA-6 fire control", "track", "Register B", "2023-01-15", "D4"),
            ("h3", "E2", "SYS-B", "SA-11", "SA-11 acquisition", "Search", "Register A", "2025-12-01", "C3"),
            ("h4", "E3", "SYS-C", "SA-8", "SA-8 track", "Track", "Register A", "2026-05-20", "C2"),
            ("h5", "E4", "SYS-D", "SA-15", "SA-15 search", "Search", "Register B", "2025-06-11", "??"),
        ],
        columns=[
            "mode_id", "emitter_id", "system_id", "designator", "label", "mode", "source",
            "last_observed", "source_reliability",
        ],
    )  # fmt: skip
    rng = np.random.default_rng(3)
    parts = []
    for mode_id, n in (("h1", 40), ("h2", 30), ("h3", 4), ("h4", 40)):
        pw = np.exp(np.linspace(-0.05, 0.05, n))  # evenly spread: no IQR outliers
        if mode_id == "h4":
            pw[:8] *= 40.0
        parts.append(
            pd.DataFrame(
                {
                    "mode_id": mode_id,
                    "rf_mhz": rng.normal(9000, 20, n),
                    "pw_us": pw,
                    "pri_us": np.exp(np.linspace(np.log(190), np.log(210), n)),
                    "amplitude_dbm": -55.0,
                }
            )
        )
    intercepts = pd.concat(parts, ignore_index=True)
    intercepts.insert(0, "intercept_id", range(1, len(intercepts) + 1))
    return modes, intercepts


@pytest.fixture
def health_frames():
    modes, intercepts = _health_frames()
    return modes.copy(), intercepts.copy()
