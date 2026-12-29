"""Calibrated VisFunc silhouettes -> editable parametric model3d profiles, verified in memory.

Solves exact CAD primitives (least-squares circles, axis-aligned & rotated rounded rectangles,
oblong slots/stadiums, regular polygons / hex pockets, smooth sub-pixel polygons, and smooth
axisymmetric revolve profiles) from a front-on orthographic silhouette, then verifies the
compiled STL projection against the source image.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math

DESCRIPTION = (
    "VisFunc 函数解参精细建模。Read a front-on high contrast silhouette or transparent PNG, "
    "fit parametric CAD primitives (circle, rounded rect, rotated slot/stadium, "
    "regular polygon / hex pocket, smooth revolve profile) and return an editable spec + expect "
    "for model3d_build. Reports measured features, verified width, mask IoU and edge deviations. "
    "No writes. Use extrude for flat parts with cutouts, revolve for axisymmetric side views. "
    "Ask for real width and thickness, never guess scale."
)
FIELDS = {
    "path": {"type": "string", "description": "Workspace PNG, JPEG or WebP silhouette."},
    "width_mm": {"type": "number", "description": "Known overall part width in mm (maximum diameter for revolve)."},
    "mode": {"type": "string", "enum": ["extrude", "revolve"], "description": "Default extrude."},
    "thickness_mm": {"type": "number", "description": "Required extrusion thickness in mm. Omit for revolve."},
    "foreground": {"type": "string", "enum": ["auto", "alpha", "dark", "light"],
                   "description": "Default auto uses transparency or border contrast."},
    "tolerance_px": {"type": "number", "minimum": 0.5, "maximum": 3,
                     "description": "Outline simplification & primitive-fit tolerance in source pixels, default 1."},
}
LIMIT = 24 * 1024 * 1024


def _number(args, key, minimum=.01, maximum=10000):
    value = args.get(key)
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError(f"{key} 需要 {minimum} 至 {maximum} 范围内的数值。缺少实测尺寸时请先询问用户。")
    return value


def _mask(raster, foreground, np, cv):
    rgba = np.frombuffer(raster.samples, np.uint8).reshape(raster.height, raster.width, 4)
    alpha = rgba[:, :, 3]
    if foreground == 'alpha' or (foreground == 'auto' and (alpha < 128).any()):
        mask = alpha >= 128
    else:
        grey = cv.cvtColor(rgba, cv.COLOR_RGBA2GRAY)
        if (alpha != 255).any():
            grey = (255 - ((255 - grey).astype(np.uint16) * alpha + 127) // 255).astype(np.uint8)
        if int(grey.max()) - int(grey.min()) < 32:
            raise ValueError('轮廓对比度不足。')
        _, pixels = cv.threshold(grey, 0, 1, cv.THRESH_BINARY | cv.THRESH_OTSU)
        # Estimate border majority rather than single corner pixel (robust to single-pixel noise)
        border_vals = np.concatenate([pixels[0, :], pixels[-1, :], pixels[:, 0], pixels[:, -1]])
        bg_is_dark = float(border_vals.mean()) < 0.5
        light = foreground == 'light' or (foreground == 'auto' and bg_is_dark)
        mask = pixels == int(light)

    # Remove tiny 1-3px dust speckles while keeping the main part + its internal holes intact
    mask_u8 = mask.astype(np.uint8)
    n_cc, labels, stats, _ = cv.connectedComponentsWithStats(mask_u8, connectivity=4)
    if n_cc <= 1:
        raise ValueError('未检测到有效前景轮廓。')
    areas = stats[1:, cv.CC_STAT_AREA]
    best = 1 + int(np.argmax(areas))
    # Ignore only tiny dust; do not silently drop a second usable component.
    if len(areas) > 1:
        sorted_a = np.sort(areas)[::-1]
        if sorted_a[1] > max(12, min(64, sorted_a[0] * 0.0001)):
            raise ValueError('需要单个连通零件，不能把分离零件当作孔。')
    mask = labels == best

    if not mask.any() or mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        raise ValueError('请提供四周留白、背景干净的完整零件正投影。')
    yy = np.flatnonzero(mask.any(axis=1))
    xx = np.flatnonzero(mask.any(axis=0))
    x, y = int(xx[0]), int(yy[0])
    cropped = mask[y:yy[-1] + 1, x:xx[-1] + 1]
    if min(cropped.shape) < 12:
        raise ValueError('轮廓太小，无法进行精细建模。')
    return cropped, [x, y, int(xx[-1]) + 1, int(yy[-1]) + 1]


def _loops(mask, np, cv):
    """Extract outer contour + internal hole contours robustly (handles diagonal pixel touches cleanly)."""
    # First try exact pixel-corner oriented edge walk (sub-pixel faithful)
    pad = np.pad(mask, 1)
    edges = {}
    ambiguous = False
    for neighbor, x0, y0, x1, y1 in (
        (pad[:-2, 1:-1], 0, 0, 1, 0), (pad[1:-1, 2:], 1, 0, 1, 1),
        (pad[2:, 1:-1], 1, 1, 0, 1), (pad[1:-1, :-2], 0, 1, 0, 0),
    ):
        border = mask & ~neighbor
        if len(edges) + int(border.sum()) > 120000:
            raise ValueError('轮廓过于复杂，请换用平整、无纹理的剪影。')
        for y, x in zip(*np.nonzero(border)):
            a = (int(x) + x0, int(y) + y0)
            if a in edges:
                ambiguous = True
                break
            edges[a] = (int(x) + x1, int(y) + y1)
        if ambiguous:
            break

    if not ambiguous:
        loops = []
        while edges:
            if len(loops) >= 33:
                raise ValueError('单次最多支持 32 个通孔。')
            p = next(iter(edges))
            loop = [p]
            while (p := edges.pop(p)) != loop[0]:
                loop.append(p)
            loops.append(np.asarray(loop, dtype=np.float32))
        return loops

    # Fallback when diagonal corner-touches occur: use OpenCV RETR_CCOMP with +0.5 pixel centering
    contours, hierarchy = cv.findContours(mask.astype(np.uint8), cv.RETR_CCOMP, cv.CHAIN_APPROX_NONE)
    if hierarchy is None or len(contours) == 0:
        raise ValueError('无法提取闭合轮廓。')
    hier = hierarchy[0]
    outer_indices = [i for i in range(len(contours)) if hier[i][3] == -1]
    if len(outer_indices) != 1:
        raise ValueError('需要单个连通零件，不能把分离零件或内部孤岛当作孔。')
    outer_i = outer_indices[0]
    loops = [contours[outer_i].reshape(-1, 2).astype(np.float32) + 0.5]
    child = hier[outer_i][2]
    while child != -1:
        if len(loops) >= 33:
            raise ValueError('单次最多支持 32 个通孔。')
        pts = contours[child].reshape(-1, 2).astype(np.float32) + 0.5
        if len(pts) >= 4 and cv.contourArea(pts) >= 12.0:
            loops.append(pts)
        child = hier[child][0]
    return loops


def _segments(radius):
    return min(128, max(24, 4 * math.ceil(math.pi / (4 * math.acos(1 - .18 / max(radius, 1.0))))))


def _fit_circle_lsq(loop, tolerance, np):
    """Algebraic least-squares Kasa circle fit -> (cx, cy, r, max_err) or None."""
    pts = loop.astype(np.float64)
    x, y = pts[:, 0], pts[:, 1]
    A = np.column_stack([2.0 * x, 2.0 * y, np.ones_like(x)])
    b = x * x + y * y
    try:
        sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy = float(sol[0]), float(sol[1])
    r2 = float(sol[2]) + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    if r < 4.0:
        return None
    extents = np.ptp(pts, axis=0)
    if extents[0] == extents[1] and abs(extents[0] - 2*r) < .2:
        r = float(extents[0]) / 2
    dists = np.linalg.norm(pts - np.array([cx, cy]), axis=1)
    max_err = float(np.abs(dists - r).max())
    mean_err = float(np.abs(dists - r).mean())
    if max_err <= max(1.0, tolerance * 1.15) and mean_err <= tolerance * 0.55:
        return cx, cy, r, max_err
    return None


def _refine_corner(lx, ly, width, height, radius, np):
    """Refine side locations and radius against all edge samples, in local axes."""
    original = np.array([width, height]) / 2
    half = original.copy()
    coords = np.abs(np.column_stack((lx, ly)))
    for _ in range(5):
        q = coords - half + radius
        outside = np.maximum(q, 0)
        norm = np.linalg.norm(outside, axis=1)
        residual = norm + np.minimum(q.max(axis=1), 0) - radius
        grad = outside / np.maximum(norm[:, None], 1e-12)
        inner = norm < 1e-12
        grad[inner, q[inner].argmax(axis=1)] = 1
        jac = np.column_stack((-grad, grad.sum(axis=1)-1))
        delta = np.linalg.lstsq(jac, -residual, rcond=None)[0]
        half = np.clip(half + delta[:2], original-1, original+1)
        radius = min(float(half.min()), max(0., radius+float(delta[2])))
        if float(np.max(np.abs(delta))) < .001:
            break
    return float(2*half[0]), float(2*half[1]), radius


def _fit_rotated_rounded_rect(loop, tolerance, np, cv):
    """Fit axis-aligned OR arbitrarily rotated rectangle / rounded_rect / oblong slot (stadium).

    Uses both cv.minAreaRect and PCA principal-axis orientation so rotated oblong slots
    (e.g. 30-deg stadium cutouts) solve to sub-degree precision!
    Returns (cx, cy, w, h, radius, angle_deg, max_err, kind) or None.
    """
    pts = loop.astype(np.float32)
    pts64 = pts.astype(np.float64)
    (rcx0, rcy0), (rw0, rh0), ang0 = cv.minAreaRect(pts)
    if min(rw0, rh0) < 6.0:
        return None
    if ang0 > 45.0:
        ang0 -= 90.0
    elif ang0 <= -45.0:
        ang0 += 90.0

    # Candidate angles: minAreaRect angle, snapped 0 deg, and PCA major-axis angle
    cands = [ang0]
    if abs(ang0) < 1.5:
        cands.insert(0, 0.0)
    mean_xy = pts64.mean(axis=0)
    cov = np.cov((pts64 - mean_xy).T)
    evals, evecs = np.linalg.eigh(cov)
    if evals[1] > evals[0] * 1.15:
        pca_ang = math.degrees(math.atan2(float(evecs[1, 1]), float(evecs[0, 1])))
        while pca_ang > 45.0:
            pca_ang -= 90.0
        while pca_ang <= -45.0:
            pca_ang += 90.0
        cands.append(pca_ang)

    area = abs(float(cv.contourArea(pts)))
    best = None
    for ang in cands:
        rad_a = math.radians(-ang)
        ca, sa = math.cos(rad_a), math.sin(rad_a)
        shifted = pts64 - mean_xy
        lx = shifted[:, 0] * ca - shifted[:, 1] * sa
        ly = shifted[:, 0] * sa + shifted[:, 1] * ca
        w = float(lx.max() - lx.min())
        h = float(ly.max() - ly.min())
        if min(w, h) < 6.0:
            continue
        ox = 0.5 * (float(lx.max()) + float(lx.min()))
        oy = 0.5 * (float(ly.max()) + float(ly.min()))
        lx -= ox
        ly -= oy
        rcx = float(mean_xy[0]) + ox * math.cos(math.radians(ang)) - oy * math.sin(math.radians(ang))
        rcy = float(mean_xy[1]) + ox * math.sin(math.radians(ang)) + oy * math.cos(math.radians(ang))

        half_min = 0.5 * min(w, h)
        corner_r_raw = math.sqrt(max(0.0, (w * h - area) / (4.0 - math.pi)))
        w, h, corner_r_eval = _refine_corner(lx, ly, w, h, min(corner_r_raw, half_min), np)
        half_min = 0.5 * min(w, h)
        if corner_r_eval < 1.0:
            corner_r_eval = 0.0
        elif half_min - corner_r_eval < .5:
            corner_r_eval = half_min

        q = np.column_stack([np.abs(lx) - (0.5 * w - corner_r_eval), np.abs(ly) - (0.5 * h - corner_r_eval)])
        sdf = np.linalg.norm(np.maximum(q, 0.0), axis=1) + np.minimum(q.max(axis=1), 0.0) - corner_r_eval
        max_err = float(np.abs(sdf).max())
        mean_err = float(np.abs(sdf).mean())
        if max_err <= max(1.65, tolerance * 1.65) and mean_err <= max(0.78, tolerance * 0.78):
            if best is None or max_err < best[6]:
                if corner_r_eval >= half_min * 0.95 and abs(w - h) > 2.0:
                    kind = "slot"
                elif corner_r_eval > 0.0:
                    kind = "rounded_rect"
                else:
                    kind = "rect"
                best = (rcx, rcy, w, h, corner_r_eval, ang, max_err, kind)
    return best


def _fit_regular_polygon(loop, tolerance, np, cv):
    """Fit regular N-gon (N in 3, 5, 6, 8 — triangles, pentagons, hex pockets, octagons).

    Returns (cx, cy, r_circum, sides, angle_deg, max_err) or None.
    """
    pts = loop.astype(np.float64)
    approx = cv.approxPolyDP(loop.astype(np.float32), max(1.5, tolerance * 1.6), True).reshape(-1, 2)
    n_sides = len(approx)
    if n_sides not in (3, 5, 6, 8):
        return None
    # Initial center & circumradius from simplified vertices
    v = approx.astype(np.float64)
    cx, cy = float(v[:, 0].mean()), float(v[:, 1].mean())
    dv = v - np.array([cx, cy])
    radii = np.linalg.norm(dv, axis=1)
    r_circ = float(radii.mean())
    if r_circ < 5.0 or float(np.abs(radii - r_circ).max()) > max(1.5, r_circ * 0.08):
        return None

    # Estimate base orientation angle modulo 2*pi/n_sides
    step = 2.0 * math.pi / n_sides
    angs = np.arctan2(dv[:, 1], dv[:, 0])
    # Circular mean of (angs * n_sides)
    s_mean = float(np.sin(angs * n_sides).mean())
    c_mean = float(np.cos(angs * n_sides).mean())
    theta0 = math.atan2(s_mean, c_mean) / n_sides

    # Compute exact distance from EVERY pixel boundary point to the ideal regular N-gon edges
    ideal = np.array([[cx + r_circ * math.cos(theta0 + k * step),
                       cy + r_circ * math.sin(theta0 + k * step)] for k in range(n_sides)])
    min_d = np.full(len(pts), 1e9, dtype=np.float64)
    for k in range(n_sides):
        p0 = ideal[k]
        p1 = ideal[(k + 1) % n_sides]
        seg = p1 - p0
        l2 = float(seg[0] * seg[0] + seg[1] * seg[1])
        t = np.clip(((pts - p0) @ seg) / max(l2, 1e-9), 0.0, 1.0)
        proj = p0 + t[:, None] * seg[None, :]
        d = np.linalg.norm(pts - proj, axis=1)
        min_d = np.minimum(min_d, d)

    max_err = float(min_d.max())
    mean_err = float(min_d.mean())
    if max_err <= max(1.15, tolerance * 1.35) and mean_err <= tolerance * 0.65:
        return cx, cy, r_circ, n_sides, math.degrees(theta0), max_err
    return None


def _smooth_polygon_points(loop, tolerance, np, cv):
    """Sub-pixel gently smoothed polygon simplification (removes 1px staircase jitter)."""
    pts = loop.astype(np.float64)
    if len(pts) >= 16:
        # 1-pass circular 3-point weighted smoothing (0.2, 0.6, 0.2) to remove pixel stair-steps
        pts = 0.2 * np.roll(pts, -1, axis=0) + 0.6 * pts + 0.2 * np.roll(pts, 1, axis=0)
    approx = cv.approxPolyDP(pts.astype(np.float32), max(0.55, tolerance * 0.85), True).reshape(-1, 2)
    return approx.tolist()


def _extrusion(mask, scale, thickness, tolerance, np, cv):
    h, w = mask.shape
    loops = _loops(mask, np, cv)
    if len(loops) == 0:
        raise ValueError('无法提取有效轮廓。')
    loops.sort(key=lambda p: -abs(float(cv.contourArea(p))))
    profiles = []
    solved = []
    max_err_px = 0.0
    vertices = 0

    for idx, loop in enumerate(loops):
        role = "outer" if idx == 0 else f"hole_{idx}"
        lo, hi = loop.min(axis=0), loop.max(axis=0)
        if min(hi - lo) < 4:
            raise ValueError('存在小于 4 像素的细节，请提供更高分辨率的剪影。')

        # 1. Exact least-squares circle
        c_fit = _fit_circle_lsq(loop, tolerance, np)
        if c_fit is not None:
            cx, cy, r, err = c_fit
            segments = _segments(r)
            vertices += segments
            max_err_px = max(max_err_px, err)
            profile = dict(
                shape='circle',
                r=round(r * scale, 6),
                segments=segments,
                translate=[round(cx * scale, 6), round((h - cy) * scale, 6)],
            )
            solved.append(dict(role=role, type="circle", diameter_mm=round(2 * r * scale, 3),
                               center_mm=[round(cx * scale, 3), round((h - cy) * scale, 3)],
                               fit_error_mm=round(err * scale, 4)))
        # 2. Exact axis-aligned OR rotated rect / rounded_rect / oblong slot
        elif (r_fit := _fit_rotated_rounded_rect(loop, tolerance, np, cv)) is not None:
            rcx, rcy, rw, rh, cr, ang_deg, err, kind = r_fit
            max_err_px = max(max_err_px, err)
            segments = _segments(cr) if cr > 0 else 4
            vertices += segments + 4
            # Note: image Y is down while CAD Y is up -> negate angle for CAD coordinates!
            cad_rot = round(-ang_deg, 3)
            profile = dict(
                shape='rect',
                size=[round(rw * scale, 6), round(rh * scale, 6)],
                center=True,
                translate=[round(rcx * scale, 6), round((h - rcy) * scale, 6)],
            )
            if cr > 0:
                profile['radius'] = round(cr * scale, 6)
                profile['segments'] = segments
            if abs(cad_rot) > 0.05:
                profile['rotate'] = cad_rot
            solved.append(dict(role=role, type=kind,
                               size_mm=[round(rw * scale, 3), round(rh * scale, 3)],
                               radius_mm=round(cr * scale, 3), rotate_deg=cad_rot,
                               center_mm=[round(rcx * scale, 3), round((h - rcy) * scale, 3)],
                               fit_error_mm=round(err * scale, 4)))
        # 3. Exact regular polygon (hex nut pockets, octagons, triangles, pentagons)
        elif (p_fit := _fit_regular_polygon(loop, tolerance, np, cv)) is not None:
            cx, cy, r_circ, sides, ang_deg, err = p_fit
            max_err_px = max(max_err_px, err)
            vertices += sides
            cad_rot = round(-ang_deg, 3)
            profile = dict(
                shape='regular_polygon',
                sides=int(sides),
                r=round(r_circ * scale, 6),
                translate=[round(cx * scale, 6), round((h - cy) * scale, 6)],
            )
            if abs(cad_rot) > 0.05:
                profile['rotate'] = cad_rot
            solved.append(dict(role=role, type=f"regular_{sides}gon",
                               radius_mm=round(r_circ * scale, 3), rotate_deg=cad_rot,
                               center_mm=[round(cx * scale, 3), round((h - cy) * scale, 3)],
                               fit_error_mm=round(err * scale, 4)))
        # 4. Smooth sub-pixel polygon fallback
        else:
            points = _smooth_polygon_points(loop, tolerance, np, cv)
            vertices += len(points)
            profile = dict(shape='polygon', points=[[round(x * scale, 6), round((h - y) * scale, 6)] for x, y in points])
            solved.append(dict(role=role, type="polygon", vertices=len(points)))

        if vertices > 1200:
            raise ValueError('轮廓顶点过多，请简化输入。')
        profiles.append(profile)

    outer, holes = profiles[0], profiles[1:]
    if holes:
        outer['holes'] = holes
    return dict(op='extrude', profile=outer, height=thickness), len(holes), [w * scale, h * scale, thickness], solved, max_err_px * scale


def _revolution(mask, scale, tolerance, np, cv):
    h, w = mask.shape
    row_has = mask.any(axis=1)
    if not row_has.all():
        raise ValueError('旋转体需要逐行连续的侧面轮廓。')
    left = mask.argmax(axis=1).astype(np.float64)
    right = (w - mask[:, ::-1].argmax(axis=1)).astype(np.float64)
    if np.any(mask.sum(axis=1) != right - left):
        raise ValueError('侧视图中有空隙或孔位，不能从外径推断实心旋转体。请提供完整剖面。')
    # Check symmetry tolerance (tolerant up to max(4px, 3.5% of width) slight centering drift)
    centers = 0.5 * (left + right)
    cx = float(np.median(centers))
    asym_tol = max(4.0, 2.5 * tolerance, w * 0.035)
    if float(np.abs(centers - cx).max()) > asym_tol:
        raise ValueError('旋转体需要竖直轴对称的侧面轮廓。')

    # Average left & right half-widths for sub-pixel symmetry, smooth 1px staircase jitter gently
    radii = 0.5 * ((cx - left) + (right - cx))
    radii = np.maximum(0.5, radii)
    # Only smooth gentle slopes (preserve crisp horizontal steps/flanges where |dr/dz| > 2.5px)
    r_smooth = radii.copy()
    for i in range(1, h - 1):
        if abs(radii[i + 1] - radii[i]) < 2.5 and abs(radii[i] - radii[i - 1]) < 2.5:
            r_smooth[i] = 0.25 * radii[i - 1] + 0.5 * radii[i] + 0.25 * radii[i + 1]

    # Simplify smooth spans independently. A global simplifier rounded off
    # shoulders and shortened the widest diameter of a curved silhouette.
    r_bot = r_smooth[::-1]
    widest = int(np.argmax(radii[::-1]))
    r_bot[widest] = w/2
    breaks = np.flatnonzero(np.abs(np.diff(r_bot)) >= 2.5) + 1
    section = [(0., 0.)]
    start = 0
    for end in [*breaks.tolist(), h]:
        edge = [(r_bot[start], start), *((r_bot[i], i+.5) for i in range(start,end)), (r_bot[end-1], end)]
        curve = np.asarray(edge, dtype=np.float32)
        spans = (curve,)
        if start <= widest < end:
            apex = widest-start+1
            spans = (curve[:apex+1], curve[apex:])
        for span in spans:
            simple = cv.approxPolyDP(span, max(.26, tolerance*.44), False).reshape(-1,2)
            for r,z in simple.tolist():
                if section[-1] != (r,z):
                    section.append((r,z))
        start = end
    section.append((0., float(h)))
    from .profiles import clean
    section = clean(section)
    if not 4 <= len(section) <= 220:
        raise ValueError('侧面轮廓过于复杂或退化。')
    profile = dict(shape='polygon', points=[[round(x * scale, 6), round(z * scale, 6)] for x, z in section])
    fitted = np.interp(np.arange(h)+.5, [p[1] for p in section], [p[0] for p in section])
    error = float(np.max(np.abs(fitted-radii[::-1]))) * scale
    segments = max(64, _segments(w / 2))
    solved = [dict(role="revolve_profile", type="axisymmetric_revolve",
                   max_diameter_mm=round(w * scale, 3), fit_error_mm=round(error,4),
                   height_mm=round(h * scale, 3), profile_points=len(section), segments=segments)]
    return dict(op='revolve', profile=profile, segments=segments), 0, [w * scale, w * scale, h * scale], solved, error


def _calibrate_profile(node, solved, width, scale):
    """Apply the one known length to the fitted outline, retaining the image frame."""
    from .spec import Compiler
    outer = node["profile"]
    contour, _ = Compiler().profile(outer, "profile")
    xs, ys = zip(*contour)
    origin = (min(xs), min(ys))
    factor = width / (max(xs)-min(xs))

    def point(p):
        return [round((v-offset)*factor, 7) for v,offset in zip(p, origin)]

    for shape, feature in zip([outer, *outer.get("holes", [])], solved):
        for key in ("r", "radius"):
            if key in shape:
                shape[key] = round(shape[key]*factor, 7)
        if "size" in shape:
            shape["size"] = [round(x*factor, 7) for x in shape["size"]]
        if "translate" in shape:
            shape["translate"] = point(shape["translate"])
            feature["center_mm"] = [round(x, 4) for x in shape["translate"]]
        if "points" in shape:
            shape["points"] = [point(p) for p in shape["points"]]
        if "diameter_mm" in feature:
            feature["diameter_mm"] = round(shape["r"] * 2, 4)
        if "radius_mm" in feature:
            feature["radius_mm"] = round(shape.get("radius", shape.get("r", 0)), 4)
        if "size_mm" in feature:
            feature["size_mm"] = [round(x, 4) for x in shape["size"]]
        if feature["type"] == "slot":
            long_side = max(shape["size"])
            feature["straight_length_mm"] = round(long_side-2*shape["radius"], 4)
            angle = feature["rotate_deg"] + (90 if shape["size"][1] == long_side else 0)
            feature["axis_deg"] = round((angle+90) % 180-90, 3)
        if shape["shape"] == "regular_polygon" and shape["sides"] % 2 == 0:
            feature["across_flats_mm"] = round(2*shape["r"]*math.cos(math.pi/shape["sides"]), 4)
        if "fit_error_mm" in feature:
            feature["fit_error_mm"] = round(feature["fit_error_mm"] * factor, 5)
    return factor, (max(ys)-min(ys))*factor, [x/scale for x in origin]


def _machining_features(node, solved, scale, np, cv):
    """Measure profile clearances and regular, concentric hole patterns."""
    from .spec import Compiler
    outer, holes = Compiler().profile(node["profile"], "profile")
    features = {}
    if not holes:
        return features
    contours = [np.asarray(p, dtype=np.float32) for p in [outer,*holes]]
    nearest = math.inf
    for i, first in enumerate(contours):
        for j, second in enumerate(contours[:i]):
            for points, boundary in ((first,second),(second,first)):
                gap = min(abs(cv.pointPolygonTest(boundary, tuple(map(float,p)), True)) for p in points)
                if gap < nearest:
                    nearest = gap
                    features["minimum_web"] = dict(mm=round(gap,4), between=[solved[j]["role"],solved[i]["role"]])
    if "center_mm" not in solved[0]:
        return features
    center = np.array(solved[0]["center_mm"])
    rings = []
    for part in solved[1:]:
        if part["type"] != "circle":
            continue
        dx, dy = np.asarray(part["center_mm"]) - center
        radius = math.hypot(dx,dy)
        if radius < 2*scale:
            continue
        diameter = part["diameter_mm"]
        found = next((g for g in rings if abs(g[0][0]-radius) <= 1.5*scale and
                      abs(g[0][1]-diameter) <= 1.5*scale), None)
        if found is None:
            found = []
            rings.append(found)
        found.append((radius,diameter,math.atan2(dy,dx) % math.tau))
    for ring in rings:
        if len(ring) < 3:
            continue
        radii, diameters, angles = np.asarray(ring).T
        gaps = np.diff(np.r_[np.sort(angles), min(angles)+math.tau])
        pitch = math.tau/len(ring)
        if float(np.max(np.abs(gaps-pitch)))*float(radii.mean()) <= scale*2:
            features.setdefault("bolt_circles",[]).append(dict(
                count=len(ring), pitch_circle_mm=round(2*float(radii.mean()),4),
                hole_diameter_mm=round(float(diameters.mean()),4), pitch_deg=round(math.degrees(pitch),4),
                radial_spread_mm=round(float(np.ptp(radii)),4)))
    return features


def _projection(mesh, mask, mode, scale, origin, cv, np):
    h, w = mask.shape
    canvas = np.zeros((2 * h + 1, 2 * w + 1), np.uint8)
    vertices = np.array(mesh.vertices)[:, [0, 1 if mode == 'extrude' else 2]] / scale
    if mode == 'revolve':
        vertices[:, 0] += w / 2
    else:
        vertices += origin
    vertices[:, 1] = h - vertices[:, 1]
    fixed = np.rint(vertices * 2).astype(np.int32)
    for face in mesh.triangles:
        cv.fillConvexPoly(canvas, fixed[list(face)], 1)
    return canvas[1::2, 1::2] > 0


def measure(raw, args, cancel=None):
    """Return a checked parametric recipe. Only model3d_build can write the resulting model."""
    from . import analyze, compile_spec, encode, decode
    from .._vendor.visfunc.monocular.raster import RasterFunction
    try:
        import cv2 as cv
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise ValueError('精细轮廓测量需要桌面版的 OpenCV 和 NumPy。') from exc
    if set(args) - set(FIELDS):
        raise ValueError('无效的精细建模参数。')
    mode = args.get('mode', 'extrude')
    foreground = args.get('foreground', 'auto')
    if mode not in ('extrude', 'revolve') or foreground not in ('auto', 'alpha', 'light', 'dark'):
        raise ValueError('未知建模模式或前景。')
    width = _number(args, 'width_mm')
    tolerance = _number(args, 'tolerance_px', .5, 3) if 'tolerance_px' in args else 1.
    if mode == 'extrude':
        thickness = _number(args, 'thickness_mm')
    elif 'thickness_mm' in args and not (type(args['thickness_mm']) in (int, float) and args['thickness_mm'] == 0):
        raise ValueError('旋转体由侧面轮廓决定高度，请省略 thickness_mm。')

    def check():
        if cancel and cancel.is_set():
            raise ValueError('已取消精细建模。')
    check()
    try:
        raster = RasterFunction.from_image(raw)
        mask, crop = _mask(raster, foreground, np, cv)
        scale = width / mask.shape[1]
        check()
        origin = [0., 0.]
        if mode == 'extrude':
            node, holes, sizes, solved, max_err_mm = _extrusion(mask, scale, thickness, tolerance, np, cv)
            factor, sizes[1], origin = _calibrate_profile(node, solved, width, scale)
            sizes[0] = width
            scale *= factor
            max_err_mm *= factor
        else:
            node, holes, sizes, solved, max_err_mm = _revolution(mask, scale, tolerance, np, cv)
        check()
        spec = dict(units='mm', model=node)
        expect = dict(size=[round(n, 6) for n in sizes], through_holes=holes,
                      shells=1, watertight=True, tolerance=round(max(.005, scale * tolerance * 1.5), 6))
        mesh, _ = compile_spec(spec)
        check()
        encoded = encode(mesh, 'stl', mm_per_unit=1.0)
        proof = decode(encoded, 'stl')
        if len(proof.triangles) != len(mesh.triangles):
            raise ValueError('STL 导出会丢失微小三角面，请调整拟合精度再试。')
        # A matching box and hole count cannot prove a bolt circle or slot
        # location. Bind the measured profile to the exact deterministic exports.
        expected_hashes = {}
        for fmt in ('glb','gltf'):
            check()
            artifact = encode(mesh,fmt)
            if len(decode(artifact,fmt).triangles) != len(mesh.triangles):
                raise ValueError(f'{fmt} 读回发生三角面丢失，请调整拟合精度。')
            expected_hashes[fmt] = sha256(artifact).hexdigest()
        report = analyze(proof, units='mm', purpose='visual', expect=expect)
        from .reference_metrics import compare_masks
        actual = _projection(proof, mask, mode, scale, origin, cv, np)
        comparison = compare_masks(mask, actual, mm_per_pixel=scale, source_origin=crop[:2])
        machining = _machining_features(node, solved, scale, np, cv) if mode == 'extrude' else {}
        score = comparison["iou"]
        check()
    except (cv.error, Image.DecompressionBombError, SyntaxError, ArithmeticError) as exc:
        raise ValueError('轮廓计算失败，请使用清晰的正投影图。') from exc
    if not report['passed'] or score < .96:
        raise ValueError(f'几何检查未通过或原图投影重合度不足（IoU {score:.4f}），请更换正投影或调整 tolerance_px。')
    return dict(
        spec=spec,
        expect=expect,
        solved_primitives=solved,
        outline_check=comparison,
        **machining,
        readback_size_mm=report['bbox']['size'],
        source_origin_xy_px=[round(crop[0]+(mask.shape[1]*.5 if mode=='revolve' else origin[0]),4),
                             round(crop[3]-origin[1],4)],
        max_fit_error_mm=round(max_err_mm, 4),
        source_sha256=sha256(raw).hexdigest(),
        stl_geometry_sha256=sha256(encoded[80:]).hexdigest(),
        export_sha256=expected_hashes,
        pixel_sha256=raster.pixel_sha256,
        crop_xyxy=crop,
        mm_per_pixel=round(scale, 8),
        projection_iou=round(score, 6),
        stl_triangles=len(proof.triangles),
        next_step='将 spec 和 expect 原样传给 model3d_build，另指定输出 path。仅测量可见轮廓，内部结构和实际公差需另行确认。',
    )


def content(report):
    return json.dumps(report, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
