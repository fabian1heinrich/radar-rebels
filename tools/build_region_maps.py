"""Build the four packaged SVGs from local Natural Earth 5.1.2 GeoJSON files."""

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from html import escape
from pathlib import Path

from shapely.affinity import affine_transform
from shapely.geometry import shape
from shapely.ops import clip_by_rect

WIDTH, HEIGHT = 800, 480
SOURCES = {
    "ne_10m_admin_0_countries": "239eec57ac17f100a11e2536cffc56752c318b50ae765b0918ff7aab4ce8f255",
    "ne_10m_lakes": "2d036f53dedec578001c5c30c2959ee7d4eebc1306900fa4367c49929ec8f2d9",
    "ne_10m_rivers_lake_centerlines": "bb854a900ecbd3b408df46d5e16e3e0f974ba55993f9d8b5c26e855273c0905a",
}


@dataclass(frozen=True)
class Region:
    title: str
    lon: float
    lat: float
    lat_span: float
    featured: tuple[str, ...]
    # Text anchors are geographic features, independent of any exercise.
    labels: tuple[tuple[str, float, float, str], ...]
    scale_km: int


REGIONS = {
    "germany": Region(
        "Germany",
        10.7,
        51.2,
        8.9,
        ("DEU",),
        (
            ("Germany", 10.3, 50.55, "focus"),
            ("Poland", 17.6, 52.15, "country"),
            ("Czechia", 15.05, 49.65, "country"),
            ("Austria", 14.0, 47.55, "country"),
            ("Switzerland", 7.95, 47.1, "country"),
            ("France", 3.05, 48.75, "country"),
            ("Netherlands", 5.2, 52.35, "country"),
            ("Denmark", 9.2, 55.29, "country"),
            ("Belgium", 4.35, 50.55, "country"),
            ("North Sea", 3.3, 54.35, "water"),
            ("Baltic Sea", 16.7, 55.15, "water"),
        ),
        100,
    ),
    "kaliningrad": Region(
        "Kaliningrad border region",
        20.95,
        54.78,
        2.5,
        ("RUS",),
        (
            ("Kaliningrad", 20.89, 54.68, "focus"),
            ("Russia", 20.89, 54.59, "minor"),
            ("Lithuania", 22.7, 55.47, "country"),
            ("Poland", 20.7, 54.02, "country"),
            ("Baltic Sea", 18.72, 55.48, "water"),
            ("Curonian Lagoon", 21.16, 55.22, "smallwater"),
        ),
        25,
    ),
    "romania": Region(
        "Romania",
        24.85,
        45.83,
        6.45,
        ("ROU",),
        (
            ("Romania", 24.8, 45.46, "focus"),
            ("Hungary", 20.13, 46.98, "country"),
            ("Serbia", 20.68, 44.18, "country"),
            ("Bulgaria", 25.3, 43.14, "country"),
            ("Ukraine", 25.49, 48.58, "country"),
            ("Moldova", 28.56, 47.25, "country"),
            ("Black Sea", 30.53, 44.0, "water"),
        ),
        100,
    ),
    "baltics": Region(
        "Eastern Baltic states and Russia",
        25.25,
        56.98,
        7.2,
        ("EST", "LVA", "LTU"),
        (
            ("Estonia", 25.1, 58.69, "focus"),
            ("Latvia", 25.1, 56.69, "focus"),
            ("Lithuania", 23.85, 55.36, "focus"),
            ("Russia", 31.97, 57.47, "country"),
            ("Finland", 25.9, 60.24, "country"),
            ("Belarus", 28.7, 54.3, "country"),
            ("Poland", 20.63, 53.67, "country"),
            ("Kaliningrad", 20.99, 54.72, "minor"),
            ("Baltic Sea", 18.98, 57.83, "water"),
        ),
        100,
    ),
}

HEADER = """<defs>
  <linearGradient id="water" x2=".8" y2="1" gradientUnits="objectBoundingBox"><stop stop-color="#102738"/><stop offset="1" stop-color="#14212d"/></linearGradient>
  <linearGradient id="focus" x2=".5" y2="1"><stop stop-color="#2c4148"/><stop offset="1" stop-color="#283a41"/></linearGradient>
</defs>
<style>
  .land{fill:#202f39;stroke:#637581;stroke-width:.9;stroke-linejoin:round}
  .focus-land{fill:url(#focus);stroke:#a1b5b8;stroke-width:1.5;stroke-linejoin:round}
  .river{fill:none;stroke:#406277;stroke-width:.85;stroke-linecap:round;stroke-linejoin:round}
  .lake{fill:#142c3a;stroke:#436170;stroke-width:.6}
  .grid{stroke:#90afbc;stroke-width:.65;opacity:.12;stroke-dasharray:2 5}
  .names{text-anchor:middle;font-family:Arial,sans-serif;paint-order:stroke;stroke:#1b2b35;stroke-width:3.8;stroke-linejoin:round}
  .country{fill:#b5c2cb;font-size:16px;letter-spacing:1.8px}
  .focus{fill:#e0e7e4;font-size:19px;letter-spacing:2.2px;font-weight:bold}
  .minor{fill:#aab9c5;font-size:13px;letter-spacing:.5px}
  .water,.smallwater{fill:#92adbd;font-size:17px;font-family:Georgia,serif;font-style:italic;letter-spacing:1.2px;stroke:#132737}
  .smallwater{font-size:12px;letter-spacing:.3px}
</style>
<rect width="800" height="480" fill="url(#water)"/>"""


def local_geojson(folder, name):
    content = (folder / f"{name}.geojson").read_bytes()
    if hashlib.sha256(content).hexdigest() != SOURCES[name]:
        raise ValueError(f"Unexpected checksum for {name}. Use the v5.1.2 source file.")
    return json.loads(content)["features"]


def svg_path(geometry):
    if geometry.is_empty:
        return ""
    if geometry.geom_type == "Polygon":
        return "".join(
            svg_path(ring) for ring in (geometry.exterior, *geometry.interiors)
        )
    if geometry.geom_type in ("LineString", "LinearRing"):
        points = list(geometry.coords)
        if geometry.is_ring:
            points.pop()
        coordinates = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        return "M" + coordinates + ("Z" if geometry.is_ring else "")
    if hasattr(geometry, "geoms"):
        return "".join(svg_path(part) for part in geometry.geoms)
    return ""


def render(region, layers):
    sy = HEIGHT / region.lat_span
    sx = sy * math.cos(math.radians(region.lat))
    left = region.lon - WIDTH / (2 * sx)
    top = region.lat + region.lat_span / 2
    # Clip just outside the image to hide artificial strokes at the crop edge.
    bbox = (
        left - 2 / sx,
        top - (HEIGHT + 2) / sy,
        left + (WIDTH + 2) / sx,
        top + 2 / sy,
    )
    matrix = (sx, 0, 0, -sy, -left * sx, top * sy)
    elements = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="480" viewBox="0 0 800 480">',
        f"<title>{escape(region.title)}</title>",
        HEADER,
    ]

    def add_features(features, base_style):
        for feature in features:
            if "bbox" not in feature:  # Natural Earth includes an empty river feature.
                continue
            xmin, ymin, xmax, ymax = feature["bbox"]
            if xmax < bbox[0] or xmin > bbox[2] or ymax < bbox[1] or ymin > bbox[3]:
                continue
            attrs = feature["properties"]
            if base_style == "river" and attrs["scalerank"] > 6:
                continue
            geometry = clip_by_rect(shape(feature["geometry"]), *bbox)
            projected = affine_transform(geometry, matrix).simplify(0.35)
            path = svg_path(projected)
            if path:
                elements.append(
                    f'<path class="{base_style}" fill-rule="evenodd" d="{path}"/>'
                )

    countries, lakes, rivers = layers
    add_features(
        [f for f in countries if f["properties"]["ADM0_A3"] not in region.featured],
        "land",
    )
    add_features(
        [f for f in countries if f["properties"]["ADM0_A3"] in region.featured],
        "focus-land",
    )
    add_features(rivers, "river")
    add_features(lakes, "lake")
    interval = 0.5 if region.lat_span < 3 else 2
    for degree in range(math.ceil(left / interval), math.ceil(bbox[2] / interval)):
        elements.append(
            f'<path class="grid" d="M{(degree * interval - left) * sx:.1f},0v480"/>'
        )
    for degree in range(math.ceil(bbox[1] / interval), math.ceil(top / interval)):
        elements.append(
            f'<path class="grid" d="M0,{(top - degree * interval) * sy:.1f}h800"/>'
        )
    elements.append('<g class="names">')
    for name, lon, lat, style in region.labels:
        label = name.upper() if style in ("focus", "country") else name
        elements.append(
            f'<text class="{style}" x="{(lon - left) * sx:.1f}" y="{(top - lat) * sy:.1f}">{escape(label)}</text>'
        )
    elements.append("</g>")
    length = region.scale_km * sy / 111.195
    elements.append(
        f'<g transform="translate(18 462)" stroke="#afbfcb"><path d="M0,-4v4h{length:.1f}v-4" fill="none"/><text x="0" y="-8" font-family="Arial,sans-serif" font-size="12" fill="#bacbd3" stroke="none">{region.scale_km} km</text></g>'
    )
    elements.append("</svg>")
    return "\n".join(elements) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "geojson", type=Path, help="Local Natural Earth v5.1.2 geojson directory"
    )
    args = parser.parse_args()
    layers = [local_geojson(args.geojson, name) for name in SOURCES]
    output = Path(__file__).resolve().parents[1] / "src/radar_rebels/assets/regions"
    output.mkdir(exist_ok=True)
    for key, region in REGIONS.items():
        (output / f"{key}.svg").write_text(render(region, layers), encoding="utf-8")


if __name__ == "__main__":
    main()
