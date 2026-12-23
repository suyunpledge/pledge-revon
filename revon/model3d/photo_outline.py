"""Refine approximate part outlines against the pixels of the reference image."""
from base64 import b64encode
from io import BytesIO


def polygon(mask, *, limit=180):
    import cv2 as cv
    from .profiles import clean, self_intersects
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    largest = max(contours, key=cv.contourArea)
    epsilon = .8
    while True:
        points = cv.approxPolyDP(largest, epsilon, True).reshape(-1, 2)
        if len(points) < 3 or cv.contourArea(points) < 12:
            return None
        if len(points) <= limit and not self_intersects(clean(points.tolist())):
            return points
        epsilon *= 1.2


def painted(points, shape):
    import cv2 as cv
    import numpy as np
    mask = np.zeros(shape, 'uint8')
    cv.fillPoly(mask, [np.rint(points).astype('int32')], 1)
    return mask


def overlap(a, b):
    return round(float((a & b).sum() / max(1, (a | b).sum())), 6)


def foreground(pixels, masks):
    """Use coarse outlines as seeds. Retain the seed if pixel evidence is ambiguous."""
    import cv2 as cv
    import numpy as np
    seeds = np.bitwise_or.reduce(masks)
    alpha = pixels[:, :, 3] >= 128
    if not alpha.all():
        local = seeds | (cv.distanceTransform(1 - seeds, cv.DIST_L2, 3) < 12)
        return (alpha & local).astype('uint8'), 'alpha'
    yy, xx = np.nonzero(seeds)
    span = max(np.ptp(xx), np.ptp(yy))
    inset = max(3, span * .043)
    inside = cv.distanceTransform(seeds, cv.DIST_L2, 3)
    outside = cv.distanceTransform(1 - seeds, cv.DIST_L2, 3)
    hard_fg = inside > inset
    if hard_fg.sum() < 20:
        hard_fg = inside > max(1, inside.max() * .42)
    hard_bg = outside > max(6, span * .072)
    if hard_fg.sum() < 12 or hard_bg.sum() < 12:
        return seeds, 'outline'
    labels = np.where(hard_bg, cv.GC_BGD, np.where(hard_fg, cv.GC_FGD,
                      np.where(seeds, cv.GC_PR_FGD, cv.GC_PR_BGD))).astype('uint8')
    try:
        cv.grabCut(np.ascontiguousarray(pixels[:, :, :3]), labels, None, None, None, 3, cv.GC_INIT_WITH_MASK)
    except cv.error:
        return seeds, 'outline'
    chosen = (labels % 2).astype('uint8')
    count, ids, areas, _ = cv.connectedComponentsWithStats(chosen)
    connected = set(np.unique(ids[seeds > 0]))
    seed_area = seeds.sum()
    keep = np.array([i and i in connected and areas[i, cv.CC_STAT_AREA] >= max(12, seed_area * .0002)
                     for i in range(count)], dtype='uint8')
    chosen = keep[ids]
    # An original outline can cross a similar-colored background. Discard large,
    # poorly supported changes instead of exporting that region as part of the model.
    if overlap(seeds, chosen) < .57 or not .68 <= chosen.sum() / seed_area <= 1.58:
        return seeds, 'outline'
    return chosen, 'pixels'


def partition(target, masks, rows):
    """Assign each visible pixel to a part, extending seed labels across the refined contour."""
    import cv2 as cv
    import numpy as np

    owner = np.zeros(target.shape, 'uint8')
    for i in sorted(range(len(rows)), key=lambda i: rows[i]['offset'] + rows[i]['thickness']/2):
        owner[(masks[i] & target) > 0] = i+1
    occupied = owner > 0
    if not occupied.any():
        return [], []
    _, nearest = cv.distanceTransformWithLabels((~occupied).astype('uint8'), cv.DIST_L2, 5,
                                                labelType=cv.DIST_LABEL_PIXEL)
    labels = np.zeros(1+int(nearest.max()), 'uint8')
    labels[nearest[occupied]] = owner[occupied]
    owner = labels[nearest] * target
    outlines, parts = [], []
    minimum = max(25, int(target.sum() * .00035))
    for i, row in enumerate(rows, 1):
        count, ids, sizes, _ = cv.connectedComponentsWithStats((owner == i).astype('uint8'))
        components = sorted(range(1, count), key=lambda j: sizes[j, cv.CC_STAT_AREA], reverse=True)
        for number, component in enumerate(components[:2], 1):
            if sizes[component, cv.CC_STAT_AREA] < minimum:
                break
            mask = ids == component
            outline = polygon(mask.astype('uint8'))
            if outline is not None:
                outlines.append(outline)
                # Shared silhouettes may produce coincident edges when two flattened
                # parts use the same depth. Keep their exported shells distinct.
                parts.append(dict(row, name=row['name'] if number == 1 else row['name']+f' ({number})',
                                  offset=row['offset']+.003*len(parts)))
    return outlines, parts


def texture(pixels, target, origin, scale):
    """Encode only the modeled region. The file contains no source image metadata."""
    import cv2 as cv
    import numpy as np
    from PIL import Image

    y, x = np.nonzero(target)
    left, top = max(0, int(x.min()) - 2), max(0, int(y.min()) - 2)
    right, bottom = min(target.shape[1], int(x.max()) + 3), min(target.shape[0], int(y.max()) + 3)
    fg = target[top:bottom, left:right]
    crop = pixels[top:bottom, left:right, :3].copy()
    # Edge padding comes from the selected subject, never from background pixels.
    # It prevents an unrelated color fringe when the texture is filtered.
    _, nearest = cv.distanceTransformWithLabels(1-fg, cv.DIST_L2, 5, labelType=cv.DIST_LABEL_PIXEL)
    colors = np.empty((1 + int(nearest.max()), 3), dtype='uint8')
    colors[0] = 128
    colors[nearest[fg > 0]] = crop[fg > 0]
    crop = colors[nearest]
    out = BytesIO()
    Image.fromarray(crop).save(out, 'JPEG', quality=94, subsampling=0)
    x0, y0 = origin
    sx, sy = scale
    bounds = [(left-.5-x0)*sx, (y0-bottom+.5)*sy, (right-.5-x0)*sx, (y0-top+.5)*sy]
    return dict(jpeg=b64encode(out.getvalue()).decode('ascii'), bounds=[float(value) for value in bounds])
