"""Opening Encyclopedia article formatting, captions, and tag chips."""

from __future__ import annotations

import html
import re
from typing import List, Optional, Tuple

from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QLabel, QSizePolicy

from app.services.opening_encyclopedia_service import EncyclopediaImage
from app.utils.font_utils import resolve_font_family

# SAN-aware matcher for encyclopedia prose (aligned with notes formatter ideas).
_FILE = r"[a-h]"
_RANK = r"[1-8]"
_SQUARE = rf"{_FILE}{_RANK}"
_CHECK = r"[+#]?"
_PROMO = r"(?:=[QRBN])?"
_CASTLING = rf"O-O(?:-O)?{_CHECK}"
_PAWN_SAN = rf"(?:{_FILE}x)?{_SQUARE}{_PROMO}{_CHECK}"
_PIECE_SAN = rf"[KQRBN](?:{_SQUARE}|{_FILE}|{_RANK})?x?{_SQUARE}{_PROMO}{_CHECK}"
_SAN = rf"(?:{_CASTLING}|{_PIECE_SAN}|{_PAWN_SAN})"
_ELLIPSIS = r"(?:…|\.\.\.)"
_BOUNDARY = r"(?<![A-Za-z0-9])"
_TOKEN_END = r"(?=[\s,.;:)\!\?/\-–—]|$)"

_NUMBERED_WHITE = re.compile(
    rf"{_BOUNDARY}(?P<full>(?P<num>\d+)\.\s*(?P<w>{_SAN})){_TOKEN_END}"
    rf"(?:\s+(?P<b>{_SAN}){_TOKEN_END})?"
)
_NUMBERED_BLACK = re.compile(
    rf"{_BOUNDARY}(?P<full>(?P<num>\d+)\s*{_ELLIPSIS}\s*(?P<b>{_SAN})){_TOKEN_END}"
)
_ELLIPSIS_MOVE = re.compile(
    rf"(?<![A-Za-z0-9])(?P<full>{_ELLIPSIS}\s*(?P<m>{_SAN})){_TOKEN_END}"
)
_BARE_SAN = re.compile(rf"{_BOUNDARY}(?P<full>{_SAN}){_TOKEN_END}")


def _collect_move_spans(plain: str) -> List[Tuple[int, int]]:
    """Return non-overlapping [start, end) spans of move references in ``plain``."""
    spans: List[Tuple[int, int]] = []

    def add(start: int, end: int) -> None:
        if start < end:
            spans.append((start, end))

    for m in _NUMBERED_WHITE.finditer(plain):
        add(m.start("full"), m.end("w"))
        if m.group("b"):
            add(m.start("b"), m.end("b"))
    for m in _NUMBERED_BLACK.finditer(plain):
        add(m.start("full"), m.end("full"))
    for m in _ELLIPSIS_MOVE.finditer(plain):
        add(m.start("full"), m.end("full"))
    for m in _BARE_SAN.finditer(plain):
        add(m.start("full"), m.end("full"))

    if not spans:
        return []
    spans.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    merged: List[Tuple[int, int]] = []
    last_end = -1
    for start, end in spans:
        if start < last_end:
            continue
        merged.append((start, end))
        last_end = end
    return merged


def format_encyclopedia_text_html(
    plain: str,
    *,
    body_color: list[int],
    move_color: list[int],
    move_font_weight: str = "600",
) -> str:
    """Escape prose and wrap recognized move references in styled spans."""
    if not plain:
        return ""
    spans = _collect_move_spans(plain)
    br = body_color
    mr = move_color
    body_style = f"color: rgb({br[0]}, {br[1]}, {br[2]});"
    move_style = (
        f"color: rgb({mr[0]}, {mr[1]}, {mr[2]}); "
        f"font-weight: {html.escape(str(move_font_weight))};"
    )
    parts: List[str] = [f'<span style="{body_style}">']
    i = 0
    for start, end in spans:
        if start > i:
            parts.append(html.escape(plain[i:start]))
        parts.append(f'<span style="{move_style}">{html.escape(plain[start:end])}</span>')
        i = end
    if i < len(plain):
        parts.append(html.escape(plain[i:]))
    parts.append("</span>")
    return "".join(parts).replace("\n", "<br/>")


def format_image_caption(image: EncyclopediaImage) -> Optional[str]:
    """Primary caption with optional lifespan, e.g. ``Name (1726–1795)``."""
    caption = (image.caption or "").strip()
    lifespan = (image.lifespan or "").strip()
    if caption and lifespan:
        if lifespan in caption:
            return caption
        return f"{caption} ({lifespan})"
    if caption:
        return caption
    if lifespan:
        return lifespan
    return None


def format_image_credit_html(
    image: EncyclopediaImage,
    *,
    credit_color: list[int],
    link_color: list[int],
    font_size_pt: int = 8,
) -> Optional[str]:
    """Attribution / license / source credit line (HTML, source as link when URL)."""
    parts: List[str] = []
    if image.attribution:
        parts.append(html.escape(image.attribution))
    if image.license:
        parts.append(html.escape(image.license))

    credit = " · ".join(parts) if parts else ""
    source = (image.source or "").strip()
    cc = credit_color
    lc = link_color
    color_style = (
        f"color: rgb({cc[0]}, {cc[1]}, {cc[2]}); font-size: {int(font_size_pt)}pt;"
    )
    link_style = f"color: rgb({lc[0]}, {lc[1]}, {lc[2]}); font-size: {int(font_size_pt)}pt;"

    if source and (source.startswith("http://") or source.startswith("https://")):
        href = html.escape(source, quote=True)
        link = f'<a href="{href}" style="{link_style}">Source</a>'
        if credit:
            return f'<span style="{color_style}">{credit}<br/>{link}</span>'
        return f'<span style="{color_style}">{link}</span>'
    if source:
        src_line = html.escape(source)
        if credit:
            return f'<span style="{color_style}">{credit}<br/>{src_line}</span>'
        return f'<span style="{color_style}">{src_line}</span>'
    if credit:
        return f'<span style="{color_style}">{credit}</span>'
    return None


def build_encyclopedia_tag_chip(
    prefix: str,
    value: str = "",
    *,
    bg: List[int],
    fg: List[int],
    font_size: int = 8,
    border_radius: int = 4,
    padding: Optional[List[int]] = None,
    tooltip: Optional[str] = None,
) -> QLabel:
    """Create a small colored metadata chip (``Prefix: value`` or ``Prefix`` alone)."""
    pad = padding if isinstance(padding, (list, tuple)) and len(padding) >= 4 else [2, 6, 2, 6]
    label = prefix if not value else f"{prefix}: {value}"
    tag = QLabel(label)
    tag.setFont(QFont(resolve_font_family("Helvetica Neue"), int(font_size)))
    tag.setStyleSheet(
        f"background-color: rgb({bg[0]}, {bg[1]}, {bg[2]}); "
        f"color: rgb({fg[0]}, {fg[1]}, {fg[2]}); "
        f"border-radius: {int(border_radius)}px; "
        f"padding: {int(pad[0])}px {int(pad[1])}px {int(pad[2])}px {int(pad[3])}px;"
    )
    tag.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    if tooltip:
        tag.setToolTip(tooltip)
    return tag

