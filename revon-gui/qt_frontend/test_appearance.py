"""Native SVG checks for the Qt desktop interface."""
import base64
from pathlib import Path
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from ._test_app import APP  # noqa: F401 - Qt application for native rendering
from .appearance import glyph_source


class AppearanceTests(unittest.TestCase):
    @staticmethod
    def render(name, size, selected, illustrated=False):
        uri = glyph_source(name, "#a6b5ca", size, selected, illustrated)
        renderer = QSvgRenderer(base64.b64decode(uri.split(",", 1)[1]))
        image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        with QPainter(image) as painter:
            renderer.render(painter)
        return image

    def test_bundled_glyphs_paint_in_all_three_size_bands(self):
        icons = list((Path(__file__).resolve().parents[1] / "assets/ui/lucide").glob("*.svg"))
        self.assertTrue(icons)
        for path in icons:
            for size in (12, 18, 24):
                with self.subTest(icon=path.name, size=size):
                    normal = self.render(path.stem, size, False)
                    selected = self.render(path.stem, size, True)
                    self.assertNotEqual(normal, selected)
                    for icon in (normal, selected):
                        # Detect transparent strokes, e.g. gradients with a zero-width bounding box.
                        ink = sum(icon.pixelColor(x, y).alphaF() for x in range(size) for y in range(size))
                        self.assertGreater(ink, size * 0.32)

    def test_work_icons_have_colored_faces_and_preserve_the_standard_fallback(self):
        from .work_icons import ART
        for name in ART:
            for size in (15, 20, 30):
                with self.subTest(icon=name, size=size):
                    image = self.render(name, size, False, illustrated=True)
                    pixels = [image.pixelColor(x, y) for y in range(size) for x in range(size)]
                    visible = [p for p in pixels if p.alpha() > 100]
                    self.assertGreater(len(visible), size * size * .12)
                    self.assertGreater(sum(p.saturation() > 42 for p in visible), size)
                    self.assertGreater(len({p.rgb() for p in visible}), 5)
        self.assertEqual(glyph_source("chevron-up", "#ffffff", illustrated=True),
                         glyph_source("chevron-up", "#ffffff"))
        self.assertFalse(glyph_source("../network", "#ffffff", illustrated=True))
        self.assertNotEqual(glyph_source("search", "#ffffff", illustrated=True),
                            glyph_source("search", "#ffffff"))

    def test_tints_remain_local_and_validate_inputs(self):
        self.assertFalse(glyph_source("../settings", "#ffffff"))
        self.assertFalse(glyph_source("search", "#1234567"))
        self.assertEqual(glyph_source("missing", "#ffffff"), glyph_source("info", "#ffffff"))
        self.assertNotEqual(glyph_source("search", "#ffffff"), glyph_source("search", "#99ffffff"))
        self.assertNotIn(b"currentColor", base64.b64decode(glyph_source("search", "#a6b5ca").split(",")[1]))
