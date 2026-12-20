"""Bounded worker protocol, pixel changes and grant lifetime; no desktop access."""
import io
import json
import struct
import threading
import unittest
from unittest.mock import patch

from revon.capture_worker import CaptureWorker, FrameHistory, _exchange
from revon.computer_capture import _black_client, _encode_png, inspect_frame


class Pipe:
    def __init__(self, packets):
        self.stdout = io.BytesIO(packets)
        self.stdin = io.BytesIO()
        self.killed = threading.Event()

    def poll(self):
        return 1 if self.killed.is_set() else None

    def wait(self, **_):
        return self.killed.wait(1)

    def kill(self):
        self.killed.set()


def response(unchanged=False, **extra):
    props = dict(width=2, height=1, rect=[0,0,2,1], client_rect=[0,0,2,1], dpi=96,
                 client_sha256='one', delta={'unchanged':unchanged})
    header = json.dumps({**props, **extra}).encode()
    png = b'' if unchanged else _encode_png(2,1,bytes([50,40,30,255])*2)
    return struct.pack('>II',len(header),len(png)) + header + png


class WorkerTests(unittest.TestCase):
    def test_black_client_excludes_borders_and_detects_one_nonblack_pixel(self):
        pixels = bytearray(b'\x00\x00\x00\xff' * 20)
        pixels[0] = 1
        self.assertTrue(_black_client(memoryview(pixels),5,1,1,4,4))
        pixels[4*(3*5+3)+2] = 1
        self.assertFalse(_black_client(memoryview(pixels),5,1,1,4,4))

    def test_first_black_capture_rechecks_once_without_issuing_a_dangling_reference(self):
        first = dict(black_client=True, rect=[0,0,2,1], client_rect=[0,0,2,1], dpi=96)
        history = FrameHistory()
        history.png = b'black'
        def capture(*a,**kw):
            return dict(first, delta={'unchanged':False})
        with patch('revon.computer_capture._capture',side_effect=capture) as grab:
            result = inspect_frame(1,2,None,history)
            self.assertTrue(result['black_client'] and result['recaptured'])
            self.assertEqual(grab.call_count,2)
            self.assertIsNone(history.png)
        with patch('revon.computer_capture._capture',return_value=dict(first,delta={'unchanged':True})) as grab:
            self.assertNotIn('recaptured',inspect_frame(1,2,None,history))
            grab.assert_called_once()
        with patch('revon.computer_capture._capture',side_effect=[first,dict(first,dpi=144)]):
            with self.assertRaises(ValueError):
                inspect_frame(1,2,None,history)

    def test_bands_include_border_pixels_and_geometry(self):
        cache = FrameHistory()
        pixels = bytearray(2*77*4)
        self.assertFalse(cache.compare(pixels, 'view1', 2, 77)['unchanged'])
        cache.png = b'last'
        self.assertTrue(cache.compare(pixels, 'view1', 2, 77)['unchanged'])
        pixels[-2] = 255
        self.assertEqual(cache.compare(pixels, 'view1', 2, 77)['rows'],[64,77])
        self.assertFalse(cache.compare(pixels, 'view2', 2, 77)['unchanged'])

    def test_skip_identical_png_but_always_read_new_controls(self):
        pipe = Pipe(response(local={'control':'before'}) + response(True,local={'control':'after'}))
        worker = CaptureWorker(1,2)
        self.addCleanup(worker.close)
        with patch.object(worker,'_start',return_value=pipe) as start:
            first = worker.capture(inspect={'list_controls':True})
            second = worker.capture(inspect={'list_controls':True})
        self.assertIs(first['png'],second['png'])
        self.assertNotEqual(first['local'],second['local'])
        start.assert_called_once()
        worker.close()
        self.assertTrue(pipe.killed.is_set())
        self.assertIsNone(worker._previous)
        with self.assertRaises(RuntimeError):
            worker.capture()

    def test_reject_unbound_missing_changed_and_oversize_frames(self):
        for packet in [response(True), struct.pack('>II',1,9*1024*1024),b'broken']:
            with self.assertRaises(ValueError):
                _exchange(Pipe(packet),b'{}\n',None,1,2,None)
        original = _exchange(Pipe(response()),b'{}\n',None,1,2,None)
        for changes in [dict(dpi=150),dict(client_sha256='two'),dict(rect=[2,2,4,3])]:
            with self.assertRaises(ValueError):
                _exchange(Pipe(response(True,**changes)),b'{}\n',original,1,2,None)

    def test_timeout_discards_late_response_and_restarts_only_on_fresh_request(self):
        first, second = Pipe(b''), Pipe(response())
        worker = CaptureWorker(1,2)
        self.addCleanup(worker.close)
        with patch.object(worker, '_start', side_effect=[first,second]) as start:
            with patch('revon.capture_worker._exchange',side_effect=lambda *a: first.killed.wait(2)):
                with self.assertRaises(TimeoutError):
                    worker.capture(timeout=.05)
            self.assertTrue(first.killed.is_set())
            start.assert_called_once()
            self.assertEqual(worker.capture()['target'],'win32:2:1')
            self.assertEqual(start.call_count,2)

    def test_revoke_while_waiting_and_idle_expiry(self):
        for revoke in (True,False):
            worker = CaptureWorker(1,2,idle_seconds=.04)
            self.addCleanup(worker.close)
            pipe = Pipe(response())
            with patch.object(worker,'_start',return_value=pipe):
                if revoke:
                    ready = threading.Event()
                    errors = []
                    def wait(*args):
                        ready.set()
                        pipe.killed.wait(2)
                    def request():
                        try:
                            worker.capture()
                        except RuntimeError as exc:
                            errors.append(str(exc))
                    with patch('revon.capture_worker._exchange',side_effect=wait):
                        t = threading.Thread(target=request)
                        t.start()
                        self.assertTrue(ready.wait(1))
                        worker.close()
                        t.join(1)
                        self.assertFalse(t.is_alive())
                        self.assertEqual(errors,['Capture cancelled'])
                else:
                    worker.capture()
                self.assertTrue(pipe.killed.wait(1))
                self.assertIsNone(worker._previous)
