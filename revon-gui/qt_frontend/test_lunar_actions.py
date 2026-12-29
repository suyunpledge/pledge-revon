"""Exercise the actual desktop window and the Lunar New Year action timeline."""
from PySide6.QtCore import QObject, QPoint, Qt
from PySide6.QtTest import QTest

from . import test_aurora_pet
from .pets import LUNAR_ACTIONS, PetController
from .test_workbench import until
import unittest


class SeasonalActions(unittest.TestCase):
    tearDown = test_aurora_pet.AuroraTests.tearDown
    click = test_aurora_pet.AuroraTests.click

    def setUp(self):
        test_aurora_pet.AuroraTests.setUp(self)
        self.pc.setOutfit("lunar")
        self.pet.setPosition(320, 170)
        self.player = self.fox.findChild(QObject, "lunarPlayer")
        self.clock = self.fox.findChild(QObject, "lunarClock")
        self.mini = self.fox.findChild(QObject, "auroraMini")
        self.assertEqual(set(self.pc.current["lunarActions"]), set(LUNAR_ACTIONS))
        # Inspecting an atlas must never replace the desktop hit area.
        self.assertEqual((self.pet.width(), self.pet.height()), (254, 284))

    def playing(self, key):
        return self.player.property("actionKey") == key and self.player.property("showing")

    def test_single_shots_show_every_cell_and_yield_to_the_next_tap(self):
        for key in ("bow", "gift", "startle", "drop"):
            self.pc.play(key)
            seen = []
            def done():
                if self.playing(key):
                    cell = self.player.property("cell")
                    if not seen or seen[-1] != cell:
                        seen.append(cell)
                return not self.player.property("playing")
            until(done, timeout=5)
            self.assertEqual(seen, list(range(9 if key=="drop" else 8)), key)
            self.assertFalse(self.clock.property("running"))
        self.assertFalse(self.client.requests)

    def test_tail_gift_instead_of_opening_the_chat(self):
        self.pc.play("pat")
        self.click(1, .205, .674)
        until(lambda: self.playing("gift"))
        self.click(1, .5, .18)
        self.assertFalse(self.player.property("playing"))
        self.assertEqual(self.fox.property("action"), "pat")
        QTest.qWait(350)
        self.assertFalse(self.pet.property("chatOpen"))

    def test_pop_does_not_steal_a_tail_tap_at_the_cheek(self):
        self.pc.play("q:wink")
        until(lambda: self.mini.property("phase") == "reaction")
        self.mini.findChild(QObject, "miniClock").setProperty("running", False)
        for ms in range(145, 350, 2):
            self.mini.setProperty("timeAlive", float(ms))
            def region(x, y):
                return self.fox.contactRegion(self.body.width()*x, self.body.height()*y)
            self.assertEqual(region(.31, .74), "tail", ms)
            self.assertEqual(region(.5, .51), "pat", ms)
            self.assertEqual(region(.5, .79), "turn", ms)

    def test_lantern_interruptions_and_outfit_switch(self):
        self.pc.play("lantern")
        until(lambda: self.player.property("loops") >= 2, timeout=4)
        self.assertTrue(self.player.property("lantern"))
        self.click(1, .5, .56)
        location = self.pet.position()
        QTest.qWait(380)
        self.assertEqual(self.pet.position(), location)
        self.assertFalse(self.clock.property("running"))
        self.assertFalse(self.pet.property("chatOpen"))
        self.pc.play("lantern")
        until(lambda: self.playing("lantern"))
        self.pc.setOutfit("christmas")
        until(lambda: not self.player.property("playing"))
        self.assertFalse(self.player.property("showing"))
        self.assertFalse(self.pc.current["lunarActions"])
        self.assertTrue(self.mini.property("winter"))

    def test_gold_sleep_holds_last_frame_without_a_driver(self):
        self.pc.play("sleep")
        until(lambda: self.playing("gold"))
        until(lambda: self.player.property("sleeping"), timeout=6)
        self.assertEqual(self.player.property("cell"), 7)
        self.assertFalse(self.clock.property("running"))
        self.click(1, .5, .76)
        until(lambda: not self.player.property("showing"))
        self.assertEqual(self.pet.property("ambient"), "idle")
        self.assertFalse(self.pet.property("chatOpen"))

    def test_explicit_sleep_during_old_mood_yields_to_a_new_task(self):
        self.pc.observe(busy=False, error="offline check", approvals=0)
        until(lambda: self.playing("startle"))
        self.pc.observe(busy=False, error="", approvals=0)
        self.pc.play("sleep")
        until(lambda: self.player.property("sleeping"), timeout=6)
        self.pc._clock = lambda: 10**12
        self.pc.observe(busy=True, error="", approvals=0)
        until(lambda: not self.player.property("sleeping"))
        self.assertFalse(self.player.property("showing"))

    def test_reduced_motion_and_hidden_window(self):
        self.pet.setProperty("reduced", True)
        origin = self.pet.position()
        self.pc.play("lantern")
        until(lambda: self.playing("lantern"))
        QTest.qWait(130)
        self.assertEqual(origin, self.pet.position())
        self.assertFalse(self.clock.property("running"))
        self.pet.setProperty("reduced", False)
        self.pc.play("lantern")
        until(lambda: self.clock.property("running"))
        self.pet.hide()
        until(lambda: not self.clock.property("running"))
        self.assertFalse(self.player.property("playing"))

    def test_interrupted_drop_still_remembers_the_release(self):
        pos = QPoint(self.pet.width()//2, self.pet.height()//2)
        QTest.mousePress(self.pet,Qt.LeftButton,Qt.NoModifier,pos)
        until(lambda: self.mini.property("tossing"))
        QTest.mouseRelease(self.pet,Qt.LeftButton,Qt.NoModifier,pos)
        self.assertEqual(self.mini.property("phase"), "fall")
        where = self.pet.position()
        self.pc.setOutfit("classic")
        until(lambda: not self.mini.property("active"))
        saved = PetController(self.home)
        self.assertEqual(QPoint(saved.posX, saved.posY), where)
        self.assertEqual(saved.current["outfit"], "classic")
        self.assertFalse(self.client.requests)

    def test_optional_boards_can_be_independently_absent(self):
        records = self.pc._packs["aurora"]["lunar_actions"]
        records.pop("gold")
        self.pc.changed.emit()
        self.pc.play("sleep")
        until(lambda: self.pet.property("ambient") == "sleep")
        self.assertFalse(self.player.property("showing"))
        self.pc.play("gift")
        until(lambda: self.playing("gift"))
        self.pc.setOutfit("classic")
        self.assertFalse(self.player.property("showing"))
