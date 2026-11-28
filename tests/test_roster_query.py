import pytest
from streamlit.testing.v1 import AppTest

from radar_rebels import app, bench
from radar_rebels.roster_query import RosterQueryError, select_ids


def test_sql_uses_only_selected_area_and_valid_ids():
    roster = bench.emitters()
    assert select_ids(
        "SELECT DISTINCT emitter_id FROM emitters WHERE eob_id = 'LAB-B' ORDER BY emitter_id DESC",
        roster,
    ) == ("E", "D", "C")
    assert select_ids("SELECT * FROM emitters WHERE lower(label)='jade'", roster) == (
        "C",
    )
    for statement in (
        "",
        "DELETE FROM emitters",
        "SELECT * FROM systems",
        "SELECT label FROM emitters",
        "SELECT 'unknown' AS emitter_id",
        "SELECT emitter_id FROM emitters; SELECT 1",
    ):
        with pytest.raises(RosterQueryError):
            select_ids(statement, roster)


def submit(page, area, sql, mode):
    page.text_area(key=f"sql_{area}").set_value(sql)
    page.radio(key=f"sql_mode_{area}").set_value(mode)
    page.button(key=f"FormSubmitter:query_form_{area}-Run SQL").click().run()
    assert not page.exception


def test_sql_edits_flow_into_preparation_and_leave_the_expected_eob_intact():
    page = AppTest.from_file(app.__file__).run()
    page.selectbox(key="atlas_area").set_value("bench").run()
    page.button_group(key="atlas_lists_bench").set_value(["LAB-A"]).run()
    page.button(key="open_query").click().run()
    submit(
        page,
        "bench",
        "SELECT * FROM emitters WHERE emitter_id IN ('A','B')",
        "Replace list",
    )
    assert page.dataframe[0].value.label.tolist() == ["Copper", "Cobalt"]
    assert (
        "2 channel rectangles and 1 shared area"
        in page.get("vega_lite_chart")[0].proto.alt
    )
    submit(page, "bench", "SELECT * FROM emitters WHERE label='Jade'", "Add to list")
    assert page.dataframe[0].value.emitter_id.tolist() == ["A", "B", "C", "C"]
    assert (
        "3 channel rectangles and 2 shared areas"
        in page.get("vega_lite_chart")[0].proto.alt
    )
    page.button(key="prepare_result").click().run()
    page.button(key="run_jobs").click().run()
    assert page.dataframe[0].value.emitter_id.tolist() == ["A", "B", "C"]
    page.button(key="nav_query").click().run()
    submit(page, "bench", "invalid SQL", "Replace list")
    assert page.error and "prepared_rows" in page.session_state
    submit(page, "bench", "SELECT emitter_id FROM emitters WHERE 0", "Replace list")
    assert not page.get("vega_lite_chart") and not page.dataframe
    assert (
        page.button(key="nav_jobs").disabled
        and "prepared_rows" not in page.session_state
    )
    page.button(key="restore_query").click().run()
    assert page.dataframe[0].value.emitter_id.tolist() == ["A", "B", "C"]
    page.button(key="nav_scope").click().run()
    page.selectbox(key="atlas_area").set_value("romania").run()
    page.button_group(key="atlas_lists_romania").set_value([]).run()
    page.button(key="open_query").click().run()
    assert page.button(key="nav_jobs").disabled
    submit(
        page,
        "romania",
        "SELECT DISTINCT emitter_id FROM emitters ORDER BY emitter_id DESC",
        "Replace list",
    )
    assert page.dataframe[0].value.emitter_id.drop_duplicates().tolist() == [
        f"RO-{i:02d}" for i in range(6, 0, -1)
    ]
    page.button(key="nav_scope").click().run()
    assert not page.dataframe and not page.text_area
    page.button(key="open_query").click().run()
    assert not page.dataframe and "Custom SQL" != page.session_state["query_origin"]
    assert not page.exception
