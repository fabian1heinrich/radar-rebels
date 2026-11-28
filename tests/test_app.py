from streamlit.testing.v1 import AppTest

from radar_rebels import app, exercise


def workspace():
    page = AppTest.from_file(app.__file__, default_timeout=30).run()
    assert not page.exception
    return page


def main_button(page, label):
    return next(button for button in page.main.button if button.label == label)


def test_complete_classroom_workflow_uses_sidebar_and_invalidates_stale_results():
    page = workspace()
    assert [b.label for b in page.sidebar.button] == [
        "Exercise EOBs",
        "Catalogue query",
        "Review jobs",
        "Debrief",
    ]
    assert not any(b.key.startswith("nav_") for b in page.main.button)
    assert page.sidebar.button(key="nav_catalogue").disabled
    page.button(key="query_catalogue").click().run()
    assert not page.exception
    assert len(page.main.dataframe[0].value) == 7
    page.sidebar.button(key="nav_jobs").click().run()
    for job in ["median", "echo"]:
        page.checkbox(key=f"job_{job}").check().run()
    main_button(page, "Run selected jobs").click().run()
    assert not page.exception
    assert len(exercise.overlap_pairs(page.session_state["prepared"])) == 3
    assert page.session_state["prepared"].review_note.str.len().gt(0).all()
    main_button(page, "Open debrief").click().run()
    assert not page.exception
    assert len(page.get("download_button")) == 1

    page.sidebar.button(key="nav_jobs").click().run()
    page.checkbox(key="job_flag").uncheck().run()
    assert page.sidebar.button(key="nav_debrief").disabled
    assert "prepared" not in page.session_state
    page.sidebar.button(key="nav_eobs").click().run()
    page.checkbox(key="pack_RHINE").uncheck().run()
    assert page.sidebar.button(key="nav_jobs").disabled
    assert "source_cards" not in page.session_state
    page.button(key="query_catalogue").click().run()
    assert len(page.main.dataframe[0].value) == 4


def test_empty_selection_and_empty_jobs():
    page = workspace()
    for pack in ["NORTH", "RHINE"]:
        page.checkbox(key=f"pack_{pack}").uncheck().run()
    assert page.button(key="query_catalogue").disabled
    page.checkbox(key="pack_ELBE").check().run()
    page.button(key="query_catalogue").click().run()
    main_button(page, "Choose review jobs").click().run()
    for job in ["index", "flag"]:
        page.checkbox(key=f"job_{job}").uncheck().run()
    assert main_button(page, "Run selected jobs").disabled
    assert page.sidebar.button(key="nav_debrief").disabled
    assert not page.exception
