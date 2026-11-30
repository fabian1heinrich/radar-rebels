"""Self-contained, printable HTML report for one data-preparation run.

``render_report`` returns one HTML document (A4 portrait) with inline SVG for
the map and the before/after spectrum chart. There is no script, no external
font, image or stylesheet and no URL, so the file opens and prints on an
air-gapped machine. Every text value is escaped. All data is
SYNTHETIC / UNCLASSIFIED.
"""

from __future__ import annotations

import colorsys
import math
from collections.abc import Iterable, Mapping, Sequence
from html import escape
from typing import Any

import pandas as pd

from radar_rebels import spectrum_chart, threat_map

CLASSIFICATION = "SYNTHETIC / UNCLASSIFIED"
TITLE = "Mission data preparation report"
MAX_PAIR_ROWS = 60
MAP_WIDTH = 680
APP_MAP_PX = (900, 560)  # the app's scope map, used to turn a view into a window
KM_PER_DEG_LAT = 110.574
KM_PER_DEG_LON = 111.320
ALERT = "#c62828"
INK = "#1b232c"
MUTED = "#5b6773"
RULE = "#c9d0d7"
SEA = "#e3eaf0"
LAND = "#f6f6f4"
FOCUS = "#e6e9ed"
SYSTEM_FONT = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", '
    "Arial, sans-serif"
)
MONO_FONT = 'ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace'

METRIC_LABELS = {
    "modes": ("Modes", "int"),
    "emitters": ("Emitters", "int"),
    "systems": ("Systems", "int"),
    "ambiguous_pairs": ("Ambiguous pairs", "int"),
    "systems_in_conflict": ("Systems in conflict", "int"),
    "mean_score": ("Mean overlap score", "pct"),
    "max_score": ("Max overlap score", "pct"),
    "median_rf_span_mhz": ("Median RF span (MHz)", "num"),
    "median_pw_span_us": ("Median PW span (µs)", "num"),
    "median_pri_span_us": ("Median PRI span (µs)", "num"),
}


# ---------------------------------------------------------------- helpers


def _e(value: Any) -> str:
    if value is None or (not isinstance(value, str | Sequence) and pd.isna(value)):
        return "–"
    if isinstance(value, list | tuple):
        return escape(", ".join(str(v) for v in value))
    return escape(str(value), quote=True)


def _num(value: Any, kind: str = "num") -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return _e(value)
    if math.isnan(v):
        return "–"
    if kind == "int":
        return f"{v:,.0f}"
    if kind == "pct":
        return f"{v * 100:,.1f} %"
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.3g}"


def _print_colour(rgb: Sequence[float]) -> str:
    """The screen colour (made for a dark background) darkened for paper."""
    r, g, b = (max(0.0, min(1.0, float(c) / 255)) for c in rgb[:3])
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = min(l, 0.40)
    s = max(s, 0.45) if s > 0.08 else s
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def _hex_rgb(colour: str) -> tuple[int, int, int]:
    c = colour.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _table(headers: Sequence[str], rows: Iterable[Sequence[str]], cls: str = "") -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows
    )
    if not body:
        body = f'<tr><td colspan="{len(headers)}" class="muted">None</td></tr>'
    return (
        f'<table class="{cls}"><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table>"
    )


def _dl(items: Iterable[tuple[str, str]]) -> str:
    return (
        '<dl class="facts">'
        + "".join(f"<dt>{escape(k)}</dt><dd>{v}</dd>" for k, v in items)
        + "</dl>"
    )


def _f(v: float) -> str:
    """Compact SVG number."""
    s = f"{v:.1f}"
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s in ("-0", "") else s


# ---------------------------------------------------------------- map


class _Projection:
    """Equirectangular projection scaled by cos(lat), in pixels (y down)."""

    def __init__(self, window: tuple[float, float, float, float], width: float):
        self.lat_lo, self.lat_hi, self.lon_lo, self.lon_hi = window
        self.k = math.cos(math.radians((self.lat_lo + self.lat_hi) / 2))
        km_w = (self.lon_hi - self.lon_lo) * KM_PER_DEG_LON * self.k
        km_h = (self.lat_hi - self.lat_lo) * KM_PER_DEG_LAT
        self.px_per_km = width / km_w
        self.width = width
        self.height = km_h * self.px_per_km

    def xy(self, lon: float, lat: float) -> tuple[float, float]:
        x = (lon - self.lon_lo) * KM_PER_DEG_LON * self.k * self.px_per_km
        y = (self.lat_hi - lat) * KM_PER_DEG_LAT * self.px_per_km
        return x, y


def _clip(points: list[tuple[float, float]], box) -> list[tuple[float, float]]:
    """Sutherland-Hodgman clip of a closed ring against an axis-aligned box."""
    x0, y0, x1, y1 = box
    edges = (
        (lambda p: p[0] >= x0, lambda a, b: _cut_x(a, b, x0)),
        (lambda p: p[0] <= x1, lambda a, b: _cut_x(a, b, x1)),
        (lambda p: p[1] >= y0, lambda a, b: _cut_y(a, b, y0)),
        (lambda p: p[1] <= y1, lambda a, b: _cut_y(a, b, y1)),
    )
    out = points
    for inside, cut in edges:
        if not out:
            break
        src, out = out, []
        prev = src[-1]
        for cur in src:
            if inside(cur):
                if not inside(prev):
                    out.append(cut(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cut(prev, cur))
            prev = cur
    return out


def _cut_x(a, b, x):
    t = (x - a[0]) / (b[0] - a[0])
    return x, a[1] + t * (b[1] - a[1])


def _cut_y(a, b, y):
    t = (y - a[1]) / (b[1] - a[1])
    return a[0] + t * (b[0] - a[0]), y


def _simplify(
    points: list[tuple[float, float]], tol: float
) -> list[tuple[float, float]]:
    """Radial-distance simplification, then rounding to 0.1 px."""
    if not points:
        return []
    kept = [points[0]]
    t2 = tol * tol
    for p in points[1:]:
        q = kept[-1]
        if (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 >= t2:
            kept.append(p)
    return kept


def _ring_path(points: list[tuple[float, float]]) -> str:
    coords = [f"{_f(x)} {_f(y)}" for x, y in points]
    return "M" + coords[0] + "L" + " ".join(coords[1:]) + "Z"


def _polygons(geometry: Mapping) -> list:
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return list(geometry["coordinates"])
    return []


def _feature_path(feature: Mapping, proj: _Projection, box, tol: float) -> str:
    parts = []
    for polygon in _polygons(feature["geometry"]):
        for ring in polygon:
            pts = [proj.xy(lon, lat) for lon, lat, *_ in ring]
            pts = _simplify(_clip(pts, box), tol)
            if len(pts) >= 3:
                parts.append(_ring_path(pts))
    return "".join(parts)


def _window_from_view(view: Mapping[str, float]) -> tuple[float, float, float, float]:
    w, h = APP_MAP_PX
    lon_span = 360 * w / (threat_map.TILE_SIZE * 2 ** float(view["zoom"]))
    lat = float(view["lat"])
    lat_span = lon_span * h / w * math.cos(math.radians(lat))
    lon = float(view["lon"])
    return (
        lat - lat_span / 2,
        lat + lat_span / 2,
        lon - lon_span / 2,
        lon + lon_span / 2,
    )


def _window_from_sites(sites: pd.DataFrame) -> tuple[float, float, float, float]:
    if sites is None or sites.empty:
        v = threat_map.DEFAULT_VIEW
        return _window_from_view(v)
    radii = pd.to_numeric(sites["threat_range_km"], errors="coerce").fillna(0.0)
    lat_lo, lat_hi, lon_lo, lon_hi = threat_map.site_bounds(sites, radii, 0.3)
    # keep at least ~3 degrees of context and a landscape-ish aspect
    lat_c, lon_c = (lat_lo + lat_hi) / 2, (lon_lo + lon_hi) / 2
    k = math.cos(math.radians(lat_c))
    lon_span = max(lon_hi - lon_lo, 3.0)
    lat_span = max(lat_hi - lat_lo, lon_span * k * 0.55)
    lon_span = max(lon_span, lat_span / k / 1.2)
    return (
        lat_c - lat_span / 2,
        lat_c + lat_span / 2,
        lon_c - lon_span / 2,
        lon_c + lon_span / 2,
    )


def _clamp_to_geo(
    window: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    """Crop the window to the bundled geography so no empty band is drawn."""
    boxes = threat_map._bbox("countries")
    lon_min, lat_min = min(b[0] for b in boxes), min(b[1] for b in boxes)
    lon_max, lat_max = max(b[2] for b in boxes), max(b[3] for b in boxes)
    lat_lo, lat_hi, lon_lo, lon_hi = window
    out = (
        max(lat_lo, lat_min),
        min(lat_hi, lat_max),
        max(lon_lo, lon_min),
        min(lon_hi, lon_max),
    )
    if out[0] >= out[1] or out[2] >= out[3]:
        return window
    return out


def _site_colour_map(scope_eobs: Sequence[str]) -> dict[str, str]:
    return {
        e: _print_colour(c) for e, c in threat_map.eob_colors(list(scope_eobs)).items()
    }


def map_svg(
    sites: pd.DataFrame,
    scope_eobs: Sequence[str],
    *,
    view: Mapping[str, float] | None = None,
    focus_countries: Sequence[str] = (),
    width: float = MAP_WIDTH,
) -> str:
    """Inline SVG map of the sites (coloured by EOB) with nominal threat rings."""
    window = _clamp_to_geo(
        _window_from_view(view) if view else _window_from_sites(sites)
    )
    proj = _Projection(window, width)
    w, h = proj.width, proj.height
    box = (-4.0, -4.0, w + 4.0, h + 4.0)
    tol = 0.8
    lat_lo, lat_hi, lon_lo, lon_hi = window
    pad = 0.5

    def visible(feature) -> bool:
        lons, lats = [], []
        for polygon in _polygons(feature["geometry"]):
            for lon, lat, *_ in polygon[0]:
                lons.append(lon)
                lats.append(lat)
        return bool(lons) and not (
            max(lons) < lon_lo - pad
            or min(lons) > lon_hi + pad
            or max(lats) < lat_lo - pad
            or min(lats) > lat_hi + pad
        )

    focus = set(focus_countries)
    land, focus_paths = [], []
    for feature in threat_map._geo("countries")["features"]:
        if not visible(feature):
            continue
        d = _feature_path(feature, proj, box, tol)
        if not d:
            continue
        (focus_paths if feature["properties"].get("ADM0_A3") in focus else land).append(
            d
        )
    lakes = [
        d
        for f in threat_map._geo("lakes")["features"]
        if visible(f) and (d := _feature_path(f, proj, box, tol))
    ]

    colours = _site_colour_map(scope_eobs)
    chosen = list(scope_eobs)
    rings, dots = [], []
    if sites is not None and len(sites):
        frame = sites.copy()
        if "eob_ids" not in frame:
            frame["eob_ids"] = [()] * len(frame)
        frame = frame.sort_values("site_id", kind="stable")
        for row in frame.itertuples(index=False):
            x, y = proj.xy(float(row.lon), float(row.lat))
            if not (-50 <= x <= w + 50 and -50 <= y <= h + 50):
                continue
            picked = [e for e in chosen if e in tuple(row.eob_ids)]
            colour = colours[picked[0]] if picked else "#8a949e"
            km = float(row.threat_range_km or 0.0)
            label = f"{row.designator} · {row.label} · {', '.join(row.eob_ids)}"
            if picked and km > 0:
                rings.append(
                    f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(km * proj.px_per_km)}" '
                    f'fill="{colour}" fill-opacity="0.07" stroke="{colour}" '
                    'stroke-opacity="0.75" stroke-width="0.8"/>'
                )
            shared = len(picked) >= 2
            r = 3.2 if picked else 2.0
            dots.append(
                f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{r}" fill="{colour}" '
                f'stroke="{INK if shared else "#ffffff"}" '
                f'stroke-width="{1.4 if shared else 0.8}">'
                f"<title>{escape(label)}</title></circle>"
            )

    # 100 km scale bar
    bar = 100 * proj.px_per_km
    sx, sy = 14, h - 16
    scale = (
        f'<g class="scale"><rect x="{sx - 6}" y="{_f(sy - 16)}" width="{_f(bar + 12)}" '
        f'height="26" fill="#ffffff" fill-opacity="0.8"/>'
        f'<path d="M{sx} {_f(sy)}h{_f(bar)}M{sx} {_f(sy - 4)}v4M{_f(sx + bar)} '
        f'{_f(sy - 4)}v4" stroke="{INK}" stroke-width="1.2" fill="none"/>'
        f'<text x="{sx}" y="{_f(sy - 6)}">100 km</text></g>'
    )
    return (
        f'<svg class="map" viewBox="0 0 {_f(w)} {_f(h)}" width="100%" '
        f'role="img" aria-label="Map of the scope sites and threat rings">'
        f'<defs><clipPath id="map-clip"><rect width="{_f(w)}" height="{_f(h)}"/>'
        "</clipPath></defs>"
        f'<rect width="{_f(w)}" height="{_f(h)}" fill="{SEA}"/>'
        f'<g clip-path="url(#map-clip)">'
        f'<path d="{"".join(land)}" fill="{LAND}" stroke="#aab3bc" '
        'stroke-width="0.6" fill-rule="evenodd"/>'
        f'<path d="{"".join(focus_paths)}" fill="{FOCUS}" stroke="#6f7a85" '
        'stroke-width="0.9" fill-rule="evenodd"/>'
        f'<path d="{"".join(lakes)}" fill="{SEA}" stroke="none"/>'
        f'<g class="rings">{"".join(rings)}</g><g class="sites">{"".join(dots)}</g>'
        f"</g>{scale}"
        f'<rect width="{_f(w)}" height="{_f(h)}" fill="none" stroke="{RULE}"/></svg>'
    )


# ---------------------------------------------------------------- spectrum


def _linear_ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.ceil(lo / step) * step
    return [start + i * step for i in range(int((hi - start) / step) + 1)]


def _log_ticks(lo: float, hi: float) -> list[float]:
    out = []
    for e in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi)) + 1):
        steps = (1, 2, 5) if math.log10(hi / lo) < 3 else (1,)
        for m in steps:
            v = m * 10**e
            if lo <= v <= hi:
                out.append(v)
    return out


def _tick_label(v: float) -> str:
    if v >= 1000:
        return f"{v:,.0f}"
    return f"{v:g}"


def _spectrum_panel(
    modes: pd.DataFrame | None,
    pairs: pd.DataFrame | None,
    domains: Mapping[str, Sequence[float]],
    colours: Mapping[str, str],
    title: str,
    *,
    clip_id: str,
    width: float = 330,
    height: float = 250,
) -> str:
    left, right, top, bottom = 52, 8, 22, 34
    pw, ph = width - left - right, height - top - bottom
    (x_lo, x_hi), (y_lo, y_hi) = domains["x"], domains["y"]
    ly_lo, ly_hi = math.log10(y_lo), math.log10(y_hi)

    def sx(v: float) -> float:
        return left + (v - x_lo) / (x_hi - x_lo) * pw

    def sy(v: float) -> float:
        return top + ph - (math.log10(max(v, 1e-12)) - ly_lo) / (ly_hi - ly_lo) * ph

    grid, labels = [], []
    for t in _linear_ticks(x_lo, x_hi):
        x = sx(t)
        grid.append(f"M{_f(x)} {top}v{_f(ph)}")
        labels.append(
            f'<text x="{_f(x)}" y="{_f(top + ph + 13)}" text-anchor="middle">'
            f"{_tick_label(t)}</text>"
        )
    for t in _log_ticks(y_lo, y_hi):
        y = sy(t)
        grid.append(f"M{left} {_f(y)}h{_f(pw)}")
        labels.append(
            f'<text x="{left - 5}" y="{_f(y + 3)}" text-anchor="end">{_tick_label(t)}</text>'
        )

    def rect(x0, x1, y0, y1) -> tuple[float, float, float, float]:
        a, b = sx(float(x0)), sx(float(x1))
        c, d = sy(float(y1)), sy(float(y0))
        return a, c, max(b - a, 0.6), max(d - c, 0.6)

    boxes = []
    if modes is not None and len(modes):
        for row in modes.sort_values("mode_id").itertuples(index=False):
            vals = (row.rf_min_mhz, row.rf_max_mhz, row.pw_min_us, row.pw_max_us)
            if any(pd.isna(v) for v in vals) or row.pw_min_us <= 0:
                continue
            x, y, w, h = rect(*vals)
            c = colours.get(str(row.designator), MUTED)
            boxes.append(
                f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" '
                f'fill="{c}" fill-opacity="0.10" stroke="{c}" stroke-width="0.9">'
                f"<title>{escape(f'{row.designator} {row.mode} ({row.mode_id})')}</title>"
                "</rect>"
            )
    reds = []
    if pairs is not None and len(pairs):
        for p in pairs.itertuples(index=False):
            if p.pw_min_us <= 0:
                continue
            x, y, w, h = rect(p.rf_min_mhz, p.rf_max_mhz, p.pw_min_us, p.pw_max_us)
            reds.append(
                f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}"/>'
            )
    return (
        f'<svg class="spectrum" viewBox="0 0 {width} {height}" width="100%" '
        f'role="img" aria-label="{escape(title)}">'
        f'<defs><clipPath id="{clip_id}"><rect x="{left}" y="{top}" '
        f'width="{_f(pw)}" height="{_f(ph)}"/></clipPath></defs>'
        f'<text class="panel-title" x="{left}" y="14">{escape(title)}</text>'
        f'<path d="{"".join(grid)}" stroke="#e1e5ea" stroke-width="0.7" fill="none"/>'
        f'<g clip-path="url(#{clip_id})">{"".join(boxes)}'
        f'<g fill="{ALERT}" fill-opacity="0.32" stroke="{ALERT}" stroke-width="0.9" '
        f'stroke-dasharray="3 2">{"".join(reds)}</g></g>'
        f'<rect x="{left}" y="{top}" width="{_f(pw)}" height="{_f(ph)}" fill="none" '
        f'stroke="{RULE}"/>'
        f'<g class="ticks">{"".join(labels)}</g>'
        f'<text class="axis" x="{_f(left + pw / 2)}" y="{height - 4}" '
        'text-anchor="middle">RF (MHz)</text>'
        f'<text class="axis" transform="translate(11 {_f(top + ph / 2)}) rotate(-90)" '
        'text-anchor="middle">Pulse width (µs, log)</text></svg>'
    )


def spectrum_svg(
    before: pd.DataFrame | None,
    after: pd.DataFrame | None,
    pairs_before: pd.DataFrame | None,
    pairs_after: pd.DataFrame | None,
) -> tuple[str, dict[str, str]]:
    """Before/after RF x PW box charts on shared axes, plus the palette used."""
    frames = [f for f in (before, after, pairs_before, pairs_after) if f is not None]
    domains = spectrum_chart.axis_domains(*frames, x="rf", y="pw")
    designators = sorted(
        {
            str(d)
            for f in (before, after)
            if f is not None and "designator" in f
            for d in f["designator"]
        }
    )
    colours = {
        d: _print_colour(_hex_rgb(c))
        for d, c in spectrum_chart.system_palette(designators).items()
    }
    n_before = 0 if pairs_before is None else len(pairs_before)
    n_after = 0 if pairs_after is None else len(pairs_after)
    panels = (
        _spectrum_panel(
            before,
            pairs_before,
            domains,
            colours,
            f"Before · {n_before} ambiguous pairs",
            clip_id="clip-before",
        ),
        _spectrum_panel(
            after,
            pairs_after,
            domains,
            colours,
            f"After · {n_after} ambiguous pairs",
            clip_id="clip-after",
        ),
    )
    return "".join(f'<div class="panel">{p}</div>' for p in panels), colours


# ---------------------------------------------------------------- sections


def _swatches(items: Iterable[tuple[str, str]], extra: str = "") -> str:
    return (
        '<div class="legend">'
        + "".join(
            f'<span><i style="background:{c};border-color:{c}"></i>{escape(t)}</span>'
            for t, c in items
        )
        + extra
        + "</div>"
    )


def _metrics_table(before: Mapping, after: Mapping) -> str:
    keys = [k for k in METRIC_LABELS if k in before or k in after]
    keys += [k for k in (*before, *after) if k not in METRIC_LABELS and k not in keys]
    rows = []
    for key in dict.fromkeys(keys):
        label, kind = METRIC_LABELS.get(
            key, (key.replace("_", " ").capitalize(), "num")
        )
        b, a = before.get(key), after.get(key)
        try:
            delta = float(a) - float(b)
            sign = "+" if delta > 0 else ("−" if delta < 0 else "±")
            d = sign + _num(abs(delta), kind)
        except (TypeError, ValueError):
            d = "–"
        rows.append(
            (
                escape(label),
                _num(b, kind),
                _num(a, kind),
                f'<span class="delta">{d}</span>',
            )
        )
    return _table(["Metric", "Before", "After", "Change"], rows, "num-cols")


def _params(params: Any) -> str:
    if isinstance(params, Mapping):
        if not params:
            return '<span class="muted">defaults</span>'
        return "<br>".join(
            f"<code>{_e(k)}</code>={_e(_short(v))}" for k, v in params.items()
        )
    return _e(params)


def _short(value: Any, limit: int = 80) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _run_log(steps: Sequence[Mapping]) -> str:
    rows = []
    for i, s in enumerate(steps, 1):
        ms = s.get("duration_ms")
        rows.append(
            (
                str(i),
                f"<b>{_e(s.get('name') or s.get('job'))}</b><br>"
                f'<code class="muted">{_e(s.get("job"))}</code>'
                + (
                    f' <span class="muted">v{_e(s.get("version"))}</span>'
                    if s.get("version")
                    else ""
                ),
                _params(s.get("params")),
                _e(s.get("summary")),
                _num(ms) + " ms" if ms is not None else "–",
            )
        )
    return _table(["#", "Job", "Parameters", "Result", "Time"], rows, "log")


def _decisions(ai: Mapping, recs_fallback: pd.DataFrame | None) -> str:
    recs = list(ai.get("recommendations") or [])
    if not recs and recs_fallback is not None and len(recs_fallback):
        recs = recs_fallback.to_dict(orient="records")
    accepted = set(ai.get("accepted") or [])
    if not recs:
        return '<p class="muted">The AI deconfliction step made no recommendations.</p>'
    blocks = []
    for r in recs:
        rid = str(r.get("rec_id", ""))
        ok = rid in accepted
        conf = r.get("confidence")
        blocks.append(
            f'<div class="decision {"accepted" if ok else "rejected"}">'
            f'<div class="decision-head"><span class="badge">'
            f"{'Accepted' if ok else 'Rejected'}</span>"
            f"<b>{_e(r.get('title'))}</b>"
            f'<span class="muted"> · {_e(rid)} · {_e(r.get("action"))}'
            + (f" · confidence {_num(conf, 'pct')}" if conf is not None else "")
            + (f" · {_e(r.get('expected_effect'))}" if r.get("expected_effect") else "")
            + "</span></div>"
            f"<p>{_e(r.get('rationale'))}</p></div>"
        )
    n_ok = sum(1 for r in recs if str(r.get("rec_id")) in accepted)
    engine = _e(ai.get("engine") or "SPECTRA (simulated)")
    return (
        f'<p class="muted">{engine}: {n_ok} of {len(recs)} recommendations accepted '
        "by the operator.</p>" + "".join(blocks)
    )


def _overrides(overrides: Any) -> str:
    if isinstance(overrides, Mapping):
        items = [
            {"mode_id": k, **(v if isinstance(v, Mapping) else {"value": v})}
            for k, v in overrides.items()
        ]
    else:
        items = [o if isinstance(o, Mapping) else {"value": o} for o in overrides or []]
    if not items:
        return ""
    cols = list(dict.fromkeys(k for o in items for k in o))[:8]
    rows = [[_e(_short(o.get(c, ""), 120)) for c in cols] for o in items]
    return (
        '<section class="block"><h2>Analyst overrides</h2>'
        + _table([c.replace("_", " ").capitalize() for c in cols], rows)
        + "</section>"
    )


def _pairs_table(pairs: pd.DataFrame | None) -> str:
    if pairs is None or pairs.empty:
        return '<p class="ok">No ambiguous pairs remain.</p>'
    table = spectrum_chart.pair_table(pairs)
    shown = table.head(MAX_PAIR_ROWS)
    rows = [
        (
            _e(r["Pair"]),
            f"<code>{_e(r['Modes'])}</code>",
            _num(r["Score %"]),
            _num(r["RF overlap %"]),
            _num(r["PW overlap %"]),
            _num(r["PRI overlap %"]),
        )
        for _, r in shown.iterrows()
    ]
    more = (
        f'<p class="muted">… and {len(table) - len(shown)} more (see the prepared CSV '
        "and manifest).</p>"
        if len(table) > len(shown)
        else ""
    )
    return (
        _table(["Pair", "Modes", "Score %", "RF %", "PW %", "PRI %"], rows, "num-cols")
        + more
    )


def _outputs(manifest: Mapping) -> str:
    rows = []
    for name, out in (manifest.get("outputs") or {}).items():
        if isinstance(out, Mapping):
            rows.append(
                (
                    f"<code>{_e(name)}</code>",
                    f'<code class="hash">{_e(out.get("sha256"))}</code>',
                    _num(out.get("bytes"), "int"),
                    _num(out.get("rows"), "int"),
                )
            )
    for key in ("config_sha256", "output_sha256", "manifest_sha256"):
        if manifest.get(key):
            rows.append(
                (
                    f"<code>{_e(key)}</code>",
                    f'<code class="hash">{_e(manifest[key])}</code>',
                    "–",
                    "–",
                )
            )
    return _table(["Output", "SHA-256", "Bytes", "Rows"], rows, "hashes")


CSS = f"""
@page {{ size: A4 portrait; margin: 9mm 14mm 9mm 14mm; }}
:root {{ color-scheme: light; }}
* {{ box-sizing: border-box; }}
html {{ background: #ffffff; }}
body {{ margin: 0; color: {INK}; background: #ffffff; font: 10pt/1.42 {SYSTEM_FONT};
  -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.doc {{ max-width: 182mm; margin: 0 auto; padding: 14mm 0; }}
.banner {{ position: fixed; left: 0; right: 0; z-index: 10; text-align: center;
  font: 700 8.5pt/1 {SYSTEM_FONT}; letter-spacing: 0.14em; color: #ffffff;
  background: #2e7d32; padding: 1.6mm 0; }}
.banner.top {{ top: 0; }}
.banner.bottom {{ bottom: 0; }}
header.title {{ border-bottom: 2px solid {INK}; padding-bottom: 3mm; margin-bottom: 4mm; }}
h1 {{ font-size: 17pt; margin: 0 0 1mm; letter-spacing: -0.01em; }}
h2 {{ font-size: 12pt; margin: 0 0 2.5mm; padding-bottom: 1mm;
  border-bottom: 1px solid {RULE}; }}
.sub {{ color: {MUTED}; margin: 0; }}
section.block {{ margin: 0 0 6mm; }}
section.sheet {{ break-before: page; }}
.facts {{ display: grid; grid-template-columns: max-content 1fr; gap: 1mm 5mm; margin: 0; }}
.facts dt {{ color: {MUTED}; }}
.facts dd {{ margin: 0; overflow-wrap: anywhere; }}
code, pre {{ font-family: {MONO_FONT}; font-size: 8.5pt; }}
pre {{ background: #f3f5f7; border: 1px solid {RULE}; padding: 2mm 3mm; white-space: pre-wrap;
  overflow-wrap: anywhere; margin: 1mm 0 0; }}
.hash {{ overflow-wrap: anywhere; }}
.muted {{ color: {MUTED}; }}
.ok {{ color: #2e7d32; font-weight: 600; }}
table {{ width: 100%; border-collapse: collapse; font-size: 8.8pt; }}
th, td {{ text-align: left; vertical-align: top; padding: 1.2mm 2mm;
  border-bottom: 1px solid #e1e5ea; }}
th {{ color: {MUTED}; font-weight: 600; border-bottom: 1px solid {RULE}; }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; }}
table.num-cols td:not(:first-child), table.num-cols th:not(:first-child) {{
  text-align: right; font-variant-numeric: tabular-nums; }}
table.num-cols td:nth-child(2) {{ text-align: left; }}
table.num-cols th:nth-child(2) {{ text-align: left; }}
figure {{ margin: 0; break-inside: avoid; }}
figcaption {{ color: {MUTED}; font-size: 8.5pt; margin-top: 1.5mm; }}
svg {{ display: block; font-family: {SYSTEM_FONT}; }}
svg.map text {{ font-size: 10px; fill: {INK}; }}
svg.spectrum text {{ font-size: 9px; fill: {MUTED}; }}
svg.spectrum .panel-title {{ font-size: 10.5px; font-weight: 600; fill: {INK}; }}
svg.spectrum .axis {{ fill: {INK}; }}
.cols {{ display: grid; grid-template-columns: 1.35fr 1fr; gap: 6mm; }}
.cols > * {{ min-width: 0; }}
.panels {{ display: grid; grid-template-columns: 1fr 1fr; gap: 4mm; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 1mm 4mm; font-size: 8.5pt; margin-top: 2mm; }}
.legend i {{ display: inline-block; width: 9px; height: 9px; margin-right: 1.5mm;
  border: 1px solid; vertical-align: -1px; }}
.legend i.ring {{ border-radius: 50%; background: transparent !important; }}
.legend i.alert {{ background: {ALERT}; border-color: {ALERT}; opacity: 0.6; }}
.decision {{ border-left: 3px solid {RULE}; padding: 1mm 0 1mm 3mm; margin: 0 0 3mm;
  break-inside: avoid; }}
.decision p {{ margin: 1mm 0 0; }}
.decision.accepted {{ border-color: #2e7d32; }}
.decision.rejected {{ border-color: #9aa4ad; }}
.badge {{ display: inline-block; font-size: 7.5pt; font-weight: 700; letter-spacing: 0.05em;
  text-transform: uppercase; padding: 0.4mm 1.6mm; margin-right: 2mm; border-radius: 2px;
  color: #ffffff; background: #9aa4ad; }}
.accepted .badge {{ background: #2e7d32; }}
footer.end {{ border-top: 2px solid {INK}; padding-top: 2mm; margin-top: 6mm; font-size: 8.8pt; }}
@media screen {{
  body {{ background: #e9edf1; }}
  .doc {{ background: #ffffff; padding: 18mm 14mm; margin: 10mm auto;
    box-shadow: 0 1px 4px rgba(0,0,0,0.15); max-width: 210mm; }}
  .banner {{ position: sticky; }}
}}
table.frame, table.frame > * > tr > td {{ border: 0; padding: 0; font-size: inherit; }}
table.frame > * > tr {{ break-inside: auto; }}
.frame .spacer {{ height: 9mm; }}
@media screen {{ .frame .spacer {{ display: none; }} }}
@media print {{
  .banner.top {{ top: 0; }}
  .banner.bottom {{ bottom: 0; }}
  .doc {{ padding: 0; }}
  svg.map {{ height: auto; max-height: 150mm; }}
}}
"""


def _scope_facts(manifest: Mapping, region_label: str) -> str:
    scope = manifest.get("scope") or {}
    items = [
        ("Region", _e(region_label or scope.get("region_id"))),
        ("EOBs", _e(", ".join(scope.get("eob_ids") or []) or "–")),
        ("Query origin", _e(scope.get("query_origin") or "selection")),
    ]
    emitters = manifest.get("emitter_ids") or scope.get("emitter_ids")
    if emitters:
        items.append(("Queried emitters", _e(f"{len(emitters)} emitters")))
    sql = scope.get("custom_sql")
    block = _dl(items)
    if sql:
        block += f'<p class="muted" style="margin:2mm 0 0">Custom SQL</p><pre>{_e(sql)}</pre>'
    return block


def _header_facts(manifest: Mapping) -> str:
    ds = manifest.get("dataset") or {}
    version = ds.get("dataset_version") or ds.get("version")
    items = [
        ("Run ID", f"<code>{_e(manifest.get('run_id'))}</code>"),
        ("Created (UTC)", _e(manifest.get("created_utc"))),
        ("Operator", _e(manifest.get("operator") or "not recorded")),
        ("App version", _e(manifest.get("app_version"))),
        (
            "Dataset",
            _e(version) + (f" · as of {_e(ds['as_of'])}" if ds.get("as_of") else ""),
        ),
        ("Dataset SHA-256", f'<code class="hash">{_e(ds.get("sha256"))}</code>'),
        ("Manifest schema", f"<code>{_e(manifest.get('schema'))}</code>"),
    ]
    return _dl(items)


def _before_modes(result: Any, before: pd.DataFrame | None) -> pd.DataFrame | None:
    if before is not None:
        return before
    for name in ("original", "modes_before", "query_rows", "before"):
        frame = getattr(result, name, None)
        if isinstance(frame, pd.DataFrame):
            return frame
    return None


def render_report(
    *,
    manifest: Mapping[str, Any],
    result: Any,
    region_label: str,
    sites: pd.DataFrame,
    region_view: Mapping[str, float] | None = None,
    focus_countries: Sequence[str] = (),
    before: pd.DataFrame | None = None,
) -> str:
    """One self-contained printable HTML document for a run.

    ``manifest`` is ``pipeline.build_manifest`` output (v1 or v2), ``result``
    the ``PipelineResult``, ``sites`` the sites to draw (normally
    ``emitter_db.sites(region_id=...)``; those in the scope EOBs are coloured
    by EOB, the rest grey). ``region_view`` (lat, lon, zoom as in the app)
    frames the map, otherwise the sites do. ``before`` are the queried modes
    before preparation for the left chart panel (falls back to a
    ``result.original`` style attribute when present).
    """
    scope = manifest.get("scope") or {}
    scope_eobs = [str(e) for e in scope.get("eob_ids") or []]
    run_id = str(manifest.get("run_id") or "")
    classification = str(manifest.get("classification") or CLASSIFICATION)
    if CLASSIFICATION not in classification:
        classification = CLASSIFICATION

    map_part = map_svg(
        sites, scope_eobs, view=region_view, focus_countries=focus_countries
    )
    eob_legend = _swatches(
        [(e, c) for e, c in _site_colour_map(scope_eobs).items()],
        '<span><i style="background:#8a949e;border-color:#8a949e"></i>outside scope</span>'
        f'<span><i class="ring" style="border-color:{MUTED}"></i>'
        "threat ring (nominal)</span>"
        f'<span><i style="background:#ffffff;border:2px solid {INK}"></i>'
        "shared by two EOBs</span>",
    )

    prepared = getattr(result, "prepared", None)
    pairs_before = getattr(result, "pairs_before", None)
    pairs_after = getattr(result, "pairs_after", None)
    before_modes = _before_modes(result, before)
    charts, colours = spectrum_svg(before_modes, prepared, pairs_before, pairs_after)
    chart_legend = _swatches(
        colours.items(), '<span><i class="alert"></i>ambiguous overlap</span>'
    )
    chart_note = (
        ""
        if before_modes is not None
        else '<p class="muted">The queried modes were not supplied; the left panel '
        "shows only the overlaps before preparation.</p>"
    )

    metrics = manifest.get("metrics") or {}
    m_before = metrics.get("before") or getattr(result, "metrics_before", {}) or {}
    m_after = metrics.get("after") or getattr(result, "metrics_after", {}) or {}
    overrides = manifest.get("overrides")
    title = f"{TITLE} · {run_id}" if run_id else TITLE

    body = f"""
<div class="banner top">{escape(classification)}</div>
<table class="frame" role="presentation">
<thead><tr><td><div class="spacer"></div></td></tr></thead>
<tfoot><tr><td><div class="spacer"></div></td></tr></tfoot>
<tbody><tr><td>
<main class="doc">
<header class="title">
  <h1>{escape(TITLE)}</h1>
  <p class="sub">Aircraft mission data file (MDF) preparation · {_e(region_label)}</p>
</header>
<div class="cols">
<section class="block"><h2>Run</h2>{_header_facts(manifest)}</section>
<section class="block"><h2>Scope</h2>{_scope_facts(manifest, region_label)}</section>
</div>
<section class="block">
  <h2>Sites in scope</h2>
  <figure>{map_part}{eob_legend}
  <figcaption>Fictional training laydown. Rings show the nominal threat range;
  early-warning radars have none.</figcaption></figure>
</section>
<section class="block sheet">
  <h2>Spectral overlap before and after</h2>
  <figure><div class="panels">{charts}</div>{chart_legend}{chart_note}
  <figcaption>Every mode is a box in RF × pulse width (log scale), same axes in both
  panels. Red boxes are the intersections of ambiguous pairs.</figcaption></figure>
</section>
<section class="block"><h2>Before → after</h2>{_metrics_table(m_before, m_after)}</section>
<section class="block sheet"><h2>Run log</h2>{_run_log(manifest.get("steps") or [])}</section>
<section class="block"><h2>SPECTRA decisions</h2>
{_decisions(manifest.get("ai") or {}, getattr(result, "recommendations", None))}</section>
{_overrides(overrides) if overrides else ""}
<section class="block sheet"><h2>Remaining ambiguous pairs</h2>{_pairs_table(pairs_after)}</section>
<section class="block"><h2>Output hashes</h2>{_outputs(manifest)}</section>
<footer class="end">
  <p><b>{escape(classification)}</b>. All emitters, parameters, sites and intercepts
  are synthetic.</p>
  <p>Compiling the binary mission data file (MDF) is not part of this proof of
  concept. This report documents the data preparation only.</p>
  <p class="muted">Run <code>{_e(run_id)}</code> · generated from manifest
  <code>{_e(manifest.get("schema"))}</code>.</p>
</footer>
</main>
</td></tr></tbody></table>
<div class="banner bottom">{escape(classification)}</div>
"""
    return (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{CSS}</style></head>"
        f"<body>{body}</body></html>\n"
    )
