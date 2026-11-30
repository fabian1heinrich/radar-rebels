import re
from datetime import UTC, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from radar_rebels import emitter_db, pipeline
from radar_rebels.report import CLASSIFICATION, map_svg, render_report

EVIL = '<script>alert("x")</script> & Co'
SIZE_CAP = 600_000


@pytest.fixture(scope="module")
def run():
    region = emitter_db.regions().set_index("region_id").loc["kaliningrad"]
    eobs = list(emitter_db.eobs(region_id="kaliningrad").eob_id)
    modes = emitter_db.query_modes(eobs)
    intercepts = emitter_db.intercepts(modes.mode_id)
    steps = [(k, {}) for k in ("dedupe", "outliers", "tighten", "ambiguity", "spectra")]
    result = pipeline.run(modes, intercepts, steps, accept="all")
    manifest = pipeline.build_manifest(
        dataset=emitter_db.dataset_info(),
        scope={
            "region_id": "kaliningrad",
            "eob_ids": eobs,
            "query_origin": "custom_sql",
            "custom_sql": "SELECT emitter_id FROM emitters WHERE label LIKE '%<b>%'",
        },
        result=result,
        prepared_csv=pipeline.csv_bytes(result.prepared),
        operator=EVIL,
        app_version="0.0-test",
        now=datetime(2026, 6, 11, 12, 0, tzinfo=UTC),
    )
    manifest = {
        **manifest,
        "overrides": [
            {
                "mode_id": str(result.prepared.mode_id.iloc[0]),
                "field": "rf_max_mhz",
                "value": 9100.0,
                "reason": "analyst <judgement>",
            }
        ],
    }
    view = {"lat": region.center_lat, "lon": region.center_lon, "zoom": region.zoom}
    html = render_report(
        manifest=manifest,
        result=result,
        region_label=region.label,
        sites=emitter_db.sites(region_id="kaliningrad"),
        region_view=view,
        focus_countries=region.focus_countries,
        before=modes,
    )
    return SimpleNamespace(
        html=html, manifest=manifest, result=result, modes=modes, eobs=eobs
    )


def test_single_html_document(run):
    html = run.html
    assert html.lower().startswith("<!doctype html>")
    assert html.count("<html") == 1 and html.count("</html>") == 1
    assert html.count("<body>") == 1 and html.count("<head>") == 1
    head = html.split("</head>")[0]
    assert head.count("<title>") == 1 and "SYNTHETIC" not in head.split("<title>")[0]
    assert "<script" not in html.replace("&lt;script", "")
    assert html.count("<svg") >= 3  # map + before + after panels
    assert 'class="map"' in html and html.count('class="spectrum"') == 2


def test_banners_and_print_css(run):
    html = run.html
    assert html.count(f'<div class="banner top">{CLASSIFICATION}</div>') == 1
    assert html.count(f'<div class="banner bottom">{CLASSIFICATION}</div>') == 1
    assert re.search(r"\.banner \{[^}]*position: fixed", html)
    assert "size: A4 portrait" in html
    assert "break-before: page" in html


def test_offline(run):
    lower = run.html.lower()
    for bad in (
        "http",
        "https",
        "//cdn",
        "@import",
        "url(http",
        "<link",
        "<img",
        "<iframe",
    ):
        assert bad not in lower, bad
    # the only url() references are local SVG clip paths
    assert set(re.findall(r"url\(([^)]*)\)", run.html)) <= {
        "#map-clip",
        "#clip-before",
        "#clip-after",
    }


def test_escapes_everything(run):
    html = run.html
    assert EVIL not in html
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; Co" in html
    assert "analyst &lt;judgement&gt;" in html
    assert "LIKE &#x27;%&lt;b&gt;%&#x27;" in html


def test_content(run):
    html, manifest, result = run.html, run.manifest, run.result
    assert manifest["run_id"] in html
    assert manifest["created_utc"] in html
    assert manifest["dataset"]["sha256"] in html
    assert manifest["outputs"]["prepared_csv"]["sha256"] in html
    assert "0.0-test" in html and "Kaliningrad" in html
    for eob in run.eobs:
        assert eob in html
    for step in manifest["steps"]:
        assert step["job"] in html
    for rec in manifest["ai"]["recommendations"]:
        assert rec["rec_id"] in html
    assert html.count("Accepted</span>") == len(manifest["ai"]["accepted"])
    assert "Analyst overrides" in html
    assert f"Before · {len(result.pairs_before)} ambiguous pairs" in html
    assert f"After · {len(result.pairs_after)} ambiguous pairs" in html
    assert "not part of this proof of" in html
    assert "Ambiguous pairs</td>" in html  # metrics table


def test_size(run):
    assert len(run.html.encode("utf-8")) < SIZE_CAP


def test_chart_boxes_and_red_intersections(run):
    before, after = re.findall(r'<svg class="spectrum".*?</svg>', run.html)
    n_modes_before = len(run.modes)
    assert before.count("<rect") >= n_modes_before + len(run.result.pairs_before)
    assert after.count("<title>") == len(run.result.prepared)
    assert 'stroke-dasharray="3 2"' in before
    assert "Pulse width (µs, log)" in before and "RF (MHz)" in after


def test_map_draws_scope_sites_and_rings(run):
    svg = re.search(r'<svg class="map".*?</svg>', run.html).group(0)
    sites = emitter_db.sites(region_id="kaliningrad")
    in_scope = sites[sites.eob_ids.map(lambda ids: bool(set(ids) & set(run.eobs)))]
    rings = in_scope[in_scope.threat_range_km > 0]
    assert svg.count('fill-opacity="0.07"') == len(rings)
    assert svg.count("<title>") == len(sites)
    assert "100 km" in svg
    assert 'fill-rule="evenodd"' in svg


def test_map_projection_and_clipping():
    sites = pd.DataFrame(
        [
            {
                "site_id": "a",
                "label": "A",
                "designator": "SA-6",
                "lat": 51.0,
                "lon": 10.0,
                "threat_range_km": 50.0,
                "eob_ids": ("EOB-C",),
            }
        ]
    )
    svg = map_svg(sites, ["EOB-C"], view={"lat": 51.0, "lon": 10.0, "zoom": 7.0})
    width, height = (
        float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups()
    )
    circle = re.search(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"', svg)
    cx, cy, r = (float(v) for v in circle.groups())
    assert cx == pytest.approx(width / 2, abs=1) and cy == pytest.approx(
        height / 2, abs=1
    )
    # 50 km on a window of ~ (360 * 900 / 512 / 128) deg * 111.32 km * cos(51);
    # deck.gl's Web Mercator world is 512 px wide at zoom 0.
    km_wide = 360 * 900 / (512 * 2**7) * 111.32 * 0.6293
    assert r == pytest.approx(50 / km_wide * width, rel=0.02)
    # every path coordinate stays inside the clipped, padded view
    coords = [
        float(v)
        for v in re.findall(
            r"-?\d+(?:\.\d+)?", " ".join(re.findall(r' d="([^"]*)"', svg))
        )
    ]
    assert coords and min(coords) >= -5 and max(coords) <= max(width, height) + 5
    assert len(svg) < 120_000


def test_degrades_without_before_and_ai():
    result = SimpleNamespace(
        prepared=pd.DataFrame(
            {
                "mode_id": ["m1"],
                "designator": ["SA-6"],
                "mode": ["Track"],
                "rf_min_mhz": [8000.0],
                "rf_max_mhz": [8400.0],
                "pw_min_us": [0.5],
                "pw_max_us": [1.2],
            }
        ),
        pairs_before=None,
        pairs_after=None,
    )
    manifest = {"run_id": "RR-TEST", "scope": {"eob_ids": []}, "operator": None}
    html = render_report(
        manifest=manifest, result=result, region_label="Nowhere", sites=pd.DataFrame()
    )
    assert "RR-TEST" in html and "No ambiguous pairs remain." in html
    assert "made no recommendations" in html and "not recorded" in html
    assert "Analyst overrides" not in html
    assert "http" not in html
