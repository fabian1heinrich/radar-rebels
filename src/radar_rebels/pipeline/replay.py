"""Re-run a recorded run from its manifest and verify the prepared CSV hash."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from .config import (
    MANIFEST_V1,
    MANIFEST_V2,
    ConfigError,
    Loader,
    RunConfig,
    load_data,
    order_by_emitters,
    run_config,
)
from .core import PipelineResult
from .export import csv_bytes
from .manifest import build_manifest
from .overrides import OVERRIDES_KEY
from .registry import JOBS
from .runner import preview_recommendations

_METRIC_KEYS = ("modes", "ambiguous_pairs", "systems_in_conflict")


class ReplayError(ValueError):
    """The manifest cannot be replayed (invalid, unsupported or incomplete)."""


@dataclass
class ReplayResult:
    match: bool
    expected_sha: str
    actual_sha: str
    dataset_match: bool
    result: PipelineResult
    csv: bytes
    differences: list[str]
    notes: list[str] = field(default_factory=list)
    config: RunConfig | None = None
    dataset: dict[str, Any] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)  # manifest of the replay


def _expected_sha(manifest: Mapping[str, Any]) -> str:
    try:
        sha = manifest["outputs"]["prepared_csv"]["sha256"]
    except (KeyError, TypeError):
        raise ReplayError("manifest has no outputs.prepared_csv.sha256") from None
    if not isinstance(sha, str) or len(sha) != 64:
        raise ReplayError(
            "manifest outputs.prepared_csv.sha256 is not a SHA-256 hex digest"
        )
    return sha


def _dataset_differences(
    recorded: Mapping[str, Any], now: Mapping[str, Any]
) -> list[str]:
    out = []
    for key in ("sha256", "dataset_version", "as_of", "seed"):
        a, b = recorded.get(key), now.get(key)
        if a is not None and a != b:
            short = (lambda v: str(v)[:12]) if key == "sha256" else str
            out.append(
                f"dataset {key} differs: manifest {short(a)}, current {short(b) if b is not None else 'missing'}"
            )
    return out


def _csv_differences(expected: bytes, actual: bytes, limit: int = 5) -> list[str]:
    old, new = expected.decode().splitlines(), actual.decode().splitlines()
    out = []
    if old[:1] != new[:1]:
        out.append("CSV header differs")
    if len(old) != len(new):
        out.append(f"CSV has {len(new) - 1} rows, expected {len(old) - 1}")
    changed = [
        i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b and i
    ]
    for i in changed[:limit]:
        out.append(f"CSV row {i} differs: {new[i].split(',', 1)[0]}")
    if len(changed) > limit:
        out.append(f"… and {len(changed) - limit} more differing rows")
    return out


def replay(
    manifest: Mapping[str, Any],
    *,
    load: Loader | None = None,
    expected_csv: bytes | None = None,
    app_version: str = "0.0.0",
    now: datetime | None = None,
) -> ReplayResult:
    """Rebuild the run config from ``manifest``, rerun it and compare the CSV SHA-256.

    ``load(eob_ids, emitter_ids) -> (modes, intercepts, dataset_info)`` defaults to
    ``emitter_db``. A changed dataset is reported (``dataset_match=False``) but is not
    an error. ``expected_csv`` (the original prepared.csv) adds row-level differences.
    Raises ReplayError when the manifest is invalid or cannot be replayed.
    """
    if not isinstance(manifest, Mapping):
        raise ReplayError("a manifest must be a JSON object")
    schema = manifest.get("schema")
    if schema not in (MANIFEST_V1, MANIFEST_V2):
        raise ReplayError(f"unsupported manifest schema {schema!r}")
    expected = _expected_sha(manifest)
    try:
        config = RunConfig.from_manifest(manifest)
    except (ConfigError, ValueError, TypeError, KeyError) as exc:
        raise ReplayError(f"cannot rebuild the run configuration: {exc}") from None
    if not config.scope.eob_ids:
        raise ReplayError("manifest scope has no eob_ids")
    notes: list[str] = []
    differences: list[str] = []
    if schema == MANIFEST_V1:
        notes.append(
            "v1 manifest: best-effort replay (job versions, analyst overrides and the "
            "reference date were not recorded)"
        )
    recorded_versions = {
        s.get("job"): s.get("version") for s in manifest.get("steps") or []
    }
    for job, version in recorded_versions.items():
        if job in JOBS and version is not None and version != JOBS[job].version:
            differences.append(
                f"job {job} was version {version}, now version {JOBS[job].version}"
            )

    modes, intercepts, dataset = (load or load_data)(
        config.scope.eob_ids, config.scope.emitter_ids
    )
    modes = order_by_emitters(modes, config.scope.emitter_ids)
    dataset = dict(dataset)
    recorded_ds = manifest.get("dataset") or manifest.get("source") or {}
    ds_diff = _dataset_differences(recorded_ds, dataset)
    dataset_match = not ds_diff
    differences += ds_diff

    if config.spectra_enabled and isinstance(config.spectra_accept, list):
        context = {"as_of": config.as_of or dataset.get("as_of")}
        recs = preview_recommendations(modes, intercepts, config.steps, context=context)
        known = set(recs["rec_id"]) if len(recs) else set()
        missing = [r for r in config.spectra_accept if r not in known]
        if missing:
            differences.append(
                f"accepted recommendation(s) no longer proposed: {', '.join(missing)}"
            )
            config = replace(
                config, spectra_accept=[r for r in config.spectra_accept if r in known]
            )
    result = run_config(
        modes, intercepts, config, dataset=dataset, missing_overrides="skip"
    )
    if len(result.overrides) != len(config.overrides):
        gone = sorted(
            {o.mode_id for o in config.overrides}
            - {o.mode_id for o in result.overrides}
        )
        differences.append(f"override(s) skipped, mode(s) missing: {', '.join(gone)}")
    csv = csv_bytes(result.prepared)
    actual = hashlib.sha256(csv).hexdigest()
    match = actual == expected
    if not match:
        differences.insert(
            0, f"prepared CSV sha256 {actual[:12]} != expected {expected[:12]}"
        )
        out = (manifest.get("outputs") or {}).get("prepared_csv") or {}
        if out.get("rows") is not None and out["rows"] != len(result.prepared):
            differences.append(f"rows {len(result.prepared)} != expected {out['rows']}")
        cols = [str(c) for c in result.prepared.columns]
        if out.get("columns") is not None and out["columns"] != cols:
            added = [c for c in cols if c not in out["columns"]]
            removed = [c for c in out["columns"] if c not in cols]
            differences.append(
                f"columns differ (added {added or '-'}, removed {removed or '-'})"
            )
        after = (manifest.get("metrics") or {}).get("after") or {}
        for key in _METRIC_KEYS:
            if key in after and after[key] != result.metrics_after.get(key):
                differences.append(
                    f"metric {key} {result.metrics_after.get(key)} != expected {after[key]}"
                )
        recorded_steps = [
            s.get("job")
            for s in manifest.get("steps") or []
            if s.get("job") != OVERRIDES_KEY
        ]
        replayed = [s.job for s in result.log if s.job != OVERRIDES_KEY]
        if recorded_steps != replayed:
            differences.append(f"steps {replayed} != recorded {recorded_steps}")
        if expected_csv is not None:
            differences += _csv_differences(expected_csv, csv)
    scope = dict(manifest.get("scope") or {})
    new_manifest = build_manifest(
        dataset=dataset,
        scope=scope,
        result=result,
        prepared_csv=csv,
        operator=config.operator,
        app_version=app_version,
        now=now,
        config=config,
    )
    return ReplayResult(
        match=match,
        expected_sha=expected,
        actual_sha=actual,
        dataset_match=dataset_match,
        result=result,
        csv=csv,
        differences=differences,
        notes=notes,
        config=config,
        dataset=dataset,
        manifest=new_manifest,
    )
