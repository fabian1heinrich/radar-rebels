"""An offline, north-up atlas of the synthetic weather stations."""

from collections.abc import Iterable
from functools import cache
from html import escape
from pathlib import Path
from typing import TypedDict


class Station(TypedDict):
    id: str
    name: str
    lat: float
    lon: float


# The bundled plate uses a cylindrical equidistant projection. Coordinates in
# its 650 × 415 viewBox start at 0° east and 55.7° north.
def _position(station: Station) -> tuple[float, float]:
    return (float(station["lon"]) * 30.0, (55.7 - float(station["lat"])) * 47.7)


@cache
def _base_map() -> str:
    return (Path(__file__).parent / "assets" / "map.svg").read_text(encoding="utf-8")


type _Bounds = tuple[float, float, float, float]


def _intersects(a: _Bounds, b: _Bounds) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _label(name: str, x: float, y: float, occupied: list[_Bounds]) -> str:
    """Place labels beside selected sites while leaving nearby markers visible."""
    width = 7.2 * len(name) + 5
    preferred = -1 if x < 301 else 1
    for offset in (-12, 17, -28, 32, -44, 48):
        for direction in (preferred, -preferred):
            anchor = "start" if direction == 1 else "end"
            tx, ty = x + direction * 21, y + offset
            left = tx if direction == 1 else tx - width
            rect = (left - 2, ty - 12, left + width + 2, ty + 2)
            if rect[0] < 8 or rect[2] > 642 or rect[1] < 16 or rect[3] > 408:
                continue
            if any(_intersects(rect, prior) for prior in occupied):
                continue
            occupied.append(rect)
            near_x = x + direction * 7
            near_y = y + (-4 if offset < 0 else 4)
            return (
                f'<path d="M{near_x:.1f} {near_y:.1f} L{tx - 7 * direction:.1f} '
                f'{ty - 3:.1f} H{tx - 2 * direction:.1f}" fill="none" '
                'stroke="#d6c999" stroke-width=".8"/>'
                f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" '
                'font-family="system-ui,sans-serif" font-weight="550" font-size="11.7" '
                'fill="#fbf2d5" stroke="#183c34" stroke-width="3" stroke-linejoin="round" '
                f'paint-order="stroke">{escape(name)}</text>'
            )
    return ""


def render_map(stations: Iterable[Station], active_ids: Iterable[str]) -> str:
    """Render inline SVG. The caller supplies fixed local catalog rows and selection."""
    sites = sorted(stations, key=lambda station: station["id"])
    active = set(active_ids)
    positions = [_position(site) for site in sites]
    # Keep important map annotations and all station symbols free of labels.
    occupied: list[_Bounds] = [(262, 197, 372, 219), (602, 7, 640, 58)]
    occupied.extend((x - 6, y - 6, x + 6, y + 6) for x, y in positions)
    names = [escape(site["name"]) for site in sites if site["id"] in active]
    description = (
        f"Germany and neighbouring countries. {len(names)} of {len(sites)} "
        "weather stations selected."
    )
    if names:
        description += " Selected stations include " + ", ".join(names) + "."
    parts = [_base_map().rstrip().removesuffix("</svg>"), f"<desc>{description}</desc>"]
    labels = []
    for site, (x, y) in zip(sites, positions, strict=True):
        selected = site["id"] in active
        status = "selected" if selected else "outside selection"
        title = f"{site['id']} · {site['name']} · {status}"
        parts.append(
            f'<g transform="translate({x:.1f},{y:.1f})"><title>{escape(title)}</title>'
        )
        if selected:
            parts.append(
                '<circle r="9" fill="#f6cb72" fill-opacity=".13" '
                'stroke="#f6cb72" stroke-opacity=".64" stroke-width=".9"/>'
                '<circle r="4.2" fill="#ffd37b" stroke="#283e32" stroke-width="1.25"/>'
            )
            labels.append(_label(site["name"], x, y, occupied))
        else:
            parts.append(
                '<circle r="3.4" fill="#7eaa9f" stroke="#193d36" stroke-width="1.2"/>'
            )
        parts.append("</g>")
    return "".join([*parts, *labels, "</svg>"])
