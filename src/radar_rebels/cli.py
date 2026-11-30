"""Headless runner: ``python -m radar_rebels.cli run CONFIG.toml --out DIR``."""

from __future__ import annotations

import argparse
import sys
import tomllib
from importlib import metadata
from pathlib import Path
from typing import Any

import pandas as pd

from . import pipeline


class ConfigError(ValueError):
    """Invalid or unreadable pipeline configuration."""


def load_data(eob_ids: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, str]]:
    from . import emitter_db

    modes = emitter_db.query_modes(eob_ids)
    return modes, emitter_db.intercepts(modes["mode_id"]), emitter_db.dataset_info()


def _app_version() -> str:
    try:
        return metadata.version("radar-rebels")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def parse_config(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            cfg = tomllib.load(fh)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc
    eobs = cfg.get("scope", {}).get("eobs")
    if (
        not isinstance(eobs, list)
        or not eobs
        or not all(isinstance(e, str) for e in eobs)
    ):
        raise ConfigError("[scope] eobs must be a non-empty list of EOB ids")
    steps = cfg.get("steps", [])
    if not isinstance(steps, list) or not all(
        isinstance(s, dict) and "job" in s for s in steps
    ):
        raise ConfigError("each [[steps]] entry needs a 'job' key")
    spectra = cfg.get("spectra", {})
    if spectra.get("accept", "none") not in ("all", "none", "min_confidence"):
        raise ConfigError("[spectra] accept must be 'all', 'none' or 'min_confidence'")
    return cfg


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


def _region_of(eobs: list[str]) -> str | None:
    """The single region the configured EOBs belong to, or None if they span several."""
    from radar_rebels import emitter_db

    regions = set(
        emitter_db.eobs().set_index("eob_id").reindex(eobs).region_id.dropna()
    )
    return regions.pop() if len(regions) == 1 else None


def run_command(config: Path, out: Path, operator: str | None) -> int:
    try:
        cfg = parse_config(config)
        eobs = cfg["scope"]["eobs"]
        steps = [
            (s["job"], {k: v for k, v in s.items() if k != "job"})
            for s in cfg.get("steps", [])
        ]
        spectra = cfg.get("spectra", {})
        if spectra.get("enabled", False):
            steps.append(("spectra", {}))
        modes, intercepts, dataset = load_data(eobs)
        accept: Any = None
        mode = spectra.get("accept", "none")
        if spectra.get("enabled", False):
            if mode == "all":
                accept = "all"
            elif mode == "min_confidence":
                minimum = float(spectra.get("min_confidence", 0.8))
                recs = pipeline.preview_recommendations(modes, intercepts, steps)
                accept = list(recs.loc[recs["confidence"] >= minimum, "rec_id"])
        result = pipeline.run(modes, intercepts, steps, accept=accept)
    except (ConfigError, ValueError, TypeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    csv = pipeline.csv_bytes(result.prepared)
    manifest = pipeline.build_manifest(
        dataset=dataset,
        scope={
            "region_id": _region_of(eobs),
            "eob_ids": eobs,
            "query_origin": f"cli:{config.name}",
            "custom_sql": None,
        },
        result=result,
        prepared_csv=csv,
        operator=operator,
        app_version=_app_version(),
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "prepared.csv").write_bytes(csv)
    (out / "manifest.json").write_bytes(pipeline.manifest_bytes(manifest))
    print(f"radar-rebels run {manifest['run_id']}  [{pipeline.CLASSIFICATION}]")
    print(_summary(result))
    print(f"\nwrote {out / 'prepared.csv'} and {out / 'manifest.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="radar_rebels.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a data-preparation pipeline headless")
    run.add_argument("config", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--operator", default=None)
    args = parser.parse_args(argv)
    return run_command(args.config, args.out, args.operator)


if __name__ == "__main__":
    sys.exit(main())
