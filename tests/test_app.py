import gzip
import io
import json

import pandas as pd
from streamlit.testing.v1 import AppTest

from radar_rebels import app, workflow


def workspace():
    page = AppTest.from_file(app.__file__, default_timeout=30).run()
    assert not page.exception
    return page


def test_default_workflow_prepares_and_exports_only_the_queried_dataframe(monkeypatch):
    exports = []
    compress = workflow.download_bytes

    def capture(frame):
        exports.append(compress(frame))
        return exports[-1]

    monkeypatch.setattr(workflow, "download_bytes", capture)
    page = workspace()
    assert [button.label for button in page.sidebar.button] == [
        "EOB scope",
        "Emitter query",
        "Prepare & export",
    ]
    assert page.selectbox(key="atlas_area").value == "germany"
    assert not page.text_area and "query_rows" not in page.session_state
    assert page.sidebar.button(key="nav_jobs").disabled
    page.button(key="open_query").click().run()
    records = page.dataframe[0].value.copy()
    assert (len(records), records.emitter_id.nunique()) == (8, 6)
    assert set(records.revision) == {1, 2}
    assert page.text_area(key="sql_germany") and not page.get("download_button")
    page.button(key="prepare_result").click().run()
    pd.testing.assert_frame_equal(page.dataframe[0].value, records)
    example = page.get("vega_lite_chart")[0].proto
    assert "5 channel rectangles and 3 shared areas" in example.alt
    assert any("fictional lab generators" in item.value for item in page.caption)
    page.checkbox(key="job_echo").check().run()
    page.button(key="run_jobs").click().run()
    assert not page.exception
    prepared = page.dataframe[0].value
    assert prepared.emitter_id.tolist() == records.emitter_id.drop_duplicates().tolist()
    shared = prepared[prepared.shared_entry]
    assert shared.emitter_id.tolist() == ["DE-03", "DE-04"]
    assert shared.eob.tolist() == ["DE-A / DE-B"] * 2
    assert shared.membership_count.tolist() == [2, 2]
    assert shared.simulated_review.tolist() == ["Check shared entry"] * 2
    assert len(page.get("download_button")) == 1
    assert page.get("vega_lite_chart")[0].proto.data == example.data
    assert set(workflow.BOUNDS).isdisjoint(prepared.columns)
    result = pd.read_csv(io.BytesIO(gzip.decompress(exports[-1])))
    pd.testing.assert_frame_equal(result, prepared)
    pd.testing.assert_frame_equal(page.session_state["query_rows"], records)


def test_deselected_jobs_pass_through_and_changing_scope_clears_the_download():
    page = workspace()
    page.button(key="nav_query").click().run()
    source = page.dataframe[0].value.copy()
    page.button(key="nav_jobs").click().run()
    for job in ("merge", "counts"):
        page.checkbox(key=f"job_{job}").uncheck().run()
    assert page.button(key="run_jobs").label == "Use queried rows"
    page.button(key="run_jobs").click().run()
    pd.testing.assert_frame_equal(page.dataframe[0].value, source)
    page.checkbox(key="job_echo").check().run()
    assert not page.get("download_button")
    page.button(key="run_jobs").click().run()
    page.button(key="nav_scope").click().run()
    page.button_group(key="atlas_lists_germany").set_value(["DE-B"]).run()
    assert "prepared_rows" not in page.session_state
    assert page.button(key="nav_jobs").disabled
    page.button(key="nav_query").click().run()
    assert page.dataframe[0].value.eob.tolist() == ["DE-B"] * 4
    assert not page.exception


def test_bench_jobs_use_selected_generator_rows_and_saved_repeat_run():
    page = workspace()
    page.selectbox(key="atlas_area").set_value("bench").run()
    page.button_group(key="atlas_lists_bench").set_value(["LAB-A"]).run()
    assert not page.get("vega_lite_chart") and not page.text_area
    page.button(key="open_query").click().run()
    chart = page.get("vega_lite_chart")[0].proto
    axes = json.loads(chart.spec)["layer"][0]["encoding"]
    assert (axes["x"]["field"], axes["x2"]["field"]) == ("rf_min_mhz", "rf_max_mhz")
    assert (axes["y"]["field"], axes["y2"]["field"]) == ("width_min_us", "width_max_us")
    assert "3 channel rectangles and 2 shared areas" in chart.alt
    source = page.session_state["query_rows"].copy()
    page.button(key="prepare_result").click().run()
    assert page.get("vega_lite_chart")[0].proto.data == chart.data
    for job in ("repeat", "pairs"):
        page.checkbox(key=f"job_{job}").check().run()
    assert page.get("vega_lite_chart")[0].proto.alt == chart.alt
    page.button(key="run_jobs").click().run()
    frame = page.dataframe[0].value
    assert frame.emitter_id.tolist() == ["A", "B", "C"]
    assert frame.bench_overlap_with.tolist() == ["B", "A", ""]
    assert frame.rf_min_mhz.tolist() == [0.3, 0.45, 0.84]
    assert (
        "3 channel rectangles and 1 shared area"
        in page.get("vega_lite_chart")[0].proto.alt
    )
    page.button(key="nav_query").click().run()
    pd.testing.assert_frame_equal(page.dataframe[0].value, source)
    assert (
        "3 channel rectangles and 2 shared areas"
        in page.get("vega_lite_chart")[0].proto.alt
    )
    page.button(key="nav_jobs").click().run()
    assert len(page.get("download_button")) == 1 and not page.exception
    page.checkbox(key="job_repeat").uncheck().run()
    assert page.get("vega_lite_chart")[0].proto.data == chart.data
