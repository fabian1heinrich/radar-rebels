import json
import sqlite3
from contextlib import closing

from streamlit.testing.v1 import AppTest

from radar_rebels import app


def workspace(*, scope=True):
    page = AppTest.from_file(app.__file__, default_timeout=30).run()
    assert not page.exception
    if scope:
        page.sidebar.button(key="nav_catalogue").click().run()
    return page


def click(page, label):
    next(button for button in page.main.button if button.label == label).click().run()
    assert not page.exception


def test_build_and_search_verified_reference_library():
    page = workspace()
    assert [b.label for b in page.sidebar.button] == [
        "EOB workspace",
        "Historical catalogue",
        "Prepare records",
        "Built library",
    ]
    assert page.sidebar.button(key="nav_library").disabled
    click(page, "Query public catalogue")
    assert page.main.dataframe[0].value.Designation.tolist() == [
        "SA-6",
        "SA-8",
        "SA-12",
        "SA-2",
        "SA-3",
        "SA-13",
    ]
    click(page, "Choose library jobs")
    for job in ("echo", "summary"):
        page.checkbox(key=f"job_{job}").check().run()
    click(page, "Run library jobs")
    click(page, "Build SQLite library")
    assert len(page.get("download_button")) == 1
    blob, metadata = page.session_state["artifact"]
    assert blob.startswith(b"SQLite format 3\x00") and metadata["system_count"] == 6
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(blob)
        assert db.execute("SELECT COUNT(*) FROM systems").fetchone() == (6,)
    page.text_input(key="inventory_search").set_value("oSa").run()
    assert page.main.dataframe[0].value.Designation.tolist() == ["SA-8"]
    page.text_input(key="inventory_search").set_value("S 300 V").run()
    assert page.main.dataframe[0].value.Designation.tolist() == ["SA-12"]
    page.text_input(key="inventory_search").set_value("no-such-system").run()
    assert any("No system" in msg.value for msg in page.info)
    page.sidebar.button(key="nav_jobs").click().run()
    page.checkbox(key="job_echo").uncheck().run()
    assert page.sidebar.button(key="nav_library").disabled
    assert "artifact" not in page.session_state


def test_source_only_build_and_scope_change():
    page = workspace()
    for pack in ["NORTH", "RHINE", "MUSEUM"]:
        page.checkbox(key=f"pack_{pack}").uncheck().run()
    assert page.button(key="query_catalogue").disabled
    page.checkbox(key="pack_NORTH").check().run()
    click(page, "Query public catalogue")
    click(page, "Build from source")
    assert not page.session_state["jobs"]
    assert page.session_state["artifact"][1]["system_count"] == 2
    page.sidebar.button(key="nav_catalogue").click().run()
    page.checkbox(key="pack_ALPINE").check().run()
    assert "artifact" not in page.session_state
    assert page.sidebar.button(key="nav_jobs").disabled


def test_stale_buttons_return_to_the_step_that_supplies_missing_data():
    page = workspace()
    click(page, "Query public catalogue")
    del page.session_state["records"]
    click(page, "Build from source")
    assert page.session_state["view"] == "catalogue"
    assert not page.session_state.get("artifact")
    click(page, "Query public catalogue")
    click(page, "Choose library jobs")
    click(page, "Run library jobs")
    del page.session_state["prepared"]
    click(page, "Build SQLite library")
    assert page.session_state["view"] == "jobs"
    assert page.sidebar.button(key="nav_library").disabled


def test_bench_plot_and_selection_survive_library_navigation():
    page = workspace(scope=False)
    assert page.session_state["view"] == "scope"
    assert page.selectbox(key="atlas_area").value == "germany"
    page.selectbox(key="atlas_area").set_value("bench").run()
    pick = page.button_group(key="atlas_lists_bench")
    assert pick.value == ["LAB-A", "LAB-B"]
    chart = page.get("vega_lite_chart")[0]
    spec = json.loads(chart.proto.spec)
    axes = spec["layer"][0]["encoding"]
    assert (axes["x"]["field"], axes["x2"]["field"]) == ("rf_min_mhz", "rf_max_mhz")
    assert (axes["y"]["field"], axes["y2"]["field"]) == ("width_min_us", "width_max_us")
    pick.set_value(["LAB-A"]).run()
    page.sidebar.button(key="nav_catalogue").click().run()
    click(page, "Query public catalogue")
    assert "Citations" not in page.main.dataframe[0].value.columns
    page.sidebar.button(key="nav_scope").click().run()
    assert page.button_group(key="atlas_lists_bench").value == ["LAB-A"]
    page.button_group(key="atlas_lists_bench").set_value([]).run()
    assert not page.exception
    assert any("Select a bench EOB" in message.value for message in page.info)
