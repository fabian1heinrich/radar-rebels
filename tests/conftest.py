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
