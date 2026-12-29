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


# Bespoke pure-line mode icons (Chat / Work / Code) drawn on a 24-unit grid.
# Strictly open strokes (fill="none") with balanced Apple SF Symbols proportions.
_PURE_LINE_ICONS = {
    "mode-chat": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
        'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M5.5 18.2 3.2 20.5c-.4.4-1.1.1-1.1-.5v-3.4A7.8 7.8 0 0 1 3 11.4C3 6.8 7 3.5 12 3.5s9 3.3 9 7.9-4 7.9-9 7.9c-1.4 0-2.7-.2-3.9-.7a3.2 3.2 0 0 0-2.6-.4Z"/>'
        '<path d="M8.5 10.4h7"/>'
        '<path d="M8.5 13.6h4.4"/>'
        '</svg>'
    ),
    "mode-work": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
        'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="7.2" width="18" height="13.3" rx="3.2"/>'
        '<path d="M8.8 7.2V5.4c0-1 .8-1.9 1.9-1.9h2.6c1.1 0 1.9.9 1.9 1.9v1.8"/>'
        '<path d="M3.2 12.2c5.4 2.1 12.2 2.1 17.6 0"/>'
        '<path d="M10.8 12.6h2.4"/>'
        '</svg>'
    ),
    "mode-code": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
        'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="m7.8 7.8-4.3 4.2 4.3 4.2"/>'
        '<path d="m16.2 7.8 4.3 4.2-4.3 4.2"/>'
        '<path d="m13.8 5.8-3.6 12.4"/>'
        '</svg>'
    ),
}


@lru_cache(maxsize=128)
def _glyph_template(name):
    if not re.fullmatch(r"[a-z0-9-]+", name):
        return "", ""
    if name in _PURE_LINE_ICONS:
        return name, _PURE_LINE_ICONS[name]
    lucide_dir = Path(__file__).resolve().parents[1] / "assets" / "ui" / "lucide"
    path = lucide_dir / (name + ".svg")
    if not path.is_file():
        fallback = {
            "pencil": "square-pen", "panel-right": "panels-top-left", "arrow-down": "chevron-down",
            "code": "code-xml", "blocks": "puzzle", "grid-2x2": "layers", "list-checks": "clipboard-check",
            "users": "user-round", "sparkles": "dna", "calendar-clock": "clock-3", "file-code": "file-text",
            "refresh": "refresh-cw", "file": "file-text", "office": "file-text", "wrench": "sliders-horizontal",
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
