"""Observe which side owns an edge when a second contour ends at it."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .contracts import Boundary
from .perspective import pair
from .support import clamp


@dataclass
class Candidate:
    center: np.ndarray
    cap: int
    stem: int | None
    endpoints: np.ndarray
    votes: tuple[int, int]
    strength: np.ndarray
    contrast: float
    continuity: float
    ambiguity: float
    quality: float


def _branches(lines, k, tol):
    # Use the endpoint nearest to the centre line. A crossing line has an
    # endpoint on neither side of the intersection, so it cannot vote as a T.
    tangent = lines.unit[k]
    n = tangent[::-1] * [-1, 1]
    p = lines.a[k]
    a, b = lines.a - p, lines.b - p
    da, db = a @ n, b @ n
    first = abs(da) <= abs(db)
    start = np.where(first[:, None], a, b)
    along = start @ tangent
    distance = np.minimum(abs(da), abs(db))
    depth = np.where(first, db, da)
    angle = abs(lines.unit @ n)
    margin = np.minimum(along, lines.length[k] - along)
    eligible = (
        (distance <= tol)
        & (angle >= 0.48)
        & (margin >= max(5.0, 1.8 * tol))
        & (abs(depth) >= max(6.0, tol * 2))
    )
    selected = np.flatnonzero(eligible)
    if not len(selected):
        return n, np.empty((0, 4))
    quality = (1 - distance[selected] / (2 * tol)) * angle[selected] ** 0.6
    quality *= np.minimum(1, abs(depth[selected]) / (tol * 6)) * np.minimum(
        1, margin[selected] / (3 * tol)
    )
    return n, np.column_stack([selected, along[selected], np.sign(depth[selected]), quality])


def _probe(lab, lines, k, n, branches, index, unit):
    # The test probes sit inside the two patches rather than exactly on
    # the edge. Both alternatives use the identical observed locations.
    t = lines.unit[k]
    length = lines.length[k]
    anchor = length / 2 if index is None else branches[index, 1]
    c = lines.a[k] + anchor * t
    radius = min(max(4.0, unit * 0.019), length * 0.21)
    reach = min(radius * 1.25, 0.75 * min(anchor, length - anchor))
    if reach < 2.7:
        return None
    offsets = np.array([1, -1])
    # The first sampled patch is +n, the second is -n.
    profile = (
        c[None, None, None, :]
        + offsets[:, None, None, None]
        * radius
        * n[None, :]
        * np.array([0.45, 1.0, 1.5])[None, None, :, None]
    )
    profile = profile + reach * t[None, :] * np.array([-1.0, -0.5, 0.5, 1.0])[None, :, None, None]
    h, w = lab.shape[:2]
    if np.any(profile < [1, 1]) or np.any(profile > [w - 2, h - 2]):
        return None
    pixels = np.rint(profile).astype(int)
    sampled = lab[pixels[..., 1], pixels[..., 0]].astype(float)
    diff = np.linalg.norm(sampled[0] - sampled[1], axis=-1)
    continuity = float(np.mean(diff > 13))
    contrast = min(1.0, float(np.median(diff)) / 50.0)
    if continuity < 0.5 or contrast < 0.24:
        return None
    sides = np.linalg.norm(sampled[:, 0] - sampled[:, -1], axis=2)
    variability = np.median(sides, axis=1)
    # Move the probes along the bar, away from the terminating contour.
    side = int(np.argmax(diff[[0, -1]].mean(axis=1)))
    locations = pixels[:, 0 if side == 0 else -1, 1]
    votes = []
    weights = []
    for direction in offsets:
        group = branches[branches[:, 2] == -direction]
        votes.append(len(group))
        local = group[:, 3] * np.exp(-abs(group[:, 1] - anchor) / max(2 * radius, 0.4 * length))
        weights.append(
            float(local.max(initial=0)) + min(0.4, float(local.sum() - local.max(initial=0)) * 0.2)
        )
    support = np.array(weights)
    # A branch on either side at the same position suggests a cross instead.
    mixed = min(support) / max(0.1, max(support))
    # A very thin stripe often continues with the old surface behind it.
    leakage = np.linalg.norm(sampled[0, :, 0] - sampled[1, :, -1], axis=1)
    opposite = np.linalg.norm(sampled[1, :, 0] - sampled[0, :, -1], axis=1)
    stripe = max(float(np.mean(leakage < 10)), float(np.mean(opposite < 10)))
    # Is one band repeated across the other? This is common on lane
    # markings, shelves and window frames even with a perfect T junction.
    repeated = 0.0
    for factor in (2.0, 3.0, 4.0):
        across = (
            c
            + factor * offsets[:, None, None] * radius * n
            + reach * t * np.array([-1.0, -0.5, 0.5, 1.0])[None, :, None]
        )
        if np.any(across < 0) or np.any(across > [w - 1, h - 1]):
            continue
        other = np.rint(across).astype(int)
        outer = lab[other[..., 1], other[..., 0]].astype(float)
        similar = np.linalg.norm(outer - sampled[::-1, :, 1], axis=-1)
        threshold = np.minimum(19.0, diff[:, 1] * 0.32)
        repeated = max(repeated, float(np.mean(similar < threshold, axis=1).max()))
    ambiguous = max(mixed, 0.88 * stripe, 1 - continuity)
    stable = np.exp(-variability / 47)
    strength = np.clip(
        (1 - np.exp(-2.4 * support)) * (0.48 + 0.52 * stable) * (0.5 + 0.5 * contrast) * continuity,
        0,
        1,
    )
    quality = (0.3 + contrast) * continuity * np.sqrt(min(length, unit * 0.33))
    if index is not None:
        quality *= max(strength) * (0.6 + 0.4 * branches[index, 3]) * (1 - 0.8 * ambiguous)
    else:
        ambiguous = max(ambiguous, repeated)
        quality *= 0.15 + repeated
    return Candidate(
        c,
        k,
        None if index is None else int(branches[index, 0]),
        locations,
        (votes[0], votes[1]),
        strength,
        contrast,
        continuity,
        ambiguous,
        float(quality),
    )


def find(lab, lines, *, limit=6):
    """Reserve some ordinary edges to test false occlusions as well as positive cases."""
    scale = min(lab.shape[:2])
    smooth = cv2.GaussianBlur(lab, (3, 3), 0)
    junctions = []
    ordinary = []
    for k in np.flatnonzero(lines.length >= max(16, 0.045 * scale))[:210]:
        n, branches = _branches(lines, k, max(3, 0.009 * scale))
        if len(branches):
            for j in np.argsort(-branches[:, 3], kind="stable")[:2]:
                a = _probe(smooth, lines, k, n, branches, j, scale)
                if a and a.quality > 0:
                    junctions.append(a)
        else:
            a = _probe(smooth, lines, k, n, branches, None, scale)
            if a:
                ordinary.append(a)
    selected: list[Candidate] = []
    for rows, quota in ((junctions, max(0, limit - 2)), (ordinary, limit), (junctions, limit)):
        for item in sorted(rows, key=lambda e: -e.quality):
            if len(selected) >= quota:
                break
            if any(
                np.linalg.norm(item.center - r.center) < max(17, 0.11 * scale) or item.cap == r.cap
                for r in selected
            ):
                continue
            selected.append(item)
    return sorted(selected, key=lambda e: (e.center[1], e.center[0])), junctions


def boundary(lines, edge: Candidate, slots, reverse):
    order = (1, 0) if reverse else (0, 1)
    return Boundary(
        points=tuple(slots),
        center=pair(edge.center),
        cap=lines.segment(edge.cap),
        stem=None if edge.stem is None else lines.segment(edge.stem),
        stem_votes=(edge.votes[order[0]], edge.votes[order[1]]),
        ownership=tuple(clamp(edge.strength[i]) for i in order),
        contrast=clamp(edge.contrast),
        continuity=clamp(edge.continuity),
        ambiguity=clamp(edge.ambiguity),
    )
