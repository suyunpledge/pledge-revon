"""Deterministic checks for foreground motion. Never inject input from these tests."""
import importlib.util
import threading
import unittest

from revon.pointer_motion import approach, duration, interpolate, MotionStopped
from revon.pointer_vision import VisualAnchor, verify_fixed


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.points = []

    def wait(self, seconds):
        self.now += seconds

    def run_path(self, **opts):
        return approach((1, 2), (501, 2), move=self.points.append, clock=lambda: self.now,
                        sleep=self.wait, guard=opts.pop("guard", lambda: None), **opts)

    def test_quiet_endpoints_and_monotone_movement(self):
        self.assertLess(duration(50), duration(500))
        self.assertGreater(duration(100, 8), duration(100, 30))
        self.assertEqual(interpolate((1, 2), (21, 12), .5), (11, 7))
        trace = self.run_path()
        self.assertTrue(all(y == 2 for _, y in self.points))
        self.assertEqual(self.points, sorted(set(self.points)))
        self.assertEqual(self.points[-1], (501, 2))
        self.assertEqual(trace["steps"], len(self.points))
        self.assertLess(self.points[0][0], 5)
        self.assertLess(501 - self.points[-2][0], 5)

    def test_retarget_before_press_and_while_dragging(self):
        for dragging in (False, True):
            start = self.now
            trace = self.run_path(observe=lambda: (501, 2) if self.now-start < .12 else (489, 9),
                                  dragging=dragging)
            self.assertEqual(trace["corrections"], 1)
            self.assertEqual(self.points[-1], (489, 9))
            self.assertGreaterEqual(trace["samples"], 4)

    def test_mid_course_shift_does_not_restart_or_stop_the_main_reach(self):
        baseline = self.run_path()
        self.points.clear()
        start = self.now
        samples = []
        def move(p):
            samples.append((p,self.now))
        result = approach((1,2),(501,2), move=move, guard=lambda:None,
                          observe=lambda:(501,2) if self.now-start<.12 else (515,8),
                          clock=lambda:self.now,sleep=self.wait)
        self.assertEqual(result['point'],(515,8))
        self.assertLessEqual(result['elapsed_ms'],baseline['elapsed_ms']+24)
        self.assertLess(max(b-a for ((x,y),a),(_,b) in zip(samples,samples[1:]) if 90<x<400), .017)
        self.assertTrue(all(1<=x<=515 and 2<=y<=8 for (x,y),_ in samples))

    def test_slow_last_sample_times_out_even_if_the_point_matches(self):
        calls = 0
        def stalled():
            nonlocal calls
            calls += 1
            if calls==2:
                self.now += 2
            return (1,2)
        with self.assertRaises(MotionStopped):
            approach((1,2),(1,2),move=self.points.append,guard=lambda:None,
                     observe=stalled,clock=lambda:self.now,sleep=self.wait)

    def test_takeover_during_visual_sample_cannot_send_another_move(self):
        history = []
        def sample():
            history.extend(self.points)
            return (505, 5)
        def guard():
            if history:
                raise MotionStopped("user")
        with self.assertRaisesRegex(MotionStopped, "user"):
            self.run_path(observe=sample, guard=guard)
        self.assertEqual(self.points, history)

    def test_never_chase_or_commit_a_lost_target(self):
        points = iter([(507, 5), (501, 2)] * 4)
        with self.assertRaisesRegex(MotionStopped, "settle"):
            self.run_path(observe=lambda: next(points))
        self.assertLess(self.now, 1.8)
        def lost():
            raise MotionStopped("lost")
        with self.assertRaisesRegex(MotionStopped, "lost"):
            self.run_path(observe=lost)
        self.assertNotIn((501, 2), self.points)

    def test_hover_tint_and_replaced_fixed_point(self):
        verify_fixed(bytes(400), bytes([20, 20, 20, 255])*100)
        with self.assertRaises(MotionStopped):
            verify_fixed(bytes(400), bytes([200, 200, 0, 255])*100)

    def test_frame_wait_wakes_for_takeover_and_disposes_timer(self):
        from revon.computer_pointer import MotionStop
        stop = MotionStop()
        self.addCleanup(stop.close)
        self.assertFalse(stop.wait(.002))
        thread = threading.Timer(.01, stop.set)
        thread.start()
        try:
            self.assertTrue(stop.wait(.5))
        finally:
            thread.join(1)
        stop.close()
        self.assertIsNone(stop._handles)
        stop.set()
        self.assertTrue(stop.wait(.002))


@unittest.skipUnless(importlib.util.find_spec("cv2") and importlib.util.find_spec("numpy"), "optional local vision")
class VisionTests(unittest.TestCase):
    def image(self, offsets):
        import numpy as np
        image = np.zeros((151, 151, 3), dtype=np.uint8)
        for dx, dy in offsets:
            x, y = 75+dx, 75+dy
            image[y-6:y+7, x-6:x+7] = (230, 150, 80)
            image[y-4:y+3, x-1:x+4] = 0
        return image

    def anchor(self, coords=((0, 0),), pixel=(75, 75)):
        import cv2
        frame = dict(rect=[-200, 20, -49, 171], width=151, height=151,
                     client_rect=[-200, 20, -49, 171],
                     png=cv2.imencode(".png", self.image(coords))[1].tobytes())
        return VisualAnchor(frame, pixel, 30)

    def test_original_template_and_absolute_coordinates(self):
        anchor = self.anchor()
        patch = self.image([(12, -8)])[26:125, 26:125]
        self.assertEqual(anchor.locate(patch), (-113, 87))
        self.assertEqual(anchor.center, (-125, 95))

    def test_identity_loss_and_approval_limits(self):
        anchor = self.anchor()
        for coords in [[], [(25, 25)], [(-22, 0), (22, 0)], [(38, 0)]]:
            with self.subTest(coords=coords), self.assertRaises(MotionStopped):
                anchor.locate(self.image(coords)[26:125, 26:125])
        with self.assertRaises(MotionStopped):
            self.anchor([])
        with self.assertRaises(MotionStopped):
            self.anchor(pixel=(3, 3))
