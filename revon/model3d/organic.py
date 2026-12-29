"""Closed mesh primitives for layered figures, wings, horn tips and hair."""
import math

from . import profiles
from .mesh import Mesh, cross, dot, length, sub


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _scale(v, factor):
    return tuple(x * factor for x in v)


def _unit(v):
    size = length(v)
    if size < 1e-9:
        raise ValueError('Sweep has a repeated point or a reversal.')
    return _scale(v, 1 / size)


def _walls(faces, a, b, c, d):
    faces.extend(((a, b, c), (a, c, d)))


def sweep(centres, radii, sides):
    """Parallel-transport a circular section along the centreline, then cap both ends."""
    tangents = [_unit(sub(centres[min(i + 1, len(centres) - 1)], centres[max(0, i - 1)]))
                for i in range(len(centres))]
    axis = min(range(3), key=lambda i: abs(tangents[0][i]))
    normal = tuple(float(i == axis) for i in range(3))
    mesh = Mesh()
    for i, (p, t, radius) in enumerate(zip(centres, tangents, radii)):
        projected = sub(normal, _scale(t, dot(normal, t)))
        if length(projected) < 1e-6:
            projected = cross(t, tangents[i - 1])
        normal = _unit(projected)
        binormal = cross(t, normal)
        for j in range(sides):
            angle = math.tau * j / sides
            delta = _add(_scale(normal, math.cos(angle)), _scale(binormal, math.sin(angle)))
            mesh.vertices.append(_add(p, _scale(delta, radius)))
            if i:
                a = (i - 1) * sides + j
                b = (i - 1) * sides + (j + 1) % sides
                _walls(mesh.triangles, a, b, b + sides, a + sides)
    last = (len(centres) - 1) * sides
    for i in range(1, sides - 1):
        mesh.triangles.extend(((0, i + 1, i), (last, last + i, last + i + 1)))
    return mesh


def _edge_distance(p, a, b):
    v = (b[0] - a[0], b[1] - a[1])
    delta = (p[0] - a[0], p[1] - a[1])
    denom = v[0] * v[0] + v[1] * v[1]
    u = max(0., min(1., (delta[0] * v[0] + delta[1] * v[1]) / denom)) if denom > 1e-12 else 0.0
    return math.hypot(delta[0] - v[0] * u, delta[1] - v[1] * u)


def _smooth_heights(heights, faces, boundary_set, iterations=3):
    """Laplacian-smooth interior relief heights to remove sharp medial-axis creases."""
    if iterations <= 0:
        return heights
    adj = [set() for _ in range(len(heights))]
    for a, b, c in faces:
        adj[a].update((b, c))
        adj[b].update((a, c))
        adj[c].update((a, b))
    cur = list(heights)
    for _ in range(iterations):
        nxt = list(cur)
        for i, nbrs in enumerate(adj):
            if i in boundary_set or not nbrs:
                continue
            avg = sum(cur[j] for j in nbrs) / len(nbrs)
            nxt[i] = 0.45 * cur[i] + 0.55 * avg
        cur = nxt
    return cur


def relief(outline, thickness, depth, offset, refinements, profile="dome", back_depth=None,
           bend_y=0.0, tilt_y=0.0, bend_center_x=None):
    """Inflate both sides of a closed front-view contour into sculpted 3D volume.

    The contour is in X,Z. Larger offset is toward a front camera at negative Y.
    `profile`:
      - "dome": smooth clay-like rounded sculpture (default for face, hair, limbs, body)
      - "bevel": crisp flat top with softly chamfered rim (wings, ribbons, plaques, folds)
      - "slab": architectural flat front/back block with subtle micro-chamfer (pedestal, steps)
    `bend_y`: parabolic backward (+Y) wrap curvature in mm as |x - bend_center_x| approaches half-width.
              Makes heads/hair/dresses wrap around a 3D cylinder/sphere and wings sweep backward.
    `tilt_y`: linear backward (+Y) lean in mm from bottom to top of the layer (negative leans top forward).
    """
    points = profiles.clean(outline)
    if len(points) < 3 or profiles.self_intersects(points):
        raise ValueError('Use a simple, non-self-intersecting outline.')
    if profiles.signed_area(points) < 0:
        points.reverse()
    faces = profiles.triangulate(points)
    if len(faces) != len(points) - 2:
        raise ValueError('Unable to triangulate a closed outline.')
    xs_orig = [p[0] for p in points]
    zs_orig = [p[1] for p in points]
    x_min, x_max = min(xs_orig), max(xs_orig)
    z_min, z_max = min(zs_orig), max(zs_orig)
    cx = (x_min + x_max) * 0.5 if bend_center_x is None else float(bend_center_x)
    cz = (z_min + z_max) * 0.5
    rx = max((x_max - x_min) * 0.5, 1e-3)
    rz = max((z_max - z_min) * 0.5, 1e-3)
    min_span = min(x_max - x_min, z_max - z_min)

    count = len(points)
    boundary = list(zip(range(count), list(range(1, count)) + [0]))
    edges = [(points[a], points[b]) for a, b in boundary]
    for _ in range(refinements):
        midpoints = {}
        def midpoint(a, b):
            key = (min(a, b), max(a, b))
            if key not in midpoints:
                midpoints[key] = len(points)
                points.append(tuple((x + y) / 2 for x, y in zip(points[a], points[b])))
            return midpoints[key]
        refined = []
        for a, b, c in faces:
            ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
            refined.extend(((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)))
        boundary = [segment for a, b in boundary for segment in ((a, midpoint(a, b)), (midpoint(a, b), b))]
        faces = refined

    indices = {a for a, b in boundary}
    distances = [0. if i in indices else min(_edge_distance(p, a, b) for a, b in edges)
                 for i, p in enumerate(points)]
    maximum = max(distances) or 1.

    # Guard against thin/narrow features ballooning into thick marshmallows.
    eff_depth = min(float(depth), max(1.5, min_span * 0.45)) if profile != "slab" else float(depth)

    if profile == "slab":
        norm_h = [min(1.0, (v / maximum) / 0.08) ** 0.5 if v > 0 else 0.0 for v in distances]
        smooth_iters = 1
        default_back = 0.0
    elif profile == "bevel":
        norm_h = [min(1.0, (v / maximum) / 0.28) ** 0.65 if v > 0 else 0.0 for v in distances]
        smooth_iters = 2
        default_back = 0.25 * eff_depth
    else:  # "dome"
        norm_h = [math.sqrt(max(0.0, 1.0 - (1.0 - v / maximum) ** 2)) if v > 0 else 0.0
                  for v in distances]
        smooth_iters = 3
        default_back = 0.60 * eff_depth

    norm_h = _smooth_heights(norm_h, faces, indices, iterations=smooth_iters)
    bd = default_back if back_depth is None else min(max(0.0, float(back_depth)), max(1.5, min_span * 0.45))
    if profile == "dome":
        # Convert thick vertical cookie-cutter rims into smooth rounded sculptural volume.
        rim_t = min(thickness, max(0.8, thickness * 0.16))
        extra = max(0.0, thickness - rim_t) * 0.5
        front_r = [rim_t / 2 + (eff_depth + extra) * h for h in norm_h]
        back_r = [rim_t / 2 + (bd + extra) * h for h in norm_h]
    else:
        front_r = [thickness / 2 + eff_depth * h for h in norm_h]
        back_r = [thickness / 2 + bd * h for h in norm_h]

    by = float(bend_y)
    ty = float(tilt_y)
    max_tx = max(abs(x_min - cx), abs(x_max - cx), rx)

    def y_shift_front(x, z):
        s = 0.0
        if by != 0.0:
            tx = (x - cx) / max_tx
            s += by * (tx * tx)
        if ty != 0.0:
            tz = (z - cz) / rz
            s += ty * tz
        return s

    def y_shift_back(x, z):
        # For thin membranes ("bevel", e.g. wings), bend front and back together.
        # For solid volumetric parts ("dome", e.g. head/body/hair), keep the back
        # convex instead of scooping it into a hollow concave crescent moon!
        s = 0.0
        if by != 0.0 and profile == "bevel":
            tx = (x - cx) / max_tx
            s += by * (tx * tx)
        elif by != 0.0 and profile == "dome":
            tx = (x - cx) / max_tx
            s += by * 0.25 * (tx * tx)
        if ty != 0.0:
            tz = (z - cz) / rz
            s += ty * tz
        return s

    n = len(points)
    front_verts = [(x, -offset + y_shift_front(x, z) - r, z) for (x, z), r in zip(points, front_r)]
    back_verts = [(x, -offset + y_shift_back(x, z) + r, z) for (x, z), r in zip(points, back_r)]
    vertices = front_verts + back_verts
    triangles = [*faces, *((a + n, c + n, b + n) for a, b, c in faces)]
    for a, b in boundary:
        _walls(triangles, b, a, a + n, b + n)
    return Mesh(vertices, triangles)
