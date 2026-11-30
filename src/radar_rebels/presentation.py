"""Shared page chrome: classification banner, headings, metric rows, table formatting."""

from collections.abc import Iterable
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
MARKING = "SYNTHETIC / UNCLASSIFIED"


def classification_banner() -> None:
    st.html(f'<div class="classification">{escape(MARKING)}</div>')


def page_heading(
    heading: str, description: str, section: str = "Mission data workflow"
) -> None:
    st.html(
        '<div class="context-line">'
        f'<div class="desktop-context">radar-rebels <span>/</span> {escape(section)}</div>'
        '<div class="mobile-brand"><img src="app/static/mark.svg" alt="">radar-rebels</div>'
        '<span class="offline-state"><i></i>Offline</span></div>'
        f'<div class="page-heading"><h1>{escape(heading)}</h1><p>{escape(description)}</p></div>'
    )


def panel_title(heading: str, detail: str = "") -> None:
    meta = f'<span class="panel-detail">{escape(detail)}</span>' if detail else ""
    st.html(f'<div class="panel-heading"><h2>{escape(heading)}</h2>{meta}</div>')


def metric_row(
    items: Iterable[tuple[str, str | int | float, str | int | float | None]],
    *,
    inverse: bool = False,
) -> None:
    """Metrics side by side; ``(label, value, delta)`` with delta None for none."""
    items = list(items)
    for column, (label, value, delta) in zip(
        st.columns(len(items), gap="small"), items, strict=True
    ):
        with column:
            st.metric(
                label,
                value,
                delta=delta,
                delta_color="inverse" if inverse else "normal",
                border=True,
                height="stretch",
            )


def count_text(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def joined(frame: pd.DataFrame) -> pd.DataFrame:
    """Copy with tuple columns (EOB memberships) joined as text for display."""
    out = frame.copy()
    for column in out.columns:
        if out[column].map(lambda v: isinstance(v, tuple | list)).any():
            out[column] = out[column].map(
                lambda v: " / ".join(map(str, v)) if isinstance(v, tuple | list) else v
            )
    return out
