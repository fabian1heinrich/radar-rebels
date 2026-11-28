from streamlit.testing.v1 import AppTest

from radar_rebels import app


def test_regional_maps_preview_selected_eobs_and_queries_follow_the_scope():
    page = AppTest.from_file(app.__file__).run()
    for area, code in (
        ("germany", "DE"),
        ("kaliningrad", "KG"),
        ("romania", "RO"),
        ("baltics", "BA"),
    ):
        page.selectbox(key="atlas_area").set_value(area).run()
        expected = page.main.dataframe[0].value
        assert expected["Emitter ID"].tolist() == [
            f"{code}-{i:02d}" for i in range(1, 7)
        ]
        page.button_group(key=f"atlas_lists_{area}").set_value([f"{code}-B"]).run()
        scoped = page.main.dataframe[0].value
        assert scoped.EOB.tolist() == [f"{code}-B"] * 4
        assert not page.text_area
        markup = next(
            n.proto.body for n in page.get("html") if 'class="rr-atlas"' in n.proto.body
        )
        assert markup.count("data-emitter-id=") == 4
        page.button(key="open_query").click().run()
        assert (
            page.main.dataframe[0].value.emitter_id.tolist()
            == scoped["Emitter ID"].tolist()
        )
        assert page.text_area(key=f"sql_{area}")
        page.button(key="nav_scope").click().run()
    page.selectbox(key="atlas_area").set_value("romania").run()
    assert page.button_group(key="atlas_lists_romania").value == ["RO-B"]
    page.button_group(key="atlas_lists_romania").set_value([]).run()
    assert not page.main.dataframe and not page.text_area and not page.exception
