"""Session state shared by the three workflow screens."""

from functools import cache
from importlib import metadata

import streamlit as st

from radar_rebels import emitter_db

NAVIGATION = {
    "scope": ("EOB scope", "map"),
    "query": ("Emitter query", "database"),
    "jobs": ("Prepare & export", "tune"),
}
DEFAULT_REGION = "germany"
DEFAULT_EOBS = ("EOB-N", "EOB-E")
EOB_ORIGIN = "EOB selection"
SQL_ORIGIN = "Custom SQL"
# Keys that describe a preparation run; cleared whenever its inputs change.
PREPARATION_KEYS = ("run_request", "review", "result", "result_time")


@cache
def dataset_info() -> dict[str, str]:
    return emitter_db.dataset_info()


def app_version() -> str:
    try:
        return metadata.version("radar-rebels")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def go(view: str) -> None:
    st.session_state.view = view


def clear_preparation() -> None:
    for key in PREPARATION_KEYS:
        st.session_state.pop(key, None)


def set_query(rows, origin: str, sql: str | None = None) -> None:
    state = st.session_state
    if "query_rows" not in state or not state.query_rows.equals(rows):
        clear_preparation()
    state.query_rows = rows
    state.query_origin = origin
    state.custom_sql = sql if origin == SQL_ORIGIN else None


def region_id() -> str:
    return st.session_state.get("scope_region", DEFAULT_REGION)


def eobs_key(region: str) -> str:
    return f"scope_eobs_{region}"


def default_eobs(region: str) -> list[str]:
    """Germany starts with EOB-N and EOB-E; the other regions with both of theirs."""
    ids = list(emitter_db.eobs(region_id=region).eob_id)
    return [e for e in DEFAULT_EOBS if e in ids] if region == DEFAULT_REGION else ids


def use_eob_query(eobs: tuple[str, ...]) -> None:
    set_query(emitter_db.query_modes(eobs), EOB_ORIGIN)


def open_query(eobs: tuple[str, ...]) -> None:
    use_eob_query(eobs)
    go("query")


def selected_eobs() -> tuple[str, ...]:
    """The selected EOB ids of the current region in laydown order."""
    region = region_id()
    chosen = st.session_state.get(eobs_key(region), default_eobs(region))
    return tuple(e for e in emitter_db.eobs(region_id=region).eob_id if e in chosen)
