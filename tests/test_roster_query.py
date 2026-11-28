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


def test_lab_and_regional_sql_drive_the_same_visible_result_and_restore():
    page = AppTest.from_file(app.__file__).run()
    page.selectbox(key="atlas_area").set_value("bench").run()
    page.button_group(key="atlas_lists_bench").set_value(["LAB-A"]).run()
    assert page.dataframe[0].value["Emitter ID"].tolist() == ["A", "B", "C"]
    submit(
        page,
        "bench",
        "SELECT * FROM emitters WHERE emitter_id IN ('A','B')",
        "Replace list",
    )
    assert page.dataframe[0].value.Name.tolist() == ["Copper", "Cobalt"]
    assert (
        "2 channel rectangles and 1 shared area"
        in page.get("vega_lite_chart")[0].proto.alt
    )
    submit(page, "bench", "SELECT * FROM emitters WHERE label='Jade'", "Add to list")
    assert page.dataframe[0].value["Emitter ID"].tolist() == ["A", "B", "C"]
    assert (
        "3 channel rectangles and 2 shared areas"
        in page.get("vega_lite_chart")[0].proto.alt
    )
    submit(page, "bench", "SELECT emitter_id FROM emitters WHERE 0", "Replace list")
    assert not page.get("vega_lite_chart")
    assert not page.dataframe
    submit(page, "bench", "invalid SQL", "Replace list")
    assert page.error and not page.dataframe
    page.button(key="restore_bench").click().run()
    assert page.dataframe[0].value.Name.tolist() == ["Copper", "Cobalt", "Jade"]

    page.selectbox(key="atlas_area").set_value("romania").run()
    page.button_group(key="atlas_lists_romania").set_value([]).run()
    submit(page, "romania", "SELECT DISTINCT emitter_id FROM emitters", "Replace list")
    assert len(page.dataframe[0].value) == 6
    page.button_group(key="atlas_lists_romania").set_value(["RO-A"]).run()
    assert len(page.dataframe[0].value) == 4
    submit(
        page,
        "romania",
        "SELECT * FROM emitters WHERE emitter_id='RO-06'",
        "Add to list",
    )
    assert page.dataframe[0].value["Emitter ID"].tolist() == [
        "RO-01",
        "RO-02",
        "RO-03",
        "RO-04",
        "RO-06",
    ]
    markup = next(
        n.proto.body for n in page.get("html") if "data-emitter-id=" in n.proto.body
    )
    assert (
        'data-emitter-id="RO-06"' in markup and 'data-emitter-id="RO-05"' not in markup
    )
    assert not page.get("vega_lite_chart")
