"""Chain registered jobs, record before/after metrics and apply analyst overrides."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

import pandas as pd

from .core import PipelineResult, StepRecord, _empty_recs
from .jobs import resolve_as_of
from .metrics import metrics, overlap_pairs, reannotate
from .overrides import (
    OVERRIDES_KEY,
    OVERRIDES_NAME,
    OVERRIDES_VERSION,
    Override,
    apply_overrides,
    coerce_overrides,
)
from .registry import JOBS, get_job, validate_params
from .spectra import AcceptSpec, spectra, spectra_recommendations

Steps = Sequence[tuple[str, Mapping[str, Any]]]


def _plan(steps: Steps) -> list[tuple[str, dict[str, Any]]]:
    """Validate ``steps`` and return them in execution order with full params."""
    seen: dict[str, dict[str, Any]] = {}
    for key, params in steps:
        get_job(key)
        if key in seen:
            raise ValueError(f"job {key!r} given more than once")
        seen[key] = validate_params(key, params)
    return [(k, seen[k]) for k in JOBS if k in seen]


def _emitter_order(modes: pd.DataFrame) -> tuple[str, ...]:
    if "emitter_id" not in modes.columns:
        return ()
    return tuple(dict.fromkeys(map(str, modes["emitter_id"])))


def _run_plan(modes, intercepts, plan, accept, clock, with_ai, context):
    log: list[StepRecord] = []
    thr = next((p["threshold"] for k, p in plan if k == "ambiguity"), 0.0)
    cur_m, cur_i = modes, intercepts
    m_now = metrics(cur_m, thr)
    recs, accepted = _empty_recs(), ()
    for key, params in plan:
        if key == "spectra" and not with_ai:
            break  # a preview stops where the operator review happens
        job = JOBS[key]
        t0 = clock()
        if key == "spectra":
            out, recs, accepted = spectra(cur_m, cur_i, accept=accept, **params)
        else:
            extra = {"context": context} if job.wants_context else {}
            out = job.func(cur_m, cur_i, **params, **extra)
        if key != "ambiguity":
            out.modes = reannotate(out.modes, thr)
        ms = round((clock() - t0) * 1000.0, 3)
        cur_m, cur_i = out.modes, out.intercepts
        m_next = metrics(cur_m, thr)
        log.append(
            StepRecord(
                key,
                job.name,
                dict(params),
                out.summary,
                m_now,
                m_next,
                out.details,
                ms,
                job.version,
            )
        )
        m_now = m_next
    return cur_m, cur_i, log, recs, accepted, thr


def run(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    steps: Steps,
    *,
    accept: AcceptSpec = None,
    clock: Callable[[], float] = time.perf_counter,
    overrides: Iterable[Override | Mapping[str, Any]] = (),
    context: Mapping[str, Any] | None = None,
    missing_overrides: str = "error",
) -> PipelineResult:
    """Run jobs in execution order, then the analyst overrides as a final step.

    ``accept`` only matters for the ``spectra`` step. ``context`` carries run-level
    facts for jobs that want them, notably ``as_of`` (the dataset reference date;
    defaults to the newest ``last_observed``).
    """
    plan = _plan(steps)
    items = coerce_overrides(overrides)
    ctx = dict(context or {})
    ctx["as_of"] = resolve_as_of(modes, ctx)
    m, i, log, recs, accepted, thr = _run_plan(
        modes, intercepts, plan, accept, clock, True, ctx
    )
    if items:
        t0 = clock()
        before = metrics(m, thr)
        out = apply_overrides(m, i, items, threshold=thr, missing=missing_overrides)
        ms = round((clock() - t0) * 1000.0, 3)
        m, i = out.modes, out.intercepts
        applied = tuple(o for o in items if o.mode_id in set(out.details["mode_id"]))
        log.append(
            StepRecord(
                OVERRIDES_KEY,
                OVERRIDES_NAME,
                {"count": len(applied)},
                out.summary,
                before,
                metrics(m, thr),
                out.details,
                ms,
                OVERRIDES_VERSION,
            )
        )
        items = applied
    return PipelineResult(
        prepared=m,
        intercepts=i,
        log=log,
        pairs_before=overlap_pairs(modes, thr),
        pairs_after=overlap_pairs(m, thr),
        metrics_before=metrics(modes, thr),
        metrics_after=metrics(m, thr),
        recommendations=recs,
        accepted=accepted,
        overrides=items,
        context=ctx,
        input_emitter_ids=_emitter_order(modes),
    )


def preview_recommendations(
    modes: pd.DataFrame,
    intercepts: pd.DataFrame,
    steps: Steps,
    *,
    context: Mapping[str, Any] | None = None,
) -> pd.DataFrame:
    """Run the non-AI steps and return the SPECTRA recommendations for review."""
    plan = _plan(steps)
    ctx = dict(context or {})
    ctx["as_of"] = resolve_as_of(modes, ctx)
    m, i, *_ = _run_plan(modes, intercepts, plan, None, time.perf_counter, False, ctx)
    spectra_params = dict(
        next((p for k, p in plan if k == "spectra"), JOBS["spectra"].defaults)
    )
    return spectra_recommendations(m, i, spectra_params["threshold"])
