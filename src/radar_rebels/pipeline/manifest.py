"""Provenance manifest (schema ``radar-rebels/manifest/v2``)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from .config import MANIFEST_V2, RunConfig, Scope
from .core import AI_ENGINE, CLASSIFICATION, PipelineResult
from .export import _jsonable
from .overrides import OVERRIDES_KEY

MANIFEST_SCHEMA = MANIFEST_V2


def _scope_out(
    scope: Mapping[str, Any], config: RunConfig | None, result: PipelineResult
) -> dict[str, Any]:
    out = {
        "region_id": scope.get("region_id"),
        "eob_ids": list(scope.get("eob_ids") or []),
        "query_origin": scope.get("query_origin") or "selection",
        "custom_sql": scope.get("custom_sql"),
    }
    emitter_ids = scope.get("emitter_ids")
    if emitter_ids is None and config is not None:
        emitter_ids = config.scope.emitter_ids
    if emitter_ids is None and out["custom_sql"]:
        # a custom SQL selection is only replayable with the emitters it returned
        emitter_ids = list(result.input_emitter_ids)
    if emitter_ids is not None:
        out["emitter_ids"] = list(emitter_ids)
    return out


def config_from_result(
    result: PipelineResult, scope: Mapping[str, Any], operator: str | None = None
) -> RunConfig:
    """The ``RunConfig`` that reproduces ``result`` (used when none was given)."""
    steps = [(s.job, s.params) for s in result.log if s.job != OVERRIDES_KEY]
    ran_spectra = any(k == "spectra" for k, _ in steps)
    return RunConfig(
        scope=Scope(
            eob_ids=list(scope.get("eob_ids") or []),
            region_id=scope.get("region_id"),
            emitter_ids=scope.get("emitter_ids"),
            custom_sql=scope.get("custom_sql"),
            query_origin=scope.get("query_origin"),
        ),
        steps=steps,
        spectra_accept=list(result.accepted) if ran_spectra else "none",
        overrides=list(result.overrides),
        operator=operator,
        as_of=result.context.get("as_of"),
    )


def build_manifest(
    *,
    dataset: Mapping[str, Any],
    scope: Mapping[str, Any] | None = None,
    result: PipelineResult,
    prepared_csv: bytes,
    operator: str | None = None,
    app_version: str,
    now: datetime | None = None,
    run_id: str | None = None,
    config: RunConfig | None = None,
) -> dict[str, Any]:
    """Provenance record for one run (JSON-ready, see ``manifest_bytes``).

    ``config`` is the ``RunConfig`` that produced ``result``; without it one is
    derived from the result (steps, accepted rec_ids, overrides), so every manifest
    can be replayed. ``scope`` defaults to the config's scope.
    """
    if scope is None:
        if config is None:
            raise TypeError("build_manifest needs scope= or config=")
        s = config.scope
        scope = {
            "region_id": s.region_id,
            "eob_ids": s.eob_ids,
            "emitter_ids": s.emitter_ids,
            "query_origin": s.query_origin,
            "custom_sql": s.custom_sql,
        }
    now = now or datetime.now(UTC)
    created = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    csv_sha = hashlib.sha256(prepared_csv).hexdigest()
    scope_out = _scope_out(scope, config, result)
    if operator is None and config is not None:
        operator = config.operator
    if config is None:
        config = config_from_result(result, scope_out, operator)
    else:
        config = replace(
            config,
            scope=replace(config.scope, emitter_ids=scope_out.get("emitter_ids")),
            operator=operator,
            as_of=config.as_of or result.context.get("as_of"),
        )
    steps = [
        {
            "job": s.job,
            "name": s.name,
            "version": s.version,
            "params": _jsonable(s.params),
            "summary": s.summary,
            "before": _jsonable(s.before),
            "after": _jsonable(s.after),
            "duration_ms": s.duration_ms,
        }
        for s in result.log
    ]
    overrides = [o.to_dict() for o in result.overrides]
    if run_id is None:
        seed_data: dict[str, Any] = {
            "dataset": dataset,
            "scope": scope_out,
            "steps": [(s["job"], s["params"]) for s in steps],
            "accepted": result.accepted,
            "csv": csv_sha,
            "created": created,
        }
        if overrides:
            seed_data["overrides"] = overrides
        seed = json.dumps(_jsonable(seed_data), sort_keys=True)
        run_id = "RR-" + hashlib.sha256(seed.encode()).hexdigest()[:12].upper()
    recs = result.recommendations
    all_ids = list(recs["rec_id"]) if len(recs) else []
    return {
        "schema": MANIFEST_SCHEMA,
        "run_id": run_id,
        "created_utc": created,
        "classification": CLASSIFICATION,
        "app_version": app_version,
        "operator": operator,
        "dataset": _jsonable(dataset),
        "source": _jsonable(dataset),
        "scope": _jsonable(scope_out),
        "config": _jsonable(config.to_dict()),
        "steps": steps,
        "overrides": _jsonable(overrides),
        "ai": {
            "engine": AI_ENGINE,
            "recommendations": _jsonable(recs),
            "accepted": list(result.accepted),
            "rejected": [i for i in all_ids if i not in result.accepted],
        },
        "metrics": {
            "before": _jsonable(result.metrics_before),
            "after": _jsonable(result.metrics_after),
        },
        "outputs": {
            "prepared_csv": {
                "sha256": csv_sha,
                "bytes": len(prepared_csv),
                "rows": len(result.prepared),
                "columns": [str(c) for c in result.prepared.columns],
            }
        },
    }


def manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    """Indented, key-sorted UTF-8 JSON with a trailing newline."""
    return (
        json.dumps(_jsonable(manifest), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
