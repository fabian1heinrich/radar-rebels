"""Query the emitter database for the selected EOBs and inspect spectral overlap."""

from collections.abc import Mapping
from functools import partial
from html import escape
from typing import Any

import pandas as pd
import streamlit as st

from radar_rebels import emitter_db, health, pipeline, spectrum_chart, state, threat_map
from radar_rebels.presentation import (
    count_text,
    joined,
    metric_row,
    page_heading,
    panel_title,
)
from radar_rebels.roster_query import RosterQueryError, select_ids

ALL_EMITTERS = "SELECT DISTINCT emitter_id\nFROM emitters\nORDER BY emitter_id"
EXAMPLE_SQL = "SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz > 8000"
TOP_PAIRS = 25
AXIS_PAIRS = {
    "RF × PW": ("rf", "pw"),
    "RF × PRI": ("rf", "pri"),
    "PRI × PW": ("pri", "pw"),
}
MODE_COLUMNS = {
    "mode_id": st.column_config.TextColumn("Mode ID"),
    "designator": st.column_config.TextColumn("System"),
    "label": st.column_config.TextColumn("Emitter"),
    "mode": st.column_config.TextColumn("Mode"),
    "source": st.column_config.TextColumn("Source"),
    "revision": st.column_config.NumberColumn("Rev", format="%d"),
    "rf_min_mhz": st.column_config.NumberColumn("RF min (MHz)", format="%.0f"),
    "rf_max_mhz": st.column_config.NumberColumn("RF max (MHz)", format="%.0f"),
    "pw_min_us": st.column_config.NumberColumn("PW min (µs)", format="%.2f"),
    "pw_max_us": st.column_config.NumberColumn("PW max (µs)", format="%.2f"),
    "pri_min_us": st.column_config.NumberColumn("PRI min (µs)", format="%.0f"),
    "pri_max_us": st.column_config.NumberColumn("PRI max (µs)", format="%.0f"),
    "last_observed": st.column_config.DateColumn(
        "Last observed",
        format="D MMM YYYY",
        help="Date of the newest observation behind this record.",
    ),
    "source_reliability": st.column_config.TextColumn(
        "Reliability",
        help="NATO admiralty code. Letter: source reliability, A completely reliable, "
        "B usually reliable, C fairly reliable, D not usually reliable, E unreliable, "
        "F cannot be judged. Digit: information credibility, 1 confirmed, "
        "2 probably true, 3 possibly true, 4 doubtful, 5 improbable, "
        "6 cannot be judged. Example: B2.",
    ),
    "eob_ids": st.column_config.TextColumn("EOB"),
}
SOURCE_LETTERS = {
    "A": "completely reliable",
    "B": "usually reliable",
    "C": "fairly reliable",
    "D": "not usually reliable",
    "E": "unreliable",
    "F": "reliability cannot be judged",
}
CREDIBILITY_DIGITS = {
    1: "confirmed",
    2: "probably true",
    3: "possibly true",
    4: "doubtful",
    5: "improbable",
    6: "truth cannot be judged",
}
CHART_KEY = "overlap_chart"
PAIRS_KEY = "overlap_pairs"
HEALTH_COLUMNS = {
    "mode_id": st.column_config.TextColumn("Mode ID"),
    "designator": st.column_config.TextColumn("System"),
    "mode": st.column_config.TextColumn("Mode"),
    "source": st.column_config.TextColumn("Source"),
    "intercepts": st.column_config.NumberColumn("Intercepts", format="%d"),
    "outlier_share": st.column_config.NumberColumn(
        "Outliers", format="percent", help="Estimated share of outlier intercepts"
    ),
    "age_days": st.column_config.NumberColumn(
        "Age (days)", format="%d", help="Days between last observation and data as-of"
    ),
    "source_reliability": st.column_config.TextColumn("Reliability"),
    "issues": st.column_config.TextColumn("Issues"),
}


def sql_editor(codes: tuple[str, ...]) -> None:
    session = st.session_state
    with st.expander("Custom SQL query", icon=":material/code:"):
        st.caption(
            "Tables: emitters(emitter_id, label, designator, function, eob_id) and "
            "modes(mode_id, emitter_id, designator, mode, rf_min_mhz, rf_max_mhz, pw_min_us, "
            "pw_max_us, pri_min_us, pri_max_us), limited to the selected EOBs. "
            f"Return emitter_id, for example `{EXAMPLE_SQL}`. "
            "Replace loads all matches, Add loads only new emitters."
        )
        with st.form("sql_form"):
            sql = st.text_area(
                "SQL",
                value=ALL_EMITTERS,
                key="sql",
                height=104,
                max_chars=6000,
                persist_state="session",
            )
            mode = st.radio(
                "Apply results",
                ("Replace list", "Add to list"),
                horizontal=True,
                key="sql_mode",
            )
            run = st.form_submit_button("Run SQL", icon=":material/play_arrow:")
        if run:
            try:
                found = select_ids(
                    sql, emitter_db.emitters(codes), emitter_db.query_modes(codes)
                )
            except RosterQueryError as error:
                st.error(str(error))
            else:
                if mode == "Add to list":
                    existing = set(session.query_rows.emitter_id)
                    fetch = [key for key in found if key not in existing]
                    rows = session.query_rows
                    if fetch:
                        rows = pd.concat(
                            [rows, emitter_db.query_modes(codes, fetch)],
                            ignore_index=True,
                        )
                else:
                    rows = emitter_db.query_modes(codes, list(found))
                state.set_query(rows, state.SQL_ORIGIN, sql)
                st.success(f"Matched {count_text(len(found), 'distinct emitter')}.")
        if session.query_origin == state.SQL_ORIGIN:
            st.button(
                "Restore EOB query",
                key="restore_query",
                on_click=state.use_eob_query,
                args=(codes,),
            )


def top_pairs(pairs: pd.DataFrame, *, key: str) -> pd.DataFrame:
    """The strongest overlaps unless the user asks for all of them."""
    if len(pairs) <= TOP_PAIRS:
        return pairs
    if st.toggle(f"Show all {len(pairs)} overlaps", key=key):
        return pairs
    st.caption(f"Showing the {TOP_PAIRS} strongest of {len(pairs)} overlaps by score.")
    return pairs.head(TOP_PAIRS)


def axis_selector(key: str) -> tuple[str, str]:
    choice = st.segmented_control(
        "Axes",
        list(AXIS_PAIRS),
        default="RF × PW",
        key=key,
        persist_state="session",
        label_visibility="collapsed",
    )
    return AXIS_PAIRS[choice or "RF × PW"]


# --------------------------------------------------------- focus (pure helpers)


def pair_key(left: Any, right: Any) -> tuple[str, str]:
    """Canonical (left_mode_id, right_mode_id) with left < right."""
    a, b = str(left), str(right)
    return (a, b) if a <= b else (b, a)


def pair_keys(pairs: pd.DataFrame) -> list[tuple[str, str]]:
    if pairs is None or pairs.empty:
        return []
    return [
        pair_key(a, b)
        for a, b in zip(pairs.left_mode_id, pairs.right_mode_id, strict=True)
    ]


def chart_pick(
    selection: Mapping[str, Any] | None,
) -> tuple[tuple[str, str] | None, str | None]:
    """(picked pair, picked mode) from an ``st.altair_chart`` selection event.

    ``selection["pair_pick"] == [{"left_mode_id": ..., "right_mode_id": ...}]``,
    ``selection["mode_pick"] == [{"mode_id": ...}]``; empty selections may be {}.
    """
    selection = selection or {}
    pair, mode = None, None
    for item in selection.get(spectrum_chart.PAIR_SELECTION) or []:
        if item.get("left_mode_id") is not None and item.get("right_mode_id"):
            pair = pair_key(item["left_mode_id"], item["right_mode_id"])
            break
    for item in selection.get(spectrum_chart.MODE_SELECTION) or []:
        if item.get("mode_id") is not None:
            mode = str(item["mode_id"])
            break
    return pair, mode


def strongest_pair(pairs: pd.DataFrame, mode_id: str) -> tuple[str, str] | None:
    """The highest-scoring pair that involves ``mode_id``; None when it has none."""
    if pairs is None or pairs.empty:
        return None
    hit = pairs[
        (pairs.left_mode_id.astype(str) == mode_id)
        | (pairs.right_mode_id.astype(str) == mode_id)
    ]
    if hit.empty:
        return None
    top = hit.sort_values("score", ascending=False, kind="stable").iloc[0]
    return pair_key(top.left_mode_id, top.right_mode_id)


def resolve_focus_pair(
    pairs: pd.DataFrame, focus: tuple[str, str] | list[str] | None
) -> tuple[str, str] | None:
    """The focus pair when it is still ambiguous, else the top-scoring pair."""
    keys = pair_keys(pairs)
    if not keys:
        return None
    if focus and len(focus) == 2 and pair_key(*focus) in keys:
        return pair_key(*focus)
    best = pairs.sort_values("score", ascending=False, kind="stable").iloc[0]
    return pair_key(best.left_mode_id, best.right_mode_id)


def pair_row(pairs: pd.DataFrame, pair: tuple[str, str]) -> pd.Series:
    """The pairs row of ``pair``, oriented as stored."""
    return pairs.iloc[pair_keys(pairs).index(pair_key(*pair))]


def table_pick(shown: pd.DataFrame, rows: list[int]) -> tuple[str, str] | None:
    """The pair of the selected row of the pair table (rows of ``shown``)."""
    for r in rows:
        if 0 <= int(r) < len(shown):
            row = shown.iloc[int(r)]
            return pair_key(row.left_mode_id, row.right_mode_id)
    return None


def focus_highlight(pair: tuple[str, str] | None, mode: str | None) -> tuple[str, ...]:
    """Mode ids to highlight in the spectrum chart."""
    ids = list(pair or ())
    if mode and mode not in ids:
        ids.append(mode)
    return tuple(ids)


def outside_bounds(rows: pd.DataFrame, intercepts: pd.DataFrame) -> dict[str, tuple]:
    """{mode_id: (intercepts outside the mode's current bounds, all intercepts)}."""
    out: dict[str, tuple[int, int]] = {}
    if intercepts is None or intercepts.empty:
        return out
    bounds = rows.drop_duplicates("mode_id").set_index("mode_id")
    for mode_id, group in intercepts.groupby("mode_id", sort=False):
        if mode_id not in bounds.index:
            continue
        mode = bounds.loc[mode_id]
        inside = pd.Series(True, index=group.index)
        for axis, column in spectrum_chart.INTERCEPT_COLUMNS.items():
            lo, hi = spectrum_chart.AXES[axis]["min"], spectrum_chart.AXES[axis]["max"]
            values = pd.to_numeric(group[column], errors="coerce")
            inside &= values.between(mode[lo], mode[hi]) | values.isna()
        out[str(mode_id)] = (int((~inside).sum()), len(group))
    return out


def reliability_text(code: Any) -> str:
    parsed = health.parse_reliability(code)
    if parsed is None:
        return "unrated" if code is None or pd.isna(code) else str(code)
    letter, digit = parsed
    return f"{letter}{digit} · {SOURCE_LETTERS[letter]}, {CREDIBILITY_DIGITS[digit]}"


def date_text(value: Any, as_of: Any = None) -> str:
    when = pd.to_datetime(value, errors="coerce")
    if pd.isna(when):
        return "unknown"
    text = when.strftime("%-d %b %Y")
    ref = pd.to_datetime(as_of, errors="coerce")
    if pd.notna(ref):
        text += f" ({(ref - when).days:,} days before as-of)"
    return text


def pair_sites(
    sites: pd.DataFrame, rows: pd.DataFrame, pair: tuple[str, str]
) -> list[str]:
    """Site ids of the scope that host either system of the pair."""
    if sites.empty:
        return []
    systems = set(rows[rows.mode_id.astype(str).isin(pair)].system_id)
    return list(sites[sites.system_id.isin(systems)].site_id.astype(str))


# ------------------------------------------------------------------ callbacks


def on_chart_select(key: str, pairs: pd.DataFrame) -> None:
    session = st.session_state
    event = session.get(key)
    pair, mode = chart_pick(getattr(event, "selection", None))
    if pair is None and mode is not None:
        pair = strongest_pair(pairs, mode)
    if pair is None and mode is None:
        return  # cleared with a double click: keep the focus
    if pair is not None:
        session[state.FOCUS_PAIR_KEY] = pair
    session[state.FOCUS_MODE_KEY] = mode
    state.reset_selection(PAIRS_KEY)


def on_pair_select(key: str, shown: pd.DataFrame) -> None:
    session = st.session_state
    event = session.get(key)
    rows = getattr(getattr(event, "selection", None), "rows", None) or []
    pair = table_pick(shown, rows)
    if pair is None:
        return
    session[state.FOCUS_PAIR_KEY] = pair
    session[state.FOCUS_MODE_KEY] = None
    state.reset_selection(CHART_KEY)


# ---------------------------------------------------------------------- cards


@st.cache_data(show_spinner=False, max_entries=8)
def cached_intercepts(mode_ids: tuple[str, ...], dataset: str) -> pd.DataFrame:
    """Intercepts of the queried modes; ``dataset`` (its hash) keys the cache."""
    return emitter_db.intercepts(list(mode_ids))


def health_card(rows: pd.DataFrame, intercepts: pd.DataFrame) -> None:
    as_of = state.dataset_info().get("as_of")
    report = health.data_health(rows, intercepts, as_of=as_of)
    summary = report.summary
    with st.container(key="card_health"):
        panel_title(
            "Data health",
            f"{summary['modes']} modes · {summary['intercepts']:,} intercepts"
            + (f" · as of {as_of}" if as_of else ""),
        )
        low = summary.get("low_reliability")
        metric_row(
            [
                ("Duplicate records", summary["duplicates"], None),
                ("Thin modes", summary["modes_below_min_intercepts"], None),
                ("Estimated outliers", f"{summary['estimated_outliers']:,}", None),
                ("Stale records", summary.get("stale", 0) or 0, None),
                ("Low reliability", "n/a" if low is None else low, None),
            ]
        )
        if report.issues:
            items = "".join(f"<li>{escape(text)}</li>" for text in report.issues[:5])
            st.html(f'<ul class="health-issues">{items}</ul>')
        else:
            st.caption("No data-quality issues found.")
        st.caption(
            "Thin modes have fewer than 8 intercepts; stale records were last observed "
            "more than 730 days before the data as-of date; low reliability is worse "
            "than C3. The preparation jobs clean these up."
        )
        with st.expander("Per-mode health", icon=":material/table_rows:"):
            per_mode = report.per_mode.copy()
            per_mode["issues"] = per_mode["issues"].map(
                lambda found: "; ".join(found) if found else "—"
            )
            st.dataframe(
                per_mode,
                column_config=HEALTH_COLUMNS,
                hide_index=True,
                width="stretch",
                height=300,
            )


def overlap_card(
    rows: pd.DataFrame, pairs: pd.DataFrame, focus: tuple[str, str] | None
) -> tuple[str, str, dict[str, str]]:
    session = st.session_state
    palette = spectrum_chart.system_palette(rows.designator.unique())
    with st.container(key="card_overlap"):
        panel_title("Spectral overlap", f"{len(pairs)} ambiguous pairs")
        x, y = axis_selector("axes_query")
        chart_tab, matrix_tab = st.tabs(["Spectrum", "Overlap matrix"])
        with chart_tab:
            shown = top_pairs(pairs, key="show_all_query")
            highlight = focus_highlight(focus, session.get(state.FOCUS_MODE_KEY))
            chart_key = state.versioned_key(CHART_KEY)
            st.altair_chart(
                spectrum_chart.spectrum_chart(
                    rows,
                    shown,
                    x=x,
                    y=y,
                    palette=palette,
                    highlight_mode_ids=highlight,
                ),
                width="stretch",
                on_select=partial(on_chart_select, chart_key, pairs),
                selection_mode=[
                    spectrum_chart.PAIR_SELECTION,
                    spectrum_chart.MODE_SELECTION,
                ],
                key=chart_key,
            )
            if len(shown):
                st.caption(
                    "Click a red overlap, a mode box or a table row to drill into a "
                    "pair. Double-click the chart to clear its selection."
                )
                table = spectrum_chart.pair_table(shown)
                table.insert(0, "Focus", [k == focus for k in pair_keys(shown)])
                table_key = state.versioned_key(PAIRS_KEY)
                st.dataframe(
                    table,
                    column_config={
                        "Focus": st.column_config.CheckboxColumn(
                            "Focus", help="Shown in the pair drill-down", width="small"
                        )
                    },
                    hide_index=True,
                    width="stretch",
                    height=min(36 + 35 * len(table), 260),
                    on_select=partial(on_pair_select, table_key, shown),
                    selection_mode="single-row",
                    key=table_key,
                )
        with matrix_tab:
            st.altair_chart(
                spectrum_chart.overlap_matrix(pairs, rows.designator.unique()),
            )
    return x, y, palette


def pair_details_html(
    rows: pd.DataFrame,
    pair_frame: pd.Series,
    outside: Mapping[str, tuple[int, int]],
    as_of: Any,
) -> str:
    modes = rows.drop_duplicates("mode_id").set_index("mode_id")
    blocks = []
    for side in ("left", "right"):
        mode_id = str(pair_frame[f"{side}_mode_id"])
        if mode_id not in modes.index:
            continue
        mode = modes.loc[mode_id]
        out, total = outside.get(mode_id, (0, 0))
        blocks.append(
            '<div class="drill-mode">'
            f"<strong>{escape(str(mode['designator']))} · {escape(str(mode['mode']))}</strong>"
            f"<code>{escape(mode_id)}</code>"
            f"<span>{escape(str(mode['label']))}</span>"
            "<dl>"
            f"<dt>Source</dt><dd>{escape(str(mode['source']))}</dd>"
            "<dt>Reliability</dt>"
            f"<dd>{escape(reliability_text(mode.get('source_reliability')))}</dd>"
            "<dt>Last observed</dt>"
            f"<dd>{escape(date_text(mode.get('last_observed'), as_of))}</dd>"
            "<dt>Outside bounds</dt>"
            f"<dd>{out:,} of {total:,} intercepts</dd>"
            "</dl></div>"
        )
    dims = " · ".join(
        f"{label} {float(pair_frame[f'{dim}_overlap']) * 100:.0f} %"
        for dim, label in (("rf", "RF"), ("pw", "PW"), ("pri", "PRI"))
    )
    score = float(pair_frame["score"]) * 100
    return (
        '<div class="drill-details">'
        f'<p class="drill-score"><b>Overlap score {score:.1f} %</b>'
        f"<span>{escape(dims)}</span></p>" + "".join(blocks) + "</div>"
    )


def drilldown_card(
    rows: pd.DataFrame,
    pairs: pd.DataFrame,
    pair: tuple[str, str],
    intercepts: pd.DataFrame,
    codes: tuple[str, ...],
    axes: tuple[str, str],
    palette: dict[str, str],
) -> None:
    session = st.session_state
    x, y = axes
    row = pair_row(pairs, pair)
    pair_intercepts = intercepts[intercepts.mode_id.astype(str).isin(pair)]
    as_of = state.dataset_info().get("as_of")
    region = emitter_db.regions().set_index("region_id").loc[state.region_id()]
    sites = emitter_db.sites(codes)
    hosts = pair_sites(sites, rows, pair)
    with st.container(key="card_drilldown"):
        panel_title(
            "Pair drill-down",
            f"{row.left_designator} × {row.right_designator} · "
            f"{row.left_mode_id} / {row.right_mode_id}",
        )
        chart_col, side_col = st.columns([1.75, 1], gap="medium")
        with chart_col:
            st.altair_chart(
                spectrum_chart.intercept_drilldown(
                    rows, pair_intercepts, row, x=x, y=y, palette=palette, width=470
                ),
                width="content",
            )
            st.caption(
                "Filled dots lie inside the mode's current bounds, hollow dots outside "
                "(outliers or cut by tightening). Scroll to zoom."
            )
        with side_col:
            st.pydeck_chart(
                threat_map.mini_map(
                    sites,
                    hosts,
                    colors=threat_map.eob_colors(codes),
                    height=240,
                    focus_countries=region.focus_countries,
                    width_px=380,
                    target_altitude_m=session.get("target_altitude"),
                ),
                height=240,
            )
            st.caption(
                f"{len(hosts)} site{'s' if len(hosts) != 1 else ''} in scope host "
                "either system."
            )
            st.html(
                pair_details_html(
                    rows, row, outside_bounds(rows, pair_intercepts), as_of
                )
            )


def query_view(codes: tuple[str, ...]) -> None:
    session = st.session_state
    page_heading(
        "Emitter query",
        "Fetch every mode of the expected emitters, or narrow the list with SQL.",
    )
    region = emitter_db.regions().set_index("region_id").label[state.region_id()]
    st.caption(f"{region} · {' / '.join(codes) if codes else 'No EOB selected'}")
    sql_editor(codes)
    rows = session.query_rows
    if rows.empty:
        st.info(
            "The query returned no modes. Change the EOB selection or run a custom SQL query."
        )
        return
    summary = pipeline.metrics(rows)
    metric_row(
        [
            ("Modes", summary["modes"], None),
            ("Emitters", summary["emitters"], None),
            ("Systems", summary["systems"], None),
            ("Ambiguous pairs", summary["ambiguous_pairs"], None),
        ]
    )
    with st.container(key="card_query"):
        panel_title("Query result", session.query_origin)
        shown = joined(rows)[[c for c in MODE_COLUMNS if c in rows.columns]]
        if "last_observed" in shown:
            shown["last_observed"] = pd.to_datetime(
                shown["last_observed"], errors="coerce"
            )
        st.dataframe(
            shown,
            column_config=MODE_COLUMNS,
            hide_index=True,
            width="stretch",
            height=320,
        )
    intercepts = cached_intercepts(
        tuple(rows.mode_id.astype(str)), state.dataset_info().get("sha256", "")
    )
    health_card(rows, intercepts)
    pairs = pipeline.overlap_pairs(rows)
    focus = resolve_focus_pair(pairs, session.get(state.FOCUS_PAIR_KEY))
    session[state.FOCUS_PAIR_KEY] = focus
    x, y, palette = overlap_card(rows, pairs, focus)
    if focus is not None:
        drilldown_card(rows, pairs, focus, intercepts, codes, (x, y), palette)
    st.button(
        "Prepare these records",
        key="prepare_result",
        type="primary",
        icon=":material/arrow_forward:",
        on_click=state.go,
        args=("jobs",),
    )
