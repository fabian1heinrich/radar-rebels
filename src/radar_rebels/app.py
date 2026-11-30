"""EOB selection, emitter query, mission data preparation and replay verification."""

import html

import streamlit as st

from radar_rebels import state
from radar_rebels.prepare_view import prepare_view
from radar_rebels.presentation import MARKING, ROOT, classification_banner
from radar_rebels.query_view import query_view
from radar_rebels.replay_view import replay_view
from radar_rebels.scope_view import scope_view

VIEWS = {
    "scope": scope_view,
    "query": query_view,
    "jobs": prepare_view,
    "replay": replay_view,
}


def sidebar() -> None:
    session = st.session_state
    info = state.dataset_info()
    with st.sidebar:
        st.html(
            '<div class="brand"><img src="app/static/mark.svg" width="42" height="42" alt="">'
            "<div><strong>radar-rebels</strong><span>EW mission data workflow</span></div></div>"
        )
        with st.container(key="workflow_navigation", gap="xxsmall"):
            st.html('<p class="rail-label">Workflow</p>')
            for view, (name, icon) in state.NAVIGATION.items():
                blocked = view == "jobs" and (
                    "query_rows" not in session or session.query_rows.empty
                )
                st.button(
                    name,
                    icon=f":material/{icon}:",
                    key=f"nav_{view}",
                    width="stretch",
                    type="primary" if session.view == view else "tertiary",
                    on_click=state.go,
                    args=(view,),
                    disabled=blocked,
                    help="Query at least one emitter mode first." if blocked else None,
                )
        with st.container(key="rail_source"):
            st.html(
                '<div class="rail-library"><span class="rail-label">Data source</span>'
                "<strong>Emitter database</strong>"
                f"<span>Dataset {html.escape(info['dataset_version'])}</span>"
                f"<code>{html.escape(MARKING)}</code></div>"
            )


def main() -> None:
    st.set_page_config(
        page_title="radar-rebels · EW mission data workflow",
        page_icon=str(ROOT / "static/mark.svg"),
        layout="wide",
        initial_sidebar_state=248,
    )
    session = st.session_state
    codes = state.selected_eobs()
    scope = (state.region_id(), codes)
    if session.get("scope") != scope:
        session.scope = scope
        session.query_eobs = codes
        session.pop("query_rows", None)
        state.clear_preparation()
    if session.get("view") not in state.NAVIGATION:
        session.view = "scope"
    if session.view not in state.STANDALONE_VIEWS and "query_rows" not in session:
        state.use_eob_query(codes)
    if session.view == "jobs" and session.query_rows.empty:
        session.view = "query"

    st.html(ROOT / "style.css")
    classification_banner()
    VIEWS[session.view](codes)
    sidebar()


if __name__ == "__main__":
    main()
