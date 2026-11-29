"""Replace an isolated silhouette with compatible grain sampled from the same raster."""
import cv2
import numpy as np
from PIL import Image

from revon._vendor.visfunc.geometry import iou
from .grain_redraw import grain_axis, grain_layout, redraw
from .local_tool_runtime import ToolFailure


def _silhouette(tile, roi, target):
    # Segment at a bounded scale; extend to include the contact shadow when blending.
    h, w = tile.shape[:2]
    scale = min(1, 480 / max(w, h))
    small = cv2.resize(tile, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    x, y, r, b = (v - roi[i % 2] for i, v in enumerate(target))
    pad = max(2, round(min(r-x, b-y) * .05))
    x0, y0 = max(1, round((x-pad)*scale)), max(1, round((y-pad)*scale))
    x1 = min(small.shape[1]-1, round((r+pad)*scale))
    y1 = min(small.shape[0]-1, round((b+pad)*scale))
    if min(x1-x0, y1-y0) < 6:
        raise ToolFailure('目标附近可用于分离纹理的像素不足。')
    labels = np.zeros(small.shape[:2], np.uint8)
    cv2.grabCut(small, labels, (x0, y0, x1-x0, y1-y0), None, None, 4, cv2.GC_INIT_WITH_RECT)
    mask = (labels & 1).astype(np.uint8)
    _, components, stats, _ = cv2.connectedComponentsWithStats(mask)
    matches = []
    for idx, (cx, cy, cw, ch, area) in enumerate(stats[1:], 1):
        box = (cx/scale, cy/scale, (cx+cw)/scale, (cy+ch)/scale)
        if area >= .16 * cw * ch and iou(box, (x, y, r, b)) >= .70:
            matches.append(idx)
    if len(matches) != 1:
        raise ToolFailure('目标轮廓与识别框不一致，无法安全补纹理。')
    return cv2.resize((components == matches[0]).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)


def _donor(image, tile, collar, protected):
    h, w = tile.shape[:2]
    scale = min(1, 480 / max(image.size))
    sw, sh = max(1, round(w*scale)), max(1, round(h*scale))
    frame = cv2.resize(np.asarray(image), (max(sw, round(image.width*scale)), max(sh, round(image.height*scale))),
                       interpolation=cv2.INTER_AREA)
    template = cv2.resize(tile, (sw, sh), interpolation=cv2.INTER_AREA)
    ring = cv2.resize(collar, (sw, sh), interpolation=cv2.INTER_AREA) > .85
    axis = grain_axis(cv2.cvtColor(template, cv2.COLOR_RGB2GRAY), ring)
    scores = cv2.matchTemplate(frame, template, cv2.TM_SQDIFF, mask=ring.astype(np.uint8))
    # Every pixel of the donor rectangle must clear identified objects and their shadows.
    guards = []
    for x, y, r, b in protected:
        border = max(4, round(.05 * (b-y)))
        shadow = max(border, round(.20 * (b-y)))
        guards.append((x-border, y-border, r+border, b+shadow))
    for x, y, r, b in guards:
        scores[max(0, int(np.floor((y-h)*scale))):max(0, int(np.ceil(b*scale))+1),
               max(0, int(np.floor((x-w)*scale))):max(0, int(np.ceil(r*scale))+1)] = np.inf
    # Prefer compatible boundary color/contrast; do not copy an unrelated surface into the hole.
    sample = template[ring].astype(np.float32)
    spread = np.mean(np.std(sample, axis=0))
    low, high = np.percentile(sample, [1, 99], axis=0)
    for _ in range(8):
        sy, sx = np.unravel_index(scores.argmin(), scores.shape)
        if not np.isfinite(scores[sy, sx]):
            break
        error = np.sqrt(max(0, float(scores[sy, sx])) / (3 * len(sample)))
        if error > min(32, max(10, 2*spread)):
            break
        x = min(image.width-w, round(sx / scale))
        y = min(image.height-h, round(sy / scale))
        donor = (x, y, x+w, y+h)
        if not any(x < r and x+w > l and y < b and y+h > t for l,t,r,b in guards):
            patch = frame[sy:sy+sh, sx:sx+sw]
            try:
                other = grain_axis(cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY), np.ones((sh, sw), bool))
            except ToolFailure:
                other = np.zeros(2)
            unfamiliar = np.any((patch < low-18) | (patch > high+18), axis=2)
            if axis @ other >= .8 and np.mean(unfamiliar) < .015:
                return donor
        radius = max(1, min(sh, sw)//10)
        scores[max(0, sy-radius):sy+radius+1, max(0, sx-radius):sx+radius+1] = np.inf
    raise ToolFailure('原图中找不到足够大、方向和颜色相符的空白纹理区域。')


def restore_texture(image, roi, target, protected):
    if any(roi[0] < r and roi[2] > x and roi[1] < b and roi[3] > y for x,y,r,b in protected):
        raise ToolFailure('选区包含需要保留的物体。')
    tile = np.asarray(image.crop(roi))
    mask = _silhouette(tile, roi, target)
    distance = cv2.distanceTransform(1-mask, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    radius = max(3, (target[3]-target[1]) * .16)
    alpha = np.clip((1.65*radius-distance) / (.65*radius), 0, 1)
    collar = (distance > 1.65*radius) & (distance <= 2.4*radius)
    # Refuse a clipped silhouette; use a feather when the shadow approaches the region edge.
    if np.any(mask[0]) or np.any(mask[-1]) or np.any(mask[:, 0]) or np.any(mask[:, -1]):
        raise ToolFailure('目标未被编辑区域完整包围。')
    # Taper the feather at a clipped quadrant edge, keeping the identified silhouette opaque.
    yy, xx = np.ogrid[:tile.shape[0], :tile.shape[1]]
    edge = np.minimum(np.minimum(xx, tile.shape[1]-1-xx), np.minimum(yy, tile.shape[0]-1-yy))
    alpha = np.maximum(mask, np.minimum(alpha, edge / max(2, .35*radius))).astype(np.float32)
    x, y, w, h = cv2.boundingRect((collar | (alpha > 0)).astype(np.uint8))
    crop = np.s_[y:y+h, x:x+w]
    source, ring = tile[crop], collar[crop]
    clean = distance[crop] > 1.65*radius
    layout = grain_layout(source, clean)
    donor = None
    if layout is None or layout[1] is None:
        try:
            donor = _donor(image, source, ring.astype(np.float32), [target, *protected])
        except ToolFailure:
            if layout is None:
                raise
    if donor:
        texture = np.asarray(image.crop(donor)).astype(np.float32)
        color_offset = np.median(source[ring].astype(np.float32)-texture[ring], axis=0)
        texture = np.clip(texture+color_offset, 0, 255)
        fill = {'fill_method': 'source_texture', 'texture_source_px': donor}
    else:
        texture, details = redraw(image, (roi[0]+x, roi[1]+y), clean, alpha[crop] > 0, layout, [target, *protected])
        fill = {'fill_method': 'masked_grain_redraw', 'reason': 'grain_turn' if layout[1] else 'no_matching_donor',
                **details}
    weight = alpha[crop][..., None]
    blended = np.rint(source*(1-weight) + texture*weight).astype(np.uint8)
    corrected = image.copy()
    corrected.paste(Image.fromarray(blended), (roi[0]+x, roi[1]+y))
    return corrected, fill, Image.fromarray((alpha > 0).astype('uint8')*255)
