"""Build the offline map geography (src/radar_rebels/assets/geo) from Natural Earth 5.1.2.

Run with shapely available, for example:
    uv run --no-project --with shapely==2.2.0 python tools/build_geo.py
Downloads go to a temporary directory (never the repo) unless --source DIR is given.
"""

import argparse
import hashlib
import json
import tempfile
import urllib.request
from pathlib import Path

from shapely.geometry import box, mapping, shape
from shapely.ops import linemerge

RELEASE = "v5.1.2"
URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
    + RELEASE
    + "/geojson/{name}.geojson"
)
SOURCES = {
    "ne_10m_admin_0_countries": "239eec57ac17f100a11e2536cffc56752c318b50ae765b0918ff7aab4ce8f255",
    "ne_10m_admin_1_states_provinces_lines": "1a1f30ccaaf4cc9c4bde34266f0b8cbb955d3a4cf254b756912255f2ec7c75b6",
    "ne_10m_lakes": "2d036f53dedec578001c5c30c2959ee7d4eebc1306900fa4367c49929ec8f2d9",
    "ne_10m_rivers_lake_centerlines": "bb854a900ecbd3b408df46d5e16e3e0f974ba55993f9d8b5c26e855273c0905a",
}
# Slightly beyond the view so shapes do not end inside the viewport.
CLIP = box(2.5, 43.0, 32.5, 60.5)
TOLERANCE = 0.006
DECIMALS = 3
MAX_BYTES = 1_500_000
MAJOR_RIVERS = {
    "Rhine",
    "Rhein",
    "Elbe",
    "Danube",
    "Donau",
    "Oder",
    "Weser",
    "Main",
    "Moselle",
    "Mosel",
    "Vistula",
    "Neman",
    "Neris",
    "Daugava",
    "Narva",
    "Velikaya",
    "Warta",
    "Bug",
    "Pripyat",
    "Dniester",
    "Prut",
    "Mures",
    "Olt",
    "Tisa",
    "Ialomita",
    "Dnipro",
    "Sava",
    "Bratul Sulina",
    "Bratul Sfintu Gheorghe",
    "Bratul Chillia",
    "Borcea",
}
MIN_LAKE_AREA = 0.003  # square degrees


def fetch(name: str, source: Path | None, scratch: Path) -> dict:
    path = (source or scratch) / f"{name}.geojson"
    if not path.exists():
        if source is not None:
            raise SystemExit(f"missing {path}")
        urllib.request.urlretrieve(URL.format(name=name), path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != SOURCES[name]:
        raise SystemExit(f"{name}: sha256 {digest} != pinned {SOURCES[name]}")
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(geom):
    geom = geom.intersection(CLIP).simplify(TOLERANCE, preserve_topology=True)
    return geom if not geom.is_empty else None


def round_coords(obj):
    if isinstance(obj, float):
        return round(obj, DECIMALS)
    if isinstance(obj, (list, tuple)):
        return [round_coords(item) for item in obj]
    return obj


def feature(geom, **properties) -> dict:
    out = mapping(geom)
    return {
        "type": "Feature",
        "properties": properties,
        "geometry": {
            "type": out["type"],
            "coordinates": round_coords(out["coordinates"]),
        },
    }


def write(path: Path, features: list[dict]) -> None:
    text = json.dumps(
        {"type": "FeatureCollection", "features": features}, separators=(",", ":")
    )
    path.write_text(text, encoding="utf-8")
    print(f"{path.name}: {len(features)} features, {len(text) / 1024:.0f} KiB")


def countries(data: dict) -> list[dict]:
    out = []
    for item in data["features"]:
        geom = shape(item["geometry"])
        if not geom.intersects(CLIP):
            continue
        geom = prepare(geom.buffer(0))
        if geom is not None:
            props = item["properties"]
            out.append(feature(geom, name=props["NAME"], ADM0_A3=props["ADM0_A3"]))
    return out


def states(data: dict) -> list[dict]:
    out = []
    for item in data["features"]:
        props = item["properties"]
        if props["ADM0_A3"] != "DEU":
            continue
        geom = prepare(shape(item["geometry"]))
        if geom is not None:
            out.append(feature(geom, name=props["NAME"] or "", ADM0_A3="DEU"))
    return out


def rivers(data: dict) -> list[dict]:
    out = []
    for item in data["features"]:
        props = item["properties"]
        name = props.get("name_en") or props.get("name")
        if name not in MAJOR_RIVERS and (props.get("name") not in MAJOR_RIVERS):
            continue
        geom = shape(item["geometry"])
        if geom.geom_type == "MultiLineString":
            geom = linemerge(geom)
        geom = prepare(geom)
        if geom is not None:
            out.append(feature(geom, name=name, ADM0_A3=""))
    return out


def lakes(data: dict) -> list[dict]:
    out = []
    for item in data["features"]:
        geom = shape(item["geometry"]).buffer(0).intersection(CLIP)
        if geom.is_empty or geom.area < MIN_LAKE_AREA:
            continue
        geom = prepare(geom)
        if geom is not None:
            out.append(
                feature(geom, name=item["properties"].get("name") or "", ADM0_A3="")
            )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, help="directory of pre-downloaded GeoJSON files"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "src/radar_rebels/assets/geo",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        load = lambda name: fetch(name, args.source, scratch)
        write(
            args.out / "countries.geojson", countries(load("ne_10m_admin_0_countries"))
        )
        write(
            args.out / "germany_states.geojson",
            states(load("ne_10m_admin_1_states_provinces_lines")),
        )
        write(
            args.out / "rivers.geojson", rivers(load("ne_10m_rivers_lake_centerlines"))
        )
        write(args.out / "lakes.geojson", lakes(load("ne_10m_lakes")))
    total = sum(path.stat().st_size for path in args.out.glob("*.geojson"))
    print(f"total {total / 1024:.0f} KiB")
    if total > MAX_BYTES:
        raise SystemExit("assets exceed the size budget")


if __name__ == "__main__":
    main()
