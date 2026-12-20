"""One short-lived image worker per selected window grant, never a desktop-wide cache."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time

from .computer_capture import decode_capture, inspect_frame

_HEADER = struct.Struct('>II')
_MAX_PNG = 8 * 1024 * 1024


class FrameHistory:
    """Compare all native pixels, including borders. Never keep a view of the GDI buffer."""
    def __init__(self):
        self.geometry = self.bands = self.png = self.client_sha256 = None
        self.black_client = False

    def compare(self, pixels, geometry, width, height):
        stride = width * 4 * 32
        bands = [hashlib.sha256(pixels[i:i+stride]).digest() for i in range(0, len(pixels), stride)]
        same_view = self.png is not None and self.geometry == geometry
        changed = [i for i, digest in enumerate(bands) if not same_view or digest != self.bands[i]]
        self.geometry, self.bands = geometry, bands
        return dict(unchanged=not changed, changed_bands=len(changed),
                    rows=[changed[0]*32, min(height, (changed[-1]+1)*32)] if changed else [])


def serve(hwnd, pid):
    """A private pipe carries recognition options only. The target is immutable."""
    last = FrameHistory()
    while True:
        line = sys.stdin.buffer.readline(4098)
        if not line:
            return
        if len(line) > 4097 or not line.endswith(b'\n'):
            raise ValueError('Invalid capture request')
        try:
            frame = inspect_frame(hwnd, pid, json.loads(line), last)
            png = frame.pop('png')
            if frame['delta']['unchanged']:
                png = b''
            body = json.dumps(frame, ensure_ascii=False).encode('utf8')
        except Exception as exc:
            body = json.dumps({'error': str(exc)[:500]}, ensure_ascii=False).encode('utf8')
            sys.stdout.buffer.write(_HEADER.pack(len(body), 0) + body)
            sys.stdout.buffer.flush()
            return
        sys.stdout.buffer.write(_HEADER.pack(len(body), len(png)) + body + png)
        sys.stdout.buffer.flush()
        del frame, body, png


def _read(pipe, count):
    data = pipe.read(count)
    if len(data) != count:
        raise ValueError('Incomplete capture response')
    return data


def _exchange(process, request, previous, window, pid, options):
    process.stdin.write(request)
    process.stdin.flush()
    size, length = _HEADER.unpack(_read(process.stdout, _HEADER.size))
    if not (0 < size <= (131072 if options is not None else 4096) and length <= _MAX_PNG):
        raise ValueError('Invalid capture response length')
    header = _read(process.stdout, size)
    meta = json.loads(header)
    if 'error' in meta:
        raise RuntimeError(meta['error'])
    if length:
        return decode_capture(struct.pack('>I', size) + header + _read(process.stdout, length),
                              window, pid, options)
    if (not previous or meta.get('delta', {}).get('unchanged') is not True or
            any(meta[k] != previous[k] for k in ('rect', 'client_rect', 'width', 'height', 'dpi', 'client_sha256'))):
        raise ValueError('Capture reference no longer valid')
    return {**meta, 'png': previous['png'], 'sha256': previous['sha256'], 'target': previous['target']}


class CaptureWorker:
    """Terminate on timeout, idle, protocol error or revocation. Never retry an input."""
    def __init__(self, window, pid, *, idle_seconds=30):
        self.window, self.pid = int(window), int(pid)
        self._state = threading.Lock()
        self._request = threading.Lock()
        self._idle_seconds = idle_seconds
        self._process = self._previous = self._timer = None
        self._closed = False

    def _start(self):
        root = Path(__file__).resolve().parents[1]
        env = {k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP'}}
        env.update(PYTHONPATH=str(root), PYTHONIOENCODING='utf-8')
        return subprocess.Popen([sys.executable, '-B', '-m', 'revon.computer_capture',
                                 str(self.window), str(self.pid), '--serve'], cwd=root, env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def _discard(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None
        process, self._process, self._previous = self._process, None, None
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=1)
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass  # The cancelled worker may already have closed its pipe.

    def close(self):
        with self._state:
            self._closed = True
            self._discard()

    def _expire(self):
        with self._state:
            if self._timer is threading.current_thread():
                self._discard()

    def capture(self, *, cancelled=None, timeout=6, inspect=None):
        payload = json.dumps(inspect, ensure_ascii=False).encode('utf8') + b'\n'
        if len(payload) > 4097:
            raise ValueError('Capture options too large')
        deadline = time.monotonic() + timeout

        def check():
            if self._closed or (cancelled is not None and cancelled.is_set()):
                raise RuntimeError('Capture cancelled')
            if time.monotonic() >= deadline:
                raise TimeoutError('Window capture exceeded time budget')

        # The Win32 provider may hang inside PrintWindow or UIA. Never wait for
        # its blocking pipe in the caller, and never reuse a late response.
        done = threading.Event()
        outcome = []
        def exchange():
            try:
                outcome.append(_exchange(process, payload, previous, self.window, self.pid, inspect))
            except Exception as exc:
                outcome.append(exc)
            finally:
                done.set()

        while not self._request.acquire(timeout=.02):
            check()
        try:
            with self._state:
                check()
                if self._timer:
                    self._timer.cancel()
                    self._timer = None
                if self._process is None or self._process.poll() is not None:
                    self._discard()
                    self._process = self._start()
                process, previous = self._process, self._previous
            threading.Thread(target=exchange, name='RevonCaptureRead', daemon=True).start()
            while not done.wait(.02):
                check()
            with self._state:
                check()
                frame = outcome[0]
                if isinstance(frame, Exception):
                    raise frame
                self._previous = {k:frame[k] for k in ('target', 'width', 'height', 'rect', 'client_rect',
                                                        'dpi', 'client_sha256', 'sha256', 'png')}
                self._timer = threading.Timer(self._idle_seconds, self._expire)
                self._timer.daemon = True
                self._timer.start()
                return frame
        except BaseException:
            with self._state:
                self._discard()
            raise
        finally:
            self._request.release()
