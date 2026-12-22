"""Check whether a putative stem actually stops at the crossbar."""

from __future__ import annotations

from dataclasses import replace

import cv2
import numpy as np

from ..junctions import Candidate
from ..perspective import Lines


def _check(lab, lines: Lines, edge: Candidate) -> Candidate:
    if edge.stem is None:
        return edge
    root, end = lines.a[edge.stem], lines.b[edge.stem]
    if np.linalg.norm(root - edge.center) > np.linalg.norm(end - edge.center):
        root, end = end, root
    direction = (end - root) / np.linalg.norm(end - root)
    across = direction[::-1] * [-1.0, 1.0]
    radius = np.linalg.norm(edge.endpoints[0] - edge.endpoints[1]) * 0.5
    step = radius * np.array([0.6, 0.9, 1.2, 1.5, 1.8])[:, None] * direction

    def samples(points):
        x, y = np.rint(np.clip(points, 0, np.array(lab.shape[:2][::-1]) - 1)).astype(int).T
        return lab[y, x].astype(float)

    def signal(axis):
        return (samples(axis + 2 * across) - samples(axis - 2 * across)).mean(0)

    stem = signal(edge.center + step)
    continuation = signal(edge.center - step)
    main = np.linalg.norm(stem)
    extra = np.linalg.norm(continuation)
    forward = continuation @ stem / (1 + main * main)
    first, second = samples(edge.endpoints)
    bar = np.linalg.norm(first - second)
    # A strong, same-polarity extension favours a crossing or paint. A
    # weak bar hit by a much stronger stem cannot own that boundary.
    if (
        main < 10
        or bar < 40
        or main > 1.4 * bar
        or forward > 0.50
        or (max(edge.votes) == 1 and extra > 0.42 * main)
    ):
        return replace(edge, ambiguity=max(0.80, edge.ambiguity))
    return edge


def review(lab, lines, probes, pool):
    """Review the full vote pool once. Never move or replace either evaluation point."""
    smooth = cv2.GaussianBlur(lab, (3, 3), 0)
    revised = {id(row): _check(smooth, lines, row) for row in pool}
    return [revised.get(id(row), row) for row in probes], [revised[id(row)] for row in pool]
