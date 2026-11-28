"""Render fictional exercise markers over bundled regional basemaps."""

import base64
from collections.abc import Mapping
from functools import cache
from html import escape
from pathlib import Path

import pandas as pd

_ASSETS = Path(__file__).parent / "assets" / "regions"
# Each entry is a label slot in the illustration, as a percentage of its frame.
# Using fixed slots keeps a marker in place when the other EOB is switched off.
_SLOTS = {
    "germany": ((34, 21), (59, 29), (44, 43), (61, 60), (36, 70), (55, 81)),
    "kaliningrad": ((23, 31), (47, 23), (39, 48), (62, 43), (54, 63), (75, 61)),
    "romania": ((29, 32), (52, 22), (50, 45), (68, 39), (37, 69), (62, 70)),
    "baltics": ((44, 18), (70, 22), (45, 40), (65, 50), (32, 61), (55, 80)),
}

_CSS = """
<style>
figure.rr-atlas {
  container-type: inline-size;
  margin: 0;
  border: 1px solid #34424f;
  border-radius: 12px;
  overflow: hidden;
  background: #151d26;
  color: #e8eff4;
}
.rr-atlas header, .rr-atlas figcaption { padding: .72rem 1rem; }
.rr-atlas header { display: flex; align-items: baseline; justify-content: space-between; gap: .7rem; }
.rr-atlas header strong { font-weight: 620; line-height: 1.2; font-size: 1.15rem; }
.rr-atlas-count { font-size: .82rem; color: #c4cfd8; white-space: nowrap; }
.rr-atlas-frame { position: relative; border-block: 1px solid #34424f; overflow: hidden; }
.rr-atlas-base { width: 100%; height: auto; aspect-ratio: 5/3; display: block; }
.rr-atlas-marks, .rr-atlas-legend {
  list-style: none;
  margin: 0 !important;
  padding: 0 !important;
}
.rr-atlas-marks { position: absolute; inset: 0; pointer-events: none; }
.rr-emitter {
  position: absolute;
  display: flex;
  align-items: center;
  gap: .22rem;
  pointer-events: auto;
  transform: translate(-7px,-50%);
  line-height: 1.1;
}
.rr-atlas .rr-atlas-glyph {
  box-sizing: border-box;
  display: inline-block;
  flex: 0 0 13px;
  width: 13px;
  height: 13px;
  border: 2px solid #17222b;
  background: #f6bc68;
  outline: 1px solid #f6bc68;
}
.rr-atlas .rr-glyph-a { transform: rotate(45deg) scale(.8); }
.rr-atlas .rr-glyph-b {
  transform: scale(.87);
  background: #78d6e6;
  outline-color: #78d6e6;
}
.rr-atlas .rr-glyph-shared {
  border-radius: 50%;
  background: linear-gradient(90deg,#f6bc68 0 50%,#78d6e6 50% 100%);
  outline-color: #f4f5ee;
}
.rr-emitter-code {
  border: 1px solid #607485;
  border-radius: .22rem;
  background: #14212df2;
  color: #f4f7fa;
  padding: .15rem .27rem;
  font: 650 .75rem/1 var(--rr-mono,monospace);
  white-space: nowrap;
}
.rr-atlas-legend { display: flex; flex-wrap: wrap; gap: .35rem 1rem; }
.rr-atlas-legend li { display: flex; gap: .45rem; align-items: center; font-size: .84rem; }
.rr-atlas-accuracy { display: block; font-size: .78rem; color: #b8c6d1; }
.rr-atlas-legend + .rr-atlas-accuracy { margin-top: .42rem; }
.rr-atlas-vh {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0;
}
@container (max-width: 420px) {
  .rr-atlas header, .rr-atlas figcaption { padding: .63rem .72rem; }
  .rr-emitter { gap: .12rem; }
  .rr-emitter-code { padding: .13rem .19rem; font-size: .66rem; }
  .rr-atlas .rr-atlas-glyph { width: 11px; height: 11px; flex-basis: 11px; }
}
</style>
"""


@cache
def _image_uri(region_key: str) -> str:
    if region_key not in _SLOTS:
        raise ValueError(f"Unknown exercise region {region_key!r}")
    data = (_ASSETS / f"{region_key}.svg").read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(data).decode("ascii")


def _glyph(membership: str) -> str:
    return (
        f'<span class="rr-atlas-glyph rr-glyph-{membership}" aria-hidden="true"></span>'
    )


def _eob_style(eob_id: str) -> str:
    # The letter is the EOB variant in every bundled region.
    return {"A": "a", "B": "b"}[eob_id.rsplit("-", 1)[-1]]


def figure(
    region_key: str,
    region_name: str,
    emitters: pd.DataFrame,
    selected_eobs: Mapping[str, str],
) -> str:
    """Return a self-contained regional map for the selected local EOB records."""
    source = _image_uri(region_key)
    marks = []
    has_shared = False
    for row in emitters.itertuples(index=False):
        eobs = row.eob_ids
        shared = len(eobs) > 1
        membership = "shared" if shared else _eob_style(eobs[0])
        has_shared |= shared
        names = ", ".join(selected_eobs[eob] for eob in eobs)
        label = escape(f"{row.emitter_id} · {row.label} · {names}")
        x, y = _SLOTS[region_key][row.slot - 1]
        code = escape(row.emitter_id)
        marks.append(
            f'<li class="rr-emitter" data-emitter-id="{code}" data-membership="{membership}" '
            f'style="left:{x}%;top:{y}%" title="{label}">'
            f'{_glyph(membership)}<span class="rr-emitter-code" aria-hidden="true">{code}</span>'
            f'<span class="rr-atlas-vh">{label}</span></li>'
        )
    legend = [
        f"<li>{_glyph(_eob_style(code))}{escape(code)} · {escape(name)}</li>"
        for code, name in selected_eobs.items()
    ]
    if has_shared:
        legend.append(f"<li>{_glyph('shared')}In both EOBs</li>")
    legend_html = (
        f'<ul class="rr-atlas-legend" aria-label="Map legend">{"".join(legend)}</ul>'
        if legend
        else ""
    )
    title = escape(region_name)
    return (
        f'{_CSS}<figure class="rr-atlas" aria-label="{title} exercise map">'
        f'<header><strong>{title}</strong><span class="rr-atlas-count">'
        f"{len(emitters)} {'emitter' if len(emitters) == 1 else 'emitters'}</span></header>"
        f'<div class="rr-atlas-frame"><img class="rr-atlas-base" width="800" height="480" '
        f'src="{source}" alt="Regional boundaries and water around {title}.">'
        f'<ul class="rr-atlas-marks" aria-label="Fictional exercise emitters">{"".join(marks)}</ul></div>'
        f'<figcaption>{legend_html}<span class="rr-atlas-accuracy">'
        "Exercise markers use illustrative positions. Geography by Natural Earth.</span></figcaption></figure>"
    )
