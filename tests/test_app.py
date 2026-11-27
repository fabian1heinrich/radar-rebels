from streamlit.testing.v1 import AppTest

from radar_rebels import app


def workspace():
    page = AppTest.from_file(app.__file__, default_timeout=30).run()
    assert not page.exception
    return page


def button(page, label):
    return next(widget for widget in page.button if widget.label == label)


def test_full_survey_and_stale_run_invalidation():
    page = workspace()
    page.button(key="query_catalog").click().run()
    assert not page.exception
    assert len(page.dataframe[0].value) == 384
    button(page, "Choose processing jobs").click().run()
    page.checkbox(key="job_cirrus").check().run()
    button(page, "Run selected jobs").click().run()
    assert not page.exception
    assert len(page.session_state["prepared"]) == 8
    button(page, "Review export").click().run()
    assert not page.exception
    assert len(page.get("download_button")) == 1

    button(page, "Processing").click().run()
    page.checkbox(key="job_calibrate").check().run()
    assert button(page, "Export").disabled
    assert "prepared" not in page.session_state
    button(page, "Plans").click().run()
    page.checkbox(key="pick_RHINE").uncheck().run()
    assert button(page, "Processing").disabled
    assert "readings" not in page.session_state
    page.button(key="query_catalog").click().run()
    assert len(page.dataframe[0].value) == 192


def test_empty_selection_and_empty_job_list():
    page = workspace()
    for plan in ["NORTH", "RHINE"]:
        page.checkbox(key=f"pick_{plan}").uncheck().run()
    assert page.button(key="query_catalog").disabled
    assert button(page, "Query").disabled
    page.checkbox(key="pick_ELBE").check().run()
    page.button(key="query_catalog").click().run()
    button(page, "Choose processing jobs").click().run()
    for job in ["trim", "flag"]:
        page.checkbox(key=f"job_{job}").uncheck().run()
    assert button(page, "Run selected jobs").disabled
    assert button(page, "Export").disabled
    assert not page.exception
