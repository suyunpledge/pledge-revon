"""Revon's small illustrated workbench icons, drawn on a 24-unit grid.

Only local, authored paths go into the SVG. Paint names describe materials
shared by the different faces of a symbol. Open strokes are explicit so the
same artwork can be rasterised by Qt SVG at different device scale factors.
"""

from functools import lru_cache


_COLORS = {
    "ice": ("#ffffff", "#daedff", "#8aa6dc"),
    "blue": ("#abf6ff", "#63bfff", "#4269e7"),
    "mint": ("#c0ffec", "#54e8c3", "#0c9f9a"),
    "iris": ("#f0ddff", "#af94ff", "#7052df"),
    "gold": ("#fff1b7", "#ffca68", "#e47d34"),
    "coral": ("#ffe5da", "#ff9e91", "#e74a62"),
    "dusk": ("#5578ae", "#2a4677", "#172954"),
    "dawn": ("#74ffe0", "#65d5ff", "#bd87ff"),
}


def _gradient(name):
    top, middle, base = _COLORS[name]
    return (
        f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="8" y1="2" x2="15" y2="22">'
        f'<stop offset="0" stop-color="{top}"/><stop offset=".5" stop-color="{middle}"/>'
        f'<stop offset="1" stop-color="{base}"/></linearGradient>'
    )


# Keep the light source at the upper left, including on very small insets.
_SHIELD = '<path d="M12 1.3 21 5v6c0 5.8-4.2 9.6-9 11.8C7.2 20.6 3 16.8 3 11V5Z"/>' \
          '<path fill="#fff" opacity=".32" d="M12 2.5v18.8C7.7 19 4.3 15.5 4.3 11V6Z"/>'
_BOOK = '<path d="M1.5 4Q7 2 11 5v16Q7 18 1.5 19Z"/>' \
        '<path fill="url(#ice)" d="M22.5 4Q17 2 13 5v16q4-3 9.5-2Z"/>' \
        '<path fill="none" stroke="#fff" opacity=".7" d="M4 7q2.5-.6 5 1M4 10q2.5-.6 5 1"/>'
_PEN = '<path d="m3 15 11-11 6 6L9 21 2 22Z"/>' \
       '<path d="m14 4 1.8-1.8Q18 0 20 2l2 2q2 2-.2 4.2L20 10Z" fill="url(#coral)"/>' \
       '<path fill="#fff" d="m3 15 6 6-7 1ZM13 5l1.5-1.5 6 6L19 11Z"/>' \
       '<path fill="#182645" d="M2 22l.6-3.5 2.9 3Z"/>' \
       '<path stroke="#fff" stroke-width="1.5" opacity=".7" d="m6 15 8-8"/>'
_BRIEFCASE = """
    <path fill="none" stroke="url(#ice)" stroke-width="2" d="M8 7V4q0-1 1-1h6q1 0 1 1v3"/>
    <rect x="1.6" y="6" width="20.8" height="15" rx="3.6"/>
    <path fill="#143461" opacity=".32" d="M2 10q10 5 20 0v2q-10 5-20 0Z"/>
    <path fill="#fff" opacity=".33" d="M2 10V9q0-3 3-3h14q3 0 3 3v1q-10 5-20 0"/>
    <rect x="10" y="11" width="4" height="5" rx="1.3" fill="url(#ice)"/>
"""
_GAUGE = """
    <path d="M3 19a10.8 10.8 0 1 1 18 0Z"/>
    <path fill="url(#dusk)" d="M5.1 17.3a8.1 8.1 0 1 1 13.8 0Z"/>
    <path stroke="#dcfaff" stroke-width="1.6" d="M5 12h1.2M7.2 7.7l.9.9M12 6v1.2"/>
    <path fill="#fff" d="m10.7 12.3 6.8-5.4-3.9 7.7Z"/>
    <circle cx="12" cy="14" r="2" fill="#fff"/>
"""

# Each entry supplies the primary material and one compact, independent symbol.
ART = {
    "aurora": ("dawn", """
        <path d="M1 18C4 7 5 0 10 4c4 3 5 13 13 2-3 10-8 16-14 9-3-3-5-1-8 3Z"/>
        <path fill="url(#iris)" d="M1 19C7 9 9 17 13 10c3-5 6-5 10-4-8 4-4 17-13 14-4-1-4-4-9-1Z"/>
        <path fill="url(#mint)" d="M1 19C4 6 7 2 10 4 6 5 8 15 1 19Z"/>
        <path fill="none" stroke="#d8ffff" stroke-width="1.15" d="M2 17c5-6 7 1 12-8q3-4 7-3"/>
        <path fill="#fff" d="m16 0 1 2.4L19.5 3 17 4l-1 2-1-2-2.5-1L15 2.4Z"/>
    """),
    "message-square": ("blue", """
        <path d="M2 8q0-5 6-5h8q6 0 6 5v5q0 5-6 5h-6l-6 4 .7-4.7Q2 16 2 13Z"/>
        <path fill="#fff" opacity=".28" d="M3 10V8q0-4 5-4h8q4 0 5 3-10-2-18 3"/>
        <g fill="#132b57"><circle cx="7" cy="11" r="1.35"/><circle cx="12" cy="11" r="1.35"/><circle cx="17" cy="11" r="1.35"/></g>
    """),
    "briefcase-business": ("mint", _BRIEFCASE),
    "office": ("ice", """
        <rect x="1" y="6" width="15" height="16" rx="3" fill="url(#blue)"/>
        <rect x="5" y="2" width="16" height="17" rx="3"/>
        <path stroke="#546b99" stroke-width="1.6" d="M8 6h9M8 9h5"/>
        <rect x="10" y="11" width="13" height="11" rx="2.4" fill="url(#mint)"/>
        <path stroke="#184352" stroke-width="1.6" d="M13 19v-2M16.5 19v-5M20 19v-3.5"/>
    """),
    "code": ("iris", """
        <rect x="1" y="3" width="22" height="18" rx="5"/>
        <path fill="none" stroke="#271f51" stroke-width="2.4" d="m8 9-3 3 3 3m8-6 3 3-3 3"/>
        <path stroke="#fff" stroke-width="2" d="m13.4 7-2.8 10"/>
    """),
    "grid-2x2": ("blue", """
        <rect x="2" y="2" width="9" height="9" rx="2.8"/>
        <rect x="13" y="2" width="9" height="9" rx="2.8" fill="url(#iris)"/>
        <rect x="2" y="13" width="9" height="9" rx="2.8" fill="url(#mint)"/>
        <rect x="13" y="13" width="9" height="9" rx="2.8" fill="url(#ice)"/>
    """),
    "globe": ("blue", """
        <circle cx="12" cy="12" r="10.6"/>
        <path fill="url(#mint)" d="M2.2 9A10 10 0 0 1 13 2l.6 3.8-4.5 1.7.9 3.4-3.8.7-.6 2.5L2 12Zm7 4 3.7-.5 3.5 2.1-4.2 6.8-2.2-3.1Z"/>
        <path fill="none" stroke="#f0ffff" stroke-width="1.35" d="M3 16c7 .2 15-4.3 18-9M5.8 5.6A8 8 0 0 1 10 3.5"/>
    """),
    "square-pen": ("ice", """
        <rect x="2" y="4" width="18" height="18" rx="4"/>
        <path fill="#efffff" d="M5 8h8v2H5Zm0 4h5v2H5Z"/>
        <path fill="#244374" d="M9 13 19 3l4 4-10 10-5 1Z"/>
        <path fill="url(#mint)" d="M10 13 20 3l3 3-10 10-4 1Z"/>
    """),
    "search": ("blue", """
        <path stroke="url(#ice)" stroke-width="4.8" d="m15 15 6 6"/>
        <circle cx="10" cy="10" r="8.8"/>
        <circle cx="10" cy="10" r="6.1" fill="url(#dusk)"/>
        <path fill="none" stroke="#c9ffff" stroke-width="1.8" d="M6.2 10A4 4 0 0 1 10 6"/>
        <path fill="#79edff" opacity=".32" d="M4 11q7 1 10-5Q10 1 5 7Z"/>
    """),
    "folder": ("gold", """
        <path d="M1 6q0-3 3-3h5l3 3h8q3 0 3 3v9q0 3-3 3H4q-3 0-3-3Z"/>
        <rect x="3" y="8" width="18" height="10" rx="2" fill="url(#ice)"/>
        <path d="M1 12q0-2 2-2h18q2 0 2 2l-1.1 6q-.4 3-3.2 3H5.2q-2.6 0-3-3Z"/>
        <path stroke="#fff5c7" stroke-width="1.3" d="M3 10.5h18"/>
    """),
    "pencil": ("gold", _PEN),
    "image": ("blue", """
        <rect x="1.5" y="3" width="21" height="18" rx="4"/>
        <circle cx="8" cy="8.5" r="3" fill="url(#gold)"/>
        <path fill="url(#iris)" d="M3 18l5-5 8 8H6q-3 0-3-3Z"/>
        <path fill="url(#mint)" d="m7 21 10-11 5.5 6v1q0 4-4 4Z"/>
    """),
    "file": ("ice", """
        <path d="M4 4q0-3 3-3h7l6 6v13q0 3-3 3H7q-3 0-3-3Z"/>
        <path fill="url(#blue)" d="M14 1v6h6Z"/>
        <path stroke="#415784" stroke-width="1.6" d="M8 11h8M8 14.5h8M8 18h4"/>
    """),
    "sandbox": ("mint", _SHIELD + '<path fill="none" stroke="#083d47" stroke-width="2.6" d="m7.7 11.7 3 3 5.8-6"/>'),
    "manual": ("gold", _SHIELD + '<path stroke="#633417" stroke-width="2.4" d="M12 7v5l3 1.6"/>'),
    "full": ("coral", _SHIELD + """
        <path fill="none" stroke="#602135" stroke-width="2" d="M9 11V8a3 3 0 0 1 6 0"/>
        <rect x="7.5" y="10" width="9" height="6" rx="1.5" fill="#602135"/>
    """),
    "network": ("iris", """
        <path stroke="url(#ice)" stroke-width="2.2" fill="none" d="m12 6-6 11h12Z"/>
        <circle cx="6" cy="17" r="4.5" fill="url(#blue)"/>
        <circle cx="18" cy="17" r="4.5" fill="url(#mint)"/>
        <circle cx="12" cy="6" r="5"/>
        <circle cx="11" cy="5" r="1.6" fill="#fff" opacity=".7"/>
    """),
    "sliders-horizontal": ("ice", """
        <path stroke="url(#ice)" stroke-width="2.5" d="M3 6h18M3 12h18M3 18h18"/>
        <circle cx="8" cy="6" r="3.3" fill="url(#blue)"/>
        <circle cx="16" cy="12" r="3.3" fill="url(#iris)"/>
        <circle cx="9" cy="18" r="3.3" fill="url(#mint)"/>
    """),
    "settings-2": ("ice", """
        <path d="m9 2 6 0 .8 2.7 2.3 1.4 2.7-.5 2.3 4.4-2.2 2 .1 1.8 1.5 2.2-2.8 4-2.6-.7-1.9 1-.7 2.2h-5l-.7-2.2-2-1-2.5.7-2.8-4L3 13.8V12L1 10l2.3-4.4 2.7.5 2.3-1.4Z"/>
        <circle cx="12" cy="12" r="6" fill="url(#dusk)"/>
        <circle cx="12" cy="12" r="3.5" fill="url(#blue)"/>
    """),
    "box": ("dawn", """
        <path d="M12 1 22 6.5 12 12 2 6.5Z"/>
        <path d="M2 7.6 11.5 13v10L2 17.7Z" fill="url(#blue)"/>
        <path d="m22 7.6-9.5 5.4v10l9.5-5.3Z" fill="url(#iris)"/>
    """),
    "bot": ("ice", """
        <path d="M12 3v5" stroke="#ccddf9" stroke-width="2"/>
        <circle cx="12" cy="3" r="2.3" fill="url(#mint)"/>
        <rect x=".5" y="10" width="23" height="7" rx="2" fill="url(#blue)"/>
        <rect x="2.5" y="6" width="19" height="15" rx="5"/>
        <rect x="5" y="9.2" width="14" height="8" rx="3.8" fill="#192e51"/>
        <path stroke="#73f5e0" stroke-width="2.3" d="M9 12v2.4M15 12v2.4"/>
    """),
    "list-checks": ("mint", """
        <rect x="3" y="3" width="18" height="20" rx="4"/>
        <rect x="8" y="1" width="8" height="5" rx="2" fill="url(#ice)"/>
        <path fill="none" stroke="#124155" stroke-width="1.9" d="m6.2 11 1.5 1.5 2.5-3M13 11h4.5m-11.3 6 1.5 1.5 2.5-3M13 17h4.5"/>
    """),
    "gauge": ("dawn", _GAUGE),
    "contemplate": ("gold", _GAUGE),
    "paperclip": ("ice", """
        <path fill="none" stroke="url(#ice)" stroke-width="2.9" d="M17.7 14.8 12 20.4A6 6 0 0 1 3.5 12L13 2.9a4.7 4.7 0 0 1 6.6 6.7l-8.3 8a2.7 2.7 0 1 1-3.8-3.8l7.9-7.6"/>
        <path fill="none" stroke="#9be8ff" stroke-width="1.4" d="m5 12 8-8"/>
    """),
    "wrench": ("ice", """
        <path d="M21.7 6.5a6.8 6.8 0 0 1-8.3 8.3L6.7 22a3.4 3.4 0 0 1-4.7-4.8l7.1-6.7a6.8 6.8 0 0 1 8.4-8.4L13 6.5l1.5 3.2 3.1 1.2Z"/>
        <path fill="url(#iris)" d="m9 11 4 4-6.3 7A3.4 3.4 0 0 1 2 17.2Z"/>
        <circle cx="4.8" cy="19" r="1.2" fill="#302357"/>
    """),
    "blocks": ("iris", """
        <path d="M2 6h6a3.7 3.7 0 1 1 7 0h5v5.5a3.6 3.6 0 1 0 0 7V22H3v-6a3.3 3.3 0 1 0 0-6Z"/>
        <path fill="#fff" opacity=".26" d="M2 6h17L6 12q0-2-4-2Z"/>
    """),
    "cpu": ("blue", """
        <path stroke="url(#ice)" stroke-width="2" d="M7 2v20M12 2v20M17 2v20M2 7h20M2 12h20M2 17h20"/>
        <rect x="4" y="4" width="16" height="16" rx="3"/>
        <rect x="7" y="7" width="10" height="10" rx="2" fill="url(#dusk)"/>
        <path fill="#89ffef" d="m12 8 1.2 2.8L16 12l-2.8 1.2L12 16l-1.2-2.8L8 12l2.8-1.2Z"/>
    """),
    "flask-conical": ("ice", """
        <path d="M8 2h8v2h-1v5l6.2 9.4Q23 22 19 22H5q-4 0-2.2-3.6L9 9V4H8Z"/>
        <path fill="url(#dusk)" d="M11 4h2v6l6.4 10H4.6L11 10Z"/>
        <path fill="url(#mint)" d="M8.4 14q3-1.7 7.4.2l3.6 5.8H4.6Z"/>
        <circle cx="10" cy="17.4" r="1" fill="#ebffff"/>
        <circle cx="12.6" cy="12" r=".7" fill="#baf6ff"/>
        <path stroke="url(#iris)" stroke-width="2.5" d="M8 2.5h8"/>
    """),
    "book-open": ("iris", _BOOK),
    "book-open-check": ("mint", _BOOK + '<path stroke="#264b71" stroke-width="1.8" fill="none" d="m15 11 1.7 2 3.3-4"/>'),
    "calendar-clock": ("coral", """
        <rect x="1" y="4" width="19" height="17" rx="4" fill="url(#ice)"/>
        <path d="M1 10V7q0-3 4-3h11q4 0 4 3v3Z"/>
        <path stroke="#ffe8da" stroke-width="2" d="M6 2v4M15 2v4"/>
        <circle cx="16.5" cy="16.5" r="6.4" fill="url(#dusk)"/>
        <path fill="none" stroke="white" stroke-width="2" d="M16 13v4l3 1"/>
    """),
    "eye": ("ice", """
        <path d="M1 12Q12-5 23 12 12 29 1 12Z"/>
        <circle cx="12" cy="12" r="6.9" fill="url(#iris)"/>
        <circle cx="12" cy="12" r="3.8" fill="#20204c"/><circle cx="10" cy="10" r="1.8" fill="#fff"/>
    """),
    "library-big": ("blue", """
        <rect x="1.5" y="3" width="5.5" height="18" rx="1.5"/>
        <rect x="8.5" y="2" width="5.5" height="19" rx="1.5" fill="url(#mint)"/>
        <path fill="url(#gold)" d="m14.3 5 5-1L23 20l-5 1Z"/>
        <path stroke="white" stroke-width="1.3" d="M3 16h2.5M10 7h2.4M18.4 16l2.2-.5"/>
    """),
    "plug": ("mint", """
        <path fill="none" stroke="url(#ice)" stroke-width="2.8" d="M8 3v6M16 3v6M12 16v6"/>
        <path d="M4 8h16v3a8 8 0 0 1-16 0Z"/>
        <path stroke="#c4fff7" stroke-width="2.7" d="M3.5 8h17"/>
        <path fill="#234966" d="m13 9.5-4 4h3l-1 4 4-5h-3Z"/>
    """),
    "mouse-pointer-2": ("blue", """
        <path d="M2 2 22 10 14 13.5 10 22Z"/>
        <path fill="url(#ice)" d="M2 2 22 10 14 13.5Z"/>
        <path stroke="#b3dbff" stroke-width="3" d="m14 14 6 6"/>
    """),
    "file-code": ("ice", """
        <path d="M4 4q0-3 3-3h7l6 6v13q0 3-3 3H7q-3 0-3-3Z"/>
        <path fill="url(#blue)" d="M14 1v6h6Z"/>
        <path fill="none" stroke="#303d76" stroke-width="2" d="m10 11-3 3 3 3m4-6 3 3-3 3"/>
    """),
    "sparkles": ("dawn", """
        <path d="M10 2C11 9 13 11 20 12 13 13 11 15 10 22 9 15 7 13 0 12 7 11 9 9 10 2Z"/>
        <path fill="url(#gold)" d="m19 1 1.3 3.5L24 6l-3.7 1.3L19 11l-1.3-3.7L14 6l3.7-1.5ZM19 15l1 3 3 1-3 1-1 3-1-3-3-1 3-1Z"/>
    """),
}

_ALIASES = {"folder-open": "folder", "code-xml": "code", "cable": "plug"}


@lru_cache(maxsize=128)
def illustration(name, emphasized=False):
    """Return SVG bytes for a known illustration, or defer to the standard glyph."""
    art = ART.get(_ALIASES.get(name, name))
    if art is None:
        return None
    primary, paths = art
    paints = (p for p in _COLORS if p == primary or f"url(#{p})" in paths)
    gradients = "".join(_gradient(p) for p in paints)
    # Keep the outer shape bright against both the normal and selected glass.
    opacity = "1" if emphasized else ".93"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">'
        f'<defs>{gradients}</defs><g fill="url(#{primary})" stroke-linecap="round" '
        f'stroke-linejoin="round" opacity="{opacity}">{paths}</g></svg>'
    ).encode("ascii")
