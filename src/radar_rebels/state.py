"""Session state shared by the three workflow screens."""

from functools import cache
from importlib import metadata

import streamlit as st

from radar_rebels import emitter_db

NAVIGATION = {
    "scope": ("EOB scope", "map"),
    "query": ("Emitter query", "database"),
    "jobs": ("Prepare & export", "tune"),
    "replay": ("Replay & verify", "verified"),
}
# Views that need no emitter query (the others query the selected EOBs on entry).
STANDALONE_VIEWS = ("scope", "replay")
DEFAULT_REGION = "germany"
DEFAULT_EOBS = ("EOB-N", "EOB-E")
EOB_ORIGIN = "EOB selection"
SQL_ORIGIN = "Custom SQL"
# Keys that describe a preparation run; cleared whenever its inputs change.
PREPARATION_KEYS = (
    "run_request",
    "review",
    "result",
    "result_time",
    "run_steps",
    "override_request",
    "override_error",
)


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


REGION_KEY = "scope_region"
LAST_REGION_KEY = "last_region"


def region_id() -> str:
    """The chosen exercise area; the last valid one while the control is empty.

    Clicking the active option of the segmented control deselects it (value
    None); the app keeps showing the last region instead of failing.
    """
    session = st.session_state
    chosen = session.get(REGION_KEY)
    if chosen is not None and chosen in set(emitter_db.regions().region_id):
        session[LAST_REGION_KEY] = chosen
        return chosen
    return session.get(LAST_REGION_KEY, DEFAULT_REGION)


def restore_region() -> None:
    """on_change of the "Exercise area" control: re-select the last region when
    the user deselects the active option."""
    session = st.session_state
    if session.get(REGION_KEY) is None:
        session[REGION_KEY] = session.get(LAST_REGION_KEY, DEFAULT_REGION)


# Linked site selection on the scope screen: one list of site ids.
FOCUS_SITES_KEY = "focus_sites"


def focus_sites() -> list[str]:
    return list(st.session_state.get(FOCUS_SITES_KEY, []))


def set_focus_sites(site_ids) -> None:
    st.session_state[FOCUS_SITES_KEY] = list(dict.fromkeys(str(s) for s in site_ids))


# Linked overlap exploration on the query screen: (left_mode_id, right_mode_id).
FOCUS_PAIR_KEY = "focus_pair"
FOCUS_MODE_KEY = "focus_mode"


def versioned_key(base: str) -> str:
    """Key of a selectable chart or table; bumping the version (``reset_selection``)
    remounts it without its now stale selection."""
    return f"{base}_{st.session_state.get(f'{base}_version', 0)}"


def reset_selection(base: str) -> None:
    """Clear the selection of a versioned widget, only when it has one."""
    session = st.session_state
    event = session.get(versioned_key(base))
    selection = getattr(event, "selection", None) or {}
    if any(bool(value) for value in dict(selection).values()):
        session[f"{base}_version"] = session.get(f"{base}_version", 0) + 1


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
