"""Optical sizing and local artwork for the desktop icon renderer."""
import base64
from functools import lru_cache
from pathlib import Path
import re

from PySide6.QtGui import QColor


# Only tint silhouettes. Filling open paths would connect strokes in chevrons,
# pen marks, type symbols, and the hands of clocks.
_SILHOUETTES = frozenset("""
    message-square message-circle-question wrench box grid-2x2 search settings-2
    shield globe folder file-text file-code bot bell book-open plug sparkles
    user-round panel-left panel-right panels-top-left workflow puzzle cpu
    circle-check circle-x square square-terminal calendar-clock image
""".split())


@lru_cache(maxsize=128)
def _glyph_template(name):
    if not re.fullmatch(r"[a-z0-9-]+", name):
        return "", ""
    lucide_dir = Path(__file__).resolve().parents[1] / "assets" / "ui" / "lucide"
    path = lucide_dir / (name + ".svg")
    if not path.is_file():
        fallback = {
            "pencil": "square-pen", "panel-right": "panels-top-left", "arrow-down": "chevron-down",
            "code": "code-xml", "blocks": "puzzle", "grid-2x2": "layers", "list-checks": "clipboard-check",
            "users": "user-round", "sparkles": "dna", "calendar-clock": "clock-3", "file-code": "file-text",
            "refresh": "refresh-cw", "file": "file-text", "wrench": "sliders-horizontal",
        }.get(name, name)
        path = lucide_dir / (fallback + ".svg")
    if not path.is_file():
        path = path.with_name("info.svg")
    try:
        return path.stem, path.read_text(encoding="utf-8")
    except OSError:
        return "", ""


@lru_cache(maxsize=512)
def glyph_source(name, color, size=18, emphasized=False, illustrated=False):
    """Style a local icon once per logical size band, tint and selection state."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", color):
        return ""
    if illustrated:
        from .work_icons import illustration
        artwork = illustration(name, emphasized)
        if artwork:
            return "data:image/svg+xml;base64," + base64.b64encode(artwork).decode("ascii")
    shape, svg = _glyph_template(name)
    if not svg:
        return ""
    ink = QColor(color)
    # Keep small marks legible. A single 1.75-unit stroke shrinks below one
    # logical pixel on a 12px file-tree chevron.
    weight = 2.1 if size <= 15 else 1.85 if size <= 20 else 1.65
    if emphasized:
        weight += 0.16
    svg = re.sub(r'stroke-width="[\d.]+"', f'stroke-width="{weight:.2f}"', svg, count=1)
    if shape in _SILHOUETTES:
        density = 0.24 if emphasized else 0.10
        svg = svg.replace('fill="none"', f'fill="{ink.name()}" fill-opacity="{density}"', 1)
    # The gradient shares the viewBox across all subpaths, including single
    # horizontal lines whose individual bounding boxes have zero height.
    highlight = QColor.fromRgbF(*(c + (1 - c) * (0.50 if emphasized else 0.23)
                                  for c in ink.getRgbF()[:3]))
    defs = (
        '<defs><linearGradient id="edge" gradientUnits="userSpaceOnUse" x1="5" y1="2" x2="17" y2="22">'
        f'<stop offset="0" stop-color="{highlight.name()}"/>'
        f'<stop offset="0.58" stop-color="{ink.name()}"/>'
        f'<stop offset="1" stop-color="{ink.darker(110).name()}"/>'
        '</linearGradient></defs>'
    )
    svg = svg.replace('stroke="currentColor"', 'stroke="url(#edge)"', 1)
    start = svg.index(">", svg.index("<svg"))
    svg = svg[:start] + f' opacity="{ink.alphaF():.4f}">' + defs + svg[start + 1:]
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode("ascii")
