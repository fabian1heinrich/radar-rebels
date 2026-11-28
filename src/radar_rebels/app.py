"""radar-rebels, an offline electronic warfare classroom."""

import hashlib

import streamlit as st

from radar_rebels import exercise
from radar_rebels.presentation import (
    ROOT,
    briefing_notes,
    card_table,
    citation_chart,
    exercise_map,
    metrics,
    page_heading,
    panel_title,
)

NAVIGATION = {
    "eobs": ("Exercise EOBs", "map"),
    "catalogue": ("Catalogue query", "database"),
    "jobs": ("Review jobs", "tune"),
    "debrief": ("Debrief", "inventory_2"),
}
JOB_HINTS = {
    "index": "Narrow draft ranges to indexed pages.",
    "flag": "Mark cards citing the same passage.",
    "median": "Take the median of three clarity scores.",
    "echo": "Draft an editorial note using local rules.",
}


def go(view: str) -> None:
    st.session_state.view = view


def select_pack() -> None:
    state = st.session_state
    state.packs = tuple(p for p in exercise.PACKS if state[f"pack_{p}"])
    state.pop("source_cards", None)
    state.pop("prepared", None)


def select_job() -> None:
    state = st.session_state
    state.jobs = tuple(j for j in exercise.JOBS if state[f"job_{j}"])
    state.pop("prepared", None)


def query_catalogue() -> None:
    state = st.session_state
    state.source_cards = exercise.query(state.packs)
    state.pop("prepared", None)
    go("catalogue")


def run_jobs() -> None:
    state = st.session_state
    state.prepared = exercise.prepare(state.source_cards, state.jobs)


def sidebar() -> None:
    state = st.session_state
    requirements = {
        "eobs": "",
        "catalogue": ""
        if "source_cards" in state
        else "Query an exercise EOB to open the catalogue.",
        "jobs": ""
        if "source_cards" in state
        else "Query an exercise EOB to choose jobs.",
        "debrief": ""
        if "prepared" in state
        else "Run the selected jobs to open the debrief.",
    }
    with st.sidebar:
        st.html(
            '<div class="brand"><img src="app/static/mark.svg" width="42" height="42" alt="">'
            "<div><strong>radar-rebels</strong><span>Training workspace</span></div></div>"
        )
        with st.container(key="workflow_navigation", gap="xxsmall"):
            st.html('<p class="rail-label">Workflow</p>')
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
                '<div class="rail-library"><span class="rail-label">Local catalogue</span>'
                f"<strong>{exercise.HANDBOOK}</strong><code>{exercise.CATALOGUE_VERSION}</code></div>"
            )


def eob_view() -> None:
    state = st.session_state
    page_heading(
        "Electronic warfare lab",
        "Select electronic orders of battle (EOBs) for a fictional classroom review.",
    )
    memberships = [card for pack in state.packs for card in exercise.PACK_CARDS[pack]]
    unique_cards = set(memberships)
    shared = sorted(card for card in unique_cards if memberships.count(card) > 1)
    metrics(
        [
            (
                "Selected EOBs",
                str(len(state.packs)),
                f"of {len(exercise.PACKS)} regional packs",
            ),
            ("Distinct cards", str(len(unique_cards)), "in the query"),
            (
                "Shared cards",
                str(len(shared)),
                "in multiple selected packs",
            ),
        ]
    )
    left, right = st.columns([1.55, 1], gap="medium")
    with left:
        exercise_map(state.packs)
    with right, st.container(key="card_packs", gap="small"):
        panel_title("EOB library", "Multi-select")
        for pack, name in exercise.PACKS.items():
            count = len(exercise.PACK_CARDS[pack])
            st.checkbox(
                f"**{name}**  \n{exercise.PACK_CODES[pack]} · {count} cards",
                key=f"pack_{pack}",
                value=pack in state.packs,
                on_change=select_pack,
                width="stretch",
            )
        if shared:
            st.caption(
                f"Shared across packs · {', '.join(shared)}. The query returns each card once."
            )
        st.button(
            "Query catalogue",
            key="query_catalogue",
            icon=":material/database:",
            type="primary",
            width="stretch",
            disabled=not state.packs,
            on_click=query_catalogue,
        )
        if not state.packs:
            st.caption("Select an EOB pack to enable the query.")
    with right:
        briefing_notes()


def catalogue_view() -> None:
    state = st.session_state
    source = state.source_cards
    page_heading(
        "Catalogue query",
        "Inspect the teaching cards and their draft handbook citations.",
    )
    left, right = st.columns([1.6, 1], gap="medium")
    with left, st.container(key="card_source_chart"):
        panel_title("Citation overlap")
        st.caption("Each box spans the pages and editions cited by one teaching card.")
        citation_chart(source, "source_chart")
        with st.expander("RF and pulse-width example", icon=":material/graphic_eq:"):
            st.html(
                '<img class="concept-plot" src="app/static/spectrum-example.svg" '
                'alt="A schematic with radio frequency on the horizontal axis and pulse width on the vertical axis. '
                'Two fictional ranges share the small hatched intersection.">'
            )
            st.caption(
                "The hatched area belongs to both example ranges. This unscaled illustration introduces "
                "spectrum terminology. The catalogue review uses handbook page and edition data."
            )
    with right, st.container(key="card_receipt"):
        panel_title("Query receipt")
        st.html(
            '<dl class="receipt">'
            f"<div><dt>Source</dt><dd>{exercise.HANDBOOK}</dd></div>"
            f"<div><dt>Selected packs</dt><dd>{', '.join(exercise.PACK_CODES[p] for p in state.packs)}</dd></div>"
            f"<div><dt>Distinct cards</dt><dd>{len(source)}</dd></div>"
            f"<div><dt>Overlapping pairs</dt><dd>{len(exercise.overlap_pairs(source))}</dd></div></dl>"
        )
        st.button(
            "Choose review jobs",
            type="primary",
            icon=":material/tune:",
            width="stretch",
            on_click=go,
            args=("jobs",),
        )
    with st.container(key="card_query_table"):
        panel_title("Source records", f"{len(source)} cards")
        card_table(source, source=True)


def jobs_view() -> None:
    state = st.session_state
    source = state.source_cards
    completed = "prepared" in state
    page_heading(
        "Review jobs",
        "Run catalogue checks and inspect their effect on the selected citations.",
    )
    left, right = st.columns([1.6, 1], gap="medium")
    with left, st.container(key="card_result_chart"):
        if completed:
            panel_title("Reviewed citations", f"{len(state.jobs)} jobs run")
            before, after = (
                len(exercise.overlap_pairs(frame)) for frame in [source, state.prepared]
            )
            st.caption(
                f"Overlapping pairs · {before} before review / {after} after review"
            )
            citation_chart(state.prepared, "prepared_chart")
        else:
            panel_title("Draft citations", "Source")
            st.caption(
                "Run the selected jobs to see the reviewed page and edition ranges."
            )
            citation_chart(source, "draft_chart")
    with right, st.container(key="card_jobs", gap="small"):
        panel_title("Job selection")
        for job, name in exercise.JOBS.items():
            st.checkbox(
                f"**{name}**  \n{JOB_HINTS[job]}",
                key=f"job_{job}",
                value=job in state.jobs,
                on_change=select_job,
                width="stretch",
            )
        st.button(
            "Run selected jobs",
            type="primary",
            icon=":material/play_arrow:",
            width="stretch",
            on_click=run_jobs,
            disabled=not state.jobs,
        )
        if not state.jobs:
            st.caption("Select a job to run the review.")
        if completed:
            st.button(
                "Open debrief",
                icon=":material/inventory_2:",
                width="stretch",
                on_click=go,
                args=("debrief",),
            )
    if completed:
        with st.container(key="card_result_table"):
            panel_title("Reviewed records", f"{len(state.prepared)} cards")
            card_table(state.prepared, state.jobs)


def debrief_view() -> None:
    state = st.session_state
    blob = exercise.export_debrief(state.packs, state.jobs, state.prepared)
    manifest, review = exercise.read_debrief(blob)
    digest = hashlib.sha256(blob).hexdigest()
    filename = f"radar-rebels-debrief-{digest[:8]}.zip"
    page_heading(
        "Exercise debrief", "Review the run and download the classroom archive."
    )
    metrics(
        [
            ("Reviewed cards", str(len(review)), "in the archive"),
            ("Completed jobs", str(len(manifest["jobs"])), "in execution order"),
            (
                "Remaining overlaps",
                str(manifest["stats"]["prepared_overlap_pairs"]),
                "card pairs",
            ),
        ]
    )
    left, right = st.columns([1.5, 1], gap="medium")
    with left, st.container(key="card_download"):
        panel_title("Debrief archive", f"{len(blob):,} bytes")
        st.html(
            f'<div class="file-summary"><span class="file-type">ZIP</span><div><strong>{filename}</strong>'
            "<small>Verified desktop archive</small></div></div>"
        )
        st.write(
            "Open review.csv for the card results and manifest.json for the source, jobs and checksum."
        )
        st.download_button(
            "Download debrief",
            data=blob,
            file_name=filename,
            mime="application/zip",
            key="download",
            icon=":material/download:",
            type="primary",
            on_click="ignore",
        )
        with st.expander("Verify a downloaded copy"):
            st.caption("SHA-256 of the complete ZIP file")
            st.code(digest, language=None, wrap_lines=True)
    with right, st.container(key="card_manifest"):
        panel_title("Run manifest")
        st.markdown("**Exercise EOBs**")
        st.write(", ".join(exercise.PACKS[p] for p in manifest["pack_ids"]))
        st.markdown("**Job sequence**")
        st.markdown(
            "\n".join(
                f"{i}. {exercise.JOBS[j]}" for i, j in enumerate(manifest["jobs"], 1)
            )
        )


def main() -> None:
    st.set_page_config(
        page_title="radar-rebels · EW training lab",
        page_icon=str(ROOT / "static/mark.svg"),
        layout="wide",
        initial_sidebar_state=248,
    )
    state = st.session_state
    state.setdefault("view", "eobs")
    state.setdefault("packs", ("NORTH", "RHINE"))
    state.setdefault("jobs", ("index", "flag"))
    st.html(ROOT / "style.css")
    sidebar()
    {
        "eobs": eob_view,
        "catalogue": catalogue_view,
        "jobs": jobs_view,
        "debrief": debrief_view,
    }[state.view]()


if __name__ == "__main__":
    main()
