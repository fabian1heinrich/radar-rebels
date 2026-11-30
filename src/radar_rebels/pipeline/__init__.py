"""Data-preparation pipeline for the mission data file (MDF) workflow.

Pure pandas / numpy, no Streamlit. Jobs, registered with ``@register_job``, transform
the ``modes`` and ``intercepts`` DataFrames of ``emitter_db``; ``run`` chains them,
records before/after metrics per step, an optional simulated AI deconfliction step
whose recommendations an operator accepts or rejects, and analyst overrides as the
final step. ``RunConfig`` describes a run completely, ``build_manifest`` records it
and ``replay`` reproduces it. All data is SYNTHETIC / UNCLASSIFIED.

Modules: ``registry`` (Param, Job, register_job, plugins), ``jobs`` (built-in jobs),
``spectra`` (simulated AI), ``overrides``, ``metrics`` (overlap pairs and metrics),
``runner`` (run), ``config`` (RunConfig, TOML), ``manifest``, ``replay`` and
``export`` (csv_bytes).
"""

# Private helpers are re-exported for code written against the single module.
# ruff: noqa: F401

from __future__ import annotations

from .config import (
    MANIFEST_V1,
    MANIFEST_V2,
    ConfigError,
    RunConfig,
    Scope,
    load_data,
    order_by_emitters,
    run_config,
)
from .core import (
    _BOUNDS,
    _DIM_LABEL,
    _DIMS,
    _NARROW_WINDOWS,
    _UNIT,
    AI_ENGINE,
    BOUND_FIELDS,
    CLASSIFICATION,
    MIN_INTERCEPTS,
    PAIR_COLUMNS,
    REC_COLUMNS,
    PipelineResult,
    StepOutput,
    StepRecord,
    _empty_pairs,
    _empty_recs,
    _fmt,
    _groups,
    _median_span,
    _set_bounds,
    _span_phrase,
    _spans,
)
from .export import _jsonable, csv_bytes
from .jobs import (
    CREDIBILITY_DIGITS,
    RELIABILITY_CODES,
    RELIABILITY_LETTERS,
    _bounds_from_mask,
    _count_frame,
    _finish_refit,
    _log_safe,
    _stat_details,
    ambiguity,
    dedupe,
    outliers,
    reliability_rank,
    resolve_as_of,
    stale,
    tighten,
)
from .manifest import (
    MANIFEST_SCHEMA,
    build_manifest,
    config_from_result,
    manifest_bytes,
)
from .metrics import _annotate, _overlap, metrics, overlap_pairs, reannotate
from .overrides import Override, apply_overrides
from .registry import (
    ENTRY_POINT_GROUP,
    JOBS,
    MODULES_ENV,
    PARAM_KINDS,
    PLUGIN_ERRORS,
    Job,
    Param,
    get_job,
    load_plugins,
    register_job,
    unregister_job,
    validate_params,
)
from .replay import ReplayError, ReplayResult, replay
from .runner import _plan, _run_plan, preview_recommendations, run
from .spectra import (
    AcceptSpec,
    _box,
    _is_resolved,
    _resolve_accept,
    _score,
    _UnionFind,
    _window_bounds,
    apply_recommendations,
    spectra,
    spectra_recommendations,
)

# Plain job functions by key, as in the single-module pipeline.
_RUNNERS = {
    "dedupe": dedupe,
    "outliers": outliers,
    "tighten": tighten,
    "ambiguity": ambiguity,
}

__all__ = [
    "AI_ENGINE",
    "BOUND_FIELDS",
    "CLASSIFICATION",
    "CREDIBILITY_DIGITS",
    "ENTRY_POINT_GROUP",
    "JOBS",
    "MANIFEST_SCHEMA",
    "MANIFEST_V1",
    "MANIFEST_V2",
    "MIN_INTERCEPTS",
    "MODULES_ENV",
    "PAIR_COLUMNS",
    "PARAM_KINDS",
    "PLUGIN_ERRORS",
    "REC_COLUMNS",
    "RELIABILITY_CODES",
    "RELIABILITY_LETTERS",
    "AcceptSpec",
    "ConfigError",
    "Job",
    "Override",
    "Param",
    "PipelineResult",
    "ReplayError",
    "ReplayResult",
    "RunConfig",
    "Scope",
    "StepOutput",
    "StepRecord",
    "ambiguity",
    "apply_overrides",
    "apply_recommendations",
    "build_manifest",
    "config_from_result",
    "csv_bytes",
    "dedupe",
    "get_job",
    "load_data",
    "load_plugins",
    "manifest_bytes",
    "metrics",
    "order_by_emitters",
    "outliers",
    "overlap_pairs",
    "preview_recommendations",
    "reannotate",
    "register_job",
    "reliability_rank",
    "replay",
    "resolve_as_of",
    "run",
    "run_config",
    "spectra",
    "spectra_recommendations",
    "stale",
    "tighten",
    "unregister_job",
    "validate_params",
]

load_plugins()
