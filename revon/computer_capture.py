"""Capture only an explicitly selected HWND. Runs in a bounded worker process.

PrintWindow failure never falls back to capturing the user's whole desktop.
"""
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
import zlib


def _chunk(kind, data):
    crc = zlib.crc32(data, zlib.crc32(kind))
    return b''.join((struct.pack('>I', len(data)), kind, data, struct.pack('>I', crc)))


def _compress_rows(rgba, stride, level, limit):
    """Filter type zero per row. Stop as soon as this level cannot meet the wire limit."""
    source = memoryview(rgba)
    encoder = zlib.compressobj(level)
    data = bytearray()
    for start in range(0, len(source), stride):
        data.extend(encoder.compress(b'\0' + source[start:start+stride]))
        if len(data) > limit:
            return None
    data.extend(encoder.flush())
    return data if len(data) <= limit else None


def _encode_png(width, height, rgba, *, local_preview=False):
    # Signature, IHDR, IDAT and IEND add 57 bytes to the compressed pixels.
    limit = 8 * 1024 * 1024 - 57
    data = _compress_rows(rgba, width*4, 3 if local_preview else 6, limit)
    if local_preview and data is None:
        data = _compress_rows(rgba, width*4, 6, limit)
    if data is None:
        raise ValueError('Screenshot exceeds 8 MiB')
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header) + _chunk(b'IDAT', data) + _chunk(b'IEND', b'')


def _black_client(pixels, width, left, top, right, bottom):
    """Exact RGB check; one visible nonblack pixel is enough to keep the frame."""
    black = b'\x00\x00\x00\xff' * (right - left)
    return all(pixels[(y*width+left)*4:(y*width+right)*4] == black for y in range(top, bottom))


def _capture(window, process_id, *, local_preview=False, previous=None):
    from .computer_win32 import WindowsControlDriver
    driver = WindowsControlDriver(window, process_id)
    u, g = driver.u, c.WinDLL('gdi32', use_last_error=True)
    u.IsIconic.argtypes = [w.HWND]
    if u.IsIconic(window):
        raise ValueError('Restore the selected window before capture')
    u.SetThreadDpiAwarenessContext.argtypes = [w.HANDLE]
    u.SetThreadDpiAwarenessContext(w.HANDLE(-4))
    geometry = driver.geometry()
    rect = w.RECT()
    if not u.GetWindowRect(window, c.byref(rect)): raise ValueError('Window geometry unavailable')
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0 or width * height > 16000000:
        raise ValueError('Window is empty or exceeds 16 megapixels')
    u.GetWindowDC.argtypes = [w.HWND]; u.GetWindowDC.restype = w.HDC
    u.ReleaseDC.argtypes = [w.HWND, w.HDC]
    u.PrintWindow.argtypes = [w.HWND, w.HDC, w.UINT]
    g.CreateCompatibleDC.argtypes = [w.HDC]; g.CreateCompatibleDC.restype = w.HDC
    g.SelectObject.argtypes = [w.HDC, w.HANDLE]; g.SelectObject.restype = w.HANDLE
    g.DeleteObject.argtypes = [w.HANDLE]; g.DeleteDC.argtypes = [w.HDC]
    class Header(c.Structure):
        _fields_ = [('size', w.DWORD), ('width', w.LONG), ('height', w.LONG),
                    ('planes', w.WORD), ('bits', w.WORD), ('compression', w.DWORD),
                    ('image_size', w.DWORD), ('x', w.LONG), ('y', w.LONG),
                    ('used', w.DWORD), ('important', w.DWORD)]
    g.CreateDIBSection.argtypes = [w.HDC, c.POINTER(Header), w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD]
    g.CreateDIBSection.restype = w.HBITMAP
    source = u.GetWindowDC(window)
    dc = g.CreateCompatibleDC(source)
    bits = c.c_void_p()
    header = Header(c.sizeof(Header), width, -height, 1, 32, 0, width*height*4, 0,0,0,0)
    bitmap = g.CreateDIBSection(dc, c.byref(header), 0, c.byref(bits), None, 0)
    old = None
    try:
        if not source or not dc or not bitmap or not bits.value: raise OSError('Screenshot allocation failed')
        old = g.SelectObject(dc, bitmap)
        if not old or old == c.c_void_p(-1).value:
            old = None
            raise OSError('Screenshot bitmap selection failed')
        if not u.PrintWindow(window, dc, 2): raise OSError('This window does not support PrintWindow capture')
        if not g.GdiFlush(): raise OSError('Screenshot drawing did not flush')
        driver._validate()
        after = w.RECT(); u.GetWindowRect(window, c.byref(after))
        if (geometry['rect'] != [rect.left, rect.top, rect.right, rect.bottom]
                or bytes(after) != bytes(rect) or driver.geometry() != geometry):
            raise ValueError('Window moved during capture; retry preview')
        cl,ct,cr,cb = geometry['client_rect']
        left,top = cl-rect.left,ct-rect.top
        if not (0 <= left < cr-rect.left <= width and 0 <= top < cb-rect.top <= height):
            raise ValueError('Client geometry is outside the captured image')
        frame = dict(width=width, height=height, **geometry)
        # PrintWindow and both identity/geometry checks above are mandatory on
        # every frame. Hash fresh BGRX directly, before copying and swizzling it.
        if previous is not None:
            native = (c.c_ubyte * (width*height*4)).from_address(bits.value)
            with memoryview(native).cast('B') as view:
                frame['delta'] = previous.compare(view, geometry, width, height)
            if frame['delta']['unchanged']:
                frame.update(png=previous.png, client_sha256=previous.client_sha256)
                if previous.black_client:
                    frame['black_client'] = True
                return frame
            # If encoding fails the new band hashes must not identify an old image.
            previous.png = previous.client_sha256 = None
        raw = c.string_at(bits, width*height*4)
        rgba = bytearray(len(raw))
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = raw[2::4], raw[1::4], raw[0::4], b'\xff'*(width*height)
        del raw
        client_hash = hashlib.sha256()
        pixels = memoryview(rgba)
        if _black_client(pixels, width, left, top, cr-rect.left, cb-rect.top):
            frame['black_client'] = True
        if left == 0 and cr-rect.left == width:
            client_hash.update(pixels[top*width*4:(cb-rect.top)*width*4])
        else:
            for row in range(top,cb-rect.top):
                client_hash.update(pixels[(row*width+left)*4:(row*width+cr-rect.left)*4])
        frame['client_sha256'] = client_hash.hexdigest()
        frame['png'] = _encode_png(width, height, rgba, local_preview=local_preview)
        if previous is not None:
            previous.black_client = frame.get('black_client', False)
            previous.client_sha256 = frame['client_sha256']
            previous.png = frame['png']
        return frame
    finally:
        if old: g.SelectObject(dc, old)
        if bitmap: g.DeleteObject(bitmap)
        if dc: g.DeleteDC(dc)
        if source: u.ReleaseDC(window, source)


def capture_window(window, process_id, *, cancelled=None, timeout=6, inspect=None):
    """No credentials or user config enter the capture worker."""
    if cancelled is not None and cancelled.is_set(): raise RuntimeError('Capture cancelled')
    env = {k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP'}}
    root = Path(__file__).resolve().parents[1]
    env['PYTHONPATH'] = str(root)
    env['PYTHONIOENCODING'] = 'utf-8'
    args = [sys.executable, '-B', '-m', 'revon.computer_capture', str(int(window)), str(int(process_id))]
    request = None if inspect is None else json.dumps(inspect, ensure_ascii=False).encode('utf-8')
    process = subprocess.Popen(args + ([] if request is None else ['--inspect']),
        cwd=root, env=env, stdin=subprocess.DEVNULL if request is None else subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    deadline = time.monotonic() + timeout
    try:
        while True:
            if cancelled is not None and cancelled.is_set(): raise RuntimeError('Capture cancelled')
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise TimeoutError('Window capture exceeded time budget')
            try:
                data, error = process.communicate(input=request, timeout=min(.1, remaining))
                break
            except subprocess.TimeoutExpired:
                request = None  # communicate resumes its existing pipes on the next poll
        if cancelled is not None and cancelled.is_set(): raise RuntimeError('Capture cancelled')
        if time.monotonic() >= deadline: raise TimeoutError('Window capture exceeded time budget')
        if process.returncode != 0:
            raise RuntimeError(error.decode('utf-8', 'replace')[-500:])
        return decode_capture(data, window, process_id, inspect)
    finally:
        if process.returncode is None:
            if process.poll() is None:
                process.kill()
            process.communicate()


def decode_capture(data, window, process_id, inspect):
    if len(data) < 4: raise ValueError('Incomplete capture metadata')
    size = struct.unpack('>I',data[:4])[0]
    if not 0 < size <= min(len(data) - 4, 131072 if inspect is not None else 4096):
        raise ValueError('Invalid capture metadata size')
    metadata = json.loads(data[4:4+size])
    data = data[4+size:]
    # The private worker emits exactly IHDR, IDAT, IEND. Reject a partial or
    # corrupted receipt before publishing the image or arming its coordinates.
    if (not 57 < len(data) <= 8*1024*1024 or not data.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR')
            or not data.endswith(_chunk(b'IEND', b'')) or data[37:41] != b'IDAT'
            or struct.unpack_from('>I', data, 33)[0] != len(data) - 57
            or zlib.crc32(data[12:29]) != struct.unpack_from('>I', data, 29)[0]
            or zlib.crc32(memoryview(data)[37:-16]) != struct.unpack_from('>I', data, len(data) - 16)[0]):
        raise ValueError('Capture returned an invalid PNG')
    width, height = struct.unpack('>II', data[16:24])
    if (not isinstance(metadata, dict) or not 0 < width * height <= 16000000
            or metadata.get('width') != width or metadata.get('height') != height):
        raise ValueError('Capture metadata and PNG dimensions differ')
    return {**metadata, 'png': data, 'sha256': hashlib.sha256(data).hexdigest(),
            'target': f'win32:{int(process_id)}:{int(window)}'}


def inspect_frame(window, pid, options, previous=None):
    local_preview = options is not None
    frame = _capture(window, pid, local_preview=local_preview, previous=previous)
    if frame.get('black_client') and not frame.get('delta', {}).get('unchanged'):
        # PrintWindow can succeed before an occluded Qt surface paints its
        # first frame. Retry that read only. The parent has never seen it,
        # so a repeat must always carry a full PNG, never a cache reference.
        if previous is not None:
            previous.png = None
        time.sleep(.02)
        retry = _capture(window, pid, local_preview=local_preview, previous=previous)
        if any(retry[k] != frame[k] for k in ('rect', 'client_rect', 'dpi')):
            raise ValueError('Window changed during local image check')
        frame = dict(retry, recaptured=True)
    if local_preview:
        import contextlib
        from .computer_win32 import WindowsControlDriver
        from .computer_visfunc import inspect_window
        driver = WindowsControlDriver(window, pid)
        with contextlib.redirect_stdout(sys.stderr):
            local = inspect_window(driver, frame, options)
        if driver.geometry() != {k: frame[k] for k in ('rect', 'client_rect', 'dpi')}:
            raise ValueError('Window moved during local recognition')
        frame['local'] = local
        if 'point' in local:
            point = local.pop('point')
            driver.prepare_coordinate(frame, point['x'], point['y'])
            frame['point'] = point
    return frame


if __name__ == '__main__':
    try:
        window, pid = int(sys.argv[1]), int(sys.argv[2])
        local_preview = sys.argv[3:] == ['--inspect']
        if sys.argv[3:] == ['--serve']:
            from .capture_worker import serve
            serve(window, pid)
            raise SystemExit(0)
        options = json.loads(sys.stdin.buffer.read(4096)) if local_preview else None
        frame = inspect_frame(window, pid, options)
        png = frame.pop('png')
        metadata = json.dumps(frame, ensure_ascii=False).encode('utf-8')
        sys.stdout.buffer.write(struct.pack('>I',len(metadata))+metadata+png)
    except Exception as exc:
        sys.stderr.write(str(exc)); raise SystemExit(1)
