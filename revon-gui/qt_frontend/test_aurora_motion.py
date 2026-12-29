"""Offline tests for full-size fox motion, with and without the Q-mode toggle."""
from pathlib import Path
import json
import unittest

from PySide6.QtCore import QObject, Qt, QPoint
from PySide6.QtQml import QJSEngine
from PySide6.QtTest import QTest
from . import test_aurora_pet
from .test_workbench import until


class KinematicsTests(unittest.TestCase):
    def solve(self, expression):
        # Run the actual JS functions used in QML, including all easing curves.
        source=(Path(__file__).parent/'qml'/'AuroraKinetics.js').read_text('utf-8')
        engine=QJSEngine()
        answer=engine.evaluate(source.replace('.pragma library','')+'\n'+expression)
        self.assertFalse(answer.isError(),answer.toString())
        return json.loads(answer.toString())

    def test_contacts_reach_and_travel_at_multiple_speeds(self):
        result=self.solve("""
            let err=0, drift=0, end=0, floating=0, flights=0, backward=0
            for(const span of [42,58,87,134,174,245,345]) for(const run of [false,true]) {
                const path=plan(span,run)
                let prev=null
                for (let i=0;i<=320;i++) {
                    const p=gait(path,i*path.ms/320)
                    if (!p.near.contact && !p.far.contact) {
                        if (run) flights++
                        else floating++
                    }
                    if (prev && p.distance<prev.distance-1e-6) backward++
                    for(const side of ['near','far']){
                        const foot=p[side]
                        err=Math.max(err, Math.abs(Math.hypot(foot.kx,foot.ky)-upper),
                            Math.abs(Math.hypot(foot.ax-foot.kx,foot.ay-foot.ky)-lower))
                        if (prev && foot.contact && prev[side].contact)
                            drift=Math.max(drift, Math.abs(p.distance-prev.distance+(foot.x-prev[side].x)*scale))
                    }
                    prev=p
                }
                end=Math.max(end, Math.abs(prev.distance-span),Math.abs(prev.near.z),Math.abs(prev.far.z))
            }
            JSON.stringify({err,drift,end,floating,flights,backward})""")
        for key in ['err','drift','end','floating','backward']:
            self.assertLess(result[key],1e-5,key)
        self.assertGreater(result['flights'],0)

    def test_jump_is_continuous_and_settles_on_ground(self):
        result=self.solve("""
            let mismatch=0, peak=0, below=0
            for(const t of [liftOff,touch]) {
                const h=jump(t).hip
                mismatch=Math.max(mismatch,Math.abs(jump(t-.5).hip+jump(t+.5).hip-2*h))
            }
            for(let t=0;t<=jumpMs;t++){
                const r=jump(t)
                peak=Math.max(peak,r.lift)
                below=Math.min(below,r.near.z,r.far.z)
            }
            JSON.stringify({mismatch,peak,below,rest:jump(jumpMs).hip,
                    start:jump(0).hip,crouch:jump(200).hip,contact:jump(touch).lift})""")
        self.assertLess(result['mismatch'],.01)
        self.assertAlmostEqual(result['start'],result['rest'])
        self.assertEqual(result['below'],0)
        self.assertEqual(result['contact'],0)
        self.assertGreater(result['peak'],35)
        self.assertLess(result['crouch'],result['rest']-24)

    def test_frame_rate_does_not_change_endpoints(self):
        result=self.solve("""
            let spread=0, positions=[]
            for(const hz of [30,60,90,120,144,240]) {
                const path=plan(174,false)
                let t=0, last=0
                while(t<path.ms){
                    t=Math.min(path.ms,t+1000/hz)
                    const x=gait(path,t).distance
                    spread=Math.max(spread, x-last)
                    last=x
                }
                positions.push(last)
            }
            JSON.stringify({spread,positions})""")
        for n in result['positions']:
            self.assertAlmostEqual(n,174)
        self.assertLess(result['spread'],7)


class FullSizeWindowTests(unittest.TestCase):
    setUp=test_aurora_pet.AuroraTests.setUp
    tearDown=test_aurora_pet.AuroraTests.tearDown

    def test_real_skeleton_draws_and_stops_when_interrupted(self):
        canvas=self.pet.findChild(QObject,'auroraStride')
        until(lambda:canvas.property('ready'))
        self.pc.play("walk")
        until(lambda:self.fox.property('travelling'))
        self.assertTrue(self.fox.property("articulated"))
        QTest.qWait(180)
        self.pc.play("turn")
        start=self.pet.x()
        QTest.qWait(280)
        self.assertFalse(self.fox.property('articulated'))
        self.assertEqual(self.pet.x(),start)
        self.assertFalse(canvas.isVisible())

    def test_shortcuts_and_hidden_window_stop_simulation(self):
        self.pc.play("jump")
        until(lambda:self.fox.property("articulated"))
        self.pet.setProperty("reduced",True)
        self.pc.play("run")
        self.assertFalse(self.fox.property('travelling'))
        self.assertFalse(self.fox.property('articulated'))
        self.assertFalse(self.pet.findChild(QObject,'auroraMotionClock').property("running"))
        self.pet.setProperty("reduced",False)
        self.pc.play("jump")
        self.pet.hide()
        until(lambda:not self.pet.property('live'))
        self.assertFalse(self.pet.findChild(QObject,'auroraMotionClock').property("running"))
        self.assertFalse(self.pet.findChild(QObject,'auroraBreath').property("running"))

    def test_walk_does_not_launch_behind_the_menu(self):
        self.pc.play("walk")
        p=QPoint(self.pet.width()//2, self.pet.height()//2)
        QTest.mouseClick(self.pet,Qt.RightButton,Qt.NoModifier,p)
        until(lambda:self.pet.property('menuOpen'))
        start=self.pet.x()
        QTest.qWait(370)
        self.assertEqual(start,self.pet.x())
        self.assertFalse(self.fox.property('travelling'))
        self.pet.hide()
