"""Deterministic gesture boundaries for the Lunar New Year costume."""
import unittest

from PySide6.QtCore import QObject, QPoint, Qt, QUrl
from PySide6.QtTest import QTest

from . import test_aurora_pet
from .pets import LUNAR_SHEETS
from PySide6.QtGui import QImageReader
from .test_workbench import until


class LunarFlowTests(unittest.TestCase):
    tearDown = test_aurora_pet.AuroraTests.tearDown

    def setUp(self):
        test_aurora_pet.AuroraTests.setUp(self)
        self.pc.setOutfit("lunar")
        self.pet.setPosition(385, 180)
        self.small = self.fox.findChild(QObject, "auroraMini")
        self.player = self.fox.findChild(QObject, "lunarPlayer")

    def walk(self):
        self.pc.play("lantern")
        until(lambda: self.player.property("showing"))
        self.player.findChild(QObject, "lunarClock").setProperty("running", False)
        self.player.setProperty("elapsed", 0.0)
        return self.player.findChild(QObject, "lunarWalker")

    def test_lamp_passes_between_the_palms_and_returns_home(self):
        origin = self.pet.position()
        walker = self.walk()
        grip = walker.findChild(QObject, "lanternGrip")
        pin = grip.property("pinX")
        turned = False
        poses = [set() for _ in range(4)]
        for _ in range(430):
            loop = self.player.property("loops")
            if loop == 4:
                break
            poses[loop].add(self.player.property("cell"))
            self.player.advance(8)
            next_pin = grip.property("pinX")
            self.assertLess(abs(pin - next_pin), 12)
            if self.player.property("loops") == 2 and self.player.property("elapsed") < 25:
                self.assertTrue(walker.property("facing"))
                self.assertLess(abs(next_pin), 4)
                turned = True
            pin = next_pin
        self.assertTrue(turned)
        self.assertEqual(poses, [set(range(8))] * 4)
        self.assertLessEqual(abs(self.pet.x() - origin.x()), 1)
        self.pc.play("lantern")
        self.assertFalse(self.player.property("playing"))

    def test_narrow_route_keeps_both_directions_in_bounds(self):
        walker = self.walk()
        self.player.setProperty("distance", 41.0)
        start = self.player.property("startX")
        direction = self.player.property("direction")
        points = []
        for _ in range(336):
            self.player.advance(10)
            points.append((self.pet.x()-start)*direction)
        self.assertGreaterEqual(min(points), 0)
        self.assertEqual(max(points), 41)
        self.assertEqual(points[-1], 0)
        self.assertIsNotNone(walker)

    def test_forward_pose_is_optional(self):
        self.pc._packs["aurora"]["lunar_sheets"].pop("blink")
        self.pc._packs["aurora"]["lunar_actions"].pop("drop")
        self.pc.changed.emit()
        walker = self.walk()
        # Stay below the frame-boundary guard. Larger steps intentionally
        # discard part of a delayed tick rather than skipping a drawing.
        for _ in range(168):
            self.player.advance(10)
        self.assertTrue(walker.property("facing"))
        self.assertEqual(walker.property("front"), "pickup")
        self.assertEqual(self.player.property("loops"), 2)
        self.pc.play("q:lift")
        until(lambda: self.small.property("phase") == "pickup")
        self.assertFalse(self.small.property("withPackets"))
        self.assertIsNone(self.small.findChild(QObject, "lunarEnvelopes"))

    def hold(self):
        self.at = QPoint(self.pet.width()//2, self.pet.height()//2)
        QTest.mousePress(self.pet, Qt.LeftButton, Qt.NoModifier, self.at)
        until(lambda: self.small.property("tossing"), timeout=3)
        self.small.findChild(QObject, "miniClock").setProperty("running", False)

    def advance_to(self, ms):
        while self.small.property("phase") == "pickup" and self.small.property("ms") < ms:
            self.small.tick(.008)
        self.assertEqual(self.small.property("phase"), "pickup")

    def release(self):
        current = self.small.property("lift")
        QTest.mouseRelease(self.pet, Qt.LeftButton, Qt.NoModifier, self.at)
        self.assertEqual(self.small.property("phase"), "fall")
        self.assertAlmostEqual(self.small.property("lift"), current, delta=.02)
        self.assertAlmostEqual(self.small.property("peak"), current, delta=.02)
        self.assertFalse(self.small.property("tossing"))
        self.small.findChild(QObject, "miniClock").setProperty("running", False)
        until(lambda: self.small.findChild(QObject,"lunarMiniSkin").property("current"))
        seen = set()
        for _ in range(130):
            if self.small.property("phase") != "fall":
                break
            seen.add(self.small.property("frame"))
            self.small.tick(.045)
            self.assertGreaterEqual(self.small.property("lift"), 0)
        self.assertEqual(self.small.property("phase"), "land")
        self.assertEqual(self.small.property("lift"), 0)
        self.assertEqual(seen, set(range(9)))
        return self.small.property("impact")

    def test_low_release_has_no_invented_height_or_late_envelope(self):
        self.hold()
        self.assertLess(self.small.property("ms"), 400)
        self.assertLess(self.release(), .25)
        self.assertIsNone(self.small.findChild(QObject, "lunarEnvelopes"))

    def test_releasing_after_one_envelope_cannot_spawn_the_second(self):
        self.hold()
        self.advance_to(515)
        self.assertIsNotNone(self.small.findChild(QObject, "lunarEnvelopes"))
        self.release()
        self.assertLess(self.small.property("detachLimit"), 719)
        self.assertGreater(self.small.property("detachLimit"), 470)

    def test_grip_uses_every_new_pickup_kick_and_release_pose(self):
        self.hold()
        skin = self.small.findChild(QObject, "lunarMiniSkin")
        observed = {}
        def sample():
            raw = skin.property("drawing")
            tile = raw.toVariant() if hasattr(raw, "toVariant") else raw
            observed.setdefault(tile["sheet"], set()).add(tile["cell"])
        # Decode the next page without advancing the simulation clock.
        for _ in range(305):
            until(lambda: skin.property("current"))
            sample()
            self.small.tick(.008)
        self.assertEqual(observed["pickup"], set(range(9)))
        self.assertEqual(observed["kick"], set(range(9)))
        self.assertGreater(self.release(), .9)
        self.assertEqual(self.small.property("phase"), "land")

    def test_97_cells_are_supplied_by_the_eleven_new_pngs(self):
        sheets = self.pc.current["lunarSheets"]
        self.assertEqual(set(sheets), set(LUNAR_SHEETS))
        self.assertEqual(len(set(sheets.values())), 11)
        count = 0
        for name, url in sheets.items():
            self.assertTrue(url.endswith("/lunar_q_"+name+".png"))
            dimensions = QImageReader(QUrl(url).toLocalFile()).size().toTuple()
            stride = name in ("left", "right")
            self.assertEqual(dimensions, (1774, 887) if stride else (1254, 1254))
            count += 8 if stride else 9
        self.assertEqual(count, 97)
        self.assertEqual(self.pc.current["lunarActions"]["drop"], sheets["pickup"])
        self.assertEqual(self.pc.current["lunarActions"]["lantern"], sheets["left"])
        self.pc.setOutfit("christmas")
        self.assertFalse(self.pc.current["lunarSheets"])
        self.assertFalse(self.pc.current["lunarActions"])

    def test_extra_reactions_use_their_own_nine_frame_sequences(self):
        for key, sheet in (("blink", "blink"), ("pat", "pat"), ("cheek", "cheek"),
                           ("sway", "sway"), ("joy", "jump"), ("kick", "kick"),
                           ("land", "land")):
            self.pc.play("q:"+key)
            until(lambda: self.small.property("phase") == "reaction")
            self.small.findChild(QObject, "miniClock").setProperty("running", False)
            skin = self.small.findChild(QObject, "lunarMiniSkin")
            frames = []
            for _ in range(260):
                if self.small.property("phase") != "reaction":
                    break
                raw = skin.property("drawing")
                tile = raw.toVariant() if hasattr(raw, "toVariant") else raw
                self.assertEqual(tile["sheet"], sheet)
                if not frames or frames[-1] != tile["cell"]:
                    frames.append(tile["cell"])
                self.small.tick(.008)
            self.assertEqual(frames, list(range(9)), key)
            self.small.cancel()

    def test_both_walking_directions_have_their_own_art(self):
        for key, side in (("left", -1), ("right", 1)):
            origin = self.pet.x()
            self.pc.play("q:"+key)
            until(lambda: self.small.property("phase") == "walk")
            self.small.findChild(QObject, "miniClock").setProperty("running", False)
            skin = self.small.findChild(QObject, "lunarMiniSkin")
            frames = set()
            for _ in range(170):
                if self.small.property("phase") != "walk":
                    break
                raw = skin.property("drawing")
                tile = raw.toVariant() if hasattr(raw, "toVariant") else raw
                self.assertEqual(tile["sheet"], key)
                frames.add(tile["cell"])
                self.small.tick(.012)
            self.assertEqual(frames, set(range(8)))
            self.assertGreater((self.pet.x()-origin)*side, 0)
            self.small.cancel()

    def test_reduced_motion_never_starts_the_walk_or_a_throw(self):
        self.pet.setProperty("reduced", True)
        self.pc.play("lantern")
        until(lambda: self.player.property("showing"))
        self.assertFalse(self.player.property("preparing"))
        self.assertEqual(self.player.property("compression"), 0)
        self.pc.play("q:lift")
        self.assertEqual(self.small.property("phase"), "still")
        self.assertFalse(self.small.property("withPackets"))
        self.assertFalse(self.small.findChild(QObject, "miniClock").property("running"))
        self.assertFalse(self.client.requests)
