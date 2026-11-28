"""Build and inspect a public electronic warfare reference library."""

import hashlib
import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st

from radar_rebels import bench, library
from radar_rebels.bench_plot import plot_pulses
from radar_rebels.eob_atlas_view import atlas_view
from radar_rebels.presentation import (
    ROOT,
    briefing_notes,
    exercise_map,
    metrics,
    page_heading,
    panel_title,
    reference_table,
)

NAVIGATION = {
    "bench": ("RF overlap", "graphic_eq"),
    "atlas": ("EOB atlas", "map"),
    "scope": ("Library scope", "bookmarks"),
    "catalogue": ("Source catalogue", "database"),
    "jobs": ("Prepare records", "tune"),
    "library": ("Built library", "library_books"),
}


def go(view: str) -> None:
    state = st.session_state
    if view in {"catalogue", "jobs", "library"} and "records" not in state:
        view = "scope"
    elif view == "library" and "artifact" not in state:
        view = "jobs"
    state.view = view


def select_pack() -> None:
    state = st.session_state
    packs = tuple(p for p in library.PACKS if state.get(f"pack_{p}", p in state.packs))
    if packs == state.packs:
        return
    state.packs = packs
    for key in ("records", "prepared", "artifact"):
        state.pop(key, None)


def select_job() -> None:
    state = st.session_state
    jobs = tuple(j for j in library.JOBS if state.get(f"job_{j}", j in state.jobs))
    if jobs == state.jobs:
        return
    state.jobs = jobs
    state.pop("prepared", None)
    state.pop("artifact", None)


def query_catalogue() -> None:
    state = st.session_state
    select_pack()
    if not state.packs:
        go("scope")
        return
    state.records = library.query(state.packs)
    state.pop("prepared", None)
    state.pop("artifact", None)
    go("catalogue")


def prepare_records() -> None:
    state = st.session_state
    if "records" not in state:
        go("scope")
        return
    select_job()
    state.prepared = library.prepare(state.records, state.jobs)
    state.pop("artifact", None)


def build_library(*, from_source: bool = False) -> None:
    state = st.session_state
    if "records" not in state or (not from_source and "prepared" not in state):
        go("jobs")
        return
    jobs = () if from_source else state.jobs
    prepared = library.prepare(state.records, jobs) if from_source else state.prepared
    blob = library.export_library(state.packs, jobs, prepared)
    metadata = library.verify_library(blob, state.packs, jobs)
    state.jobs = jobs
    state.prepared = prepared
    state.artifact = (blob, metadata)
    go("library")


def sidebar() -> None:
    state = st.session_state
    requirements = {
        "bench": "",
        "atlas": "",
        "scope": "",
        "catalogue": ""
        if "records" in state
        else "Select a reading list and query the public catalogue.",
        "jobs": "" if "records" in state else "Query the catalogue to prepare records.",
        "library": ""
        if "artifact" in state
        else "Build the library to inspect and download it.",
    }
    with st.sidebar:
        st.html(
            '<div class="brand"><img src="app/static/mark.svg" width="42" height="42" alt="">'
            "<div><strong>radar-rebels</strong><span>EW reference libraries</span></div></div>"
        )
        with st.container(key="workflow_navigation", gap="xxsmall"):
            st.html('<p class="rail-label">Workspace</p>')
            for view, (name, icon) in NAVIGATION.items():
                st.button(
                    name,
                    icon=f":material/{icon}:",
                    key=f"nav_{view}",
                    width="stretch",
                    type="primary" if state.view == view else "tertiary",
                    on_click=go,
                    args=(view,),
                    disabled=bool(requirements[view]),
                    help=requirements[view] or None,
                )
        with st.container(key="rail_source"):
            st.html(
                '<div class="rail-library"><span class="rail-label">Local collection</span>'
                f"<strong>Surface-to-air systems</strong><code>{library.SOURCE_EDITION}</code></div>"
            )


def bench_view() -> None:
    rows = bench.samples()
    page_heading(
        "RF and pulse-width overlap",
        "Compare the carrier frequency and pulse duration of five fictional lab-generator channels.",
        section="Signal bench",
    )
    labels = dict(zip(rows.key, rows.label, strict=True))
    keys = rows.key.tolist()
    selected = st.multiselect(
        "Visible channels",
        keys,
        default=keys,
        format_func=labels.__getitem__,
        key="channel",
        persist_state="session",
        placeholder="Select lab channels",
    )
    with st.container(key="card_bench"):
        plot_pulses(rows[rows.key.isin(selected)], key="bench_envelopes")
    with st.expander("How to read the axes"):
        st.markdown(
            "**RF carrier frequency (MHz)** counts oscillations of the carrier inside the pulse. "
            "One megahertz is one million cycles per second."
        )
        st.markdown(
            "**Pulse width (µs)** is the time between the rising and falling edges of a pulse envelope, "
            "measured here at half its amplitude. One microsecond is one millionth of a second."
        )
        st.caption(
            "The channel envelopes are illustrative laboratory settings. "
            "The historical system library has its own catalogue."
        )


def scope_view() -> None:
    state = st.session_state
    page_heading(
        "EW reference library",
        "Aircraft use mission data files to interpret the signals their sensors receive. "
        "Build a desktop reference library for the 2K12 Kub, 9K33 Osa and S-300V surface-to-air systems.",
    )
    members = {item for pack in state.packs for item in library.PACK_SYSTEMS[pack]}
    selected_ids = sorted(members, key=lambda code: int(code.split("-")[1]))
    metrics(
        [
            (
                "Reading lists",
                str(len(state.packs)),
                f"of {len(library.PACKS)} selected",
            ),
            (
                "Systems in scope",
                str(len(members)),
                " / ".join(selected_ids) or "empty selection",
            ),
            ("Library format", "SQLite", "portable desktop edition"),
        ]
    )
    left, right = st.columns([1.4, 1], gap="medium")
    with left, st.container(key="card_packs", gap="small"):
        panel_title("Historical reading lists")
        st.caption("Each fictional regional list selects published entries for study.")
        for pack, name in library.PACKS.items():
            st.checkbox(
                f"**{name}**  \n{library.PACK_CODES[pack]} · {' / '.join(library.PACK_SYSTEMS[pack])}",
                key=f"pack_{pack}",
                value=pack in state.packs,
                on_change=select_pack,
                width="stretch",
            )
        st.button(
            "Query public catalogue",
            key="query_catalogue",
            icon=":material/database:",
            type="primary",
            width="stretch",
            disabled=not state.packs,
            on_click=query_catalogue,
        )
        if not state.packs:
            st.caption("Select a reading list to query its systems.")
    with right:
        with st.container(key="card_atlas_link"):
            panel_title("Regional exercise maps")
            st.write(
                "View fictional emitters and their EOB memberships across four areas."
            )
            st.button(
                "Open EOB atlas", icon=":material/map:", on_click=go, args=("atlas",)
            )
        briefing_notes()
        with st.expander("Reading-list locations in Germany"):
            exercise_map(state.packs)


def catalogue_view() -> None:
    state = st.session_state
    records = state.records
    page_heading(
        "Source catalogue",
        "Review the names and historical context in the local SQLite catalogue.",
    )
    left, right = st.columns([1.8, 1], gap="medium")
    with left, st.container(key="card_identities"):
        panel_title("System identities", f"{len(records)} records")
        reference_table(records, source=True)
    with right, st.container(key="card_receipt"):
        panel_title("Library scope")
        st.markdown("**Selected reading lists**")
        st.write(" · ".join(library.PACKS[p] for p in state.packs))
        st.caption(
            "Prepare the name index and review source coverage, or build an edition directly from the published entries."
        )
        st.button(
            "Choose library jobs",
            type="primary",
            width="stretch",
            icon=":material/tune:",
            on_click=go,
            args=("jobs",),
        )
        st.button(
            "Build from source",
            width="stretch",
            icon=":material/library_books:",
            on_click=build_library,
            kwargs={"from_source": True},
        )


def jobs_view() -> None:
    state = st.session_state
    source = state.records
    prepared = state.get("prepared")
    page_heading(
        "Prepare library records",
        "Review the name index and provenance before building a library edition.",
    )
    left, right = st.columns([1, 1.5], gap="medium")
    with left, st.container(key="card_jobs", gap="small"):
        panel_title("Library jobs")
        for job, name in library.JOBS.items():
            st.checkbox(
                f"**{name}**  \n{library.JOB_DETAILS[job]}",
                key=f"job_{job}",
                value=job in state.jobs,
                on_change=select_job,
                width="stretch",
            )
        st.button(
            "Run library jobs" if state.jobs else "Use source records",
            type="primary",
            width="stretch",
            icon=":material/play_arrow:",
            on_click=prepare_records,
        )
        if prepared is not None:
            st.button(
                "Build SQLite library",
                width="stretch",
                icon=":material/library_books:",
                on_click=build_library,
            )
    with right, st.container(key="card_records"):
        if prepared is None:
            panel_title("Selected system records")
            reference_table(source)
        else:
            panel_title("Prepared system records")
            before = sum(map(len, source.aliases))
            after = sum(map(len, prepared.aliases))
            st.caption(
                f"{before} original name entries · {after} prepared index entries"
            )
            reference_table(prepared, state.jobs)


def search_library(blob: bytes, term: str) -> pd.DataFrame:
    """Look up names in the database generated by this session."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(blob)
        db.execute("PRAGMA query_only=ON")
        entries = pd.read_sql_query(
            "SELECT system_id, name, aliases, context FROM system_index ORDER BY length(system_id), system_id",
            db,
        )

    def search_key(value: str) -> str:
        return "".join(char for char in value.casefold() if char.isalnum())

    needle = search_key(term)
    if term.strip():
        matching = [
            bool(needle)
            and any(
                needle in search_key(label)
                for label in (row.system_id, row.name, *row.aliases.split(" · "))
            )
            for row in entries.itertuples(index=False)
        ]
        entries = entries.loc[matching]
    return entries.rename(
        columns={
            "system_id": "Designation",
            "name": "System",
            "aliases": "Indexed names",
            "context": "Historical context",
        }
    )


def library_view() -> None:
    state = st.session_state
    blob, manifest = state.artifact
    digest = hashlib.sha256(blob).hexdigest()
    filename = f"radar-rebels-{digest[:10]}.sqlite"
    page_heading(
        "Built reference library",
        "Search the compiled edition or download it for use in an offline SQLite reader.",
    )
    metrics(
        [
            ("Systems", str(manifest["system_count"]), "in this edition"),
            ("Indexed names", str(manifest["alias_count"]), "catalogue entries"),
            ("Reading lists", str(len(state.packs)), "selected for this build"),
        ]
    )
    left, right = st.columns([1.5, 1], gap="medium")
    with left, st.container(key="card_download"):
        panel_title("Download library", f"{len(blob):,} bytes")
        st.html(
            f'<div class="file-summary"><span class="file-type">DB</span><div><strong>{filename}</strong>'
            "<small>Verified SQLite database</small></div></div>"
        )
        st.download_button(
            "Download SQLite library",
            data=blob,
            file_name=filename,
            mime="application/vnd.sqlite3",
            key="download",
            icon=":material/download:",
            type="primary",
            on_click="ignore",
        )
        with st.expander("File checksum"):
            st.caption("SHA-256 of the complete database")
            st.code(digest, language=None, wrap_lines=True)
    with right, st.container(key="card_manifest"):
        panel_title("Edition details")
        st.markdown("**Reading lists**")
        st.write(", ".join(library.PACKS[p] for p in state.packs))
        st.markdown("**Jobs applied**")
        st.write(" · ".join(library.JOBS[j] for j in state.jobs) or "Source records")
    with st.container(key="card_search"):
        panel_title("Search this library")
        term = st.text_input(
            "System name or designation",
            placeholder="e.g. Osa, SA-6 or S-300V",
            key="inventory_search",
        )
        matches = search_library(blob, term)
        if matches.empty:
            st.info("No system in this edition matches that name.")
        else:
            st.dataframe(
                matches[["Designation", "System", "Indexed names"]],
                hide_index=True,
                width="stretch",
            )
            names = dict(zip(matches.Designation, matches.System, strict=True))
            selected = st.selectbox(
                "Inspect an entry",
                list(names),
                format_func=lambda code: f"{code} · {names[code]}",
            )
            record = matches.loc[matches.Designation == selected].iloc[0]
            st.write(record["Historical context"])
        st.caption("Search results are read from the compiled database.")


def main() -> None:
    st.set_page_config(
        page_title="radar-rebels · EW reference library",
        page_icon=str(ROOT / "static/mark.svg"),
        layout="wide",
        initial_sidebar_state=248,
    )
    state = st.session_state
    state.setdefault("view", "bench")
    state.setdefault("packs", ("NORTH", "RHINE"))
    state.setdefault("jobs", ("aliases", "citations"))
    go(state.view)
    st.html(ROOT / "style.css")
    sidebar()
    {
        "bench": bench_view,
        "atlas": atlas_view,
        "scope": scope_view,
        "catalogue": catalogue_view,
        "jobs": jobs_view,
        "library": library_view,
    }[state.view]()


if __name__ == "__main__":
    main()
