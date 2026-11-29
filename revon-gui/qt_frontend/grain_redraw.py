"""Continue visible wood grain through a masked hole, in the crop's own coordinates."""
import cv2
import numpy as np

from .local_tool_runtime import ToolFailure


def grain_axis(gray, mask):
    pixels = gray[mask]
    if pixels.size < 24 or np.ptp(np.percentile(pixels, [10, 90])) < 5:
        raise ToolFailure('目标附近缺少连续且可匹配的纹理。')
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)[mask]
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)[mask]
    # The principal gradient is perpendicular to the grain. Limit the influence of isolated strong edges.
    energy = dx*dx + dy*dy
    weight = np.minimum(1, np.percentile(energy, 80) / np.maximum(1, energy))
    direction = np.array([np.mean(weight*(dx*dx-dy*dy)), np.mean(weight*2*dx*dy)])
    strength = np.linalg.norm(direction)
    if strength < .22 * max(1, np.mean(weight*energy)):
        raise ToolFailure('无法确认背景纹理方向。')
    return direction / strength


def _angle(axis):
    # Structure tensors encode twice the gradient angle; the grain is perpendicular to it.
    return float((.5 * np.degrees(np.arctan2(axis[1], axis[0]))) % 180 - 90)


def _visible_axes(tile, clean):
    h, w = clean.shape
    step = max(10, min(w, h)//12)
    gray = cv2.cvtColor(tile, cv2.COLOR_RGB2GRAY)
    centers, axes = [], []
    for y in range(0, h-step+1, step):
        for x in range(0, w-step+1, step):
            block = np.s_[y:y+step, x:x+step]
            valid = clean[block]
            if valid.mean() < .8:
                continue
            try:
                axis = grain_axis(gray[block], valid)
            except ToolFailure:
                continue
            centers.append((x+step/2, y+step/2))
            axes.append(axis)
    return np.asarray(centers, np.float32), np.asarray(axes), step


def _divider(points, labels, shape, step):
    # A seam must be supported by the spatial distribution of both sets of grain observations.
    h, w = shape
    scale = float(max(w, h))
    # Fit a regularized separating line to the small set of observed tile centers.
    features = np.column_stack(((points-[w/2,h/2])/scale, np.ones(len(points))))
    coefficients = np.zeros(3)
    penalty = np.diag([.01, .01, .0001])
    for _ in range(15):
        prob = 1/(1+np.exp(-np.clip(features @ coefficients, -40, 40)))
        gradient = features.T @ (prob-labels) + penalty @ coefficients
        curvature = features.T @ ((prob*(1-prob))[:, None]*features) + penalty
        delta = np.linalg.solve(curvature, gradient)
        coefficients -= delta
        if np.linalg.norm(delta) < .001:
            break
    if ((features @ coefficients > 0) == labels).mean() < .93:
        return None
    normal = coefficients[:2] / scale
    length = np.linalg.norm(normal)
    if length < 1e-8:
        return None
    offset = (coefficients[2] - normal @ [w/2,h/2]) / length
    normal /= length
    # Require observations along the seam, not just two samples on opposite tips of the crop.
    tangent = np.array([-normal[1], normal[0]])
    support = points @ tangent
    if min(np.ptp(support[labels]), np.ptp(support[~labels])) < 2*step:
        return None
    return normal, offset


def _align_joint(tile, clean, normal, offset, step):
    # Refine on exposed seam pixels. An indistinct transition gets a wider feather.
    h, w = clean.shape
    center = np.array([w/2, h/2])
    anchor = center - normal*(center @ normal + offset)
    gray = cv2.cvtColor(tile, cv2.COLOR_RGB2GRAY).astype(np.float32)
    along = np.linspace(-max(w,h), max(w,h), 450)
    offsets = np.arange(-step, step+1, max(1, step//32))
    best = None
    for delta in np.deg2rad(np.arange(-24, 24.5, .5)):
        nx, ny = normal
        n = np.array([nx*np.cos(delta)-ny*np.sin(delta), nx*np.sin(delta)+ny*np.cos(delta)])
        cx = anchor[0]-along* n[1] + offsets[:, None]*n[0]
        cy = anchor[1]+along* n[0] + offsets[:, None]*n[1]
        def sample(distance):
            return cv2.remap(gray, (cx+distance*n[0]).astype('f'), (cy+distance*n[1]).astype('f'), cv2.INTER_LINEAR)
        available = cv2.remap(clean.astype('B'), cx.astype('f'), cy.astype('f'), cv2.INTER_NEAREST).astype(bool)
        available &= (cx>4) & (cy>4) & (cx<w-5) & (cy<h-5)
        support = available.sum(axis=1)
        middle, left, right = sample(0), sample(-3), sample(3)
        contrast = np.abs(left-right) + np.abs(left+right-2*middle)
        scores = (np.minimum(contrast, 45)*available).sum(axis=1) / np.maximum(1, support)
        scores[support < 20] = 0
        idx = int(scores.argmax())
        score = scores[idx]
        if best is None or score > best[0]:
            best = score, n, -(anchor @ n + offsets[idx])
    if best[0] < 6:
        return normal, offset, max(4., step/2)
    return best[1], best[2], 2.


def grain_layout(tile, clean):
    points, axes, step = _visible_axes(tile, clean)
    if len(axes) < 6:
        return None
    mean = axes.mean(axis=0)
    if np.linalg.norm(mean) > .86:
        return ([_angle(mean)], None)
    # Cluster double-angle vectors so that angles at 0 and 180 degrees stay neighbors.
    modes = np.array([axes[0], axes[np.argmin(axes @ axes[0])]])
    for _ in range(8):
        labels = axes @ modes[1] > axes @ modes[0]
        if min(labels.sum(), (~labels).sum()) < max(3, .15*len(axes)):
            return None
        modes = np.array([axes[~labels].mean(axis=0), axes[labels].mean(axis=0)])
        strengths = np.linalg.norm(modes, axis=1)
        modes /= np.maximum(1e-8, strengths[:, None])
    if min(strengths) < .78 or modes[0] @ modes[1] > .65:
        return None
    line = _divider(points, labels, clean.shape, step)
    if line is None:
        return None
    return ([_angle(mode) for mode in modes], _align_joint(tile, clean, *line, step))


def _continue_row(row, runs):
    index = np.arange(len(row))
    left = np.clip(np.searchsorted(runs[:, 0], index, 'right')-1, 0, len(runs)-1)
    right = np.clip(np.searchsorted(runs[:, 1], index, 'right'), 0, len(runs)-1)
    def reflect(which):
        a, b = runs[which].T
        period = 2*(b-a-1)
        phase = (index-a) % period
        return row[a + np.minimum(phase, period-phase)]
    dl = np.maximum(0, index-runs[left, 1]+1)
    dr = np.maximum(0, runs[right, 0]-index)
    mix = (dl / np.maximum(1, dl+dr))[:, None]
    return np.rint(reflect(left)*(1-mix) + reflect(right)*mix)


def _extend_rows(tile, known, needed, angle):
    # In grain coordinates each scanline can continue the neighboring fibers across the hole.
    if not needed.any():
        return tile
    h, w = known.shape
    transform = cv2.getRotationMatrix2D((w/2, h/2), angle, 1)
    c, s = np.abs(transform[0, :2])
    size = (int(np.ceil(w*c+h*s))+2, int(np.ceil(w*s+h*c))+2)
    transform[:, 2] += (np.array(size)-[w, h])/2
    aligned = cv2.warpAffine(tile, transform, size)
    valid = cv2.warpAffine(known.astype('B'), transform, size, flags=cv2.INTER_NEAREST).astype(bool)
    wanted = cv2.warpAffine(cv2.dilate(needed.astype('B'), np.ones((3,3), np.uint8)), transform, size,
                            flags=cv2.INTER_NEAREST).astype(bool)
    result = aligned.copy()
    supported = []
    for y in np.where(wanted.any(axis=1))[0]:
        runs = np.flatnonzero(np.diff(valid[y].astype(np.int8), prepend=0, append=0)).reshape(-1, 2)
        runs = runs[(runs[:, 1]-runs[:, 0]) >= max(8, min(h, w)//20)]
        if not len(runs):
            continue
        # Reflect clean runs along, never across, the grain. Blend the two continuations where they meet.
        result[y] = _continue_row(aligned[y], runs)
        supported.append(y)
    if not supported:
        raise ToolFailure('选区附近没有可延续的木纹。')
    rows = np.arange(size[1])
    nxt = np.searchsorted(supported, rows)
    hi = np.take(supported, np.minimum(len(supported)-1, nxt))
    lo = np.take(supported, np.maximum(0, nxt-1))
    nearest = np.where(hi-rows < rows-lo, hi, lo)
    missing = wanted.any(axis=1) & (rows != nearest)
    if np.any(np.abs(rows-nearest)[missing] > max(12, .24*min(h,w))):
        raise ToolFailure('选区跨度超过可辨认纹理的支撑范围。')
    # Continue adjacent bands across unsupported scanlines too; repeating a single row washes out the grain.
    for y in rows[missing]:
        a = np.searchsorted(supported, y)
        lower = supported[max(0, a-1-abs(y-lo[y]))]
        upper = supported[min(len(supported)-1, a+abs(hi[y]-y))]
        blend = np.clip((y-lo[y])/max(1, hi[y]-lo[y]), 0, 1) if hi[y] != lo[y] else float(y<hi[y])
        result[y] = np.rint(result[lower]*(1-blend) + result[upper]*blend)
    return cv2.warpAffine(result, transform, (w, h), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE)


def _redraw(tile, clean, wanted, layout):
    angles, joint = layout
    if joint is None:
        texture = _extend_rows(tile, clean, wanted, angles[0])
        regions = [wanted]
    else:
        normal, offset, feather = joint
        y, x = np.ogrid[:tile.shape[0], :tile.shape[1]]
        side = normal[0]*x + normal[1]*y + offset
        weight = np.clip(.5 + side/(2*feather), 0, 1)[..., None]
        parts, regions = [], []
        for angle, sign in zip(angles, (-1, 1)):
            parts.append(_extend_rows(tile, clean & (sign*side > 3), wanted & (sign*side > -feather-2), angle))
            regions.append(wanted & (sign*side > feather+2))
        texture = np.rint((1-weight)*parts[0] + weight*parts[1]).astype(np.uint8)
    gray = cv2.cvtColor(texture, cv2.COLOR_RGB2GRAY)
    for region, angle in zip(regions, angles):
        interior = cv2.erode(region.astype('B'), np.ones((5, 5), np.uint8)).astype(bool)
        if interior.sum() >= 64:
            observed = _angle(grain_axis(gray, interior))
            if abs((angle-observed+90) % 180-90) > 18:
                raise ToolFailure('选区重绘未能延续可见木纹的走向。')
    return texture, {'grain_angles_deg': [round(angle, 2) for angle in angles]}



def redraw(image, origin, clean, selection, layout, protected):
    left, top = origin
    h, w = clean.shape
    pad = min(320, max(16, min(w, h)//2))
    context = (max(0, left-pad), max(0, top-pad), min(image.width, left+w+pad), min(image.height, top+h+pad))
    canvas = np.asarray(image.crop(context))
    u, v = left-context[0], top-context[1]
    inner = np.s_[v:v+h, u:u+w]
    known = np.ones(canvas.shape[:2], bool)
    for l,t,r,b in protected:
        margin = max(4, round((b-t)*.20))
        known[max(0,t-margin-context[1]):max(0,b+margin-context[1]),
              max(0,l-margin-context[0]):max(0,r+margin-context[0])] = False
    known[inner] = clean
    # The halo is read-only. Reject colors outside the range of the observed surface.
    low, high = np.percentile(canvas[inner][clean], [1,99], axis=0)
    known &= np.all((canvas >= low-20) & (canvas <= high+20), axis=2)
    known = cv2.erode(known.astype('B'), np.ones((3,3),np.uint8)).astype(bool)
    wanted = np.zeros(known.shape, bool)
    wanted[inner] = selection
    angles, joint = layout
    if joint:
        normal, offset, feather = joint
        joint = (normal, offset-normal @ [u,v], feather)
    painted, details = _redraw(canvas, known, wanted, (angles, joint))
    return painted[inner], {'redraw_context_px': context, **details}
