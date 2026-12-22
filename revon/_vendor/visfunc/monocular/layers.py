"""Transmit local contour ownership only across photometrically compatible surfaces."""

from __future__ import annotations

import numpy as np

from .contracts import LayerVotes


def collect(lab, points, edges):
    """A cap gets one vote: the strongest compatible witness on each side.

    A foreground and background vote arriving with the same strength cancel.
    Colour similarity at the endpoints is insufficient if the path between
    them crosses a differently coloured patch.
    """
    if not points:
        return []
    if not edges:
        return [LayerVotes(closer=0.0, farther=0.0) for _ in points]
    probes = np.vstack([e.endpoints for e in edges])
    colors = lab[probes[:, 1], probes[:, 0]].astype(float)
    pts = np.array([p.xy for p in points], int)
    pc = lab[pts[:, 1], pts[:, 0]].astype(float)
    reach = 0.21 * min(lab.shape[:2])
    signed = np.array([(e.strength[0] - e.strength[1]) * (1 - e.ambiguity) for e in edges])
    # Bound memory by tracing one slice of each segment at a time.
    maximum = np.zeros((len(pts), len(probes)))
    for step in np.linspace(0.04, 0.96, 11):
        xy = np.rint(pts[:, None] * (1 - step) + probes[None] * step).astype(int)
        sample = lab[xy[..., 1], xy[..., 0]].astype(float)
        maximum = np.maximum(maximum, np.linalg.norm(sample - pc[:, None], axis=2))
    distance = np.linalg.norm(pts[:, None] - probes, axis=2)
    colour = np.linalg.norm(pc[:, None] - colors, axis=2)
    weight = np.exp(
        -1.5 * (distance / reach) ** 1.2 - 0.5 * (colour / 22) ** 1.5 - 0.5 * (maximum / 36) ** 1.1
    )
    contribution = (weight[:, ::2] - weight[:, 1::2]) * signed
    # Several terminating contours on the same edge are correlated.
    caps: dict[int, list[int]] = {}
    for i, e in enumerate(edges):
        caps.setdefault(e.cap, []).append(i)
    values = np.column_stack(
        [
            contribution[np.arange(len(pts)), np.asarray(ids)[abs(contribution[:, ids]).argmax(1)]]
            for ids in caps.values()
        ]
    )
    return [
        LayerVotes(
            closer=round(float(row[row > 0].sum()), 5), farther=round(float(-row[row < 0].sum()), 5)
        )
        for row in values
    ]
