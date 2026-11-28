"""Local map of the fictional classroom desks."""

from collections.abc import Iterable
from functools import cache
from html import escape
from pathlib import Path
from typing import TypedDict


class Desk(TypedDict):
    id: str
    name: str
    lat: float
    lon: float


# Map anchors represent broad regions for the classroom exercise.
DESKS: tuple[Desk, ...] = (
    {"id": "NORTH", "name": "North Sea", "lat": 53.9, "lon": 8.7},
    {"id": "RHINE", "name": "Rhineland", "lat": 50.2, "lon": 7.6},
    {"id": "ELBE", "name": "Elbe Valley", "lat": 52.1, "lon": 12.6},
    {"id": "ALPINE", "name": "Alpine Foreland", "lat": 48.0, "lon": 11.2},
)


@cache
def _base_map() -> str:
    return (Path(__file__).parent / "assets" / "map.svg").read_text(encoding="utf-8")


def _marker(desk: Desk, selected: bool) -> str:
    # The 650 × 415 plate begins at 0° east and 55.7° north.
    x = desk["lon"] * 30
    y = (55.7 - desk["lat"]) * 47.7
    name = escape(desk["name"])
    status = "selected" if selected else "outside selection"
    marker = (
        '<circle r="13" fill="#ffb653" fill-opacity=".10"/>'
        '<circle r="10" fill="none" stroke="#ffb653" stroke-opacity=".6" stroke-width=".85"/>'
        '<path d="M0 -6.1 6.1 0 0 6.1 -6.1 0Z" fill="#ffb653" stroke="#152532" stroke-width=".9"/>'
        if selected
        else '<circle r="4.2" fill="#768896" stroke="#182733" stroke-width="1.15"/>'
    )
    # Each label sits clear of its region's rivers and neighbouring country labels.
    direction = -1 if desk["id"] == "RHINE" else 1
    anchor = "end" if direction < 0 else "start"
    label_x = 24 * direction
    label_y = 14 if direction < 0 else -10
    ink = "#ffe2ac" if selected else "#afbec8"
    edge = "#dfb677" if selected else "#778a97"
    return (
        f'<g transform="translate({x:.1f},{y:.1f})">'
        f"<title>{name} exercise desk · {status}</title>"
        f'<path d="M{9 * direction},0 L{18 * direction},{label_y - 4} H{22 * direction}" '
        f'fill="none" stroke="{edge}" stroke-width=".95"/>'
        f"{marker}"
        f'<text x="{label_x}" y="{label_y}" text-anchor="{anchor}" '
        f'font-family="system-ui,sans-serif" font-size="13.6" font-weight="650" '
        f'fill="{ink}" stroke="#142430" stroke-width="3.4" stroke-linejoin="round" '
        f'paint-order="stroke">{name}</text></g>'
    )


def render_map(desks: Iterable[Desk], active_ids: Iterable[str]) -> str:
    """Render regional desk selections over the bundled German basemap."""
    locations = list(desks)
    active = set(active_ids)
    names = [escape(desk["name"]) for desk in locations if desk["id"] in active]
    description = (
        f"Germany and neighbouring countries. {len(names)} of {len(locations)} "
        "fictional exercise desks selected."
    )
    if names:
        description += " Selected desks include " + ", ".join(names) + "."
    markers = "".join(_marker(desk, desk["id"] in active) for desk in locations)
    base = _base_map().rstrip().removesuffix("</svg>")
    return f"{base}<desc>{description}</desc>{markers}</svg>"
