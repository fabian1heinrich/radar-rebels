"""The swappable source layer: selection, the SQLite source, validation, facade."""

import hashlib
import shutil
import sqlite3

import pandas as pd
import pytest

from radar_rebels import emitter_db, sources
from radar_rebels.sources import (
    BUNDLED_DATABASE,
    DataContractError,
    EmitterSource,
    SQLiteSource,
    base,
    get_source,
    reset_source,
    validation,
)

ALL_EOBS = ["EOB-N", "EOB-E", "EOB-C", "EOB-W", "EOB-S"]


@pytest.fixture(autouse=True)
def _fresh_source(monkeypatch):
    monkeypatch.delenv(sources.ENV_VAR, raising=False)
    reset_source()
    yield
    reset_source()


@pytest.fixture
def db_copy(tmp_path):
    """A writable copy of the bundled database with one EOB relabelled."""
    path = tmp_path / "copy of emitters.sqlite"
    shutil.copyfile(BUNDLED_DATABASE, path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE eobs SET label = 'Copied Plain' WHERE eob_id = 'EOB-N'")
    return path


def _use(monkeypatch, spec: str) -> None:
    monkeypatch.setenv(sources.ENV_VAR, spec)
    reset_source()


# --- source selection ----------------------------------------------------------


def test_default_source_is_the_bundled_database():
    source = get_source()
    assert isinstance(source, SQLiteSource)
    assert isinstance(source, EmitterSource)
    assert source.path == BUNDLED_DATABASE == emitter_db.DATABASE.resolve()
    assert get_source() is source
    reset_source()
    assert get_source() is not source


def test_env_points_to_another_sqlite_file(monkeypatch, db_copy):
    _use(monkeypatch, f"sqlite://{db_copy.as_posix()}")
    assert get_source().path == db_copy.resolve()
    assert emitter_db.eobs("germany").set_index("eob_id").at["EOB-N", "label"] == (
        "Copied Plain"
    )
    info = emitter_db.dataset_info()
    assert info["sha256"] == hashlib.sha256(db_copy.read_bytes()).hexdigest()
    assert info["sha256"] != hashlib.sha256(BUNDLED_DATABASE.read_bytes()).hexdigest()
    with emitter_db.open_db() as db:
        assert db.execute(
            "SELECT label FROM eobs WHERE eob_id = 'EOB-N'"
        ).fetchone() == ("Copied Plain",)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE meta SET value = 'x'")
    assert len(emitter_db.query_modes(ALL_EOBS)) == 56


def test_percent_encoded_path(monkeypatch, db_copy):
    _use(monkeypatch, "sqlite://" + db_copy.as_posix().replace(" ", "%20"))
    assert get_source().path == db_copy.resolve()


@pytest.mark.parametrize(
    "spec",
    [
        "postgresql://user@host/emitters",  # unknown scheme
        "/abs/path/emitters.sqlite",  # no scheme
        "sqlite://relative/emitters.sqlite",  # host part
        "sqlite:relative.sqlite",  # relative path
        "sqlite:///",  # root is not a file
    ],
)
def test_unsupported_spec_fails_clearly(monkeypatch, spec):
    _use(monkeypatch, spec)
    with pytest.raises(ValueError, match=r"RADAR_REBELS_SOURCE.*sqlite:///"):
        get_source()
    with pytest.raises(ValueError, match="Supported"):
        emitter_db.eobs()


def test_missing_sqlite_file_fails_clearly(monkeypatch, tmp_path):
    _use(monkeypatch, f"sqlite://{(tmp_path / 'nope.sqlite').as_posix()}")
    with pytest.raises(FileNotFoundError, match="nope.sqlite"):
        get_source()


def test_blank_env_means_bundled(monkeypatch):
    _use(monkeypatch, "  ")
    assert get_source().path == BUNDLED_DATABASE


# --- facade --------------------------------------------------------------------


def test_facade_matches_the_sqlite_source():
    source = SQLiteSource()
    pd.testing.assert_frame_equal(emitter_db.regions(), source.regions())
    pd.testing.assert_frame_equal(emitter_db.sites(), source.sites())
    pd.testing.assert_frame_equal(
        emitter_db.query_modes(ALL_EOBS), source.query_modes(ALL_EOBS)
    )


class _FakeSource:
    """A non-SQLite source built from the SQLite frames, with per-method overrides."""

    def __init__(self, **overrides):
        self._real = SQLiteSource()
        self._overrides = overrides

    def _call(self, name, *args, **kwargs):
        method = self._overrides.get(name, getattr(self._real, name))
        return method(*args, **kwargs)

    def regions(self):
        return self._call("regions")

    def eobs(self, region_id=None):
        return self._call("eobs", region_id)

    def sites(self, eob_ids=None, *, region_id=None):
        return self._call("sites", eob_ids, region_id=region_id)

    def emitters(self, eob_ids):
        return self._call("emitters", eob_ids)

    def query_modes(self, eob_ids, emitter_ids=None):
        return self._call("query_modes", eob_ids, emitter_ids)

    def intercepts(self, mode_ids):
        return self._call("intercepts", mode_ids)

    def dataset_info(self):
        return self._call("dataset_info")


def test_facade_rejects_a_bad_source(monkeypatch):
    modes = SQLiteSource().query_modes(ALL_EOBS)
    modes.loc[0, "source_reliability"] = "Z9"
    modes.loc[1, "rf_max_mhz"] = modes.loc[1, "rf_min_mhz"]
    fake = _FakeSource(
        query_modes=lambda eob_ids, emitter_ids=None: modes,
        dataset_info=lambda: {"classification": "SYNTHETIC / UNCLASSIFIED"},
    )
    assert isinstance(fake, EmitterSource)
    monkeypatch.setattr(emitter_db, "get_source", lambda: fake)
    with pytest.raises(DataContractError) as caught:
        emitter_db.query_modes(ALL_EOBS)
    assert len(caught.value.issues) == 2
    with pytest.raises(DataContractError, match="as_of"):
        emitter_db.dataset_info()
    with pytest.raises(TypeError, match="SQLite source"), emitter_db.open_db():
        pass


def test_facade_trims_extra_columns_and_reorders(monkeypatch):
    regions = SQLiteSource().regions()
    regions = regions[list(reversed(regions.columns))].assign(extra="x")
    monkeypatch.setattr(
        emitter_db, "get_source", lambda: _FakeSource(regions=lambda: regions)
    )
    assert list(emitter_db.regions().columns) == base.REGION_COLUMNS


def test_bad_rows_in_another_sqlite_file_are_caught(monkeypatch, db_copy):
    with sqlite3.connect(db_copy) as db:
        db.execute("PRAGMA ignore_check_constraints = ON")
        db.execute(
            "UPDATE modes SET source_reliability = 'G7' WHERE mode_id = 'SA6-FC-TRK'"
        )
        db.execute(
            "UPDATE modes SET last_observed = '2026-13-01' WHERE mode_id = 'SA6-FC-ILL'"
        )
        db.execute("UPDATE systems SET antenna_height_m = -1 WHERE system_id = 'sa6'")
    _use(monkeypatch, f"sqlite://{db_copy}")
    with pytest.raises(DataContractError) as caught:
        emitter_db.query_modes(ALL_EOBS)
    assert len(caught.value.issues) == 2
    assert "'SA6-FC-TRK'" in str(caught.value)
    assert "'SA6-FC-ILL'" in str(caught.value)
    with pytest.raises(DataContractError, match="antenna_height_m: not > 0"):
        emitter_db.sites()
    assert not emitter_db.regions().empty


# --- validation ----------------------------------------------------------------

_SOURCE = SQLiteSource()
GOOD = {
    "regions": _SOURCE.regions(),
    "eobs": _SOURCE.eobs(),
    "sites": _SOURCE.sites(),
    "emitters": _SOURCE.emitters(ALL_EOBS),
    "modes": _SOURCE.query_modes(ALL_EOBS),
    "intercepts": _SOURCE.intercepts(["SA6-FC-TRK", "SA6-FC-ILL"]),
}


def test_good_frames_pass():
    for kind, frame in GOOD.items():
        assert validation.check_frame(kind, frame) == [], kind
        assert validation.check_frame(kind, frame.iloc[0:0]) == [], kind
        columns = validation.SPECS[kind].columns
        assert validation.check_frame(kind, pd.DataFrame(columns=columns)) == [], kind


def _set(frame, row, column, value):
    frame = frame.copy()
    frame[column] = frame[column].astype(object)
    frame.at[frame.index[row], column] = value
    return frame


CORRUPTIONS = {
    "missing column": (
        "modes",
        lambda f: f.drop(columns="scan"),
        "missing column(s) scan",
    ),
    "min not < max": (
        "modes",
        lambda f: f.assign(pw_max_us=f["pw_min_us"]),
        "pw_min_us not < pw_max_us",
    ),
    "non-positive bound": (
        "modes",
        lambda f: f.assign(pri_min_us=-f["pri_min_us"]),
        "pri_min_us: not > 0",
    ),
    "impossible date": (
        "modes",
        lambda f: _set(f, 0, "last_observed", "2026-02-30"),
        "last_observed: not an ISO date",
    ),
    "bad reliability code": (
        "modes",
        lambda f: _set(f, 0, "source_reliability", "G2"),
        "source_reliability: not an admiralty code",
    ),
    "eob_ids not a tuple": (
        "sites",
        lambda f: f.assign(eob_ids=f["eob_ids"].map(list)),
        "eob_ids: not a non-empty tuple of strings",
    ),
    "duplicate ID": (
        "eobs",
        lambda f: pd.concat([f, f.iloc[:1]], ignore_index=True),
        "eob_id: duplicate ID",
    ),
    "missing value": (
        "sites",
        lambda f: _set(f, 0, "designator", None),
        "designator: missing value",
    ),
    "float revision": (
        "modes",
        lambda f: f.assign(revision=f["revision"].astype(float)),
        "revision: expected an integer dtype",
    ),
    "text coordinates": (
        "sites",
        lambda f: f.assign(lat=f["lat"].astype(str)),
        "lat: expected a numeric dtype",
    ),
    "latitude out of range": (
        "regions",
        lambda f: f.assign(center_lat=f["center_lat"] + 100),
        "center_lat: outside [-90, 90]",
    ),
    "not a DataFrame": ("eobs", lambda f: f.to_dict(), "expected a pandas DataFrame"),
}


@pytest.mark.parametrize("name", list(CORRUPTIONS))
def test_validation_catches_each_kind_of_bad_frame(name):
    kind, corrupt, message = CORRUPTIONS[name]
    with pytest.raises(DataContractError) as caught:
        validation.validate_frame(kind, corrupt(GOOD[kind]))
    assert any(message in issue for issue in caught.value.issues), caught.value.issues
    assert message in str(caught.value)


def test_validation_lists_every_issue():
    modes = GOOD["modes"].copy()
    modes = _set(modes, 0, "source_reliability", "X1")
    modes = _set(modes, 1, "last_observed", "yesterday")
    modes = modes.assign(eob_ids=modes["eob_ids"].map(list))
    modes.loc[2, "rf_min_mhz"] = modes.loc[2, "rf_max_mhz"] + 1
    modes.loc[3, "mode_id"] = modes.loc[4, "mode_id"]
    modes = modes.drop(columns="scan")
    issues = validation.check_frame("modes", modes)
    expected = [
        "missing column(s) scan",
        "source_reliability: not an admiralty code",
        "last_observed: not an ISO date",
        "eob_ids: not a non-empty tuple of strings in 56 row(s)",
        "rf_min_mhz not < rf_max_mhz in 1 row(s)",
        "mode_id: duplicate ID in 2 row(s)",
    ]
    assert len(issues) == len(expected), issues
    for message in expected:
        assert any(message in issue for issue in issues), (message, issues)
    with pytest.raises(DataContractError) as caught:
        validation.validate_frame("modes", modes)
    assert caught.value.issues == issues


def test_dataset_info_validation():
    good = SQLiteSource().dataset_info()
    assert validation.check_dataset_info(good) == []
    issues = validation.check_dataset_info(
        {"classification": "SYNTHETIC / UNCLASSIFIED", "as_of": "2026-02-30", "seed": 1}
    )
    assert "dataset_info: missing key 'dataset_version'" in issues
    assert "dataset_info: missing key 'sha256'" in issues
    assert "dataset_info['as_of']: not an ISO date: '2026-02-30'" in issues
    assert "dataset_info['seed']: expected a non-empty string, got 1" in issues
    assert len(issues) == 4
    assert validation.check_dataset_info(["not", "a", "dict"])


@pytest.mark.parametrize(
    ("value", "ok"),
    [("A1", True), ("F6", True), ("G1", False), ("A7", False), ("A12", False),
     ("a1", False), (None, False)],
)  # fmt: skip
def test_reliability_code(value, ok):
    assert validation.is_reliability_code(value) is ok


@pytest.mark.parametrize(
    ("value", "ok"),
    [("2024-02-29", True), ("2023-02-29", False), ("2026-6-11", False),
     ("2026-06-11T00:00", False), (None, False)],
)  # fmt: skip
def test_iso_date(value, ok):
    assert validation.is_iso_date(value) is ok
