"""Replay a recorded run from its manifest, or run a saved pipeline config."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from html import escape
from typing import Any

import pandas as pd
import streamlit as st

from radar_rebels import cli, emitter_db, pipeline, state
from radar_rebels.presentation import count_text, metric_row, page_heading, panel_title

METRICS = (
    ("Modes", "modes", "{:d}"),
    ("Ambiguous pairs", "ambiguous_pairs", "{:d}"),
    ("Systems in conflict", "systems_in_conflict", "{:d}"),
)


class UploadError(ValueError):
    """An uploaded file that cannot be read as a manifest or run config."""


@dataclass
class ConfigRun:
    """Outputs of running an uploaded pipeline config."""

    config: pipeline.RunConfig
    result: pipeline.PipelineResult
    csv: bytes
    manifest: dict[str, Any]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _text(data: bytes, what: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise UploadError(f"The file is not UTF-8 text; upload {what}.") from None


# ------------------------------------------------------------------ manifests


def parse_manifest(data: bytes) -> dict[str, Any]:
    """The manifest in ``data``; raises UploadError with a readable message."""
    try:
        manifest = json.loads(_text(data, "a manifest JSON file"))
    except json.JSONDecodeError as error:
        raise UploadError(
            f"The file is not valid JSON (line {error.lineno}, column {error.colno}: "
            f"{error.msg})."
        ) from None
    if not isinstance(manifest, dict):
        raise UploadError("A manifest must be a JSON object.")
    schema = manifest.get("schema")
    if schema not in (pipeline.MANIFEST_V1, pipeline.MANIFEST_V2):
        raise UploadError(
            f"Unsupported manifest schema {schema!r}; expected "
            f"{pipeline.MANIFEST_V2} or {pipeline.MANIFEST_V1}."
        )
    return manifest


def replay_bytes(data: bytes) -> pipeline.ReplayResult:
    """Replay the manifest in ``data`` against the current emitter database.

    Raises ValueError (UploadError or ReplayError) for a file that cannot be replayed.
    """
    manifest = parse_manifest(data)
    try:
        return pipeline.replay(manifest, app_version=state.app_version())
    except pipeline.ReplayError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise pipeline.ReplayError(f"cannot replay this manifest: {error}") from None


def _region_text(region_id: str | None) -> str:
    if not region_id:
        return "not recorded"
    labels = emitter_db.regions().set_index("region_id").label
    return str(labels.get(region_id, region_id))


def _join(items: Iterable[Any], empty: str = "none") -> str:
    items = [str(i) for i in items]
    return ", ".join(items) if items else empty


def manifest_summary(manifest: dict[str, Any]) -> list[tuple[str, str]]:
    """Label/value rows describing a recorded run."""
    scope = manifest.get("scope") or {}
    steps = [s for s in manifest.get("steps") or [] if isinstance(s, dict)]
    ai = manifest.get("ai") or {}
    overrides = manifest.get("overrides") or []
    dataset = manifest.get("dataset") or manifest.get("source") or {}
    recorded, current = dataset.get("sha256"), state.dataset_info().get("sha256")
    if not recorded:
        data_note = "not recorded"
    elif recorded == current:
        data_note = f"{recorded[:12]}… — same as the current dataset"
    else:
        data_note = f"{recorded[:12]}… — differs from the current {str(current)[:12]}…"
    emitters = scope.get("emitter_ids")
    rows = [
        ("Run", str(manifest.get("run_id") or "unknown")),
        ("Created (UTC)", str(manifest.get("created_utc") or "unknown")),
        ("Schema", str(manifest.get("schema"))),
        ("Region", _region_text(scope.get("region_id"))),
        ("EOBs", _join(scope.get("eob_ids") or [])),
        ("Query", str(scope.get("query_origin") or "not recorded")),
    ]
    if emitters:
        rows.append(("Emitters", count_text(len(emitters), "emitter")))
    rows += [
        (
            "Steps",
            _join(
                f"{s.get('name') or s.get('job')}"
                + (f" v{s['version']}" if s.get("version") else "")
                for s in steps
            ),
        ),
        ("Accepted proposals", _join(ai.get("accepted") or [])),
        (
            "Overrides",
            _join(
                f"{o.get('mode_id')} {o.get('field')} → {o.get('value')}"
                for o in overrides
                if isinstance(o, dict)
            ),
        ),
        ("Operator", str(manifest.get("operator") or "—")),
        ("Dataset SHA-256", data_note),
    ]
    return rows


def summary_table(rows: list[tuple[str, str]]) -> None:
    body = "".join(
        f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>" for label, value in rows
    )
    st.html(f'<dl class="rr-summary">{body}</dl>')


def verdict_badge(match: bool) -> None:
    word = "MATCH" if match else "MISMATCH"
    note = (
        "The replayed CSV is byte-identical to the recorded output."
        if match
        else "The replayed CSV differs from the recorded output."
    )
    st.html(
        f'<div class="rr-verdict rr-verdict-{word.lower()}" role="status">'
        f'<span class="rr-verdict-word">{word}</span>'
        f'<span class="rr-verdict-note">{escape(note)}</span></div>'
    )


def before_after(before: dict[str, Any], after: dict[str, Any]) -> None:
    metric_row(
        [
            (
                label,
                fmt.format(int(after.get(key, 0))),
                f"{int(after.get(key, 0)) - int(before.get(key, 0)):+d}",
            )
            for label, key, fmt in METRICS
        ],
        inverse=True,
    )
    st.caption(
        "Before → after: "
        + " · ".join(
            f"{label.lower()} {before.get(key, '?')} → {after.get(key, '?')}"
            for label, key, _ in METRICS
        )
    )


def replay_result(rep: pipeline.ReplayResult) -> None:
    with st.container(key="card_replay_result"):
        panel_title("Verification", "SHA-256 of the prepared CSV")
        verdict_badge(rep.match)
        st.html(
            '<dl class="rr-summary rr-hashes">'
            f"<dt>Expected</dt><dd><code>{escape(rep.expected_sha)}</code></dd>"
            f"<dt>Actual</dt><dd><code>{escape(rep.actual_sha)}</code></dd></dl>"
        )
        if rep.dataset_match:
            st.caption("The current dataset is the one the manifest records.")
        else:
            st.warning(
                "The current dataset differs from the one the manifest records, so a "
                "different output is expected.",
                icon=":material/warning:",
            )
        for note in rep.notes:
            st.info(note, icon=":material/info:")
        if rep.differences:
            st.markdown(
                "**Differences**\n\n"
                + "\n".join(f"- {escape(d)}" for d in rep.differences)
            )
        else:
            st.caption("No differences.")
        before_after(rep.result.metrics_before, rep.result.metrics_after)
        run_id = rep.manifest.get("run_id", "replay")
        first, second = st.columns(2, gap="small")
        first.download_button(
            "Download replayed CSV",
            data=rep.csv,
            file_name=f"{run_id.lower()}-replayed.csv",
            mime="text/csv",
            key="download_replay_csv",
            icon=":material/download:",
            width="stretch",
            on_click="ignore",
        )
        second.download_button(
            "Download replay manifest (JSON)",
            data=pipeline.manifest_bytes(rep.manifest),
            file_name=f"{run_id.lower()}-replay-manifest.json",
            mime="application/json",
            key="download_replay_manifest",
            icon=":material/download:",
            width="stretch",
            on_click="ignore",
        )


def manifest_panel(data: bytes) -> None:
    """Summary, replay button and result for the manifest bytes ``data``."""
    session = st.session_state
    key = digest(data)
    try:
        manifest = parse_manifest(data)
    except UploadError as error:
        st.error(f"This file cannot be replayed. {error}", icon=":material/error:")
        return
    with st.container(key="card_replay_summary"):
        panel_title("Recorded run", str(manifest.get("run_id") or ""))
        summary_table(manifest_summary(manifest))
        if st.button(
            "Replay run", key="replay_run", type="primary", icon=":material/replay:"
        ):
            try:
                session.replay_outcome = (key, replay_bytes(data))
            except Exception as error:  # noqa: BLE001 - untrusted file, never a traceback
                session.replay_outcome = (key, str(error) or type(error).__name__)
    outcome = session.get("replay_outcome")
    if outcome is None or outcome[0] != key:
        return
    if isinstance(outcome[1], str):
        st.error(f"Replay failed: {outcome[1]}", icon=":material/error:")
    else:
        replay_result(outcome[1])


# -------------------------------------------------------------------- configs


def parse_config(data: bytes) -> pipeline.RunConfig:
    """The run config in ``data``; raises ConfigError with a readable message."""
    try:
        text = _text(data, "a TOML run config")
    except UploadError as error:
        raise pipeline.ConfigError(str(error)) from None
    return pipeline.RunConfig.from_toml(text)


def run_config(config: pipeline.RunConfig, name: str = "upload") -> ConfigRun:
    """Run ``config`` the way ``cli run`` does and build its manifest."""
    scope = replace(config.scope)
    known = set(emitter_db.eobs().eob_id)
    unknown = [e for e in scope.eob_ids if e not in known]
    if unknown:
        raise pipeline.ConfigError(f"unknown EOB id(s): {', '.join(unknown)}")
    if scope.query_origin is None:
        scope.query_origin = f"app:{name}"
    if scope.region_id is None:
        scope.region_id = cli._region_of(scope.eob_ids)
    if scope.custom_sql and scope.emitter_ids is None:
        scope.emitter_ids = cli._sql_emitters(scope.eob_ids, scope.custom_sql)
    config = replace(config, scope=scope)
    modes, intercepts, dataset = pipeline.load_data(scope.eob_ids, scope.emitter_ids)
    result = pipeline.run_config(modes, intercepts, config, dataset=dataset)
    csv = pipeline.csv_bytes(result.prepared)
    manifest = pipeline.build_manifest(
        dataset=dataset,
        result=result,
        prepared_csv=csv,
        operator=config.operator,
        app_version=state.app_version(),
        config=config,
    )
    return ConfigRun(config, result, csv, manifest)


def run_config_bytes(data: bytes, name: str = "upload") -> ConfigRun:
    return run_config(parse_config(data), name)


def _params(params: dict[str, Any]) -> str:
    def value(v: Any) -> str:
        if isinstance(v, tuple | list):
            return "–".join(f"{x:g}" if isinstance(x, float) else str(x) for x in v)
        return f"{v:g}" if isinstance(v, float) else str(v)

    return ", ".join(f"{k} {value(v)}" for k, v in params.items())


def config_summary(config: pipeline.RunConfig) -> list[tuple[str, str]]:
    scope = config.scope
    accept = config.spectra_accept
    if not config.spectra_enabled:
        decision = "SPECTRA not run"
    elif isinstance(accept, dict):
        decision = f"accept proposals with confidence ≥ {accept['min_confidence']:g}"
    elif isinstance(accept, list):
        decision = f"accept {_join(accept)}"
    else:
        decision = f"accept {accept}"
    rows = [
        ("Region", _region_text(scope.region_id) if scope.region_id else "from EOBs"),
        ("EOBs", _join(scope.eob_ids)),
    ]
    if scope.emitter_ids is not None:
        rows.append(("Emitters", count_text(len(scope.emitter_ids), "emitter")))
    if scope.custom_sql:
        rows.append(("Custom SQL", scope.custom_sql))
    rows += [
        (
            "Steps",
            _join(
                f"{pipeline.JOBS[k].name} ({_params(p)})"
                if p
                else pipeline.JOBS[k].name
                for k, p in config.steps
            ),
        ),
        ("SPECTRA", decision),
        ("Overrides", count_text(len(config.overrides), "override")),
        ("Reference date", config.as_of or "dataset as_of"),
        ("Operator", config.operator or "—"),
    ]
    return rows


def config_result(run: ConfigRun) -> None:
    manifest = run.manifest
    run_id = manifest["run_id"]
    with st.container(key="card_config_result"):
        panel_title("Run complete", run_id)
        before_after(run.result.metrics_before, run.result.metrics_after)
        st.dataframe(
            pd.DataFrame(
                {
                    "Step": [s.name for s in run.result.log],
                    "Summary": [s.summary for s in run.result.log],
                }
            ),
            hide_index=True,
            width="stretch",
            height="content",
        )
        sha = manifest["outputs"]["prepared_csv"]["sha256"]
        st.caption(
            f"Run {run_id} · SHA-256 {sha[:12]}… of the prepared CSV · "
            "SYNTHETIC / UNCLASSIFIED"
        )
        first, second = st.columns(2, gap="small")
        first.download_button(
            "Download prepared CSV",
            data=run.csv,
            file_name=f"{run_id.lower()}-prepared.csv",
            mime="text/csv",
            key="download_config_csv",
            icon=":material/download:",
            type="primary",
            width="stretch",
            on_click="ignore",
        )
        second.download_button(
            "Download manifest (JSON)",
            data=pipeline.manifest_bytes(manifest),
            file_name=f"{run_id.lower()}-manifest.json",
            mime="application/json",
            key="download_config_manifest",
            icon=":material/download:",
            width="stretch",
            on_click="ignore",
        )


def config_panel(data: bytes, name: str = "upload") -> None:
    """Summary, run button and result for the TOML config bytes ``data``."""
    session = st.session_state
    key = digest(data)
    try:
        config = parse_config(data)
    except (pipeline.ConfigError, ValueError) as error:
        st.error(f"This config cannot be used. {error}", icon=":material/error:")
        return
    with st.container(key="card_config_summary"):
        panel_title("Pipeline config", name)
        summary_table(config_summary(config))
        if st.button(
            "Run config", key="config_run", type="primary", icon=":material/play_arrow:"
        ):
            try:
                session.config_outcome = (key, run_config(config, name))
            except Exception as error:  # noqa: BLE001 - untrusted file, never a traceback
                session.config_outcome = (key, str(error) or type(error).__name__)
    outcome = session.get("config_outcome")
    if outcome is None or outcome[0] != key:
        return
    if isinstance(outcome[1], str):
        st.error(f"The run failed: {outcome[1]}", icon=":material/error:")
    else:
        config_result(outcome[1])


# ----------------------------------------------------------------------- page


def replay_view(codes: tuple[str, ...] = ()) -> None:
    page_heading(
        "Replay & verify",
        "Re-run a recorded manifest and check its output hash, or run a saved "
        "pipeline config.",
    )
    info = state.dataset_info()
    st.caption(
        f"Current dataset {info.get('dataset_version', '?')} · SHA-256 "
        f"{str(info.get('sha256', ''))[:12]}… · reference date {info.get('as_of', '?')}"
    )
    manifest_tab, config_tab = st.tabs(["Replay a manifest", "Run a pipeline config"])
    with manifest_tab:
        upload = st.file_uploader(
            "Manifest (JSON)",
            type=["json"],
            key="replay_upload",
            help="A manifest downloaded from Prepare & export or written by the CLI.",
        )
        if upload is None:
            st.caption(
                "Upload a manifest to re-run its scope, jobs, SPECTRA decisions and "
                "overrides against the current dataset. The same command line: "
                "`python -m radar_rebels.cli replay manifest.json`"
            )
        else:
            manifest_panel(upload.getvalue())
    with config_tab:
        upload = st.file_uploader(
            "Run config (TOML)",
            type=["toml"],
            key="config_upload",
            help="A config downloaded from Prepare & export, or one like "
            "pipelines/example.toml.",
        )
        if upload is None:
            st.caption(
                "Upload a run config to run it here, exactly as "
                "`python -m radar_rebels.cli run config.toml --out out/` would."
            )
        else:
            config_panel(upload.getvalue(), upload.name)
