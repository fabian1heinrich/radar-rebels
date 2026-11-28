from streamlit.testing.v1 import AppTest

from radar_rebels import app


def test_scoped_atlas_selections_persist_and_leave_library_build_intact():
    page = AppTest.from_file(app.__file__).run()
    page.button(key="nav_catalogue").click().run()
    page.button(key="query_catalogue").click().run()
    next(b for b in page.main.button if b.label == "Build from source").click().run()
    edition = page.session_state["artifact"][0]

    page.button(key="nav_scope").click().run()
    page.selectbox(key="atlas_area").set_value("germany").run()
    assert len(page.main.dataframe[0].value) == 6
    for area, code in (("kaliningrad", "KG"), ("romania", "RO"), ("baltics", "BA")):
        page.selectbox(key="atlas_area").set_value(area).run()
        table = page.main.dataframe[0].value
        assert table["Emitter ID"].tolist() == [f"{code}-{i:02d}" for i in range(1, 7)]
        assert list(table.EOB).count(f"{code}-A / {code}-B") == 2
        page.button_group(key=f"atlas_lists_{area}").set_value([f"{code}-B"]).run()
        assert list(page.main.dataframe[0].value.EOB) == [f"{code}-B"] * 4
    page.selectbox(key="atlas_area").set_value("kaliningrad").run()
    assert page.button_group(key="atlas_lists_kaliningrad").value == ["KG-B"]
    page.button_group(key="atlas_lists_kaliningrad").set_value([]).run()
    assert not page.main.dataframe
    assert any("No emitters matched" in message.value for message in page.info)
    page.button(key="nav_catalogue").click().run()
    page.button(key="nav_scope").click().run()
    assert page.selectbox(key="atlas_area").value == "kaliningrad"
    assert not page.button_group(key="atlas_lists_kaliningrad").value
    assert page.session_state["artifact"][0] == edition
    assert not page.exception
