"""General-purpose 4-view orthographic character turnaround -> 3D figurine engine for Blender 4.x.

Pure Blender + NumPy implementation (zero OpenCV/PIL/SciPy dependency inside Blender).
Handles arbitrary background colors (white, light grey, dark navy, pastel), auto-aligns
Front / Left / Back / Right views, preserves asymmetric raised arms/props, extracts a
silky-smooth watertight 3D mesh via bilinear SDF + anisotropic Z-smoothing + Surface Nets +
shrink-free Taubin smoothing, and paints 4-view C-infinity normal-weighted colors into
native GLB vertex colors (`Col`).
"""
from __future__ import annotations

from collections import deque
import json
import math
from pathlib import Path
import numpy as np
import bpy
import bmesh


def _load_image_topdown_rgb(image_path: str, *, with_size=False):
    """Load any image via Blender into top-down float32 RGB in [0, 1]."""
    img = bpy.data.images.load(str(Path(image_path).resolve()), check_existing=False)
    try:
        w, h = original = (int(img.size[0]), int(img.size[1]))
        if min(w,h)<16 or w*h>48_000_000:
            raise ValueError("Use a static reference with 16+ pixels per side and up to 48 megapixels.")
        # Only the temporary Blender datablock is scaled. A large contact
        # sheet must not allocate two full-resolution RGBA float arrays.
        if max(w,h)>2048:
            factor=2048/max(w,h)
            w,h=max(1,round(w*factor)),max(1,round(h*factor))
            img.scale(w,h)
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        rgba = px.reshape((h, w, 4))[::-1]
    finally:
        bpy.data.images.remove(img)
    # If image has real alpha transparency, composite over neutral mid-grey for RGB and return alpha
    has_alpha = float(rgba[:, :, 3].min()) < 0.95
    result=rgba[:, :, :3], (rgba[:, :, 3] if has_alpha else None)
    return (*result,original) if with_size else result


if __package__:
    from .view_sheet import _auto_detect_4_views, _border_fg_mask, validate_boxes
else:
    from view_sheet import _auto_detect_4_views, _border_fg_mask, validate_boxes


def _dilate_rgb_outward(rgb: np.ndarray, fg: np.ndarray, iters: int = 12) -> np.ndarray:
    """Pure-NumPy foreground color dilation into background (eliminates dark/white edge halos!)."""
    # Erode fg by 1px first so dark/white anti-aliased border pixels get replaced by pure interior color
    p = np.pad(fg, 1, mode='constant', constant_values=False)
    valid = fg & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    if not valid.any():
        valid = fg.copy()
    out = rgb.copy()
    for _ in range(iters):
        pv = np.pad(valid, 1, mode='constant', constant_values=False)
        pc = np.pad(out, ((1, 1), (1, 1), (0, 0)), mode='edge')
        cnt = (pv[:-2, 1:-1].astype(np.float32) + pv[2:, 1:-1].astype(np.float32)
               + pv[1:-1, :-2].astype(np.float32) + pv[1:-1, 2:].astype(np.float32))
        col_sum = (pc[:-2, 1:-1] * pv[:-2, 1:-1, None]
                   + pc[2:, 1:-1] * pv[2:, 1:-1, None]
                   + pc[1:-1, :-2] * pv[1:-1, :-2, None]
                   + pc[1:-1, 2:] * pv[1:-1, 2:, None])
        grow = (~valid) & (cnt > 0)
        if not grow.any():
            break
        out[grow] = col_sum[grow] / cnt[grow, None]
        valid[grow] = True
    return out


def _edt_1d(f: np.ndarray) -> np.ndarray:
    """Exact 1D squared Euclidean distance transform (Felzenszwalb & Huttenlocher) along axis 0."""
    n = f.shape[0]
    m = f.shape[1]
    out = np.empty_like(f)
    for col in range(m):
        fc = f[:, col]
        v = [0] * n
        z = [0.0] * (n + 1)
        k = 0
        v[0] = 0
        z[0] = -1e18
        z[1] = 1e18
        for q in range(1, n):
            fq = float(fc[q])
            while True:
                r = v[k]
                s = ((fq + q * q) - (float(fc[r]) + r * r)) / (2.0 * (q - r))
                if s <= z[k]:
                    k -= 1
                else:
                    break
            k += 1
            v[k] = q
            z[k] = s
            z[k + 1] = 1e18
        k = 0
        for q in range(n):
            while z[k + 1] < q:
                k += 1
            r = v[k]
            d = q - r
            out[q, col] = d * d + fc[r]
    return out


def _signed_dist_2d(fg: np.ndarray) -> np.ndarray:
    """Exact 2D signed Euclidean distance (positive inside fg, negative outside, in pixels)."""
    INF = 1e9
    # Distance to nearest False (inside distance)
    f_in = np.where(fg, INF, 0.0).astype(np.float32)
    d_in = np.sqrt(np.maximum(0.0, _edt_1d(_edt_1d(f_in).T).T))
    # Distance to nearest True (outside distance)
    f_out = np.where(fg, 0.0, INF).astype(np.float32)
    d_out = np.sqrt(np.maximum(0.0, _edt_1d(_edt_1d(f_out).T).T))
    return (d_in - d_out).astype(np.float32)


def _gauss_blur_2d(arr: np.ndarray, sig_x=0.8, sig_y=1.2) -> np.ndarray:
    out = arr.astype(np.float32, copy=True)
    for axis, sig in ((1, sig_x), (0, sig_y)):
        if sig <= 0.05:
            continue
        rad = max(1, int(round(sig * 2.5)))
        xs = np.arange(-rad, rad + 1, dtype=np.float32)
        ker = np.exp(-0.5 * (xs / sig) ** 2)
        ker /= ker.sum()
        pad_w = [(0, 0), (0, 0)]
        pad_w[axis] = (rad, rad)
        padded = np.pad(out, pad_w, mode='edge')
        res = np.zeros_like(out)
        for k_idx, w in enumerate(ker):
            sl = [slice(None), slice(None)]
            sl[axis] = slice(k_idx, k_idx + out.shape[axis])
            res += w * padded[tuple(sl)]
        out = res
    return out


def _gauss_blur_3d(vol: np.ndarray, sigmas=(0.95, 0.95, 1.80)) -> np.ndarray:
    out = vol.astype(np.float32, copy=True)
    for axis, sig in enumerate(sigmas):
        if sig <= 0.05:
            continue
        rad = max(1, int(round(sig * 2.5)))
        xs = np.arange(-rad, rad + 1, dtype=np.float32)
        ker = np.exp(-0.5 * (xs / sig) ** 2)
        ker /= ker.sum()
        pad_w = [(0, 0), (0, 0), (0, 0)]
        pad_w[axis] = (rad, rad)
        padded = np.pad(out, pad_w, mode='edge')
        res = np.zeros_like(out)
        for k_idx, w in enumerate(ker):
            sl = [slice(None), slice(None), slice(None)]
            sl[axis] = slice(k_idx, k_idx + out.shape[axis])
            res += w * padded[tuple(sl)]
        out = res
    return out


def _sample_2d_bilinear(field: np.ndarray, fx: np.ndarray, fy: np.ndarray) -> np.ndarray:
    h, w = field.shape
    fx = np.clip(fx, 0.0, w - 1.001)
    fy = np.clip(fy, 0.0, h - 1.001)
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    dx = (fx - x0)[:, None]
    dy = (fy - y0)[None, :]
    f00 = field[np.ix_(y0, x0)].T
    f10 = field[np.ix_(y0, x0 + 1)].T
    f01 = field[np.ix_(y0 + 1, x0)].T
    f11 = field[np.ix_(y0 + 1, x0 + 1)].T
    return (f00 * (1.0 - dx) * (1.0 - dy) + f10 * dx * (1.0 - dy)
            + f01 * (1.0 - dx) * dy + f11 * dx * dy).astype(np.float32)


def _sample_rgb_bilinear(img_rgb: np.ndarray, fx: np.ndarray, fy: np.ndarray) -> np.ndarray:
    h, w, _ = img_rgb.shape
    fx = np.clip(fx, 0.0, w - 1.001)
    fy = np.clip(fy, 0.0, h - 1.001)
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    dx = (fx - x0)[:, None]
    dy = (fy - y0)[:, None]
    c00 = img_rgb[y0, x0]
    c10 = img_rgb[y0, x0 + 1]
    c01 = img_rgb[y0 + 1, x0]
    c11 = img_rgb[y0 + 1, x0 + 1]
    return (c00 * (1 - dx) * (1 - dy) + c10 * dx * (1 - dy)
            + c01 * (1 - dx) * dy + c11 * dx * dy)


def _resize_bilinear_rgb_and_mask(rgb: np.ndarray, fg: np.ndarray, out_h: int, out_w: int):
    in_h, in_w = fg.shape
    if in_h == out_h and in_w == out_w:
        return rgb, fg
    ys = np.linspace(0.0, in_h - 1.001, out_h, dtype=np.float32)
    xs = np.linspace(0.0, in_w - 1.001, out_w, dtype=np.float32)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    dy = (ys - y0)[:, None, None]
    dx = (xs - x0)[None, :, None]
    c00 = rgb[np.ix_(y0, x0)]
    c10 = rgb[np.ix_(y0, x0 + 1)]
    c01 = rgb[np.ix_(y0 + 1, x0)]
    c11 = rgb[np.ix_(y0 + 1, x0 + 1)]
    rgb_out = c00 * (1 - dx) * (1 - dy) + c10 * dx * (1 - dy) + c01 * (1 - dx) * dy + c11 * dx * dy
    fg_f = fg.astype(np.float32)
    f00 = fg_f[np.ix_(y0, x0)]
    f10 = fg_f[np.ix_(y0, x0 + 1)]
    f01 = fg_f[np.ix_(y0 + 1, x0)]
    f11 = fg_f[np.ix_(y0 + 1, x0 + 1)]
    dy2, dx2 = (ys - y0)[:, None], (xs - x0)[None, :]
    fg_out = (f00 * (1 - dx2) * (1 - dy2) + f10 * dx2 * (1 - dy2)
              + f01 * (1 - dx2) * dy2 + f11 * dx2 * dy2) >= 0.5
    return rgb_out.astype(np.float32), fg_out


def _smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    h = np.clip(0.5 + 0.5 * (b - a) / np.maximum(k, 1e-6), 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def _smax(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    return -_smin(-a, -b, k)


def _resolve_saddles(sdf):
    """A 2x2 checkerboard would give a surface-net edge four incident faces."""
    repaired = 0
    for _ in range(8):
        prior = repaired
        for axis in range(3):
            planes = np.moveaxis(sdf, axis, 0)
            inside = planes > 0
            a, b = inside[:, :-1, :-1], inside[:, :-1, 1:]
            c, d = inside[:, 1:, :-1], inside[:, 1:, 1:]
            for k, y, x in zip(*np.nonzero((a == d) & (b == c) & (a != b))):
                block = planes[k, y:y+2, x:x+2]
                if (block > 0).sum() != 2:
                    continue
                # Grow into the less certain outside sample. Only one direction
                # of change is allowed to avoid toggling between adjacent faces.
                candidates = np.where(block <= 0, block, -np.inf)
                row, col = divmod(int(candidates.argmax()), 2)
                block[row, col] = max(.04, min(.25, -float(block[row, col])))
                repaired += 1
        if repaired == prior:
            break
    return repaired


def _projection_score(points, faces, expected, registration=None):
    """Rasterize the final surface in the original registration, without refitting."""
    mask = np.zeros_like(expected, dtype=bool)
    h, w = mask.shape
    for start in range(0, len(faces), 4096):
        tri = points[faces[start:start+4096]]
        lo = np.maximum(np.ceil(tri.min(axis=1)).astype(np.int32), 0)
        hi = np.minimum(np.floor(tri.max(axis=1)).astype(np.int32), [w-1, h-1])
        span = np.maximum(hi-lo+1, 0)
        count = span[:, 0]*span[:, 1]
        ids = np.repeat(np.arange(len(tri)), count)
        if ids.size == 0:
            continue
        offsets = np.arange(len(ids)) - (count.cumsum()-count)[ids]
        x = lo[ids,0] + offsets % span[ids,0]
        y = lo[ids,1] + offsets // span[ids,0]
        a, b, c = tri[ids].transpose(1, 0, 2)
        signs = []
        for u, v in ((a,b), (b,c), (c,a)):
            signs.append((x-u[:,0])*(v[:,1]-u[:,1]) - (y-u[:,1])*(v[:,0]-u[:,0]))
        covered = (np.min(signs, axis=0) >= -1e-5) | (np.max(signs, axis=0) <= 1e-5)
        mask[y[covered],x[covered]] = True
    both = int(np.count_nonzero(expected & mask))
    score = dict(iou=round(both / max(1, int(np.count_nonzero(expected | mask))), 5),
                 coverage=round(both / max(1, int(expected.sum())), 5))
    if registration and (expected != mask).any():
        # Find the densest disagreement window, mapped to the original sheet.
        origin, gain, crop = registration
        k = max(6, min(h,w)//12)
        sums = np.pad((expected != mask).astype(np.int32), ((1,0),(1,0))).cumsum(0).cumsum(1)
        errors = sums[k:,k:] - sums[:-k,k:] - sums[k:,:-k] + sums[:-k,:-k]
        y,x = np.unravel_index(errors.argmax(),errors.shape)
        corners = (np.array([[x,y],[x+k,y+k]]) - origin)*gain + crop[:2]
        score["review_xyxy"] = np.rint(np.clip(corners,crop[:2],crop[2:])).astype(int).ravel().tolist()
        selection = np.s_[y:y+k,x:x+k]
        score["review"] = "missing" if expected[selection].sum() > mask[selection].sum() else "extra"
    return score


def _surface_nets(sdf: np.ndarray, x_coords: np.ndarray, y_coords: np.ndarray, z_coords: np.ndarray):
    nx, ny, nz = sdf.shape
    pos = ((sdf[:-1, :-1, :-1] > 0).astype(np.int8) + (sdf[1:, :-1, :-1] > 0)
           + (sdf[:-1, 1:, :-1] > 0) + (sdf[1:, 1:, :-1] > 0)
           + (sdf[:-1, :-1, 1:] > 0) + (sdf[1:, :-1, 1:] > 0)
           + (sdf[:-1, 1:, 1:] > 0) + (sdf[1:, 1:, 1:] > 0))
    active = (pos > 0) & (pos < 8)
    ax, ay, az = np.where(active)
    n_verts = len(ax)
    cell_vid = np.full((nx - 1, ny - 1, nz - 1), -1, dtype=np.int32)
    cell_vid[ax, ay, az] = np.arange(n_verts, dtype=np.int32)

    edges = [
        ((0,0,0),(1,0,0)), ((0,1,0),(1,1,0)), ((0,0,1),(1,0,1)), ((0,1,1),(1,1,1)),
        ((0,0,0),(0,1,0)), ((1,0,0),(1,1,0)), ((0,0,1),(0,1,1)), ((1,0,1),(1,1,1)),
        ((0,0,0),(0,0,1)), ((1,0,0),(1,0,1)), ((0,1,0),(0,1,1)), ((1,1,0),(1,1,1)),
    ]
    v_sum = np.zeros((n_verts, 3), dtype=np.float64)
    v_cnt = np.zeros(n_verts, dtype=np.float64)
    for (dx0, dy0, dz0), (dx1, dy1, dz1) in edges:
        va = sdf[ax + dx0, ay + dy0, az + dz0]
        vb = sdf[ax + dx1, ay + dy1, az + dz1]
        cross = (va > 0) != (vb > 0)
        if not np.any(cross):
            continue
        denom = va[cross] - vb[cross]
        t_c = np.clip(va[cross] / np.where(np.abs(denom) > 1e-9, denom, 1e-9), 0.0, 1.0)
        idx = np.where(cross)[0]
        v_sum[idx, 0] += (1.0 - t_c) * x_coords[ax[idx] + dx0] + t_c * x_coords[ax[idx] + dx1]
        v_sum[idx, 1] += (1.0 - t_c) * y_coords[ay[idx] + dy0] + t_c * y_coords[ay[idx] + dy1]
        v_sum[idx, 2] += (1.0 - t_c) * z_coords[az[idx] + dz0] + t_c * z_coords[az[idx] + dz1]
        v_cnt[idx] += 1.0

    verts = (v_sum / np.maximum(v_cnt[:, None], 1.0)).astype(np.float32)

    faces = []
    # X edges
    va, vb = sdf[:-1, 1:-1, 1:-1], sdf[1:, 1:-1, 1:-1]
    ex, ey, ez = np.where((va > 0) != (vb > 0))
    ey1, ez1 = ey + 1, ez + 1
    q0, q1, q2, q3 = cell_vid[ex, ey1-1, ez1-1], cell_vid[ex, ey1, ez1-1], cell_vid[ex, ey1, ez1], cell_vid[ex, ey1-1, ez1]
    valid = (q0 >= 0) & (q1 >= 0) & (q2 >= 0) & (q3 >= 0)
    sign = va[ex, ey, ez] > 0
    for i in np.where(valid)[0]:
        faces.append((int(q0[i]), int(q1[i]), int(q2[i]), int(q3[i])) if sign[i] else (int(q0[i]), int(q3[i]), int(q2[i]), int(q1[i])))
    # Y edges
    va, vb = sdf[1:-1, :-1, 1:-1], sdf[1:-1, 1:, 1:-1]
    ex, ey, ez = np.where((va > 0) != (vb > 0))
    ex1, ez1 = ex + 1, ez + 1
    q0, q1, q2, q3 = cell_vid[ex1-1, ey, ez1-1], cell_vid[ex1-1, ey, ez1], cell_vid[ex1, ey, ez1], cell_vid[ex1, ey, ez1-1]
    valid = (q0 >= 0) & (q1 >= 0) & (q2 >= 0) & (q3 >= 0)
    sign = va[ex, ey, ez] > 0
    for i in np.where(valid)[0]:
        faces.append((int(q0[i]), int(q1[i]), int(q2[i]), int(q3[i])) if sign[i] else (int(q0[i]), int(q3[i]), int(q2[i]), int(q1[i])))
    # Z edges
    va, vb = sdf[1:-1, 1:-1, :-1], sdf[1:-1, 1:-1, 1:]
    ex, ey, ez = np.where((va > 0) != (vb > 0))
    ex1, ey1 = ex + 1, ey + 1
    q0, q1, q2, q3 = cell_vid[ex1-1, ey1-1, ez], cell_vid[ex1, ey1-1, ez], cell_vid[ex1, ey1, ez], cell_vid[ex1-1, ey1, ez]
    valid = (q0 >= 0) & (q1 >= 0) & (q2 >= 0) & (q3 >= 0)
    sign = va[ex, ey, ez] > 0
    for i in np.where(valid)[0]:
        faces.append((int(q0[i]), int(q1[i]), int(q2[i]), int(q3[i])) if sign[i] else (int(q0[i]), int(q3[i]), int(q2[i]), int(q1[i])))
    return verts, faces


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, np.power(np.clip((c + 0.055) / 1.055, 0.0, 1.0), 2.4))


def _camera_texture(mesh,name,raw_views,registration,xy_maps,weights):
    """Use high resolution source texels only on coherent, face-on patches.

    The smooth colour field remains on grazing faces and transitions, where
    a planar projection would smear. Only the four foregrounds are packed.
    """
    names=("front","left","back","right")
    widths=[raw_views[k][1].shape[1] for k in names]
    heights=[raw_views[k][1].shape[0] for k in names]
    scale=min(1.,1016./max(max(widths),max(heights)))
    tw,th=round(max(widths)*scale)+8,round(max(heights)*scale)+8
    atlas=np.zeros((2*th,2*tw,4),dtype=np.float32)
    atlas[:,:,3]=1.
    count=len(mesh.polygons)
    first=np.empty(count,dtype=np.int32)
    mesh.polygons.foreach_get("loop_start",first)
    ids=np.empty(len(mesh.loops),dtype=np.int32)
    mesh.loops.foreach_get("vertex_index",ids)
    n=np.diff(np.r_[first,len(ids)])
    w=np.stack(weights,axis=1)
    w/=np.maximum(1e-9,w.sum(axis=1,keepdims=True))
    avg=np.add.reduceat(w[ids],first,axis=0)/n[:,None]
    camera=avg.argmax(axis=1)
    painted=np.zeros(count,dtype=np.int32)
    uv=np.zeros((len(ids),2),dtype=np.float32)
    for i,view in enumerate(names):
        rgb,fg=raw_views[view][:2]
        h,w=fg.shape
        aw,ah=max(1,round(w*scale)),max(1,round(h*scale))
        if (aw,ah)!=(w,h):
            rgb,fg=_resize_bilinear_rgb_and_mask(rgb,fg,ah,aw)
        tile=_dilate_rgb_outward(np.where(fg[:,:,None],rgb,0.),fg,iters=5)
        l=4+(i%2)*tw
        b=4+(i//2)*th
        atlas[b:b+ah,l:l+aw,:3]=tile[::-1]
        (dx,dy),(gx,gy),_=registration[view]
        cx,cy=xy_maps[view]
        u=(cx-dx)*gx*(aw-1)/max(1,w-1)
        v=(cy-dy)*gy*(ah-1)/max(1,h-1)
        valid=(u>=0)&(v>=0)&(u<aw-.5)&(v<ah-.5)
        valid &= fg[np.clip(np.rint(v).astype(int),0,ah-1),np.clip(np.rint(u).astype(int),0,aw-1)]
        on_face=(camera==i)&(avg[:,i]>.89)&np.logical_and.reduceat(valid[ids],first)
        painted[on_face]=1
        loops=np.repeat(on_face,n)
        uv[loops,0]=(l+.5+u[ids[loops]])/(2*tw)
        uv[loops,1]=(b+ah-.5-v[ids[loops]])/(2*th)
    if not painted.any():
        return {}
    tex=bpy.data.images.new(name+"_views",width=2*tw,height=2*th,alpha=False)
    tex.pixels.foreach_set(atlas.ravel())
    tex.file_format='PNG'
    tex.update()
    tex.pack()
    attr=mesh.uv_layers.new(name="ReferenceUV")
    attr.data.foreach_set("uv",uv.ravel())
    mat=bpy.data.materials.new(name+"_detail")
    mat.use_nodes=True
    shader=mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Roughness"].default_value=.46
    if "Specular IOR Level" in shader.inputs:
        shader.inputs["Specular IOR Level"].default_value=.28
    image=mat.node_tree.nodes.new("ShaderNodeTexImage")
    image.image=tex
    image.extension="EXTEND"
    mat.node_tree.links.new(image.outputs["Color"],shader.inputs["Base Color"])
    mesh.materials.append(mat)
    # A contiguous height split keeps large texture primitives below the
    # unsigned-short index limit. Sections share a single image. No vertex
    # or UV is quantized, and the mesh remains connected in Blender.
    groups=painted.copy()
    textured=np.flatnonzero(painted)
    if len(textured)>51500:
        zz=np.empty(len(mesh.vertices)*3,dtype=np.float32)
        mesh.vertices.foreach_get("co",zz)
        mid=np.add.reduceat(zz.reshape(-1,3)[ids,2],first)/n
        seq=textured[np.argsort(mid[textured],kind="stable")]
        for index,chunk in enumerate(np.array_split(seq,int(np.ceil(len(seq)/44500))),1):
            if index>1:
                mesh.materials.append(mat.copy())
            groups[chunk]=index
    mesh.polygons.foreach_set("material_index",groups)
    # Some GLB exporters include COLOR_0 on both materials. A white factor
    # on textured corners prevents multiplying the photo by itself.
    col=mesh.color_attributes["Col"]
    original=np.empty(len(mesh.vertices)*4,dtype=np.float32)
    col.data.foreach_get("color",original)
    mesh.color_attributes.remove(col)
    color=mesh.color_attributes.new(name="Col",type="FLOAT_COLOR",domain="CORNER")
    rgba=original.reshape(-1,4)[ids]
    rgba[np.repeat(painted.astype(bool),n),:3]=1.
    color.data.foreach_set("color",rgba.ravel())
    mesh.update()
    return dict(texture_size_px=[2*tw,2*th],textured_faces=int(painted.sum()),faces=count)


def make_turnaround_4view_figurine(
    name: str,
    image_path: str,
    view_boxes_px: dict | None = None,
    target_height_m: float = 0.150,
    bg_tol: float = 0.095,
    canvas_h: int = 380,
    smooth_k: float = 6.0,
    left_faces: str = "left",
    asymmetric_front_prop: bool = True,
):
    """Build a watertight, silky-smooth, 4-view-textured 3D figurine from a 4-view turnaround sheet!

    - `view_boxes_px`: optional dict `{"front":(x0,y0,x1,y1), "left":..., "back":..., "right":...}`.
      If omitted, automatically detects the 4 character views arranged left-to-right!
    - `left_faces`: `"left"` (standard Chinese/anime sheet: 左视图 faces left, 右视图 faces right)
      or `"right"`.
    - `asymmetric_front_prop`: if True, preserves asymmetric Front-only props (like a raised torch/weapon
      that wasn't drawn in neutral side views) as clean 3D cylindrical volumes!
    - Returns the created Blender mesh object (with native GLB vertex colors `Col`).
    """
    if (not math.isfinite(target_height_m) or target_height_m <= 0 or not 96 <= canvas_h <= 1024
            or left_faces not in ("left", "right") or not 0 < bg_tol < 1 or not 0 <= smooth_k <= 30):
        raise ValueError("Invalid height, view orientation or reconstruction parameters.")
    full_rgb, full_alpha, original_size = _load_image_topdown_rgb(image_path,with_size=True)
    gain_x=original_size[0]/full_rgb.shape[1]
    gain_y=original_size[1]/full_rgb.shape[0]
    if view_boxes_px is None:
        view_boxes_px = _auto_detect_4_views(full_rgb, full_alpha, bg_tol=bg_tol)
    else:
        view_boxes_px=validate_boxes(view_boxes_px,original_size)
        view_boxes_px={k:[round(p/g) for p,g in zip(v,(gain_x,gain_y,gain_x,gain_y))]
                       for k,v in view_boxes_px.items()}
    view_boxes_px = validate_boxes(view_boxes_px,(full_rgb.shape[1],full_rgb.shape[0]))

    # Extract each crop, compute clean foreground mask, find foot baseline & leg center-of-mass
    raw_views = {}
    fg_heights = []
    fg_widths = []
    for vname in ("front", "left", "back", "right"):
        if vname not in view_boxes_px or len(view_boxes_px[vname]) != 4:
            raise ValueError(f"Missing crop for {vname}.")
        x0, y0, x1, y1 = [int(round(v)) for v in view_boxes_px[vname]]
        if not (0 <= x0 < x1 <= full_rgb.shape[1] and 0 <= y0 < y1 <= full_rgb.shape[0]):
            raise ValueError(f"Invalid {vname} crop for this sheet.")
        crop_rgb = full_rgb[y0:y1, x0:x1]
        crop_a = full_alpha[y0:y1, x0:x1] if full_alpha is not None else None
        fg = _border_fg_mask(crop_rgb, crop_a, bg_tol=bg_tol)
        ys, xs = np.where(fg)
        if len(ys) == 0:
            raise ValueError(f"Empty foreground mask detected for turnaround view '{vname}' box={view_boxes_px[vname]}")
        fy0, fy1 = int(ys.min()), int(ys.max())
        fx0, fx1 = int(xs.min()), int(xs.max())
        fh = max(1, fy1 - fy0 + 1)
        fw = max(1, fx1 - fx0 + 1)
        # Initial body center X from symmetric head/upper-torso band (18%..42% from top, immune to two-boot median jump & low tails!)
        head_mask = (ys >= (fy0 + int(fh * 0.18))) & (ys <= (fy0 + int(fh * 0.42)))
        if np.any(head_mask):
            hxs = xs[head_mask]
            cx_body = 0.5 * (float(np.percentile(hxs, 8)) + float(np.percentile(hxs, 92)))
        else:
            cx_body = 0.5 * (fx0 + fx1)
        raw_views[vname] = (crop_rgb, fg, fy0, fy1, fx0, fx1, cx_body)
        fg_heights.append(fh)
        fg_widths.append(fw)

    # Normalize all 4 views onto a common aligned canvas (CW x CH)
    # Use median height of left/back/right as body reference height so raised front torch doesn't shrink body
    ref_h = float(np.median(fg_heights[1:]))
    CH = int(canvas_h)
    pad_bot = 10
    pad_top = 18
    usable_h = CH - pad_bot - pad_top
    # Allow slight headroom if Front is taller (e.g. raised torch)
    max_h = float(max(fg_heights))
    px_scale = usable_h / max(max_h, ref_h)
    half_extent = max(max(cx-x0,x1-cx) for _,_,_,_,x0,x1,cx in raw_views.values())
    CW = max(220, int(round(max(fg_widths) * px_scale * 1.45)), int(2.2*half_extent*px_scale)+64)
    if CW % 2 == 1:
        CW += 1
    if CW > 3072 or CW*CH > 2_100_000:
        raise ValueError("Turnaround aspect ratio exceeds analysis budget. Check the four source crops.")

    aligned_rgb = {}
    aligned_fg = {}
    registration = {}
    cx_canvas = (CW - 1) * 0.5
    y_bot_canvas = CH - pad_bot

    for vname in ("front", "left", "back", "right"):
        crop_rgb, fg, fy0, fy1, fx0, fx1, cx_body = raw_views[vname]
        ch_in, cw_in = fg.shape
        # Rescale crop to common pixel scale (also normalizes tiny ±3% height drift between views)
        v_h = fy1 - fy0 + 1
        # Keep a raised object above the body, without shortening its owner.
        normalize = abs(v_h - ref_h)/ref_h < .02
        extra_s = ref_h/v_h if normalize else 1.
        s_eff = px_scale * extra_s
        nw = max(8, int(round(cw_in * s_eff)))
        nh = max(8, int(round(ch_in * s_eff)))
        if nw*nh > 4_000_000:
            raise ValueError(f"Foreground of {vname} is too small. Use a tighter view box.")
        r_rgb, r_fg = _resize_bilinear_rgb_and_mask(crop_rgb, fg, nh, nw)
        r_rgb_clean = _dilate_rgb_outward(r_rgb, r_fg, iters=12)

        cx_r = cx_body * (nw-1) / max(1, cw_in-1)
        yb_r = fy1 * (nh-1) / max(1, ch_in-1)
        dx = int(round(cx_canvas - cx_r))
        dy = int(round(y_bot_canvas - yb_r))
        registration[vname] = ([dx,dy],[(cw_in-1)/(nw-1),(ch_in-1)/(nh-1)],list(view_boxes_px[vname]))

        c_rgb = np.zeros((CH, CW, 3), dtype=np.float32)
        c_fg = np.zeros((CH, CW), dtype=bool)
        sx0 = max(0, -dx); sy0 = max(0, -dy)
        dx0 = max(0, dx);  dy0 = max(0, dy)
        cw_cp = min(nw - sx0, CW - dx0)
        ch_cp = min(nh - sy0, CH - dy0)
        if cw_cp > 0 and ch_cp > 0:
            c_rgb[dy0:dy0 + ch_cp, dx0:dx0 + cw_cp] = r_rgb_clean[sy0:sy0 + ch_cp, sx0:sx0 + cw_cp]
            c_fg[dy0:dy0 + ch_cp, dx0:dx0 + cw_cp] = r_fg[sy0:sy0 + ch_cp, sx0:sx0 + cw_cp]
        # Dilate once more across full canvas so out-of-crop queries still sample nearest edge color
        c_rgb = _dilate_rgb_outward(c_rgb, c_fg, iters=10)
        aligned_rgb[vname] = c_rgb
        aligned_fg[vname] = c_fg

    # Sub-pixel-accurate horizontal cross-correlation alignment:
    # Maximize silhouette IoU between Front <-> Back[:, ::-1] and Left <-> Right[:, ::-1]!
    def _best_shift_x(ref_fg: np.ndarray, mov_fg: np.ndarray, max_shift: int = 28) -> int:
        best_dx, best_score = 0, -1.0
        area = float(ref_fg.sum() + mov_fg.sum())
        for dx in range(-max_shift, max_shift + 1):
            if dx >= 0:
                a, b = ref_fg[:, dx:], mov_fg[:, :CW - dx]
            else:
                a, b = ref_fg[:, :CW + dx], mov_fg[:, -dx:]
            inter = float(np.logical_and(a, b).sum())
            union = area - inter + 1e-6
            iou = inter / union
            if iou > best_score:
                best_score = iou
                best_dx = dx
        return best_dx

    def _shift_x(arr: np.ndarray, dx: int, fill=0):
        if dx == 0:
            return arr
        out = np.full_like(arr, fill)
        if dx > 0:
            out[:, dx:] = arr[:, :-dx]
        else:
            out[:, :dx] = arr[:, -dx:]
        return out

    # Align Back (mirrored) to Front; note shifting mirrored back by +dx == shifting unmirrored back by -dx
    dx_b = _best_shift_x(aligned_fg["front"], aligned_fg["back"][:, ::-1], max_shift=28)
    if dx_b != 0:
        registration["back"][0][0] -= dx_b
        aligned_fg["back"] = _shift_x(aligned_fg["back"], -dx_b, fill=False)
        aligned_rgb["back"] = _dilate_rgb_outward(_shift_x(aligned_rgb["back"], -dx_b, fill=0.0), aligned_fg["back"], iters=8)

    # Align Right (mirrored) to Left
    dx_r = _best_shift_x(aligned_fg["left"], aligned_fg["right"][:, ::-1], max_shift=28)
    if dx_r != 0:
        registration["right"][0][0] -= dx_r
        aligned_fg["right"] = _shift_x(aligned_fg["right"], -dx_r, fill=False)
        aligned_rgb["right"] = _dilate_rgb_outward(_shift_x(aligned_rgb["right"], -dx_r, fill=0.0), aligned_fg["right"], iters=8)

    # Compute smooth 2D exact signed distance fields
    sd_f = _gauss_blur_2d(_signed_dist_2d(aligned_fg["front"]), sig_x=0.7, sig_y=1.1)
    sd_b = _gauss_blur_2d(_signed_dist_2d(aligned_fg["back"][:, ::-1]), sig_x=0.7, sig_y=1.1)
    if left_faces == "left":
        sd_l = _gauss_blur_2d(_signed_dist_2d(aligned_fg["left"]), sig_x=0.7, sig_y=1.1)
        sd_r = _gauss_blur_2d(_signed_dist_2d(aligned_fg["right"][:, ::-1]), sig_x=0.7, sig_y=1.1)
    else:
        sd_l = _gauss_blur_2d(_signed_dist_2d(aligned_fg["left"][:, ::-1]), sig_x=0.7, sig_y=1.1)
        sd_r = _gauss_blur_2d(_signed_dist_2d(aligned_fg["right"]), sig_x=0.7, sig_y=1.1)

    sd_xz_body = 0.52 * sd_f + 0.48 * sd_b
    # Preserve clearly visible negative space in a primary view instead of
    # allowing the opposite drawing to completely close it.
    if asymmetric_front_prop:
        sd_xz_body = np.minimum(sd_xz_body,sd_f+2.4)
    sd_yz_body = 0.50 * sd_l + 0.50 * sd_r

    # World bounds in metres
    ys_all = np.where(aligned_fg["front"] | aligned_fg["back"])[0]
    total_h_px = max(10.0, float(y_bot_canvas - ys_all.min()))
    scale = target_height_m / total_h_px

    xs_xz = np.where(aligned_fg["front"] | aligned_fg["back"][:, ::-1])[1]
    xs_yz = np.where(aligned_fg["left"] | aligned_fg["right"][:, ::-1])[1]
    if left_faces == "right":
        xs_yz = CW - 1 - xs_yz
    x_min_m = (float(xs_xz.min()) - cx_canvas - 8.0) * scale
    x_max_m = (float(xs_xz.max()) - cx_canvas + 8.0) * scale
    y_min_m = (float(xs_yz.min()) - cx_canvas - 8.0) * scale
    y_max_m = (float(xs_yz.max()) - cx_canvas + 8.0) * scale
    z_min_m = -6.0 * scale
    z_max_m = target_height_m + 8.0 * scale

    span_x = x_max_m - x_min_m
    span_y = y_max_m - y_min_m
    span_z = z_max_m - z_min_m
    NZ = 240
    NX = max(72, min(168, int(round(NZ * (span_x / span_z) * 1.12))))
    NY = max(64, min(144, int(round(NZ * (span_y / span_z) * 1.12))))

    x_coords = np.linspace(x_min_m, x_max_m, NX, dtype=np.float32)
    y_coords = np.linspace(y_min_m, y_max_m, NY, dtype=np.float32)
    z_coords = np.linspace(z_min_m, z_max_m, NZ, dtype=np.float32)

    fx = x_coords / scale + cx_canvas
    fy = y_coords / scale + cx_canvas
    fz = y_bot_canvas - z_coords / scale

    sd_xz_2d = _sample_2d_bilinear(sd_xz_body, fx, fz)   # (NX, NZ)
    sd_f_2d = _sample_2d_bilinear(sd_f, fx, fz)          # (NX, NZ)
    sd_b_2d = _sample_2d_bilinear(sd_b, fx, fz)          # (NX, NZ)
    sd_yz_2d = _sample_2d_bilinear(sd_yz_body, fy, fz)   # (NY, NZ)

    # The rounding radius follows the narrower projection at each height.
    # A fixed radius flattens thin tips and leaves broad areas box-shaped.
    clearance=np.maximum(0.,np.minimum(sd_xz_2d.max(axis=0),sd_yz_2d.max(axis=0)))
    radius=np.clip(clearance*.96,1.1,31.)*(smooth_k/6.)
    sdf_body=_smin(sd_xz_2d[:,None,:],sd_yz_2d[None,:,:],k=radius[None,None,:])

    # Automatically preserve large asymmetric Front-only props (e.g. raised arm/torch/staff not in Back/Side),
    # while ignoring tiny drawing differences (<220 px^2) on symmetric A-pose characters!
    asym_2d_mask = np.zeros_like(sd_f, dtype=bool)
    if asymmetric_front_prop:
        cand_px = (sd_f > 1.5) & (sd_b < -5.5)
        if np.any(cand_px):
            # Keep only large connected asymmetric components (>220 px^2)
            ch_m, cw_m = cand_px.shape
            vis = np.zeros((ch_m, cw_m), dtype=bool)
            for y in range(ch_m):
                for x in range(cw_m):
                    if cand_px[y, x] and not vis[y, x]:
                        q = deque([(y, x)])
                        vis[y, x] = True
                        pts = []
                        while q:
                            cy, cx = q.popleft()
                            pts.append((cy, cx))
                            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                                ny, nx = cy + dy, cx + dx
                                if 0 <= ny < ch_m and 0 <= nx < cw_m and cand_px[ny, nx] and not vis[ny, nx]:
                                    vis[ny, nx] = True
                                    q.append((ny, nx))
                        # Disagreement caused by a slightly wider hairstyle
                        # must not turn a whole side into a front-facing prop.
                        if (len(pts) >= max(36,round(220*(CH/380.)**2)) and
                                max(-sd_b[j,i] for j,i in pts) > .052*CH):
                            for py_i, px_i in pts:
                                asym_2d_mask[py_i, px_i] = True
        if np.any(asym_2d_mask):
            # The seed deliberately stops before the shared silhouette. Grow
            # it back through foreground only, so an arm reaches its shoulder
            # without a straight bridge through empty space to a nearer crown.
            front_support = sd_f > .05
            for _ in range(max(6, round(18*CH/380))):
                padded = np.pad(asym_2d_mask,1)
                grow = (padded[1:-1,:-2] | padded[1:-1,2:] |
                        padded[:-2,1:-1] | padded[2:,1:-1])
                asym_2d_mask |= grow & front_support
            distance = _signed_dist_2d(asym_2d_mask)
            prop_sd = _sample_2d_bilinear(distance,fx,fz)
            radius = np.minimum(np.maximum(sd_f_2d,.0)*1.1,18.)
            y_px = y_coords[None, :, None] / scale
            # Estimate a shallow front depth, not the full torso depth.
            sdf_prop = _smin(prop_sd[:,None,:],radius[:,None,:]-np.abs(y_px+6.),k=1.4)
            sdf = _smax(sdf_body, sdf_prop, k=2.0)
        else:
            sdf = sdf_body
    else:
        sdf = sdf_body

    # Anisotropic 3D Gaussian blur (slightly stronger along Z -> melts horizontal ledges cleanly!)
    sdf = _gauss_blur_3d(sdf, sigmas=(0.59, 0.59, .83))
    for axis in range(3):
        edge = np.moveaxis(sdf, axis, 0)
        edge[0] = edge[-1] = -1.0
    repaired = _resolve_saddles(sdf)

    verts, faces = _surface_nets(sdf, x_coords, y_coords, z_coords)
    if not faces:
        raise ValueError("No shared 3D volume could be reconstructed from the four views.")

    mesh = bpy.data.meshes.new(f"{name}Mesh")
    mesh.from_pydata(verts.tolist(), [], faces)
    mesh.update()

    # Shrink-free Taubin smoothing (alternating +lambda / -mu keeps thin ears/antennae crisp & eliminates ripples!)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for _ in range(3):
        bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=0.42, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=-0.40, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=0.25, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    for poly in mesh.polygons:
        poly.use_smooth = True

    # Read smoothed vertex positions & normals
    n_v = len(mesh.vertices)
    v_co = np.empty(n_v * 3, dtype=np.float32)
    v_no = np.empty(n_v * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", v_co)
    mesh.vertices.foreach_get("normal", v_no)
    v_co = v_co.reshape((n_v, 3))
    v_no = v_no.reshape((n_v, 3))

    vx, vy, vz = v_co[:, 0], v_co[:, 1], v_co[:, 2]
    nx_v, ny_v, nz_v = v_no[:, 0], v_no[:, 1], v_no[:, 2]

    py_z = y_bot_canvas - vz / scale
    c_f = _sample_rgb_bilinear(aligned_rgb["front"], cx_canvas + vx / scale, py_z)
    c_b = _sample_rgb_bilinear(aligned_rgb["back"], cx_canvas - vx / scale, py_z)
    if left_faces == "left":
        c_l = _sample_rgb_bilinear(aligned_rgb["left"], cx_canvas + vy / scale, py_z)
        c_r = _sample_rgb_bilinear(aligned_rgb["right"], cx_canvas - vy / scale, py_z)
    else:
        c_l = _sample_rgb_bilinear(aligned_rgb["left"], cx_canvas - vy / scale, py_z)
        c_r = _sample_rgb_bilinear(aligned_rgb["right"], cx_canvas + vy / scale, py_z)

    # C-infinity smooth normal + gentle radial direction blend (zero horizontal band jumps!)
    r_xy = np.sqrt(vx * vx + vy * vy) + 1e-5
    dx_eff = nx_v + 0.78 * (vx / r_xy) * np.square(nz_v)
    dy_eff = ny_v + 0.78 * (vy / r_xy) * np.square(nz_v)
    norm_xy = np.sqrt(dx_eff * dx_eff + dy_eff * dy_eff) + 1e-6
    ux = dx_eff / norm_xy
    uy = dy_eff / norm_xy

    p = 3.2
    w_f = np.power(np.maximum(0.0, -uy) + 0.015, p)
    w_b = np.power(np.maximum(0.0,  uy) + 0.015, p)
    w_l = np.power(np.maximum(0.0,  ux) + 0.015, p)
    w_r = np.power(np.maximum(0.0, -ux) + 0.015, p)

    if left_faces == "right":
        w_l, w_r = w_r, w_l
    # Route asymmetric Front-only prop vertices cleanly to Front texture
    if asymmetric_front_prop and np.any(asym_2d_mask):
        ix_v = np.clip(np.rint(cx_canvas + vx / scale).astype(np.int32), 0, CW - 1)
        iy_v = np.clip(np.rint(cx_canvas + vy / scale).astype(np.int32), 0, CW - 1)
        iz_v = np.clip(np.rint(py_z).astype(np.int32), 0, CH - 1)
        is_asym = asym_2d_mask[iz_v, ix_v] & (sd_b[iz_v, ix_v] < -2.)
        w_f = np.where(is_asym, 1.0, w_f)
        w_b = np.where(is_asym, 0.0, w_b)
        w_l = np.where(is_asym, 0.0, w_l)
        w_r = np.where(is_asym, 0.0, w_r)

    w_sum = np.maximum(w_f + w_b + w_l + w_r, 1e-6)[:, None]
    rgb_srgb = (w_f[:, None] * c_f + w_b[:, None] * c_b + w_l[:, None] * c_l + w_r[:, None] * c_r) / w_sum
    rgb_lin = _srgb_to_linear(np.clip(rgb_srgb * 1.03, 0.0, 1.0))

    col_attr = mesh.color_attributes.new(name="Col", type='FLOAT_COLOR', domain='POINT')
    rgba = np.ones((n_v, 4), dtype=np.float32)
    rgba[:, :3] = rgb_lin
    col_attr.data.foreach_set("color", rgba.ravel())

    mat = bpy.data.materials.new(f"{name}_PVC")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.46
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.28
    vcol = nt.nodes.new("ShaderNodeVertexColor")
    vcol.layer_name = "Col"
    nt.links.new(vcol.outputs["Color"], bsdf.inputs["Base Color"])
    mesh.materials.append(mat)

    # The initial pixel scale describes the input, not the shrunken isosurface.
    # Sample texture and measure silhouette errors before the final uniform scale.
    mesh.calc_loop_triangles()
    indices = np.empty(3*len(mesh.loop_triangles), dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", indices)
    indices = indices.reshape(-1, 3)
    sx, sy = vx / scale, vy / scale
    if left_faces == "right":
        sy = -sy
    details = _camera_texture(mesh,name,raw_views,registration,
        {"front":(cx_canvas+sx,py_z),"left":(cx_canvas+sy,py_z),
         "back":(cx_canvas-sx,py_z),"right":(cx_canvas-sy,py_z)},(w_f,w_l,w_b,w_r))
    scores = {}
    for view, horizontal in (("front", sx), ("left", sy), ("back", -sx), ("right", -sy)):
        pixels = np.column_stack((cx_canvas+horizontal, py_z))
        scores[view] = _projection_score(pixels, indices, aligned_fg[view], registration[view])
        if "review_xyxy" in scores[view]:
            scores[view]["review_xyxy"]=[round(p*g) for p,g in
                                         zip(scores[view]["review_xyxy"],(gain_x,gain_y,gain_x,gain_y))]
    height = float(np.ptp(vz))
    if not height > 0:
        raise ValueError("Reconstructed height is zero.")
    v_co[:,2] -= vz.min()
    v_co *= target_height_m / height
    mesh.vertices.foreach_set("co", v_co.ravel())
    mesh.update()
    def consistency(a,b):
        aa,bb = aligned_fg[a],aligned_fg[b][:,::-1]
        return round(float(np.count_nonzero(aa & bb)/np.count_nonzero(aa | bb)),5)
    diagnostics = {"detail": details, "projection": scores, "target_height_mm": round(target_height_m * 1000, 5),
                   "input_consistency": {"front_back":consistency("front","back"),
                                         "left_right":consistency("left","right")},
                   "weakest_view": min(scores,key=lambda name:scores[name]["iou"]),
                   "size_mm": [round(float(v) * 1000, 5) for v in np.ptp(v_co, axis=0)],
                   "saddle_repairs": repaired, "grid": [NX, NY, NZ],
                   "alignment": {"back_dx": dx_b, "right_dx": dx_r}}
    obj["revon_reference"] = json.dumps(diagnostics, separators=(",", ":"))
    print("REVON_REFERENCE:", obj["revon_reference"], flush=True)
    return obj
