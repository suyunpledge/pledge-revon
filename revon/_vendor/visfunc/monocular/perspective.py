"""Line-family consensus in an unknown camera; no EXIF focal length or horizon prior."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from .contracts import Perspective, VanishingPoint


def pair(point):
    return tuple(round(float(x), 3) for x in point)


@dataclass(frozen=True)
class Lines:
    a: np.ndarray
    b: np.ndarray
    mid: np.ndarray
    unit: np.ndarray
    length: np.ndarray

    def segment(self, i):
        return pair(self.a[i]), pair(self.b[i])


def detect(gray):
    h, w = gray.shape
    result = None
    if min(h, w) >= 20:
        result = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    lines = np.zeros((0, 2, 2)) if result is None else result.reshape(-1, 2, 2).astype(float)
    lines = np.clip(lines, 0, [w - 1, h - 1])
    length = np.linalg.norm(lines[:, 1] - lines[:, 0], axis=1)
    ids = np.argsort(-length, kind="stable")
    ids = ids[length[ids] >= max(7, 0.014 * min(w, h))][:720]
    a, b = lines[ids].transpose(1, 0, 2)
    return Lines(a, b, (a + b) * 0.5, (b - a) / length[ids, None], length[ids])


def _median(values, weight):
    order = np.argsort(values, kind="stable")
    pos = np.searchsorted(np.cumsum(weight[order]), weight.sum() / 2)
    return float(values[order[pos]])


def _vertical(lines, scale):
    use = np.flatnonzero((abs(lines.unit[:, 0]) < 0.39) & (lines.length >= scale * 0.067))
    if len(use) < 3:
        return None, len(use)
    angle = np.arctan(-lines.unit[use, 0] / lines.unit[use, 1])
    weight = np.sqrt(lines.length[use])
    best = _median(angle, weight)
    valid = abs(angle - best) < np.radians(6)
    count = int(valid.sum())
    if count < 3 or np.ptp(lines.mid[use[valid], 0]) < 0.15 * scale:
        return None, count
    return _median(angle[valid], weight[valid]), count


def _models(lines, ids, shape):
    h, w = shape
    if len(ids) < 4:
        return []
    mid = lines.mid[ids]
    length = lines.length[ids]
    normal = lines.unit[ids][:, ::-1] * [-1, 1]
    intercept = (normal * mid).sum(1)
    # Intersections propose hypotheses. Convergence of almost parallel
    # copies of one edge is not evidence of a camera direction.
    i, j = np.triu_indices(len(mid), 1)
    det = normal[i, 0] * normal[j, 1] - normal[j, 0] * normal[i, 1]
    ok = (abs(det) > 0.062) & (np.linalg.norm(mid[i] - mid[j], axis=1) > 0.075 * h)
    i, j, det = i[ok], j[ok], det[ok]
    crossings = (
        (normal[j, ::-1] * intercept[i, None] - normal[i, ::-1] * intercept[j, None])
        * [1, -1]
        / det[:, None]
    )
    bound = np.abs(crossings - [w / 2, h / 2]) / [w, h]
    crossings = crossings[(bound[:, 0] < 9) & (bound[:, 1] < 1.3)]
    if not len(crossings):
        return []
    # Each vote measures the sine of the line-of-sight residual, allowing
    # one pixel of endpoint error. Score distinct places, not repeated edges.
    angle = np.minimum(0.07, 0.011 + 1.05 / length)
    weight = np.sqrt(np.minimum(length, h * 0.6))
    score = []
    for batch in np.array_split(crossings, math.ceil(len(crossings) / 400)):
        ray = mid[None, :, :] - batch[:, None, :]
        norm = np.maximum(1, np.hypot(ray[:, :, 0], ray[:, :, 1]))
        dist = np.abs((ray * normal).sum(2)) / (norm * angle)
        votes = (np.maximum(0, 1 - dist**2) ** 2) * (norm > length * 0.52)
        score.extend((votes @ weight).tolist())
    results: list[tuple[np.ndarray, np.ndarray, float, VanishingPoint, float]] = []
    for k in np.argsort(-np.array(score), kind="stable")[:500]:
        point = crossings[k]
        if any(np.linalg.norm(point - r[0]) < 0.12 * h for r in results):
            continue
        for _ in range(5):
            radius = np.maximum(3.0, np.linalg.norm(point - mid, axis=1))
            error = abs(normal @ point - intercept) / radius
            q = np.maximum(0, 1 - (error / angle) ** 2) ** 2 * (radius > length * 0.52)
            fit = q * weight / (radius * angle) ** 2
            matrix = (normal.T * fit) @ normal
            if q.sum() < 3 or np.linalg.det(matrix) < 1e-10:
                break
            point = np.linalg.solve(matrix, (normal.T * fit) @ intercept)
        else:
            used = np.flatnonzero(q > 0.18)
            if len(used) < 4 or abs(point[1] - h / 2) > h * 1.4 or abs(point[0] - w / 2) > 10 * w:
                continue
            spread = float(np.linalg.norm(np.ptp(mid[used], axis=0)))
            angular = np.arctan2(normal[used, 0], normal[used, 1])
            diversity = 1 - abs(np.average(np.exp(2j * angular), weights=weight[used]))
            if spread < 0.28 * h or diversity < 0.009:
                continue
            if any(
                np.linalg.norm(point - r[0]) < 0.13 * h
                or np.count_nonzero(np.isin(used, r[1])) >= 0.65 * min(len(r[1]), len(used))
                for r in results
            ):
                continue
            strength = (
                (q @ weight) * min(1.0, spread / (0.58 * h)) * min(1.0, math.sqrt(diversity / 0.06))
            )
            residual = math.degrees(math.asin(min(1.0, float(np.median(error[used])))))
            # Y scatter of the weighted line intersections is a stability
            # diagnostic. It is not a statistical confidence interval.
            scatter = math.sqrt(max(0, np.linalg.inv(matrix)[1, 1] * weight[used].mean()))
            desc = VanishingPoint(
                xy=pair(point),
                lines=len(used),
                residual_deg=round(residual, 4),
                spread_px=round(spread, 2),
                examples=tuple(lines.segment(ids[t]) for t in used[:6]),
            )
            results.append((point, used, strength, desc, scatter))
            if len(results) >= 12:
                break
    return sorted(results, key=lambda row: -row[2])


def estimate(lines, shape):
    h, w = shape
    roll, n = _vertical(lines, min(w, h))
    tilt = 0.0 if roll is None else math.tan(roll)
    parts = dict(roll_deg=None if roll is None else round(math.degrees(roll), 5), uprights=n)
    missing = Perspective(method="unresolved", directions=(), sigma_px=None, **parts)
    ids = np.flatnonzero(
        (np.abs(lines.unit[:, 0]) > 0.5) & (lines.length >= max(14, 0.041 * min(h, w)))
    )[:148]
    models = _models(lines, ids, shape)
    # A large fraction of photographic lines belong to just one surface.
    # Do not force a horizontal vanishing direction out of an upright family.
    candidates = []
    for i, (a, ai, sa, da, ea) in enumerate(models):
        for b, bi, sb, db, eb in models[i + 1 :]:
            if abs(a[0] - b[0]) < 0.6 * w:
                continue
            m = (a[1] - b[1]) / (a[0] - b[0])
            y = a[1] + m * ((w - 1) / 2 - a[0])
            if (
                abs(m) > 0.36
                or abs(tilt - m) > (0.078 if roll is not None else 0.24)
                or not -0.65 * h < y < 1.15 * h
            ):
                continue
            # Reject near-identical families voting for two apparent centres.
            if len(np.intersect1d(ai, bi)) > 0.25 * min(len(ai), len(bi)):
                continue
            spread = max(ea, eb)
            if spread > 0.12 * h:
                continue
            quality = math.sqrt(sa * sb) / (1 + 8 * abs(m - tilt))
            candidates.append((quality, (da, db), max(2.0, spread, 0.025 * h)))
    if candidates:
        _, directions, sigma = max(candidates, key=lambda t: t[0])
        return Perspective(
            method="two_vp", directions=directions, sigma_px=round(sigma, 3), **parts
        )
    if roll is not None:
        for point, used, strength, desc, err in models:
            if (
                len(used) >= 6
                and strength > 21
                and err < 0.1 * h
                and abs(point[0] - w / 2) < 1.6 * w
                and -0.55 * h < point[1] < 1.05 * h
            ):
                sigma = max(0.06 * h, err + abs(point[0] - w / 2) * 0.04)
                return Perspective(
                    method="vp_uprights", directions=(desc,), sigma_px=round(sigma, 3), **parts
                )
    return missing
