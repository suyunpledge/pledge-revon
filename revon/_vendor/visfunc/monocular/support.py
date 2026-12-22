"""Local surface and support hypotheses from connected colours and visible contact seams."""

from __future__ import annotations

import cv2
import numpy as np

from .contracts import Contact, Landmark
from .perspective import pair


def clamp(x):
    return round(float(np.clip(x, 0.0, 1.0)), 4)


def texture_map(lab):
    local = cv2.boxFilter(lab.astype(np.float32), -1, (5, 5))
    return np.linalg.norm(local - lab, axis=2)


def locations(lab, texture):
    """Prefer the inside of a contrasting surface over a mixed-depth edge.
    Use a stratified 4 by 3 sampling grid, identical for both comparison arms.
    """
    h, w = texture.shape
    if min(w, h) < 32:
        return []
    e = cv2.Canny(lab[:, :, 0], 35, 90)
    d = cv2.distanceTransform(255 - e, cv2.DIST_L2, 3)
    margin = max(3, int(0.016 * min(w, h)))
    near = np.minimum(1.0, d / (margin + 1))
    sob = cv2.GaussianBlur(lab.astype("f"), (5, 5), 1)
    outer = cv2.GaussianBlur(lab.astype("f"), (0, 0), margin * 1.9)
    contrast = np.linalg.norm(sob - outer, axis=2)
    score = np.log1p(contrast / 2) / (1 + texture * 0.045) + near * 2.5
    sites = []
    for mid in (0.425, 0.612, 0.793):
        for col in range(4):
            x0, x1 = int((col + 0.08) * w / 4), int((col + 0.92) * w / 4)
            y0, y1 = int((mid - 0.085) * h), int((mid + 0.085) * h)
            window = score[y0:y1, x0:x1]
            v, u = np.indices(window.shape)
            weight = np.square((u / window.shape[1] - 0.5) * 1.65) + np.square(
                (v / window.shape[0] - 0.5) * 1.65
            )
            index = np.argmax(window - 0.8 * weight)
            j, i = np.unravel_index(index, window.shape)
            sites.append((int(x0 + i), int(y0 + j)))
    return sites


def _component(lab, x, y, limit):
    h, w = lab.shape[:2]
    r = max(14, int(0.20 * min(w, h)))
    lo, hi = max(0, x - r), min(w, x + r + 1)
    top, end = max(0, y - r), min(h, y + 2 * r + 1)
    mask = np.zeros((end - top + 2, hi - lo + 2), np.uint8)
    tol = (limit, int(limit * 0.65), int(limit * 0.65))
    flags = cv2.FLOODFILL_FIXED_RANGE | cv2.FLOODFILL_MASK_ONLY | 4 | (1 << 8)
    count, _, _, box = cv2.floodFill(
        lab[top:end, lo:hi], mask, (x - lo, y - top), 0, tol, tol, flags
    )
    area = mask[1:-1, 1:-1]
    _, _, mw, mh = box
    if count < 16 or mw < 4 or mh < 4:
        return None
    used = np.flatnonzero(area.any(0))
    bottom = area.shape[0] - 1 - area[::-1, used].argmax(0)
    fraction = float(np.mean(bottom == len(area) - 1))
    extent = lo + used
    return extent, top + bottom, mw, mh, fraction


def _base(lab, lines, x, y, component):
    xs, edge, w, h, truncated = component
    total, width = lab.shape[:2]
    if truncated > 0.25 or w > 0.8 * width or h < 7:
        return None
    baseline = int(np.quantile(edge, 0.86))
    if baseline < y or baseline + 4 >= total:
        return None
    # Find a bottom contour with at least a short run of co-linear samples.
    margin = max(2, min(6, round(0.05 * h)))
    on = (abs(edge - baseline) <= margin) & (abs(xs - x) <= max(5, 0.52 * w))
    if on.sum() < max(4, 0.15 * w):
        return None
    u = xs[on]
    v = np.clip(edge[on], 2, total - 4)
    inside = lab[v - 1, u].astype(float)
    below = lab[v + 3, u].astype(float)
    gradient = np.linalg.norm(inside - below, axis=1)
    coverage = float(np.mean(gradient > 15))
    continuity = np.exp(-np.median(np.linalg.norm(below - np.median(below, axis=0), axis=1)) / 32)
    seam = coverage * continuity * min(1.0, len(u) / max(6, w * 0.4))
    # At a contact, a roughly upright outline can end near the seam.
    ends = np.maximum(lines.a[:, 1], lines.b[:, 1])
    borders = np.minimum(abs(lines.mid[:, 0] - xs.min()), abs(lines.mid[:, 0] - xs.max()))
    near = (abs(lines.unit[:, 0]) < 0.4) & (borders < max(4, w * 0.18))
    near &= (abs(ends - baseline) < max(6, h * 0.28)) & (lines.length >= h * 0.4)
    upright = max(min(1.0, max(0, h - 4) / max(12, w)), float(near.any()))
    if seam < 0.25 or upright < 0.23:
        return None
    x_contact = int(u[np.argmin(abs(u - x))])
    if abs(x_contact - x) > max(0.5 * (baseline - y), 4):
        return None
    return x_contact, baseline, w, float(seam), float(upright)


def contact(lab, lines, point, horizon):
    """Two independent colour tolerances must agree before adopting a displaced base."""
    x, y = map(int, point)
    h, w = lab.shape[:2]
    components = [_component(lab, x, y, t) for t in (17, 34)]
    candidates = [_base(lab, lines, x, y, row) for row in components if row is not None]
    base = [b for b in candidates if b is not None]
    support = 0.0
    if len(base) == 2:
        a, b = base
        dx = abs(a[0] - b[0])
        dy = abs(a[1] - b[1])
        agreement = np.exp(-(dx + dy) / max(5, 0.04 * h))
        support = float(agreement * np.sqrt(a[3] * b[3] * a[4] * b[4]))
        if support >= 0.35 and dy <= max(4, 0.022 * h):
            tx, ty, mw, seam, upright = min(base, key=lambda r: abs(r[0] - x))
            if horizon is None or ty > horizon[0] * tx + horizon[1] + horizon[2]:
                return Contact(
                    xy=(tx, ty),
                    kind="base",
                    strength=clamp(support),
                    width_px=mw,
                    seam=clamp(seam),
                    upright=clamp(upright),
                )
    # A large connected lower surface can support an on-plane hypothesis
    # at this actual point. Do not extend the surface to the bottom of frame.
    room = horizon is not None and y > horizon[0] * x + horizon[1] + horizon[2]
    scale = min(w, h)
    broad = max(
        [0.0] + [min(1.0, min(r[2], r[3]) / (0.14 * scale)) for r in components if r is not None]
    )
    touching = any(r is not None and r[4] > 0.25 for r in components)
    aligned = False
    if room:
        near = (abs(lines.mid[:, 0] - x) < 0.18 * scale) & (abs(lines.mid[:, 1] - y) < 0.12 * scale)
        aligned = bool((near & (abs(lines.unit[:, 1]) < 0.8)).sum() >= 2)
    spatial = (
        0.3 * broad + 0.3 * touching + 0.2 * aligned + 0.2 * min(1.0, max(0, y / h - 0.45) * 3)
    )
    on_plane = bool(room and spatial >= 0.33)
    return Contact(
        xy=pair(point),
        kind="surface" if on_plane else "tentative",
        strength=clamp(spatial if on_plane else min(0.3, support)),
        width_px=0.0,
        seam=clamp(max([0.0] + [r[3] for r in base])),
        upright=clamp(max([0.0] + [r[4] for r in base])),
    )


def landmark(rgb, texture, at, foot=None):
    x, y = np.rint(at).astype(int)
    return Landmark(
        xy=pair(at),
        rgb="#" + bytes(rgb[y, x]).hex().upper(),
        texture=round(float(texture[y, x]), 2),
        contact=foot,
    )
