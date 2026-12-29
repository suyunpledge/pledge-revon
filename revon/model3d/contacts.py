"""Bounded, read-only contact checks on the actual triangle geometry.

A contact group can contain overlapping or touching closed shells. It is not
a Boolean union, a strength test or a guarantee of printability.
"""
from __future__ import annotations

from heapq import heappop, heappush
from itertools import count
from math import sqrt

from .mesh import cross, dot, sub


def _move(p, v, t):
    return p[0]+v[0]*t, p[1]+v[1]*t, p[2]+v[2]*t


def _norm2(v):
    return dot(v, v)


def _clamp(t):
    return max(0., min(1., t))


def _segments(a, b, c, d):
    """Closest points on two finite segments, including the parallel case."""
    u, v, w = sub(b,a), sub(d,c), sub(a,c)
    aa, ab, bb = dot(u,u), dot(u,v), dot(v,v)
    ac, bc = dot(u,w), dot(v,w)
    denom = aa*bb - ab*ab
    s = _clamp((ab*bc - bb*ac) / denom) if denom > 1e-15*aa*bb else 0.
    t = (ab*s + bc) / bb
    if t < 0.:
        t, s = 0., _clamp(-ac/aa)
    elif t > 1.:
        t, s = 1., _clamp((ab-ac)/aa)
    return _move(a,u,s), _move(c,v,t)


def _inside(p, a, b, c, n):
    # Barycentric half-spaces. The caller has projected p onto the plane.
    eps = -1e-12 * dot(n,n)
    return (dot(cross(sub(b,a),sub(p,a)),n) >= eps and
            dot(cross(sub(c,b),sub(p,b)),n) >= eps and
            dot(cross(sub(a,c),sub(p,c)),n) >= eps)


def _triangle_pair(a, b, best, stop=0.):
    """A crossing edge, a projected vertex or two edges attain the minimum."""
    pair = None
    for left,right,reverse in ((a,b,False), (b,a,True)):
        p,q,r = right
        n = cross(sub(q,p), sub(r,p))
        den = _norm2(n)
        if not den:
            continue
        distances = [dot(n,sub(x,p)) for x in left]
        # Conservative plane-separation bound, even when boxes overlap.
        if min(distances)>0 and min(distances)**2 > best*den:
            return best, pair
        if max(distances)<0 and max(distances)**2 > best*den:
            return best, pair
        for i,x in enumerate(left):
            u,v = distances[i], distances[i-1]
            if u*v < 0:
                hit = _move(x, sub(left[i-1],x), u/(u-v))
                if _inside(hit,p,q,r,n):
                    return 0., (hit,hit)
            error = u*u/den
            if error <= best:
                y = _move(x,n,-u/den)
                if _inside(y,p,q,r,n):
                    best, pair = error, ((y,x) if reverse else (x,y))
                    if best <= stop:
                        return best,pair
    for i,x in enumerate(a):
        for j,y in enumerate(b):
            u,v = _segments(a[i-1],x,b[j-1],y)
            error = _norm2(sub(u,v))
            if error <= best:
                best,pair = error,(u,v)
                if best <= stop:
                    return best,pair
    return best,pair


def _box_distance(a,b):
    return (max(0.,a[0]-b[3],b[0]-a[3])**2
            + max(0.,a[1]-b[4],b[1]-a[4])**2
            + max(0.,a[2]-b[5],b[2]-a[5])**2)


class _Tree:
    """Spatial index split on demand. Interior nodes discard their face lists."""
    __slots__ = ("bounds", "ids", "children", "size")

    def __init__(self, bounds, ids):
        self.bounds, self.ids = bounds, ids
        self.size = len(ids)
        self.children = None

    def split(self, boxes):
        if self.children is None:
            axis = max(range(3),key=lambda k:self.bounds[k+3]-self.bounds[k])
            ids = sorted(self.ids, key=lambda i:boxes[i][axis]+boxes[i][axis+3])
            middle = len(ids)//2
            self.children = []
            for half in (ids[:middle],ids[middle:]):
                extent = list(zip(*(boxes[i] for i in half)))
                bounds = tuple(min(q) for q in extent[:3]) + tuple(max(q) for q in extent[3:])
                self.children.append(_Tree(bounds,half))
            self.ids = None
        return self.children


class _Budget(Exception):
    pass


class _Defer(Exception):
    pass


def surface_contacts(vertices, triangles, shells, bounds, mm_per_unit, tolerance_mm=0., cancel=None,
                     *, max_pairs=800_000):
    """Return components linked by surface proximity, plus nearest witnesses.

    Deliberately fail closed on excessive work. A fully enclosed, disjoint
    shell is reported separately, just like an external floating detail.
    """
    initial = dict(tolerance_mm=tolerance_mm, shells=len(shells), complete=False)
    if len(shells)>2048 or len(triangles)>500_000:
        return dict(initial, reason="Too many shells or triangles. Inspect one subassembly at a time.")
    if len(shells)==1:
        return dict(initial, complete=True,groups=1,isolated=[],tested_pairs=0)
    threshold = ((tolerance_mm+1e-8)/mm_per_unit)**2
    tri_boxes = []
    for t,(i,j,k) in enumerate(triangles):
        if t%4096==0 and cancel and cancel.is_set():
            return dict(initial,reason="Cancelled")
        a,b,c = vertices[i],vertices[j],vertices[k]
        tri_boxes.append((min(a[0],b[0],c[0]),min(a[1],b[1],c[1]),min(a[2],b[2],c[2]),
                          max(a[0],b[0],c[0]),max(a[1],b[1],c[1]),max(a[2],b[2],c[2])))
    roots = [_Tree(tuple(lo)+tuple(hi),ids) for ids,(lo,hi) in zip(shells,bounds)]
    tests = nodes = 0
    serial = count()

    # A flat book cover and each letter can have overlapping axis-aligned
    # boxes. A separating plane rules out a whole shell pair without walking
    # every triangle on each glyph. Intersection still requires a witness.
    axes, points = {}, {}
    def projection_points(i):
        if i not in points:
            points[i] = [vertices[v] for v in {v for f in shells[i] for v in triangles[f]}]
        return points[i]

    def flat_axis(i):
        if i not in axes:
            best_area = 0.
            normal = None
            for t in shells[i]:
                a,b,c = (vertices[v] for v in triangles[t])
                n = cross(sub(b,a), sub(c,a))
                area = _norm2(n)
                if area > best_area:
                    normal,best_area = n,area
            if normal:
                n = tuple(z/sqrt(best_area) for z in normal)
                distances = [dot(p,n) for p in projection_points(i)]
                axes[i] = (n,min(distances),max(distances))
            else:
                axes[i] = None
        return axes[i]

    def has_separating_plane(i,j):
        gap = sqrt(threshold)
        for a,b in ((i,j),(j,i)):
            if roots[b].size > 6000:
                continue
            plane = flat_axis(a)
            if plane is None:
                continue
            n,lo,hi = plane
            samples = projection_points(b)
            if (all(dot(p,n)<lo-gap for p in samples) or
                    all(dot(p,n)>hi+gap for p in samples)):
                return True
        return False

    def closest(x,y,limit,stop,probe=False):
        nonlocal tests,nodes
        todo = [(_box_distance(x.bounds,y.bounds),next(serial),x,y)]
        hit = None
        entry_tests,entry_nodes=tests,nodes
        while todo:
            if probe and (tests-entry_tests>32 or nodes-entry_nodes>150):
                raise _Defer
            lower,_,a,b = heappop(todo)
            if lower > limit:
                break
            nodes += 1
            if nodes>1_500_000 or (nodes%512==0 and cancel and cancel.is_set()):
                raise _Budget
            if a.size>6 or b.size>6:
                if a.size>=b.size:
                    parts = ((child,b) for child in a.split(tri_boxes))
                else:
                    parts = ((a,child) for child in b.split(tri_boxes))
                for l,r in parts:
                    lower = _box_distance(l.bounds,r.bounds)
                    if lower<=limit:
                        # Equal lower bounds are frequent on curved surfaces.
                        # Reach one leaf before expanding all its siblings.
                        heappush(todo,(lower,-next(serial),l,r))
                continue
            for i in a.ids:
                for j in b.ids:
                    if _box_distance(tri_boxes[i],tri_boxes[j])>limit:
                        continue
                    tests += 1
                    if tests>max_pairs:
                        raise _Budget
                    distance, pair = _triangle_pair(tuple(vertices[v] for v in triangles[i]),
                                                   tuple(vertices[v] for v in triangles[j]),limit,stop)
                    if pair is not None:
                        limit = distance
                        hit = (i,j,pair)
                        if limit <= stop:
                            return limit,hit
        return limit,hit

    parents = list(range(len(roots)))
    def group(i):
        while i!=parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    # Sweep near boxes. Connected pairs do not need another surface test.
    order = sorted(range(len(roots)),key=lambda i:roots[i].bounds[0])
    candidates = 0
    deferred = []
    try:
        for pos,i in enumerate(order):
            a = roots[i]
            for j in order[pos+1:]:
                b = roots[j]
                if b.bounds[0]>a.bounds[3]+sqrt(threshold):
                    break
                left,right=group(i),group(j)
                if left==right or _box_distance(a.bounds,b.bounds)>threshold:
                    continue
                candidates += 1
                if candidates>100_000:
                    raise _Budget
                try:
                    _,witness = closest(a,b,threshold,threshold,True)
                except _Defer:
                    deferred.append((i,j))
                    continue
                if witness is not None:
                    parents[right]=left
        # Many details touch a common support. Once those links are proven,
        # an expensive comparison of the details to each other adds nothing.
        for i,j in sorted(deferred,key=lambda ij:roots[ij[0]].size*roots[ij[1]].size):
            left,right = group(i),group(j)
            if left==right or has_separating_plane(i,j):
                continue
            _,witness = closest(roots[i],roots[j],threshold,threshold)
            if witness is not None:
                parents[right]=left
    except _Budget:
        reason = "Cancelled" if cancel and cancel.is_set() else "Contact budget exhausted. Inspect a smaller assembly."
        return dict(initial,reason=reason,tested_pairs=tests)
    components = {}
    for i in order:
        components.setdefault(group(i),[]).append(i)
    def extent(ids):
        return sum((max(roots[i].bounds[k+3] for i in ids) - min(roots[i].bounds[k] for i in ids))**2
                   for k in range(3))
    clusters = sorted(components.values(),key=extent,reverse=True)
    separated=[]
    for ids in clusters[1:9]:
        one = max(ids,key=lambda i:roots[i].size)
        item = dict(shells=len(ids),example_face=shells[one][0])
        separated.append(item)
        # Bound diagnostics independently of establishing connectivity.
        if len(ids)*len(clusters[0]) > 50_000:
            continue
        nearest=float('inf')
        witness=None
        try:
            options=sorted((_box_distance(roots[i].bounds,roots[j].bounds),i,j)
                           for i in ids for j in clusters[0])
            for lower,i,j in options:
                if lower>nearest:
                    break
                distance,hit=closest(roots[i],roots[j],nearest,0.)
                if hit:
                    nearest,witness=distance,hit
        except _Budget:
            break
        if witness:
            i,j,(a,b)=witness
            item.update(example_face=i,main_face=j,gap_mm=round(sqrt(nearest)*mm_per_unit,6),
                        surface_mm=[round(v*mm_per_unit,5) for v in a],
                        main_mm=[round(v*mm_per_unit,5) for v in b])
    return dict(initial,complete=True,groups=len(clusters),largest_group_shells=len(clusters[0]),
                distances_complete=(len(separated)==len(clusters)-1 and all("gap_mm" in item for item in separated)),
                isolated=separated,omitted=len(clusters)-1-len(separated),tested_pairs=tests)
