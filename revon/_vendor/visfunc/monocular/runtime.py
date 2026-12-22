"""Evaluate relative coordinates without pixels, calibration, or learned parameters."""

from __future__ import annotations

from math import hypot, radians, tan

from .contracts import Perspective, Scene


def horizon(frame: Perspective, width: int):
    if frame.method == "unresolved":
        return None
    x, y = frame.directions[0].xy
    if frame.method == "two_vp":
        u, v = frame.directions[1].xy
        slope = (v - y) / (u - x)
    else:
        if frame.roll_deg is None:
            return None
        slope = tan(radians(frame.roll_deg))
    if abs(slope) > 0.5:
        return None
    return slope, y - slope * x, frame.sigma_px


def measure(scene: Scene, index: int) -> dict:
    if type(index) is not int or not 0 <= index < len(scene.points):
        raise ValueError("unknown point index")
    point = scene.points[index]
    axis = horizon(scene.perspective, scene.size[0])
    if not axis:
        return dict(reason="no_horizon")
    if not point.contact or point.contact.kind == "tentative":
        return dict(reason="no_support")
    slope, intercept, sigma = axis
    x, y = point.xy
    u, v = point.contact.xy
    w, h = scene.size
    length = hypot(1.0, slope)
    gap = v - (intercept + slope * u)
    if gap <= sigma + 1:
        return dict(reason="near_horizon")
    # Image-aligned gauge: one image height for the ray scale, eye height
    # one, Y up, Z forward. It is not a Euclidean camera calibration.
    q = gap / (h * length)
    s = ((x - (w - 1) / 2) + slope * (y - (h - 1) / 2)) / (h * length)
    d = (y - intercept - slope * x) / (h * length)
    return dict(
        xyz=[round(s / q, 6), round(1.0 - d / q, 6), round(1.0 / q, 6)],
        inverse_z=round(q, 7),
        horizon_only_bounds=[
            round(h * length / (gap + sigma), 5),
            round(h * length / (gap - sigma), 5),
        ],
        basis=point.contact.kind,
        strength=point.contact.strength,
    )


def reproject(scene: Scene, xyz: tuple[float, float, float]) -> tuple[float, float]:
    """Invert the local chart. This verifies the chosen ray, not a physical depth."""
    from math import isfinite

    axis = horizon(scene.perspective, scene.size[0])
    if axis is None:
        raise ValueError("no usable horizon")
    if (
        len(xyz) != 3
        or not all(type(t) in (int, float) and isfinite(t) for t in xyz)
        or xyz[2] <= 0
    ):
        raise ValueError("require finite chart coordinates with positive depth")
    slope, intercept, _ = axis
    x, y, z = xyz
    w, h = scene.size
    scale = hypot(1.0, slope)
    along = x * h * scale / z + (w - 1) / 2 + slope * (h - 1) / 2
    down = (1.0 - y) * h * scale / z + intercept
    return (
        (along - slope * down) / (1 + slope * slope),
        (down + slope * along) / (1 + slope * slope),
    )


def _corridor(scene: Scene) -> bool:
    # With strong axial convergence the floor signal is often more useful
    # than isolated lettering and window frames.
    w, h = scene.size
    return any(
        abs(d.xy[0] - (w - 1) / 2) < 0.28 * w and 0.18 * h < d.xy[1] < 0.7 * h and d.lines >= 12
        for d in scene.perspective.directions
    )


def evidence(scene: Scene, index: int) -> dict:
    """Expose support reconstruction and weaker ordinal evidence as distinct quantities."""
    chart = measure(scene, index)
    p = scene.points[index]
    w, h = scene.size
    x, y = p.xy
    axis = horizon(scene.perspective, w)
    tilt = axis[0] if axis else 0.0
    height = (y - tilt * (x - (w - 1) / 2)) / h
    foot = 0.0
    if p.contact and p.contact.kind == "base":
        foot = (p.contact.xy[1] - y) * p.contact.strength / h
    vote = 0.0
    if p.layer:
        near, far = p.layer.closer, p.layer.farther
        vote = (near - far) / (0.45 + near + far)
    # This is an ordinal feature in image-height units, never a measured
    # inverse depth. Do not assign a point in space solely from this value.
    rank = height + 0.30 * foot + (0.10 if _corridor(scene) else 0.45) * vote
    return dict(
        chart=chart,
        rank=round(rank, 6),
        ownership=round(vote, 5),
        contact_shift=round(foot, 6),
        axis_corrected=bool(axis),
    )


def compare(scene: Scene, first: int, second: int) -> dict:
    if first == second:
        raise ValueError("distinct positions required")
    a, b = (evidence(scene, i) for i in (first, second))
    difference = a["rank"] - b["rank"]
    # Weak differences are easily reversed by a small shift in the contact.
    if abs(difference) < 0.025:
        return dict(value=None, reason="near_tie", difference=round(difference, 5))
    if not a["axis_corrected"] and abs(a["ownership"] - b["ownership"]) < 0.1:
        return dict(value=None, reason="no_directional_evidence", difference=round(difference, 5))
    return dict(
        value=first if difference > 0 else second, basis="ordinal", difference=round(difference, 5)
    )


def proximity(scene: Scene, anchor: int, first: int, second: int) -> dict:
    """Return relative *axial* proximity. The answer need not minimise 3D Euclidean distance."""
    indices = (anchor, first, second)
    if len(set(indices)) != 3:
        raise ValueError("distinct positions required")
    rows = [evidence(scene, i) for i in indices]
    a, b, c = [r["rank"] for r in rows]
    gap = [abs(b - a), abs(c - a)]

    def result(basis, values, minimum):
        x, y = values
        valid = abs(x - y) > max(minimum, 0.12 * max(x, y))
        return dict(
            value=(first if x < y else second) if valid else None,
            basis=basis,
            gaps=[round(x, 6), round(y, 6)],
            **({} if valid else {"reason": "near_tie"}),
        )

    if all("xyz" in r["chart"] for r in rows):
        u, v, w = [r["chart"]["xyz"][2] for r in rows]
        physical = [abs(v - u), abs(w - u)]
        if (physical[0] - physical[1]) * (gap[0] - gap[1]) < 0:
            return dict(value=None, reason="support_order_disagree", gaps=physical)
        return result("support_z", physical, 0.001)
    if not rows[0]["axis_corrected"] and max(abs(z["ownership"]) for z in rows) < 0.10:
        return dict(value=None, reason="no_directional_evidence")
    # Without reliable support at all three locations, a monotonic
    # transformation can flip the answer when the anchor is between them.
    if (b - a) * (c - a) < 0:
        return dict(value=None, reason="ambiguous_spacing", gaps=gap)
    return result("same_side_order", gap, 0.025)


def ownership(scene: Scene, first: int, second: int) -> dict:
    if type(first) is not int or type(second) is not int or first == second:
        raise ValueError("distinct boundary points required")
    edge = next((e for e in scene.boundaries if {first, second} == set(e.points)), None)
    if edge is None:
        return dict(value=None, reason="no_shared_boundary")
    a, b = edge.ownership
    strength = abs(a - b) * (1 - edge.ambiguity)
    if strength >= 0.32:
        return dict(
            value=edge.points[0 if a > b else 1],
            basis="contour_termination",
            margin=round(strength, 5),
        )
    if edge.ambiguity >= 0.7 and edge.stem is None:
        return dict(value="no_step", basis="repeated_band", margin=round(edge.ambiguity, 5))
    return dict(value=None, reason="weak_or_competing_edges", margin=round(strength, 5))


def query(scene: Scene, expression: str) -> dict:
    """Read-only, zero-based indices. A missing value always carries a reason."""
    if not isinstance(expression, str) or len(expression) > 72:
        raise ValueError("invalid expression")
    op, *args = expression.split(":")
    sizes = {"point": 1, "front": 2, "near": 3, "cover": 2}
    if (
        op not in sizes
        or len(args) != sizes[op]
        or any(not a.isascii() or not a.isdigit() or len(a) > 2 for a in args)
    ):
        raise ValueError("unknown query or wrong argument count")
    ids = list(map(int, args))
    if any(i >= len(scene.points) for i in ids):
        raise ValueError("point outside packet")
    if op == "point":
        return evidence(scene, ids[0])
    if op == "front":
        return compare(scene, ids[0], ids[1])
    if op == "near":
        return proximity(scene, ids[0], ids[1], ids[2])
    return ownership(scene, ids[0], ids[1])
