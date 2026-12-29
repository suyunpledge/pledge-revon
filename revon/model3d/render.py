"""Previews: a 2x2 PNG contact sheet (iso/front/top/right) and ASCII height maps.

Supports textured PBR meshes (with smooth shading & studio lighting) as well as
vertex-colored and CAD inspection meshes. Back faces are painted magenta on
untextured CAD inspection meshes so inside-out or open parts stand out.
"""
from __future__ import annotations

from io import BytesIO
import math
import os
import struct
import zlib

from .mesh import Mesh, cross, dot, sub

VIEWS = {
    # name: (right, up, toward-viewer)
    "iso": None,
    "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)),
    "back": ((-1., 0., 0.), (0., 0., 1.), (0., 1., 0.)),
    "top": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "left": ((0., -1., 0.), (0.,0.,1.), (-1.,0.,0.)),
    "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
}


def _norm(v):
    n = math.sqrt(dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n) if n > 0 else (0.0, 0.0, 1.0)


def _iso_basis(portrait=False):
    view = _norm((.40, -.89, .20) if portrait else (1., -1., .8))
    right = _norm(cross((0.0, 0.0, 1.0), view))
    right = (-right[0], -right[1], -right[2]) if right[0] < 0 else right
    up = cross(view, right)
    return right, up, view


def _basis(name):
    return _iso_basis() if name == "iso" else VIEWS[name]


def _projected_faces(mesh: Mesh, view: str, w: int, h: int, margin: int):
    """Yield lit faces in the Python reference renderer's draw order."""
    R, U, F = _basis(view)
    v = mesh.vertices
    proj = [(dot(p, R), dot(p, U), dot(p, F)) for p in v]
    if not proj:
        return
    xs = [p[0] for p in proj]
    ys = [p[1] for p in proj]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    span = max(x1 - x0, y1 - y0, 1e-9)
    s = min((w - 2 * margin) / max(x1 - x0, 1e-9 * span), (h - 2 * margin) / max(y1 - y0, 1e-9 * span))
    ox = (w - (x1 - x0) * s) / 2 - x0 * s
    oy = (h - (y1 - y0) * s) / 2 - y0 * s
    scr = [(p[0] * s + ox, h - (p[1] * s + oy), p[2]) for p in proj]
    light = _norm((0.35, 0.25, 1.0))
    for a, b, c in mesh.triangles:
        n = cross(sub(v[b], v[a]), sub(v[c], v[a]))
        nn = math.sqrt(dot(n, n))
        if nn == 0:
            continue
        n = (n[0] / nn, n[1] / nn, n[2] / nn)
        facing = dot(n, F)
        cam = (dot(n, R), dot(n, U), facing)
        lum = 0.25 + 0.75 * abs(dot(cam, light))
        is_front = facing >= -1e-9
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = scr[a], scr[b], scr[c]
        area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if abs(area) < 1e-12:
            continue
        material = mesh.colors[a] if mesh.colors else None
        yield scr[a], scr[b], scr[c], 1.0 / area, lum, is_front, material


def _raster(mesh: Mesh, view: str, w: int, h: int, margin: int = 6, *, colors=False):
    """Return depth and optional lit RGB, with None where empty."""
    depth: list = [None] * (w * h)
    pixels = [None] * (w * h) if colors else None
    for a, b, c, inv, lum, is_front, material in _projected_faces(mesh, view, w, h, margin):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = a, b, c
        color = _face_color(lum, is_front, material) if colors else None
        minx = max(0, int(math.floor(min(ax, bx, cx))))
        maxx = min(w - 1, int(math.ceil(max(ax, bx, cx))))
        miny = max(0, int(math.floor(min(ay, by, cy))))
        maxy = min(h - 1, int(math.ceil(max(ay, by, cy))))
        for py in range(miny, maxy + 1):
            fy = py + 0.5
            row = py * w
            for px in range(minx, maxx + 1):
                fx = px + 0.5
                w0 = ((bx - fx) * (cy - fy) - (by - fy) * (cx - fx)) * inv
                w1 = ((cx - fx) * (ay - fy) - (cy - fy) * (ax - fx)) * inv
                w2 = 1.0 - w0 - w1
                if w0 < -1e-9 or w1 < -1e-9 or w2 < -1e-9:
                    continue
                z = w0 * az + w1 * bz + w2 * cz
                k = row + px
                if depth[k] is None or z > depth[k]:
                    depth[k] = z
                    if pixels is not None:
                        pixels[k] = color
    return depth, pixels


def _numpy_textured_tile(mesh: Mesh, view: str, size: int) -> bytearray | None:
    """Fast vectorized smooth-shaded + textured software rasterizer using NumPy."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    if not mesh.vertices or not mesh.triangles:
        return None

    R, U, F = _iso_basis(portrait=True) if view == "iso" else _basis(view)
    verts = np.asarray(mesh.vertices, dtype=np.float32)
    tris = np.asarray(mesh.triangles, dtype=np.int32)
    has_tex = bool(mesh.texture_png) and bool(mesh.uvs) and len(mesh.uvs) == len(mesh.vertices)
    tex = None
    uvs = None
    if has_tex:
        with Image.open(BytesIO(mesh.texture_png)) as im:
            tex = np.asarray(im.convert("RGB"), dtype=np.uint8)
        uvs = np.asarray(mesh.uvs, dtype=np.float32)
    vcols = np.asarray(mesh.colors, dtype=np.float32) * 255.0 if mesh.colors else None

    # Smooth area-weighted vertex normals
    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vnorm = np.zeros_like(verts)
    np.add.at(vnorm, tris[:, 0], fn)
    np.add.at(vnorm, tris[:, 1], fn)
    np.add.at(vnorm, tris[:, 2], fn)
    nlen = np.linalg.norm(vnorm, axis=1, keepdims=True)
    vnorm = np.divide(vnorm, np.maximum(nlen, 1e-8))

    # Project vertices to camera space
    basis = np.array([R, U, F], dtype=np.float32)  # (3, 3)
    proj = verts @ basis.T
    cnorm = vnorm @ basis.T
    light_key = np.array(_norm((0.32, 0.28, 1.0)), dtype=np.float32)
    light_fill = np.array(_norm((-0.55, 0.15, 0.60)), dtype=np.float32)
    vlum = (0.48
            + 0.42 * np.clip(cnorm @ light_key, 0.0, 1.0)
            + 0.16 * np.clip(cnorm @ light_fill, 0.0, 1.0))

    margin = max(10, size // 24)
    x0, x1 = float(proj[:, 0].min()), float(proj[:, 0].max())
    y0, y1 = float(proj[:, 1].min()), float(proj[:, 1].max())
    span = max(x1 - x0, y1 - y0, 1e-6)
    s = min((size - 2 * margin) / max(x1 - x0, 1e-6 * span),
            (size - 2 * margin) / max(y1 - y0, 1e-6 * span))
    ox = (size - (x1 - x0) * s) * 0.5 - x0 * s
    oy = (size - (y1 - y0) * s) * 0.5 - y0 * s
    sx = proj[:, 0] * s + ox
    sy = size - (proj[:, 1] * s + oy)
    sz = proj[:, 2]

    # Subtle vertical studio gradient backdrop
    grad = np.linspace(244, 226, size, dtype=np.uint8)[:, None, None]
    fb = np.broadcast_to(np.concatenate([grad, grad + 2, np.minimum(255, grad + 6)], axis=2),
                         (size, size, 3)).copy()
    zbuf = np.full((size, size), -1e30, dtype=np.float32)

    th, tw = (tex.shape[0] - 1, tex.shape[1] - 1) if tex is not None else (0, 0)
    pixels = fb.reshape(-1, 3)
    for hit, indices, a, b, c in visible_samples(sx, sy, sz, tris, zbuf, np):
        ia, ib, ic = tris[indices].T
        lum = a * vlum[ia, None] + b * vlum[ib, None] + c * vlum[ic, None]
        if tex is not None:
            uv = a*uvs[ia] + b*uvs[ib] + c*uvs[ic]
            # glTF addresses texel centres at (i+.5)/n. Bilinear sampling
            # preserves thin linework as the view turns away from the front.
            u = np.clip(uv[:, 0]*(tw+1)-.5, 0., tw)
            v = np.clip(uv[:, 1]*(th+1)-.5, 0., th)
            x0, y0 = u.astype(np.int32), v.astype(np.int32)
            x1, y1 = np.minimum(x0+1, tw), np.minimum(y0+1, th)
            dx = (u - x0.astype(np.float32))[:,None]
            dy = (v - y0.astype(np.float32))[:,None]
            c0 = tex[y0, x0]*(1-dx) + tex[y0, x1]*dx
            c1 = tex[y1, x0]*(1-dx) + tex[y1, x1]*dx
            base_col = c0*(1-dy) + c1*dy
            if vcols is not None and mesh.texture_png.startswith(b"\xff\xd8"):
                sides = fn[indices, 1] >= -1e-9
                material = a*vcols[ia] + b*vcols[ib] + c*vcols[ic]
                base_col[sides] = material[sides]
        elif vcols is not None:
            base_col = a*vcols[ia] + b*vcols[ib] + c*vcols[ic]
        else:
            base_col = np.array([185.,195.,210.], dtype=np.float32)
        pixels[hit] = np.clip(base_col*lum, 0, 255).astype(np.uint8)

    return bytearray(fb.tobytes())


def visible_samples(sx, sy, sz, tris, zbuf, np, *, cull=True, cancel=None):
    """Yield visible samples including stable depth ties, reuse for geometry-only readback."""
    h, w = zbuf.shape
    a_idx, b_idx, c_idx = tris[:, 0], tris[:, 1], tris[:, 2]
    ax, ay, az = sx[a_idx], sy[a_idx], sz[a_idx]
    bx, by, bz = sx[b_idx], sy[b_idx], sz[b_idx]
    cx, cy, cz = sx[c_idx], sy[c_idx], sz[c_idx]
    area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    # Screen Y is flipped, so front-facing CCW in world has negative 2D area
    valid = np.flatnonzero(area < -1e-4 if cull else np.abs(area) > 1e-6)


    # Work in bounded batches of candidate pixels. A single face can cover
    # the frame, while dense reliefs have thousands of one-pixel faces.
    lo_x = np.maximum(0, np.floor(np.minimum(np.minimum(ax, bx), cx)[valid])).astype(np.int32)
    lo_y = np.maximum(0, np.floor(np.minimum(np.minimum(ay, by), cy)[valid])).astype(np.int32)
    hi_x = np.minimum(w-1, np.ceil(np.maximum(np.maximum(ax, bx), cx)[valid])).astype(np.int32)
    hi_y = np.minimum(h-1, np.ceil(np.maximum(np.maximum(ay, by), cy)[valid])).astype(np.int32)
    widths = np.maximum(0, hi_x - lo_x + 1)
    ends = np.cumsum(widths * np.maximum(0, hi_y - lo_y + 1), dtype=np.int64)
    starts = ends - widths * np.maximum(0, hi_y - lo_y + 1)
    depth = zbuf.ravel()
    batch = 98304
    total = int(ends[-1]) if len(ends) else 0
    if total > 180_000_000:
        raise ValueError("Projected surface has excessive overlap. Inspect fewer parts or use a smaller view.")
    for start in range(0, total, batch):
        if cancel is not None and cancel.is_set():
            raise ValueError("操作已取消。")
        samples = np.arange(start, min(start + batch, total), dtype=np.int64)
        face = np.searchsorted(ends, samples, side="right")
        offset = (samples - starts[face]).astype(np.int32)
        x = lo_x[face] + offset % widths[face]
        y = lo_y[face] + offset // widths[face]
        fx = x.astype(np.float32) + .5
        fy = y.astype(np.float32) + .5
        k = valid[face]
        inv = np.float32(1.) / area[k]
        w0 = ((bx[k]-fx)*(cy[k]-fy) - (by[k]-fy)*(cx[k]-fx)) * inv
        w1 = ((cx[k]-fx)*(ay[k]-fy) - (cy[k]-fy)*(ax[k]-fx)) * inv
        w2 = 1. - w0 - w1
        z = w0*az[k] + w1*bz[k] + w2*cz[k]
        pix = y*w + x
        eligible = np.flatnonzero((w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4) & (z > depth[pix]))
        if not eligible.size:
            continue
        # Stable z-buffer: a tie keeps the first submitted face, including
        # when two material primitives lie in the very same plane.
        np.maximum.at(depth, pix[eligible], z[eligible])
        winners = eligible[depth[pix[eligible]] == z[eligible]]
        _, first = np.unique(pix[winners], return_index=True)
        hit = winners[first]
        yield pix[hit], k[hit], w0[hit, None], w1[hit, None], w2[hit, None]


def png_bytes(width: int, height: int, rgb: bytearray) -> bytes:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _face_color(lum, front, material=None):
    if front:
        if material is not None:
            return bytes(round(255 * channel * (0.62 + 0.38 * lum)) for channel in material)
        channels = (70 + 150 * lum, 110 + 125 * lum, 150 + 100 * lum)
    else:
        channels = (120 + 135 * lum, 30 + 40 * lum, 120 + 135 * lum)
    return bytes(min(255, int(c)) for c in channels)


def _python_tile(mesh, view, size):
    _, pixels = _raster(mesh, view, size, size, colors=True)
    tile = bytearray(b"\xfa\xfa\xfc") * (size * size)
    for k, color in enumerate(pixels):
        if color is not None:
            tile[k * 3:k * 3 + 3] = color
    return tile


def contact_sheet(mesh: Mesh, size: int = 256, *, backend: str | None = None, show_back: bool = False, front=None) -> bytes:
    """2x2 PNG. The sculpt preset replaces the plan view with the rear."""
    from . import native_preview

    backend = backend or os.environ.get("REVON_3D_RENDERER", "auto")
    if backend not in ("auto", "python", "native"):
        raise ValueError("3D renderer must be auto, python or native")
    if front is not None:
        mesh = Mesh(mesh.vertices, mesh.triangles, list(mesh.colors),
                    [front.uv(x,z) for x,_,z in mesh.vertices], [], front.jpeg)
    use_rich = bool(mesh.texture_png) or bool(mesh.colors)
    draw = native_preview.load() if backend != "python" and not use_rich else None
    if backend == "native" and draw is None and not use_rich:
        raise RuntimeError("Native 3D preview is unavailable on this installation")
    size = max(64, min(1024, int(size)))
    W, H = size * 2 + 3, size * 2 + 3
    img = bytearray(b"\x9a\xa0\xaa") * (W * H)
    views = ("iso", "front", "right", "back") if show_back else ("iso", "front", "top", "right")
    tiles = None
    if draw is not None:
        tiles = native_preview.draw_tiles(draw, mesh, map(_basis, views), _norm((0.35, 0.25, 1.0)), size)
        if tiles is None and backend == "native":
            raise ValueError("Native 3D preview could not rasterize this mesh")
    for idx, view in enumerate(views):
        if tiles is not None:
            tile = tiles[idx]
        else:
            # Supersample the sculpt sheet to keep very narrow outlines and
            # diagonal lettering legible. Leave the CAD pixel contract intact.
            supersample = show_back and use_rich and size <= 512
            tile = _numpy_textured_tile(mesh, view, size*2 if supersample else size) if use_rich else None
            if supersample and tile is not None:
                from PIL import Image
                with Image.frombytes("RGB",(size*2,size*2),bytes(tile)) as hi:
                    tile = hi.resize((size,size),Image.Resampling.LANCZOS).tobytes()
            if tile is None:
                tile = _python_tile(mesh, view, size)
        ox = 1 + (idx % 2) * (size + 1)
        oy = 1 + (idx // 2) * (size + 1)
        for y in range(size):
            start = ((oy + y) * W + ox) * 3
            img[start:start + size * 3] = tile[y * size * 3:(y + 1) * size * 3]
    return png_bytes(W, H, img)


RAMP = " .:-=+*#%@"


def ascii_view(mesh: Mesh, view: str = "top", cols: int = 40) -> list[str]:
    """Height map in characters: blank = nothing there, '@' = nearest the viewer."""
    R, U, F = _basis(view)
    v = mesh.vertices
    if not v:
        return []
    xs = [dot(p, R) for p in v]
    ys = [dot(p, U) for p in v]
    span_x = max(max(xs) - min(xs), 1e-9)
    span_y = max(max(ys) - min(ys), 1e-9)
    rows = max(4, min(cols, int(round(cols * span_y / span_x / 2))))
    sub_x, sub_y = 2, 4
    depth, _ = _raster(mesh, view, cols * sub_x, rows * sub_y, margin=0)
    if all(d is None for d in depth):
        return []
    zs = [dot(p, F) for p in v]
    lo, hi = min(zs), max(zs)
    out = []
    for r in range(rows):
        line = []
        for c in range(cols):
            best = None
            hits = 0
            for dy in range(sub_y):
                for dx in range(sub_x):
                    d = depth[(r * sub_y + dy) * cols * sub_x + c * sub_x + dx]
                    if d is not None:
                        hits += 1
                        best = d if best is None else max(best, d)
            if best is None or hits * 2 < sub_x * sub_y:
                line.append(" ")
            else:
                t = (best - lo) / (hi - lo) if hi > lo else 1.0
                line.append(RAMP[1 + min(len(RAMP) - 2, int(t * (len(RAMP) - 1)))])
        out.append("".join(line).rstrip())
    return out
