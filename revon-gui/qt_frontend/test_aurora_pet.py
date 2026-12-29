"""Offline interaction tests for the bundled Aurora companion."""
import json
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QWheelEvent, QWindow
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest

from ._test_app import APP
from .pets import PetController, scan_packs
from .pet_chat import PetChat
from .test_pet_chat import make_controller, ScriptedClient
from .test_workbench import until


class AuroraTests(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.pc=PetController(self.home)
        self.pc.select("aurora")
        self.pc.setEnabled(True)
        self.pc.setRoaming(False)
        self.assertEqual(self.pc.currentId,"aurora")
        self.client=ScriptedClient()
        self.controller=make_controller(self.home,self.client,demo=True)
        self.chat=PetChat(self.controller,self.pc)
        self.engine=QQmlEngine()
        self.warnings=[]
        self.engine.warnings.connect(lambda errors:self.warnings.extend(map(str,errors)))
        self.host=QWindow()
        path=Path(__file__).parent/'qml/PetWindow.qml'
        self.component=QQmlComponent(self.engine,QUrl.fromLocalFile(str(path)))
        self.pet=self.component.createWithInitialProperties(dict(pets=self.pc,host=self.host,petChat=self.chat,reduced=False))
        self.assertIsNotNone(self.pet,self.component.errorString())
        self.pet.show()
        until(self.pet.isExposed)
        self.fox=self.pet.findChild(QObject,'auroraCompanion')
        self.assertIsNotNone(self.fox)
        self.body=self.pet.findChild(QObject,'petBody')

    def tearDown(self):
        self.chat.shutdown()
        self.controller.shutdown()
        self.pet.hide()
        self.pet.deleteLater()
        self.engine.deleteLater()
        APP.processEvents()
        self.assertEqual([],self.warnings)

    def click(self, count, x=.5,y=.18):
        at=QPoint(int(self.body.x()+x*self.body.width()),int(self.body.y()+y*self.body.height()))
        for _ in range(count):
            QTest.mouseClick(self.pet,Qt.LeftButton,Qt.NoModifier,at)

    def test_single_head_touch_responds_on_release_without_chat(self):
        for chibi in (True,False):
            self.pc.setChibi(chibi)
            self.click(1,.50,.18)
            self.assertEqual("pat",self.fox.property("action"))
            self.assertFalse(self.mini().property("active"))
            QTest.qWait(360)
            self.assertFalse(self.pet.property("chatOpen"))
            self.assertEqual("pat",self.fox.property("action"))
            self.assertIsNotNone(self.fox.findChild(QObject,"auroraHearts"))
        self.assertFalse(self.client.requests)

    def test_pat_does_not_close_chat_or_lose_draft(self):
        # A quick change of target must not be counted as a double tap.
        self.click(1,.5,.20)
        self.click(1,.5,.46)
        until(lambda:self.pet.property("chatOpen"))
        field=self.pet.findChild(QObject,"petChatInput")
        field.setProperty("text","还没发送")
        self.click(1,.54,.12)
        self.assertEqual("pat",self.fox.property("action"))
        QTest.qWait(350)
        self.assertTrue(self.pet.property("chatOpen"))
        self.assertEqual("还没发送",field.property("text"))
        self.assertFalse(self.client.requests)

    def test_click_tracks_head_in_full_size_and_compact_poses(self):
        self.pc.play("sit")
        until(lambda:self.fox.property("sitting") and self.fox.property("frameIndex")==5)
        self.click(1,.50,.30)
        self.assertEqual("pat",self.fox.property("action"))
        QTest.qWait(330)
        self.pc.play("q:hug")
        q=self.mini()
        until(lambda:q.property("phase")=="reaction" and q.property("ms")>330)
        self.click(1,.50,.46)
        self.assertEqual("pat",q.property("key"))
        self.assertEqual("reaction",q.property("phase"))
        QTest.qWait(330)
        self.assertFalse(self.pet.property("chatOpen"))

    def test_single_head_tap_stays_local_when_reduced_or_in_trial(self):
        self.pet.setProperty("previewOnly",True)
        self.pet.setProperty("reduced",True)
        toggles=[]
        self.pet.previewRequested.connect(lambda:toggles.append(True))
        self.click(1)
        self.assertEqual("pat",self.fox.property("action"))
        self.assertEqual(2,self.fox.property("frameIndex"))
        self.assertFalse(self.fox.findChild(QObject,"auroraMotionClock").property("running"))
        self.assertIsNone(self.fox.findChild(QObject,"auroraHearts"))
        QTest.qWait(370)
        self.assertFalse(toggles)
        self.click(1,.5,.48)
        until(lambda:bool(toggles))
        self.assertEqual([True],toggles)
        self.assertFalse(self.client.requests)

    def test_brush_is_independent_and_stops_with_the_action(self):
        self.pc.play("tail")
        brush=self.fox.findChild(QObject,"auroraWag")
        until(lambda:brush.property("ready"))
        self.assertTrue(brush.isVisible())
        start=self.pet.position()
        sweep=[]
        while self.fox.property("action")=="tail":
            self.assertEqual(("idle",0),(self.fox.property("sheet"),self.fox.property("frameIndex")))
            self.assertTrue(self.fox.property("bones").isNull())
            self.assertTrue(self.fox.property("inertia").isNull())
            self.assertEqual(start,self.pet.position())
            sweep.append(brush.property("phase"))
            QTest.qWait(60)
            if len(sweep)>55:self.fail("swing did not settle")
        self.assertGreater(len(sweep),6)
        self.assertFalse(brush.isVisible())
        self.pc.play("tail")
        self.click(1)
        self.assertEqual("pat",self.fox.property("action"))
        self.assertFalse(brush.isVisible())

    def test_same_place_double_tap_still_reaches_the_full_size_torso(self):
        self.click(2,.50,.46)
        self.assertEqual("wink",self.mini().property("key"))
        self.assertFalse(self.pet.property("chatOpen"))

    def test_full_turn_and_interrupted_turn(self):
        self.pc.play("turn")
        self.assertEqual(self.fox.property('sheet'),'views')
        self.pc.play("pat")
        until(lambda:self.fox.property('frameIndex')==2)
        self.assertEqual(self.fox.property('sheet'),'idle')
        until(lambda:not self.fox.property('active'))
        self.assertFalse(self.pet.property('chatOpen'))

    def test_wheel_displays_all_eight_drawings(self):
        p=QPointF(self.pet.width()/2,self.pet.height()*.4)
        seen=[]
        for _ in range(8):
            APP.sendEvent(self.pet,QWheelEvent(p,QPointF(self.pet.mapToGlobal(p.toPoint())),
                          QPoint(),QPoint(0,120),Qt.NoButton,Qt.NoModifier,Qt.ScrollUpdate,False))
            self.assertEqual('views',self.fox.property('sheet'))
            seen.append(self.fox.property('frameIndex'))
        self.assertEqual(set(seen),set(range(8)))

    def test_sleep_click_wakes_without_opening_a_chat(self):
        self.pc.play("sleep")
        until(lambda:self.pet.property('ambient')=='sleep')
        self.assertTrue(self.fox.property('snoozing'))
        self.click(1,.5,.80)
        until(lambda:self.fox.property('action')=='wake')
        self.assertFalse(self.pet.property('chatOpen'))
        self.assertFalse(self.client.requests)

    def test_double_click_regions_are_distinct(self):
        self.pc.setChibi(False)  # The original, full-size gestures remain selectable.
        for x,y,action in ((.5,.19,"pat"),(.5,.46,"turn"),(.25,.64,"tail")):
            self.click(2,x,y)
            until(lambda:self.fox.property('action')==action,timeout=3)
            self.assertFalse(self.pet.property('chatOpen'))

    def test_auto_wander_never_enables_itself_and_reduced_stops_travel(self):
        self.assertFalse(PetController(self.home).roaming)
        self.assertFalse(self.fox.findChild(QObject,'auroraRoam').property('running'))
        self.pc.play("run")
        until(lambda:self.fox.property('action')=='run')
        self.pet.setProperty('reduced',True)
        x=self.pet.x()
        QTest.qWait(170)
        self.assertEqual(self.pet.x(),x)
        self.assertFalse(self.fox.property('active'))
        self.pc.play("walk")
        QTest.qWait(120)
        self.assertEqual(self.pet.x(),x)

    def test_task_state_takes_precedence_and_hide_pauses(self):
        self.pc.play('walk')
        until(lambda:self.fox.property('action')=='walk')
        self.pc.observe(busy=True,error='',approvals=0)
        self.assertEqual('think',self.pet.property('animState'))
        self.assertEqual('poses',self.fox.property('sheet'))
        self.pc.observe(busy=False,error='',approvals=0)
        self.assertEqual('jump',self.fox.property('action'))
        self.pc.observe(busy=False,error='',approvals=1)
        self.assertEqual('worried',self.pet.property('animState'))
        self.pet.hide()
        until(lambda:not self.pet.property('live'))
        self.assertFalse(self.fox.property('active'))
        self.assertFalse([o for o in self.fox.findChildren(QObject)
                          if o.metaObject().className()=='QQmlTimer' and o.property('running')])

    def test_enter_uses_the_same_single_request_as_the_send_button(self):
        self.controller.demo=False
        self.controller._client=self.client
        self.controller._connected=True
        self.click(1,.5,.46)
        until(lambda:self.pet.property('chatOpen'))
        box=self.pet.findChild(QObject,'petChatInput')
        box.forceActiveFocus()
        box.setProperty('text','你好')
        box.accepted.emit()
        until(lambda:bool(self.chat.reply) and not self.chat.busy)
        self.assertEqual(1,len(self.client.requests))
        self.assertFalse(self.client.requests[0]['tools'])
        self.assertIn('Aurora',self.client.requests[0]['messages'][0].content)
        self.pc.select("robot")
        self.assertEqual('',self.chat.reply)
        self.assertFalse(self.pet.property('chatOpen'))

    def mini(self):
        obj=self.pet.findChild(QObject,"auroraMini")
        self.assertTrue(obj and obj.property("available"))
        return obj

    def test_mini_gestures_use_suitable_poses_and_restore(self):
        q=self.mini()
        # The first tap starts at full height. All later taps hit the
        # displayed miniature, whose chest is below its original location.
        for count,x,y,expected in [(4,.5,.19,"pat"),(2,.5,.79,"wink"),(2,.31,.74,"tickle"),(3,.5,.51,"joy")]:
            self.click(count,x,y)
            until(lambda:q.property("phase")=="reaction" and q.property("key")==expected,timeout=3)
            self.assertTrue(q.property("compact"))
            self.assertFalse(self.pet.property("chatOpen"))
        until(lambda:not q.property("active"),timeout=4)
        self.assertEqual(q.property("normalY"),1)
        self.assertFalse(self.client.requests)

    def test_head_combo_shrinks_only_on_fourth_and_recovers_once(self):
        q=self.mini()
        sprite=self.fox.findChild(QObject,"auroraSprite")
        origin=self.pet.position()
        for count,sheet in enumerate(("idle","pat_soft","pat_cheer"),1):
            self.click(1)
            self.assertEqual(count,self.fox.property("patLevel"))
            self.assertEqual(sheet,self.fox.property("sheet"))
            QTest.qWait(85)
            self.assertFalse(q.property("active"))
            self.assertFalse(self.pet.property("chatOpen"))
        prior=self.fox.property("sheet")
        self.click(1)
        self.assertEqual(prior,self.fox.property("sheet"))
        self.assertEqual("shrink",q.property("phase"))
        self.assertEqual("pat",q.property("key"))
        until(lambda:q.property("phase")=="reaction")
        until(lambda:q.property("phase")=="restore")
        until(lambda:not self.fox.property("active"))
        self.assertEqual(0,sprite.property("preload"))
        self.assertEqual(self.pet.position(),origin)
        self.assertFalse(self.pet.property("chatOpen"))
        self.assertFalse(self.client.requests)

    def test_three_taps_show_both_full_height_sheets_and_no_delayed_action(self):
        q=self.mini()
        self.click(3)
        seen=set()
        def finished():
            self.assertFalse(q.property("active"))
            self.assertFalse(self.pet.property("chatOpen"))
            seen.add(self.fox.property("sheet"))
            return not self.fox.property("active")
        until(finished,timeout=4)
        self.assertIn("pat_cheer",seen)
        self.assertIn("pat_laugh",seen)
        self.assertEqual(0,self.pet.property("clickCount"))
        self.assertFalse(self.client.requests)

    def test_timeout_restarts_combo_and_body_tap_keeps_its_own_meaning(self):
        self.click(2)
        self.assertEqual("pat_soft",self.fox.property("sheet"))
        QTest.qWait(610)
        self.assertFalse(self.mini().property("active"))
        self.assertFalse(self.pet.property("chatOpen"))
        self.click(1)
        self.assertEqual(1,self.fox.property("patLevel"))
        self.click(1,.5,.46)
        until(lambda:self.pet.property("chatOpen"))
        self.assertFalse(self.client.requests)

    def test_disabled_morph_never_converts_four_taps_to_a_jump(self):
        self.pc.setChibi(False)
        self.click(4)
        self.assertEqual(3,self.fox.property("patLevel"))
        QTest.qWait(720)
        self.assertEqual("pat",self.fox.property("action"))
        self.assertFalse(self.mini().property("active"))
        self.assertFalse(self.pet.property("chatOpen"))

    def test_reduced_head_combo_shows_stills_and_keeps_open_draft(self):
        self.pet.setProperty("reduced",True)
        self.click(1,.50,.46)
        until(lambda:self.pet.property("chatOpen"))
        field=self.pet.findChild(QObject,"petChatInput")
        field.setProperty("text","草稿")
        self.click(2)
        self.assertEqual("pat_soft",self.fox.property("sheet"))
        self.click(1)
        self.assertEqual("pat_laugh",self.fox.property("sheet"))
        self.assertFalse(self.fox.findChild(QObject,"auroraMotionClock").property("running"))
        self.click(1)
        self.assertEqual("still",self.mini().property("phase"))
        until(lambda:not self.fox.property("active"))
        self.assertTrue(self.pet.property("chatOpen"))
        self.assertEqual("草稿",field.property("text"))
        self.assertFalse(self.client.requests)

    def test_missing_interaction_assets_leave_ordinary_pat_and_q_enabled(self):
        motion=self.pc._packs["aurora"]["motion"]
        for name in ("pat_soft","pat_cheer","pat_laugh"):
            self.assertTrue(motion.pop(name))
        self.pc.changed.emit()
        self.click(3)
        self.assertEqual("idle",self.fox.property("sheet"))
        self.assertFalse(self.mini().property("active"))
        self.click(1)
        self.assertEqual("pat",self.mini().property("key"))
        self.assertFalse(self.pet.property("chatOpen"))

    def test_board_has_complete_left_right_frames_with_asymmetric_art(self):
        q=self.mini()
        self.pet.setPosition(280,220)
        for name,group in (("left",0),("right",1)):
            self.pc.play('q:'+name)
            seen=set()
            def completed():
                if q.property("phase")=="walk":
                    self.assertEqual(q.property("group"),group)
                    seen.add(q.property("frame"))
                return not q.property("active")
            until(completed,timeout=5)
            self.assertEqual(seen,set(range(8)))

    def test_hold_struggle_release_and_landing(self):
        q=self.mini()
        button=QPoint(self.pet.width()//2,94)
        QTest.mousePress(self.pet,Qt.LeftButton,Qt.NoModifier,button)
        seen={}
        def sample():
            phase=q.property("phase")
            seen.setdefault(phase,set()).add(q.property("frame"))
            return phase
        try:
            until(lambda:sample()=='struggle' and q.property("ms")>940,timeout=5)
        finally:
            QTest.mouseRelease(self.pet,Qt.LeftButton,Qt.NoModifier,button)
        self.assertEqual(sample(),"fall")
        until(lambda:sample()=='',timeout=4)
        for phase in ('pickup','struggle','fall','land'):
            self.assertEqual(seen[phase],set(range(9)),phase)
        self.assertFalse(self.pet.property('chatOpen'))

    def test_mini_honors_disabled_motion_and_becomes_quiet(self):
        q=self.mini()
        self.pet.setProperty("reduced",True)
        before=self.pet.position()
        self.pc.play('q:lift')
        self.assertEqual(q.property("phase"),"still")
        clock=self.pet.findChild(QObject,"miniClock")
        self.assertFalse(clock.property("running"))
        until(lambda:not q.property("active"))
        self.assertEqual(before,self.pet.position())
        self.pet.setProperty("reduced",False)
        self.pc.play('q:lift')
        until(lambda:q.property("phase")=="pickup")
        self.pet.hide()
        until(lambda:not clock.property("running") and not q.property("active"))

    def test_explicit_setting_is_independent_of_auto_wander(self):
        self.pc.setChibi(False)
        self.pc.setRoaming(True)
        saved=PetController(self.home)
        self.assertFalse(saved.chibi)
        self.assertTrue(saved.roaming)
        self.assertFalse(self.fox.property('morph'))
        self.pc.setChibi(True)
        self.assertTrue(self.fox.property('morph'))

    def test_reaction_interrupts_demo_and_returns_to_exact_floor(self):
        q=self.mini()
        self.pc.play('q:lift')
        until(lambda:q.property("phase")=="struggle")
        self.pc.play('q:hug')
        until(lambda:q.property("phase")=="reaction")
        self.assertEqual(q.property('key'),'hug')
        self.assertLess(q.property('lift'),1)
        until(lambda:not q.property('active'))
        self.assertFalse(self.pet.property('chatOpen'))

    def test_outfit_survives_restart_and_restores_original_reactions(self):
        original = self.pc.current
        self.assertEqual(original['outfit'], 'classic')
        self.assertEqual([item['id'] for item in original['outfits']], ['classic', 'christmas', 'lunar'])
        self.pc.setOutfit('christmas')
        loaded = PetController(self.home)
        self.assertEqual(loaded.currentId, 'aurora')
        self.assertEqual(loaded.current['outfit'], 'christmas')
        self.assertTrue(loaded.current['outfitSource'].endswith('/christmas.png'))
        self.assertEqual(set(loaded.current['mini']),
                         {'left', 'right', 'pickup', 'struggle', 'fall', 'fall_alt', 'land'})
        self.assertTrue(all('/christmas_' in url for url in loaded.current['mini'].values()))
        self.assertTrue(loaded.chibi)
        loaded.setOutfit('../../file')
        self.assertEqual(loaded.current['outfit'], 'christmas')
        loaded.select('crab')
        self.assertFalse(loaded.current['outfits'])
        loaded.setOutfit('classic')
        loaded.select('aurora')
        self.assertEqual(loaded.current['outfit'], 'christmas')
        loaded.setOutfit('classic')
        restored = PetController(self.home)
        self.assertEqual(restored.current, original)

    def test_outfit_switch_preserves_newer_anchor_and_renaming(self):
        second = PetController(self.home)
        second.rename('aurora', '雪团')
        second.savePosition(321, 104)
        self.pc.setOutfit('christmas')
        saved = PetController(self.home)
        self.assertEqual((saved.posX, saved.posY), (321, 104))
        self.assertEqual(saved.current['name'], '雪团')
        second.savePosition(350, 145)
        self.assertEqual(PetController(self.home).current['outfit'], 'christmas')

    def test_winter_full_size_rig_with_auto_morph_off(self):
        self.pc.setChibi(False)
        self.pc.setOutfit('christmas')
        canvas = self.fox.findChild(QObject, 'auroraChristmas')
        until(lambda: canvas and canvas.property('ready'))
        self.assertFalse(self.fox.property('morph'))
        for name in ('turn', 'run', 'jump', 'tail', 'sit'):
            self.pc.play(name)
            QTest.qWait(180)
            self.assertTrue(canvas.isVisible(), name)
            for layer in ('auroraSprite', 'auroraStride', 'auroraWag'):
                self.assertFalse(self.fox.findChild(QObject, layer).isVisible(), layer)
        self.pc.play('pat')
        self.click(4)
        self.assertEqual(self.fox.property('patLevel'), 3)
        self.assertFalse(self.fox.findChild(QObject,'auroraMini').property('active'))
        self.assertFalse(self.pet.property('chatOpen'))
        self.assertFalse(self.client.requests)

    def test_switch_during_q_pop_and_travel(self):
        self.click(4)
        mini = self.mini()
        until(lambda:mini.property('compact'))
        self.pc.setOutfit('christmas')
        until(lambda:not mini.property('active'))
        self.pc.play('walk')
        until(lambda:self.fox.property('travelling'))
        self.pc.setOutfit('classic')
        until(lambda:self.fox.findChild(QObject, 'auroraStride').isVisible())
        self.assertTrue(mini.property('available'))
        self.pc.setOutfit('christmas')
        until(lambda:self.fox.findChild(QObject, 'auroraChristmas').property('ready'))
        self.pet.setProperty('reduced', True)
        self.assertFalse(self.fox.findChild(QObject, 'auroraMotionClock').property('running'))
        self.assertFalse(self.pet.property('chatOpen'))

    def test_winter_pat_has_three_full_size_beats_and_one_matching_pop(self):
        self.pc.setOutfit("christmas")
        canvas=self.fox.findChild(QObject,"auroraChristmas")
        mini=self.mini()
        until(lambda:canvas.property("ready"))
        for level in (1,2,3):
            self.click(1)
            self.assertEqual(self.fox.property("patLevel"),level)
            self.assertFalse(mini.property("active"))
            self.assertTrue(canvas.isVisible())
        self.click(1)
        until(lambda:mini.property("compact"))
        self.assertEqual(mini.property("key"),"pat")
        self.assertFalse(canvas.isVisible())
        skin=self.fox.findChild(QObject,"miniSkin")
        self.assertIn("christmas_",skin.property("winterSource"))
        self.assertFalse(self.fox.findChild(QObject,'auroraSprite').isVisible())
        until(lambda:not mini.property("active"),timeout=4)
        self.assertTrue(canvas.isVisible())
        self.assertFalse(self.pet.property("chatOpen"))
        self.assertFalse(self.client.requests)

    def test_winter_walking_uses_both_asymmetric_sheets_and_restores(self):
        self.pc.setOutfit("christmas")
        self.pet.setPosition(335,236)
        mini=self.mini()
        for command,group in (("left",0),("right",1)):
            self.pc.play("q:"+command)
            until(lambda:mini.property("phase")=="walk")
            self.assertEqual(mini.property("group"),group)
            skin=self.fox.findChild(QObject,"miniSkin")
            self.assertTrue(skin.property("winterSource").endswith("christmas_"+command+".png"))
            until(lambda:not mini.property("active"),timeout=4)
        self.assertEqual(self.pet.position(),QPoint(335,236))
        self.assertEqual(self.pc.current["outfit"],"christmas")

    def test_winter_drop_sequences_land_and_end_in_same_place(self):
        self.pc.setOutfit("christmas")
        mini=self.mini()
        where=self.pet.position()
        for name,sheet in (("fall","fall"),("drift","fall_alt")):
            self.pc.play("q:"+name)
            until(lambda:mini.property("phase")=="fall",timeout=3)
            skin=self.fox.findChild(QObject,"miniSkin")
            self.assertTrue(skin.property("winterSource").endswith("christmas_"+sheet+".png"))
            until(lambda:mini.property("phase")=="land")
            self.assertTrue(skin.property("winterSource").endswith("christmas_land.png"))
            until(lambda:not mini.property("active"),timeout=3)
            self.assertEqual(self.pet.position(),where)
            self.assertEqual(mini.property("lift"),0)
            self.assertFalse(self.pet.property("chatOpen"))

    def test_winter_reduced_and_swap_during_hold_stop_the_clock(self):
        self.pc.setOutfit("christmas")
        mini=self.mini()
        self.pet.setProperty("reduced",True)
        self.pc.play("q:drift")
        self.assertEqual(mini.property("phase"),"still")
        self.assertFalse(mini.findChild(QObject,"miniClock").property("running"))
        self.pet.setProperty("reduced",False)
        self.pc.play("q:lift")
        until(lambda:mini.property("phase")=="struggle",timeout=3)
        self.pc.setOutfit("classic")
        until(lambda:not mini.property("active"))
        self.assertFalse(mini.property("winter"))
        self.assertTrue(mini.property("available"))
        self.assertTrue(self.fox.findChild(QObject,"auroraSprite").isVisible())

    def test_unavailable_winter_motion_does_not_borrow_a_classic_sheet(self):
        self.pc._packs["aurora"]["winter_mini"]={}
        self.pc.setOutfit("christmas")
        self.assertFalse(self.pc.current['mini'])
        self.assertFalse(self.fox.property("morph"))
        self.click(4)
        self.assertEqual(self.fox.property("patLevel"),3)
        self.pc.setOutfit("classic")
        self.assertTrue(self.mini().property("available"))

    def test_lunar_outfit_has_its_own_board_and_persists(self):
        self.pc.setOutfit('lunar')
        self.assertEqual(self.pc.current['outfit'], 'lunar')
        self.assertEqual(set(self.pc.current['mini']), {'lunar'})
        self.assertTrue(self.pc.current['outfitSource'].endswith('/lunar.png'))
        self.assertTrue(self.pc.current['mini']['lunar'].endswith('/lunar_q_fall.png'))
        self.assertEqual(self.pc.current['lunarSheets']['fall'], self.pc.current['mini']['lunar'])
        self.assertEqual(len(self.pc.current['lunarSheets']), 11)
        self.pc.savePosition(341, 191)
        self.pc.select('whale')
        self.assertFalse(self.pc.current['outfits'])
        self.assertFalse(self.pc.current['mini'])
        restored = PetController(self.home)
        restored.select('aurora')
        self.assertEqual('lunar', restored.current['outfit'])
        self.assertEqual((341, 191), (restored.posX, restored.posY))
        restored.setOutfit('classic')
        self.assertEqual(PetController(self.home).current['outfit'], 'classic')

    def test_lunar_pat_four_taps_and_restore(self):
        self.pc.setOutfit('lunar')
        rig = self.fox.findChild(QObject, 'auroraLunar')
        mini = self.mini()
        until(lambda: rig and rig.property('ready'))
        for level in (1, 2, 3):
            self.click(1)
            self.assertEqual(self.fox.property('patLevel'), level)
            self.assertFalse(mini.property('active'))
            self.assertTrue(rig.isVisible())
        self.click(1)
        until(lambda: mini.property('compact'))
        self.assertTrue(mini.property('lunar'))
        self.assertFalse(rig.isVisible())
        self.assertTrue(mini.findChild(QObject, 'lunarMiniSkin').property('ready'))
        until(lambda: not mini.property('active'), timeout=4)
        self.assertTrue(rig.isVisible())
        self.assertFalse(self.pet.property('chatOpen'))
        self.assertFalse(self.client.requests)

    def test_lunar_software_alpha_covers_head_torso_and_shoes(self):
        # At 200% a logical-size readback used to erase everything but
        # the boots, even though the gesture and frame counters advanced.
        self.pc.setOutfit("lunar")
        self.pc.play("q:pat")
        mini = self.mini()
        until(lambda: mini.property("phase") == "reaction" and mini.property("ms") > 500)
        image = self.pet.grabWindow().scaled(127, 142)
        self.assertFalse(image.isNull())
        for top, bottom, minimum in ((85, 101, 180), (102, 117, 120), (125, 140, 50)):
            coverage = sum(image.pixelColor(x, y).alpha() > 120
                           for x in range(27, 100) for y in range(top, bottom))
            self.assertGreater(coverage, minimum, (top, bottom, coverage))

    def test_lunar_airborne_frames_and_stationary_drop(self):
        self.pc.setOutfit('lunar')
        before = self.pet.position()
        mini = self.mini()
        self.pc.play('q:fall')
        until(lambda: mini.property('phase') == 'fall')
        skin = mini.findChild(QObject, 'lunarMiniSkin')
        seen = set()
        def landed():
            if mini.property('phase') == 'fall':
                tile = skin.property('drawing')
                data = tile.toVariant() if hasattr(tile, 'toVariant') else tile
                self.assertEqual(data['name'], 'lunar')
                seen.add(data['cell'])
            return mini.property('phase') == 'land'
        until(landed, timeout=3)
        self.assertEqual(set(range(9)), seen)
        until(lambda: not mini.property('active'), timeout=3)
        self.assertEqual(self.pet.position(), before)

    def test_lunar_skin_swaps_cancel_the_old_gesture(self):
        mini = self.mini()
        for outfit in ('lunar', 'christmas', 'lunar', 'classic'):
            self.pc.play('q:lift')
            until(lambda: mini.property('phase') == 'pickup')
            self.pc.setOutfit(outfit)
            until(lambda: not mini.property('active'))
            self.assertTrue(mini.property('available'))
            self.assertEqual(mini.property('lunar'), outfit=='lunar')
            self.assertEqual(mini.property('winter'), outfit=='christmas')
            self.assertEqual(self.pc.current['outfit'], outfit)
            self.assertFalse(mini.findChild(QObject, 'miniClock').property('running'))

    def test_lunar_motion_preferences_and_incomplete_install(self):
        self.pc.setOutfit('lunar')
        mini = self.mini()
        self.pc.setChibi(False)
        self.click(4)
        self.assertFalse(mini.property('active'))
        self.assertEqual(self.fox.property('patLevel'), 3)
        self.pet.setProperty('reduced', True)
        self.pc.play('q:hug')
        self.assertEqual(mini.property('phase'), 'still')
        self.assertFalse(mini.findChild(QObject, 'miniClock').property('running'))
        self.pc._packs['aurora']['lunar_mini'] = {}
        self.pc.changed.emit()
        until(lambda: not mini.property('active'))
        self.assertFalse(mini.property('available'))
        self.assertTrue(self.fox.property('lunar'))
        self.pc.setOutfit('christmas')
        self.assertTrue(mini.property('winter'))
        self.assertTrue(mini.property('available'))

    def test_missing_optional_outfit_does_not_block_original(self):
        self.pc.setOutfit('christmas')
        self.pc._packs['aurora']['outfits'] = []
        self.pc.changed.emit()
        self.assertEqual(self.pc.current['outfit'], 'classic')
        self.assertFalse(self.fox.property('winter'))
        self.assertTrue(self.mini().property('available'))

    def test_user_override_is_data_only(self):
        folder=self.home/'gui/qt/pets/aurora'
        folder.mkdir(parents=True,exist_ok=True)
        orig=Path(QUrl(self.pc.current['motion']['idle']).toLocalFile())
        (folder/'idle.png').write_bytes(orig.read_bytes())
        (folder/'pet.json').write_text(json.dumps(dict(motion='aurora-01',states=dict(idle='idle.png'))),encoding='utf8')
        packs, errors=scan_packs(self.home)
        self.assertFalse(errors)
        self.assertNotIn('views',packs['aurora']['motion'])
        self.assertFalse(packs['aurora'].get('mini'))
        self.assertFalse(packs['aurora'].get('outfits'))
        self.pc.reload()
        self.assertFalse(self.pet.property('isFox'))
