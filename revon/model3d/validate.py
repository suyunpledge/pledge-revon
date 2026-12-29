"""Mesh checks that a model can act on in the same turn.

Every problem comes with a concrete fix hint phrased in spec terms, and an
optional ``expect`` block turns the user's stated intent (outer size, number of
through-holes, volume) into pass/fail lines — the model sees "size z: want 10,
got 12" instead of having to re-derive it.
"""
from __future__ import annotations

import math
from typing import Any

from .mesh import Mesh, cross, dot, length, sub, tri_normal

UNIT_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "inch": 25.4}


def _r(v: float, nd: int = 4) -> float:
    out = round(v, nd)
    return 0.0 if out == 0 else out


def _topology(vertices, tris):
    """Count edge-connected shells and separate fans around each vertex.

    Two solids touching at a point pass an edge-count-only test. Corners
    incident on a vertex must also form one fan through shared edges.
    """
    from array import array

    def root(parent, i):
        while parent[i] >= 0:
            p = parent[i]
            if parent[p] >= 0:
                parent[i] = parent[p]
            i = p
        return i

    def join(parent, i, j):
        a, b = root(parent, i), root(parent, j)
        if a != b:
            if parent[a] > parent[b]:
                a, b = b, a
            parent[a] += parent[b]
            parent[b] = a

    n = len(vertices)
    faces = array("i", [-1]) * len(tris)
    corners = array("i", [-1]) * (3 * len(tris))
    # Use one integer per edge, without retaining two large tuple-key maps.
    first = {}
    invalid = set()
    flipped = set()
    for i,(a,b,c) in enumerate(tris):
        j = 3*i
        for x,y,s,t in ((a,b,j,j+1),(b,c,j+1,j+2),(c,a,j+2,j)):
            key = x*n+y if x < y else y*n+x
            previous = first.get(key)
            if previous is None:
                first[key] = (s+1) if x<y else -(s+1)
                continue
            if previous == 0:
                invalid.add(key)
                flipped.discard(key)
                continue
            first[key] = 0
            pa = abs(previous)-1
            pb = pa-2 if pa%3 == 2 else pa+1
            join(faces,i,pa//3)
            if (previous>0) == (x<y):
                flipped.add(key)
            else:
                pa,pb = pb,pa
            join(corners,s,pa)
            join(corners,t,pb)

    pinched = set()
    if not invalid:
        seen = bytearray(n)
        for corner, parent in enumerate(corners):
            if parent < 0:
                v = tris[corner//3][corner%3]
                if seen[v]:
                    pinched.add(v)
                seen[v] = 1
    groups = {}
    for t in range(len(tris)):
        groups.setdefault(root(faces,t), []).append(t)
    return (sum(item!=0 for item in first.values()),len(invalid),len(flipped),
            len(first),pinched,list(groups.values()))


def _shell_overlap(boxes):
    """Count bounding-box candidates with a sweep; stop on pathological scene complexity."""
    ordered = sorted(boxes,key=lambda b:b[0][0])
    count = checks = 0
    for i,(lo,hi) in enumerate(ordered):
        for j in range(i+1,len(ordered)):
            low,high = ordered[j]
            if low[0] >= hi[0] - 1e-6:
                break
            checks += 1
            if checks > 2_000_000:
                return count, False
            if all(low[k] < hi[k] - 1e-6 and lo[k] < high[k] - 1e-6 for k in (1,2)):
                count += 1
    return count, True


def analyze(mesh: Mesh, *, units: str = "mm", expect: dict | None = None,
            purpose: str = "print", cancel=None) -> dict[str, Any]:
    # UV seams and material boundaries can store the same corner more than once.
    # Validate the occupied geometry irrespective of texture coordinates.
    mesh = Mesh(mesh.vertices, mesh.triangles).welded()
    v, tris = mesh.vertices, mesh.triangles
    report: dict[str, Any] = {"units": units, "triangles": len(tris), "vertices": len(v)}
    problems: list[str] = []
    hints: list[str] = []
    if not tris:
        report.update(passed=False, problems=["mesh is empty (a difference/intersection removed everything?)"],
                      hints=["check that cutters overlap the base only where intended"])
        return report

    lo, hi = mesh.bbox()
    size = [hi[i] - lo[i] for i in range(3)]
    report["bbox"] = {"min": [_r(x) for x in lo], "max": [_r(x) for x in hi], "size": [_r(x) for x in size]}

    # faces
    area = 0.0
    degenerate = 0
    scale = max(max(size), 1e-9)
    for a, b, c in tris:
        n = tri_normal(v[a], v[b], v[c])
        double = length(n)
        area += double / 2
        if double <= 1e-12 * scale * scale:
            degenerate += 1
    report["surface_area"] = _r(area, 3)
    report["degenerate_faces"] = degenerate

    boundary, nonmanifold, flipped, edge_count, pinched, shells = _topology(v, tris)
    watertight = not (boundary or nonmanifold or pinched)
    report.update(boundary_edges=boundary, nonmanifold_edges=nonmanifold,
                  orientation_conflicts=flipped, watertight=watertight)
    if not nonmanifold:
        report["pinched_vertices"] = len(pinched)
    if pinched:
        report["pinch_examples"] = [[_r(x) for x in v[i]] for i in sorted(pinched)[:4]]
        problems.append(f"{len(pinched)} non-manifold point contact(s) at {report['pinch_examples']}")
        hints.append("Separate touching corners or join the solids with a positive volume overlap.")

    report["shells"] = len(shells)
    volume = mesh.signed_volume()
    report["volume"] = _r(abs(volume), 3)
    report["inverted"] = watertight and volume < 0
    if watertight and flipped == 0:
        euler = len(v) - edge_count + len(tris)
        genus = (2 * len(shells) - euler) // 2
        report["through_holes"] = max(0, genus)

    boxes = []
    if len(shells) > 1:
        for group in shells:
            ids = {i for t in group for i in tris[t]}
            pts = [v[i] for i in ids]
            boxes.append(([min(p[k] for p in pts) for k in range(3)],
                          [max(p[k] for p in pts) for k in range(3)]))
        overlap, complete = _shell_overlap(boxes)
        report["overlapping_shell_pairs"] = overlap
        if not complete:
            report["overlap_truncated"] = True
            hints.append("Overlap candidates are a lower bound. Inspect large assemblies part by part.")
        if overlap:
            hints.append(f"{overlap} overlapping shell bounding box pair(s). Check for intersections and union parts intended as one solid.")
        elif complete:
            hints.append(f"model has {len(shells)} separate shells. Check assembly spacing before printing.")
        if watertight and not flipped and volume >= 0:
            # Oppositely wound nested shells may be intentional voids.
            # A separate inward-wound solid cannot be masked by a larger one.
            reversed_groups = []
            for i,group in enumerate(shells):
                signed = math.fsum(dot(v[tris[t][0]],cross(v[tris[t][1]],v[tris[t][2]])) for t in group)
                if signed >= 0:
                    continue
                a,b = boxes[i]
                if not any(j!=i and all(c[k] <= a[k] and d[k] >= b[k] for k in range(3))
                           for j,(c,d) in enumerate(boxes)):
                    reversed_groups.append(i)
                if len(reversed_groups) >= 8:
                    break
            if reversed_groups:
                problems.append(f"isolated shell(s) have inward normals: {reversed_groups}")
                report["inverted_shells"] = reversed_groups

    if boundary:
        problems.append(f"not watertight: {boundary} open edge(s)")
        hints.append("open edges come from hand-written polyhedron faces or a cutter that exactly "
                     "grazes a face; prefer primitives/extrude and make cutters stick out ~1 unit")
    if nonmanifold:
        problems.append(f"{nonmanifold} non-manifold edge(s) (shared by >2 faces)")
        hints.append("parts that touch only along an edge/corner make non-manifold edges; overlap them "
                     "by a small amount before union")
    if flipped:
        problems.append(f"{flipped} edge(s) with inconsistent face orientation")
        hints.append("in a polyhedron, list every face counter-clockwise as seen from outside")
    if report["inverted"]:
        problems.append("normals point inward (negative volume)")
        hints.append("reverse the face order of the polyhedron, or check a negative scale/mirror")
    if degenerate:
        problems.append(f"{degenerate} degenerate (zero-area) face(s)")

    # printability
    if purpose == "print":
        down = 0.0
        floor = lo[2] + 1e-4 * scale
        steep = math.cos(math.radians(45))
        for a, b, c in tris:
            n = tri_normal(v[a], v[b], v[c])
            double = length(n)
            if double <= 0:
                continue
            nz = n[2] / double
            if nz < -steep and max(v[a][2], v[b][2], v[c][2]) > floor:
                down += double / 2
        report["print"] = {"rests_on_z0": abs(lo[2]) < 1e-6,
                           "overhang_area": _r(down, 2),
                           "overhang_ratio": _r(down / area if area else 0.0, 3),
                           "size_mm": [_r(x * UNIT_TO_MM.get(units, 1.0), 3) for x in size]}
        if abs(lo[2]) >= 1e-6:
            hints.append(f"lowest point is z={_r(lo[2])}, not 0: translate the model so it rests on the bed")
        if area and down / area > 0.1:
            hints.append(f"{_r(100 * down / area, 1)}% of the surface overhangs more than 45 degrees: "
                         "rotate to put a large flat face down, chamfer, or plan for supports")
        mm = max(size) * UNIT_TO_MM.get(units, 1.0)
        if mm < 1.0:
            hints.append(f"largest dimension is only {_r(mm, 3)} mm: check the units (is this metres?)")
        elif mm > 400:
            hints.append(f"largest dimension is {_r(mm, 1)} mm: larger than most printer beds (~250 mm)")

    if isinstance(expect,dict) and ("contact_groups" in expect or "contact_tolerance_mm" in expect):
        from .contacts import surface_contacts
        gap = expect.get("contact_tolerance_mm",0.)
        if type(gap) not in (int,float) or not 0 <= gap <= 10:
            problems.append("contact_tolerance_mm must be between 0 and 10.")
        elif degenerate or not watertight or flipped:
            problems.append("Repair shell geometry before checking surface contacts.")
        else:
            contact = surface_contacts(v,tris,shells,boxes,UNIT_TO_MM[units],gap,cancel)
            report["contacts"] = contact
            if contact["complete"]:
                report["contact_groups"] = contact["groups"]
                if contact["groups"]>1:
                    hints.append("Separate surface groups may be detached details, enclosed shells, or intentional loose parts.")
            else:
                problems.append(contact["reason"])

    checks = _expectations(report, expect or {}, units)
    if checks:
        report["expect"] = checks
        for row in checks:
            if not row["ok"]:
                problems.append(f"expectation failed: {row['check']} wanted {row['want']}, got {row['got']}")
    report["problems"] = problems
    report["hints"] = hints
    report["passed"] = not problems
    return report


def _expectations(report: dict, expect: dict, units: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not isinstance(expect, dict):
        return [{"check": "expect", "want": "object", "got": type(expect).__name__, "ok": False}]
    tol = expect.get("tolerance", 0.01)
    tol = float(tol) if isinstance(tol, (int, float)) and not isinstance(tol, bool) else 0.01
    size = report.get("bbox", {}).get("size")
    if "size" in expect and size is not None:
        want = expect["size"]
        if isinstance(want, (list, tuple)) and len(want) == 3:
            for axis, w, g in zip("xyz", want, size):
                if w is None:
                    continue
                ok = isinstance(w, (int, float)) and abs(g - float(w)) <= max(tol, abs(float(w)) * 1e-6)
                rows.append({"check": f"size {axis}", "want": w, "got": g, "ok": bool(ok)})
        else:
            rows.append({"check": "size", "want": "[x, y, z]", "got": want, "ok": False})
    for key, label in (("through_holes", "through_holes"), ("shells", "shells"), ("contact_groups","contact_groups")):
        if key in expect:
            want = expect[key]
            got = report.get(key)
            rows.append({"check": label, "want": want, "got": got, "ok": type(want) is int and got == want})
    if "max_size" in expect and size is not None:
        limit = expect["max_size"]
        if isinstance(limit, (list, tuple)) and len(limit) == 3:
            for axis, w, g in zip("xyz", limit, size):
                if isinstance(w, (int, float)):
                    rows.append({"check": f"max size {axis}", "want": f"<= {w}", "got": g,
                                 "ok": g <= float(w) + tol})
    if "volume" in expect:
        want = expect["volume"]
        got = report.get("volume", 0.0)
        rel = expect.get("volume_tolerance", 0.02)
        ok = isinstance(want, (int, float)) and abs(got - want) <= abs(want) * float(rel)
        rows.append({"check": "volume", "want": want, "got": got, "ok": bool(ok)})
    if expect.get("watertight") is True:
        rows.append({"check": "watertight", "want": True, "got": report.get("watertight"),
                     "ok": report.get("watertight") is True})
    return rows


def summary_lines(report: dict[str, Any]) -> list[str]:
    """Compact human/model readable digest of ``analyze`` output."""
    u = report.get("units", "mm")
    lines = []
    status = "PASS" if report.get("passed") else "FAIL"
    lines.append(f"checks: {status}")
    bbox = report.get("bbox")
    if bbox:
        sx, sy, sz = bbox["size"]
        lines.append(f"size: {sx} x {sy} x {sz} {u} (min {bbox['min']}, max {bbox['max']})")
    lines.append(f"mesh: {report.get('triangles', 0)} triangles, {report.get('vertices', 0)} vertices, "
                 f"{report.get('shells', 0)} shell(s)")
    if report.get("scene"):
        scene = report["scene"]
        lines.append(f"active scene: {scene['mesh_instances']} mesh instances, {scene['primitives']} primitives, "
                     f"{scene['source_triangles']} source triangles before welding")
        if scene["mesh_instances"] > 1:
            for part in scene.get("parts",())[:6]:
                if "size_mm" in part:
                    lines.append(f"part {part['name']}: size {part['size_mm']} mm, center {part['center_mm']} mm")
    contact = report.get("contacts")
    if contact and contact["complete"]:
        lines.append(f"表面接触检查：{contact['shells']} 个壳体，{contact['groups']} 个接触组，"
                     f"间隙容差 {contact['tolerance_mm']:g} mm。此项不证明已布尔合并。")
        for item in contact["isolated"]:
            label = item.get("part") or f"face {item['example_face']}"
            if "gap_mm" in item:
                other = item.get("main_part") or f"face {item['main_face']}"
                lines.append(f"独立表面 {label} → {other}，最近间隙 {item['gap_mm']:g} mm，"
                             f"对应点 {item['surface_mm']} → {item['main_mm']} mm")
            else:
                lines.append(f"独立表面 {label}，未测得最近间距。")
    if bbox:
        topo = (f"watertight: {'yes' if report.get('watertight') else 'NO'}; "
                f"open edges {report.get('boundary_edges', 0)}, non-manifold {report.get('nonmanifold_edges', 0)}, "
                f"orientation conflicts {report.get('orientation_conflicts', 0)}, "
                f"degenerate faces {report.get('degenerate_faces', 0)}")
        if "through_holes" in report:
            topo += f"; through-holes (genus) {report['through_holes']}"
        lines.append(topo)
        lines.append(f"volume: {report.get('volume')} {u}^3; surface: {report.get('surface_area')} {u}^2"
                     + ("; NORMALS INVERTED" if report.get("inverted") else ""))
    if report.get("print"):
        p = report["print"]
        lines.append(f"print: rests on z=0 {'yes' if p['rests_on_z0'] else 'NO'}; "
                     f"overhang >45deg {round(100 * p['overhang_ratio'], 1)}% of surface")
    for row in report.get("expect", []):
        mark = "ok" if row["ok"] else "FAIL"
        lines.append(f"expect {row['check']}: want {row['want']}, got {row['got']} [{mark}]")
    for text in report.get("problems", []):
        lines.append(f"problem: {text}")
    for text in report.get("hints", []):
        lines.append(f"hint: {text}")
    return lines
