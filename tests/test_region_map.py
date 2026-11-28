import base64
from html.parser import HTMLParser
from xml.etree import ElementTree

import pandas as pd
import pytest

from radar_rebels.region_map import figure


class MapElements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.images = []
        self.markers = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "img":
            self.images.append(attributes)
        if "data-emitter-id" in attributes:
            self.markers[attributes["data-emitter-id"]] = attributes


def test_map_embeds_four_distinct_offline_plates_when_no_eob_is_selected():
    images = set()
    for region in ("germany", "kaliningrad", "romania", "baltics"):
        chart = MapElements(figure(region, region, pd.DataFrame(), {}))
        assert len(chart.images) == 1
        assert not chart.markers
        img = chart.images[0]
        uri, data = img["src"].split(",", 1)
        assert uri == "data:image/svg+xml;base64"
        artwork = ElementTree.fromstring(base64.b64decode(data, validate=True))
        assert artwork.get("viewBox") == "0 0 800 480"
        assert artwork.findall(".//{http://www.w3.org/2000/svg}path")
        images.add(data)
    assert len(images) == 4


def test_emitter_symbols_and_drawing_positions_persist_across_eob_selections():
    eobs = {"DE-A": "First", "DE-B": "Second"}
    rows = pd.DataFrame(
        [
            ("DE-01", "One", 1, ("DE-A",)),
            ("DE-03", "Three", 3, tuple(eobs)),
            ("DE-06", "Six", 6, ("DE-B",)),
        ],
        columns=["emitter_id", "label", "slot", "eob_ids"],
    )
    both = MapElements(figure("germany", "Germany", rows, eobs))
    assert {
        code: marker["data-membership"] for code, marker in both.markers.items()
    } == {"DE-01": "a", "DE-03": "shared", "DE-06": "b"}
    assert "First, Second" in both.markers["DE-03"]["title"]
    fewer = rows.iloc[1:].copy()
    fewer["eob_ids"] = [("DE-B",), ("DE-B",)]
    one = MapElements(figure("germany", "Germany", fewer, {"DE-B": "Second"}))
    assert set(one.markers) == {"DE-03", "DE-06"}
    assert one.markers["DE-03"]["data-membership"] == "b"
    for code, mark in one.markers.items():
        assert mark["style"] == both.markers[code]["style"]
    assert one.markers["DE-06"]["data-membership"] == "b"


def test_region_identifier_cannot_address_unrelated_file():
    with pytest.raises(ValueError, match="Unknown exercise region"):
        figure("../reference", "", pd.DataFrame(), {})
