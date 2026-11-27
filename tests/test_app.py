from streamlit.testing.v1 import AppTest

from radar_rebels import app


def test_signal_explorer_renders_after_frequency_change() -> None:
    page = AppTest.from_file(app.__file__, default_timeout=30).run()
    assert not page.exception

    page.slider[0].set_value(12).run()
    assert not page.exception
    assert len(page.get("vega_lite_chart")) == 1
