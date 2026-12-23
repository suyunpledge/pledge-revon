"""Closed mesh primitives for layered figures, wings, horn tips and hair."""
import math

from . import profiles
from .mesh import Mesh, cross, dot, length, sub


def _add(a, b):
    return tuple(x + y for x,y in zip(a,b))


def _scale(v, factor):
    return tuple(x * factor for x in v)


def _unit(v):
    size = length(v)
    if size < 1e-9:
        raise ValueError('Sweep has a repeated point or a reversal.')
    return _scale(v, 1 / size)


def _walls(faces, a, b, c, d):
    faces.extend(((a,b,c), (a,c,d)))


def sweep(centres, radii, sides):
    """Parallel-transport a circular section along the centreline, then cap both ends."""
    tangents = [_unit(sub(centres[min(i+1,len(centres)-1)],centres[max(0,i-1)]))
                for i in range(len(centres))]
    axis = min(range(3), key=lambda i: abs(tangents[0][i]))
    normal = tuple(float(i == axis) for i in range(3))
    mesh = Mesh()
    for i, (p, t, radius) in enumerate(zip(centres,tangents,radii)):
        projected = sub(normal, _scale(t,dot(normal,t)))
        if length(projected) < 1e-6:
            projected = cross(t,tangents[i-1])
        normal = _unit(projected)
        binormal = cross(t,normal)
        for j in range(sides):
            angle = math.tau*j/sides
            delta = _add(_scale(normal,math.cos(angle)),_scale(binormal,math.sin(angle)))
            mesh.vertices.append(_add(p,_scale(delta,radius)))
            if i:
                a = (i-1)*sides+j
                b = (i-1)*sides+(j+1)%sides
                _walls(mesh.triangles,a,b,b+sides,a+sides)
    last = (len(centres)-1)*sides
    for i in range(1,sides-1):
        mesh.triangles.extend(((0,i+1,i),(last,last+i,last+i+1)))
    return mesh


def _edge_distance(p,a,b):
    v = (b[0]-a[0], b[1]-a[1])
    delta = (p[0]-a[0], p[1]-a[1])
    u = max(0.,min(1.,(delta[0]*v[0]+delta[1]*v[1])/(v[0]*v[0]+v[1]*v[1])))
    return math.hypot(delta[0]-v[0]*u,delta[1]-v[1]*u)


def relief(outline, thickness, depth, offset, refinements):
    """Inflate both sides of a closed front-view contour into layered volume.

    The contour is in X,Z. Larger offset is toward a front camera at negative Y.
    Shared edge subdivision keeps the mesh sealed, including concave outlines.
    """
    points = profiles.clean(outline)
    if len(points) < 3 or profiles.self_intersects(points):
        raise ValueError('Use a simple, non-self-intersecting outline.')
    if profiles.signed_area(points) < 0:
        points.reverse()
    faces = profiles.triangulate(points)
    if len(faces) != len(points) - 2:
        raise ValueError('Unable to triangulate a closed outline.')
    count = len(points)
    boundary = list(zip(range(count),list(range(1,count))+[0]))
    edges = [(points[a],points[b]) for a,b in boundary]
    for _ in range(refinements):
        midpoints = {}
        def midpoint(a,b):
            key = (min(a,b),max(a,b))
            if key not in midpoints:
                midpoints[key] = len(points)
                points.append(tuple((x+y)/2 for x,y in zip(points[a],points[b])))
            return midpoints[key]
        refined = []
        for a,b,c in faces:
            ab,bc,ca = midpoint(a,b),midpoint(b,c),midpoint(c,a)
            refined.extend(((a,ab,ca),(ab,b,bc),(ca,bc,c),(ab,bc,ca)))
        boundary = [segment for a,b in boundary for segment in ((a,midpoint(a,b)),(midpoint(a,b),b))]
        faces = refined
    indices = {a for a,b in boundary}
    distances = [0. if i in indices else min(_edge_distance(p,a,b) for a,b in edges)
                 for i,p in enumerate(points)]
    maximum = max(distances) or 1.
    radii = [thickness/2 + depth * math.sqrt(v/maximum) for v in distances]
    n = len(points)
    vertices = [(x,-offset-direction*r,z) for direction in (1,-1)
                for (x,z),r in zip(points,radii)]
    triangles = [*faces,*((a+n,c+n,b+n) for a,b,c in faces)]
    for a,b in boundary:
        _walls(triangles,b,a,a+n,b+n)
    return Mesh(vertices,triangles)
