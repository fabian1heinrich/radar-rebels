"""Headless runner.

    python -m radar_rebels.cli run CONFIG.toml --out DIR [--operator NAME] [--config-out FILE]
    python -m radar_rebels.cli replay MANIFEST.json [--out DIR] [--csv PREPARED.csv]
    python -m radar_rebels.cli jobs [--json]

``replay`` exits 0 when the prepared CSV hash matches, 1 when it does not and 2 when
the manifest is invalid. All data is SYNTHETIC / UNCLASSIFIED.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

import pandas as pd

from . import pipeline
from .pipeline import ConfigError, RunConfig


def load_data(
    eob_ids: Sequence[str], emitter_ids: Sequence[str] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Modes, intercepts and dataset info from the emitter database."""
    return pipeline.load_data(eob_ids, emitter_ids)


def _app_version() -> str:
    try:
        return metadata.version("radar-rebels")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def parse_config(path: Path) -> RunConfig:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    try:
        return RunConfig.from_toml(text)
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from None


def _summary(result: pipeline.PipelineResult) -> str:
    b, a = result.metrics_before, result.metrics_after
    lines = []
    for s in result.log:
        lines.append(f"  {s.name}: {s.summary}")
    lines.append("")
    for key in ("modes", "ambiguous_pairs", "systems_in_conflict", "max_score"):
        fmt = (lambda v: f"{v:.2f}") if key == "max_score" else str
        lines.append(f"  {key:<20}{fmt(b[key]):>8} -> {fmt(a[key]):<8}")
    return "\n".join(lines)


def _region_of(eobs: Sequence[str]) -> str | None:
    """The single region the configured EOBs belong to, or None if they span several."""
    from radar_rebels import emitter_db

    regions = set(
        emitter_db.eobs().set_index("eob_id").reindex(list(eobs)).region_id.dropna()
    )
    return regions.pop() if len(regions) == 1 else None


def _sql_emitters(eobs: list[str], sql: str) -> list[str]:
    """Run a custom roster SQL selection the way the app does."""
    from radar_rebels import emitter_db
    from radar_rebels.roster_query import RosterQueryError, select_ids

    try:
        return list(
            select_ids(sql, emitter_db.emitters(eobs), emitter_db.query_modes(eobs))
        )
    except RosterQueryError as exc:
        raise ConfigError(f"custom_sql: {exc}") from None


def _write(out: Path, csv: bytes, manifest: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "prepared.csv").write_bytes(csv)
    (out / "manifest.json").write_bytes(pipeline.manifest_bytes(manifest))


def run_command(
    config: Path, out: Path, operator: str | None, config_out: Path | None = None
) -> int:
    try:
        cfg = parse_config(config)
        scope = cfg.scope
        if scope.query_origin is None:
            scope.query_origin = f"cli:{config.name}"
        if scope.region_id is None:
            scope.region_id = _region_of(scope.eob_ids)
        if scope.custom_sql and scope.emitter_ids is None:
            scope.emitter_ids = _sql_emitters(scope.eob_ids, scope.custom_sql)
        if operator is not None:
            cfg.operator = operator
        modes, intercepts, dataset = load_data(scope.eob_ids, scope.emitter_ids)
        result = pipeline.run_config(modes, intercepts, cfg, dataset=dataset)
    except (ConfigError, ValueError, TypeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    csv = pipeline.csv_bytes(result.prepared)
    manifest = pipeline.build_manifest(
        dataset=dataset,
        result=result,
        prepared_csv=csv,
        operator=cfg.operator,
        app_version=_app_version(),
        config=cfg,
    )
    _write(out, csv, manifest)
    print(f"radar-rebels run {manifest['run_id']}  [{pipeline.CLASSIFICATION}]")
    print(_summary(result))
    print(f"\nwrote {out / 'prepared.csv'} and {out / 'manifest.json'}")
    if config_out is not None:
        config_out.parent.mkdir(parents=True, exist_ok=True)
        normalised = RunConfig.from_dict(manifest["config"])
        config_out.write_text(normalised.to_toml(), encoding="utf-8")
        print(f"wrote {config_out}")
    return 0


def replay_command(manifest_path: Path, out: Path | None, csv_path: Path | None) -> int:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_csv = csv_path.read_bytes() if csv_path is not None else None
        rep = pipeline.replay(
            manifest,
            load=load_data,
            expected_csv=expected_csv,
            app_version=_app_version(),
        )
    except (OSError, UnicodeDecodeError) as exc:
        print(f"replay error: cannot read input: {exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"replay error: {manifest_path} is not JSON: {exc}", file=sys.stderr)
        return 2
    except (pipeline.ReplayError, ValueError, TypeError) as exc:
        print(f"replay error: {exc}", file=sys.stderr)
        return 2
    verdict = "MATCH" if rep.match else "MISMATCH"
    print(
        f"radar-rebels replay {manifest.get('run_id', '?')}: {verdict}  "
        f"[{pipeline.CLASSIFICATION}]"
    )
    print(f"  expected sha256  {rep.expected_sha}")
    print(f"  actual sha256    {rep.actual_sha}")
    print(f"  dataset          {'same' if rep.dataset_match else 'CHANGED'}")
    for note in rep.notes:
        print(f"  note: {note}")
    for diff in rep.differences:
        print(f"  - {diff}")
    if out is not None:
        _write(out, rep.csv, rep.manifest)
        print(f"\nwrote {out / 'prepared.csv'} and {out / 'manifest.json'}")
    return 0 if rep.match else 1


def _fmt_default(value: Any) -> str:
    if isinstance(value, tuple):
        return "(" + ", ".join(f"{v:g}" for v in value) + ")"
    return json.dumps(value)


def jobs_command(as_json: bool) -> int:
    jobs = list(pipeline.JOBS.values())
    if as_json:
        data = [
            {
                "key": j.key,
                "name": j.name,
                "description": j.description,
                "version": j.version,
                "order": j.order,
                "module": j.module,
                "builtin": j.builtin,
                "params": [
                    {
                        "key": p.key,
                        "kind": p.kind,
                        "default": list(p.default)
                        if isinstance(p.default, tuple)
                        else p.default,
                        "label": p.label,
                        "help": p.help,
                        "min": p.min,
                        "max": p.max,
                        "step": p.step,
                        "choices": None if p.choices is None else list(p.choices),
                    }
                    for p in j.params
                ],
            }
            for j in jobs
        ]
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    print(f"radar-rebels jobs (execution order)  [{pipeline.CLASSIFICATION}]")
    for j in jobs:
        origin = "built-in" if j.builtin else f"plugin {j.module}"
        print(f"\n{j.key}  v{j.version}  order {j.order}  {j.name}  ({origin})")
        for p in j.params:
            bounds = ""
            if p.min is not None or p.max is not None:
                lo = "" if p.min is None else f"{p.min:g}"
                hi = "" if p.max is None else f"{p.max:g}"
                bounds = f"  [{lo}..{hi}]"
            choices = ""
            if p.choices:
                shown = list(p.choices)
                choices = "  choices " + (
                    ", ".join(map(str, shown))
                    if len(shown) <= 8
                    else f"{shown[0]} … {shown[-1]} ({len(shown)})"
                )
            print(
                f"    {p.key} ({p.kind}) = {_fmt_default(p.default)}{bounds}{choices}"
                f"  {p.label}"
            )
    for name, message in pipeline.PLUGIN_ERRORS:
        print(f"\nwarning: plugin {name} skipped: {message}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="radar_rebels.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a data-preparation pipeline headless")
    run.add_argument("config", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--operator", default=None)
    run.add_argument(
        "--config-out", type=Path, default=None, help="write the normalised TOML here"
    )
    rep = sub.add_parser("replay", help="re-run a manifest and verify its CSV hash")
    rep.add_argument("manifest", type=Path)
    rep.add_argument("--out", type=Path, default=None)
    rep.add_argument(
        "--csv", type=Path, default=None, help="original prepared.csv for a row diff"
    )
    jobs = sub.add_parser("jobs", help="list registered jobs and their parameters")
    jobs.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "run":
        return run_command(args.config, args.out, args.operator, args.config_out)
    if args.command == "replay":
        return replay_command(args.manifest, args.out, args.csv)
    return jobs_command(args.json)


if __name__ == "__main__":
    sys.exit(main())
