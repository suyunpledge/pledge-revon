"""Verify distant vanishing points in several independent line extractions."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from ..contracts import Perspective, VanishingPoint
from ..perspective import Lines, _median, _vertical, detect, pair


@dataclass(frozen=True)
class Convergence:
    point: np.ndarray
    altitude: float
    sigma: float
    quality: float
    witness: VanishingPoint
    scale: int


def _families(lines: Lines, shape, tilt, roll_error, level) -> list[Convergence]:
    h, w = shape
    # Parameterise by normalized direction: suppress the near-duplicates
    # that otherwise fill a global shortlist in nearly parallel line fields.
    ids = np.flatnonzero(
        (abs(lines.unit[:, 0]) > 0.54) & (lines.length >= max(12, 0.04 * min(w, h)))
    )[:140]
    if len(ids) < 6:
        return []
    p = lines.mid[ids]
    length = lines.length[ids]
    unit = lines.unit[ids]
    slopes = unit[:, 1] / unit[:, 0]
    normal = unit[:, ::-1] * [-1, 1]
    b = (normal * p).sum(1)
    i, j = np.triu_indices(len(ids), 1)
    determinant = normal[i, 0] * normal[j, 1] - normal[i, 1] * normal[j, 0]
    ok = (abs(determinant) > 0.038) & (np.linalg.norm(p[i] - p[j], axis=1) > 0.13 * min(h, w))
    i, j, determinant = i[ok], j[ok], determinant[ok]
    proposals = (
        (normal[j, ::-1] * b[i, None] - normal[i, ::-1] * b[j, None])
        * [1, -1]
        / determinant[:, None]
    )
    cx = (w - 1) / 2
    alt = proposals[:, 1] - (proposals[:, 0] - cx) * tilt
    proposals = proposals[
        (alt > -0.7 * h) & (alt < 1.15 * h) & (abs(proposals[:, 0] - cx) < 5.5 * w)
    ]
    if not len(proposals):
        return []
    tolerance = np.maximum(0.012, np.minimum(0.055, 0.006 + 1.15 / length))
    weights = np.sqrt(np.minimum(length, 0.45 * h))
    ranking = []
    for batch in np.array_split(proposals, math.ceil(len(proposals) / 256)):
        ray = p[None, :, :] - batch[:, None]
        dist = np.maximum(1, np.hypot(ray[:, :, 0], ray[:, :, 1]))
        residual = np.abs((ray * normal).sum(2)) / (dist * tolerance)
        membership = np.maximum(0.0, 1 - residual**2) ** 2 * (dist > length * 0.54)
        mass = membership @ weights
        # Several disjoint directions have to meet; one strip does not suffice.
        avg = (membership @ (weights * slopes)) / np.maximum(1, mass)
        variance = (membership @ (weights * slopes**2)) / np.maximum(1, mass) - avg**2
        ranking.extend((mass * np.minimum(1.0, np.sqrt(np.maximum(0, variance)) / 0.13)).tolist())
    result: list[Convergence] = []
    tested: list[np.ndarray] = []
    for idx in np.argsort(-np.array(ranking), kind="stable"):
        if ranking[idx] < 14 or len(tested) >= 36:
            break
        q = proposals[idx]
        if any(np.linalg.norm(q - r) < 0.08 * h + 0.04 * abs(q[0] - cx) for r in tested):
            continue
        tested.append(q)
        for _ in range(4):
            d = np.maximum(1.0, np.linalg.norm(p - q, axis=1))
            miss = abs(normal @ q - b) / d
            vote = np.maximum(0.0, 1 - (miss / tolerance) ** 2) ** 2 * (d > length * 0.54)
            fit = weights * vote / (d * tolerance) ** 2
            gram = (normal.T * fit) @ normal
            if np.linalg.det(gram) < 1e-13:
                break
            q = np.linalg.solve(gram, (normal.T * fit) @ b)
        else:
            keep = np.flatnonzero(vote > 0.22)
            if len(keep) < 6 or abs(q[0] - cx) > 5.5 * w:
                continue
            height = q[1] - (q[0] - cx) * tilt
            if not -0.7 * h < height < 1.15 * h:
                continue
            sigma_proj = np.array([-tilt, 1.0])
            var = sigma_proj @ np.linalg.inv(gram) @ sigma_proj * weights[keep].mean()
            sigma = math.sqrt(max(0.0, var) + ((q[0] - cx) * roll_error) ** 2)
            spread = np.linalg.norm(np.ptp(p[keep], axis=0))
            if sigma > 0.16 * h or spread < 0.28 * min(h, w):
                continue
            angles = slopes[keep]
            # Refuse horizontal bands whose tiny slope variations could all be noise.
            if np.std(angles) < 0.029 or np.ptp(angles) < 0.08:
                continue
            independent = np.count_nonzero(abs(angles - np.median(angles)) > 0.035)
            if independent < 3:
                continue
            if any(np.linalg.norm(q - v.point) < 0.15 * h + 0.05 * abs(q[0] - cx) for v in result):
                continue
            evidence = VanishingPoint(
                xy=pair(q),
                lines=len(keep),
                residual_deg=round(
                    math.degrees(math.asin(min(1.0, float(np.median(miss[keep]))))), 4
                ),
                spread_px=round(float(spread), 2),
                examples=tuple(lines.segment(ids[j]) for j in keep[:6]),
            )
            quality = float(
                (vote @ weights) * min(1.0, np.std(angles) / 0.14) / (1 + sigma / (0.08 * h))
            )
            result.append(Convergence(q, float(height), sigma, quality, evidence, level))
    return sorted(result, key=lambda c: -c.quality)[:6]


def _pyramid(gray):
    h, w = gray.shape
    views = []
    for s in (1.0, 0.67, 0.45):
        size = (round(s * w), round(s * h))
        if min(size) < 64:
            continue
        scaled = gray if s == 1 else cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        found = detect(scaled)
        ratio = np.array([w / size[0], h / size[1]])
        a = (found.a + 0.5) * ratio - 0.5
        b = (found.b + 0.5) * ratio - 0.5
        d = np.linalg.norm(a - b, axis=1)
        views.append(Lines(a, b, (a + b) / 2, (b - a) / d[:, None], d))
    return views


def recover(gray, initial: Perspective):
    if initial.method != "unresolved" or min(gray.shape) < 128:
        return initial
    h, w = gray.shape
    views = _pyramid(gray)
    directions = []
    for lines in views:
        angle, count = _vertical(lines, min(h, w))
        if angle is not None:
            directions.append((angle, count))
    if len(directions) < 2:
        return initial
    angles = np.array([a for a, _ in directions])
    angle = _median(angles, np.array([min(n, 24) for _, n in directions]))
    uncertainty = max(math.radians(0.55), float(np.median(abs(angles - angle))))
    if uncertainty > math.radians(3):
        return initial
    proposals = []
    for i, lines in enumerate(views):
        proposals.extend(_families(lines, gray.shape, math.tan(angle), uncertainty, i))
    candidates = []
    for a in proposals:
        others = [
            b
            for b in proposals
            if b.scale != a.scale
            and abs(b.altitude - a.altitude) < 0.115 * h
            and abs(b.point[0] - a.point[0]) < 0.16 * w + 0.28 * abs(a.point[0] - w / 2)
        ]
        if not others:
            continue
        quality = a.quality + max(b.quality for b in others) * 0.65
        if len({a.scale, *(b.scale for b in others)}) >= 3:
            quality *= 1.35
        if quality < 25:
            continue
        delta = min(abs(a.altitude - b.altitude) for b in others)
        candidates.append((quality, a, max(a.sigma, 0.05 * h, delta)))
    if not candidates:
        return initial
    weight, a, sigma = max(candidates, key=lambda c: c[0])
    if any(z > 0.81 * weight and abs(b.altitude - a.altitude) > 0.2 * h for z, b, _ in candidates):
        return initial
    return Perspective(
        method="vp_uprights",
        directions=(a.witness,),
        roll_deg=round(math.degrees(angle), 5),
        uprights=max(n for _, n in directions),
        sigma_px=round(sigma, 3),
    )
