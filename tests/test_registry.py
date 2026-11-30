import sys
from pathlib import Path

import pandas as pd
import pytest
from test_pipeline import make_intercepts, mode_row

from radar_rebels import pipeline as pl
from radar_rebels.pipeline import Param, registry

PLUGINS = Path(__file__).resolve().parent.parent / "examples" / "plugins"


def test_builtin_jobs_in_execution_order():
    assert list(pl.JOBS)[:6] == [
        "stale",
        "dedupe",
        "outliers",
        "tighten",
        "ambiguity",
        "spectra",
    ]
    for job in pl.JOBS.values():
        assert job.builtin and job.version and job.func is not None
        assert dict(job.defaults) == {p.key: p.default for p in job.params}
    assert pl.JOBS["dedupe"].version == "2"
    tighten = pl.JOBS["tighten"].param("percentiles")
    assert (tighten.kind, tighten.default, tighten.min, tighten.max) == (
        "range",
        (5.0, 95.0),
        0.0,
        100.0,
    )
    stale = pl.JOBS["stale"]
    assert stale.wants_context and not pl.JOBS["dedupe"].wants_context
    assert stale.param("min_reliability").choices[:3] == ("A1", "A2", "A3")


@pytest.mark.parametrize(
    ("param", "value", "expected"),
    [
        (Param("x", "float", 1.0, "X", min=0, max=2), 2, 2.0),
        (Param("x", "int", 1, "X"), 7.0, 7),
        (Param("x", "bool", False, "X"), True, True),
        (Param("x", "choice", "a", "X", choices=("a", "b")), "b", "b"),
        (Param("x", "range", (0.0, 1.0), "X", min=0, max=100), [5, 95], (5.0, 95.0)),
    ],
)
def test_param_coerce(param, value, expected):
    out = param.coerce(value)
    assert out == expected and type(out) is type(expected)


@pytest.mark.parametrize(
    ("param", "value"),
    [
        (Param("x", "float", 1.0, "X", min=0, max=2), 3),
        (Param("x", "float", 1.0, "X"), "1.0"),
        (Param("x", "float", 1.0, "X"), True),
        (Param("x", "float", 1.0, "X"), float("nan")),
        (Param("x", "int", 1, "X"), 1.5),
        (Param("x", "bool", False, "X"), 1),
        (Param("x", "choice", "a", "X", choices=("a", "b")), "c"),
        (Param("x", "range", (0.0, 1.0), "X", min=0, max=100), (90, 10)),
        (Param("x", "range", (0.0, 1.0), "X", min=0, max=100), (5, 101)),
        (Param("x", "range", (0.0, 1.0), "X"), (1, 2, 3)),
        (Param("x", "range", (0.0, 1.0), "X"), "5,95"),
    ],
)
def test_param_rejects(param, value):
    with pytest.raises(ValueError):
        param.coerce(value)


def test_param_definition_errors():
    with pytest.raises(ValueError):
        Param("x", "text", "", "X")
    with pytest.raises(ValueError):
        Param("x", "choice", "a", "X")
    with pytest.raises(ValueError):
        Param("x", "int", 50, "X", max=10)


def test_validate_params_defaults_aliases_and_errors():
    assert pl.validate_params("tighten", {}) == {"percentiles": (5.0, 95.0)}
    assert pl.validate_params("tighten", {"lower": 10}) == {"percentiles": (10.0, 95.0)}
    assert pl.validate_params("tighten", {"lower": 1, "upper": 2}) == {
        "percentiles": (1.0, 2.0)
    }
    assert pl.validate_params("stale", {"max_age_days": 365.0}) == {
        "max_age_days": 365,
        "min_reliability": "C3",
    }
    with pytest.raises(ValueError, match="unknown job"):
        pl.validate_params("nope", {})
    with pytest.raises(ValueError, match="unknown parameter"):
        pl.validate_params("outliers", {"bogus": 1})
    with pytest.raises(ValueError, match="not both"):
        pl.validate_params("tighten", {"lower": 1, "percentiles": [1, 2]})
    with pytest.raises(ValueError, match="below"):
        pl.validate_params("tighten", {"lower": 99, "upper": 10})
    with pytest.raises(ValueError, match="not one of"):
        pl.validate_params("stale", {"min_reliability": "G7"})
    with pytest.raises(ValueError, match="maximum"):
        pl.validate_params("ambiguity", {"threshold": 1.5})


@pytest.fixture
def small():
    rows = [
        mode_row("M01", "S1", "E1", "Search", (1000, 1100)),
        mode_row("M03", "S2", "E2", "Track", (1090, 1200)),
    ]
    inter = make_intercepts(rows, n=20)
    return pd.DataFrame(rows), inter[(inter["mode_id"] == "M01") | (inter.index < 23)]


def test_register_custom_job_runs_in_order(small):
    modes, inter = small

    @pl.register_job(
        "test_tag",
        "Tag modes",
        "Adds a tag column.",
        params=(Param("tag", "choice", "x", "Tag", choices=("x", "y")),),
        order=15,
        version="3",
    )
    def tag(modes, intercepts, *, tag="x"):
        out = modes.copy()
        out["tag"] = tag
        return pl.StepOutput(out, intercepts, f"tagged {tag}", pd.DataFrame())

    try:
        assert list(pl.JOBS).index("test_tag") == 2  # after stale and dedupe
        res = pl.run(modes, inter, [("test_tag", {"tag": "y"}), ("dedupe", {})])
        assert [s.job for s in res.log] == ["dedupe", "test_tag"]
        assert res.log[1].version == "3" and (res.prepared["tag"] == "y").all()
        with pytest.raises(ValueError, match="already registered"):
            registry.register_job("dedupe", "x", "x", order=1)(lambda m, i: None)
    finally:
        pl.unregister_job("test_tag")
    assert "test_tag" not in pl.JOBS


@pytest.fixture
def plugin_env(monkeypatch):
    monkeypatch.syspath_prepend(str(PLUGINS))
    yield monkeypatch
    pl.unregister_job("drop_sparse")
    sys.modules.pop("rr_example_jobs", None)
    pl.PLUGIN_ERRORS.clear()


def test_plugin_loaded_from_env(plugin_env, small):
    plugin_env.setenv(pl.MODULES_ENV, " rr_example_jobs , ")
    assert "drop_sparse" not in pl.JOBS
    assert pl.load_plugins() == []  # already ran at import: idempotent
    assert pl.load_plugins(refresh=True) == ["rr_example_jobs"]
    assert pl.load_plugins(refresh=True) == ["rr_example_jobs"]  # no duplicate
    job = pl.JOBS["drop_sparse"]
    assert not job.builtin and job.module == "rr_example_jobs"
    assert list(pl.JOBS).index("drop_sparse") == list(pl.JOBS).index("tighten") - 1
    assert job.param("min_intercepts").kind == "int"
    modes, inter = small
    res = pl.run(modes, inter, [("drop_sparse", {"min_intercepts": 10})])
    assert list(res.prepared["mode_id"]) == ["M01"]
    assert set(res.intercepts["mode_id"]) == {"M01"}
    assert "Dropped 1 of 2 modes" in res.log[0].summary


def test_broken_plugin_is_skipped_with_warning(plugin_env, tmp_path):
    (tmp_path / "rr_broken_jobs.py").write_text("raise RuntimeError('boom')\n")
    plugin_env.syspath_prepend(str(tmp_path))
    plugin_env.setenv(pl.MODULES_ENV, "rr_broken_jobs,rr_example_jobs,rr_missing")
    with pytest.warns(RuntimeWarning) as caught:
        loaded = pl.load_plugins(refresh=True)
    assert loaded == ["rr_example_jobs"]
    assert len(caught) == 2 and "rr_broken_jobs" in str(caught[0].message)
    assert [name for name, _ in pl.PLUGIN_ERRORS] == ["rr_broken_jobs", "rr_missing"]
    assert "boom" in pl.PLUGIN_ERRORS[0][1]
    sys.modules.pop("rr_broken_jobs", None)


def test_entry_point_plugins(plugin_env, monkeypatch):
    class EP:
        name = "example"

        def load(self):
            import rr_example_jobs

            return rr_example_jobs

    class Bad(EP):
        name = "bad"

        def load(self):
            raise ImportError("missing dependency")

    seen = {}

    def fake_entry_points(group):
        seen["group"] = group
        return [Bad(), EP()]

    monkeypatch.setattr(registry.metadata, "entry_points", fake_entry_points)
    plugin_env.delenv(pl.MODULES_ENV, raising=False)
    with pytest.warns(RuntimeWarning, match="bad"):
        assert pl.load_plugins(refresh=True) == ["example"]
    assert seen["group"] == "radar_rebels.jobs"
    assert "drop_sparse" in pl.JOBS
