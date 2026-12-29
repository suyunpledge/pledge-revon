"""Read the active static glTF scene, applying node transforms before measuring in mm."""
from __future__ import annotations

import math
import struct

from .mesh import Matrix, Mesh

# Bound the expanded scene, including instances of the same mesh.
MAX_VERTICES = 1_000_000
MAX_TRIANGLES = 1_000_000
INDEX_FORMATS = {5121: "<B", 5123: "<H", 5125: "<I"}


def _index(rows, key):
    if type(key) is not int or not 0 <= key < len(rows):
        raise ValueError("invalid glTF object reference")
    return rows[key]


def _numbers(values, count):
    if (not isinstance(values, (list, tuple)) or len(values) != count
            or any(type(v) not in (float, int) or not math.isfinite(v) for v in values)):
        raise ValueError("invalid glTF node transform")
    return values


def _transform(node):
    if "matrix" in node:
        m = _numbers(node["matrix"], 16)
        if m[3::4] != [0, 0, 0, 1] or any(k in node for k in ("translation", "rotation", "scale")):
            raise ValueError("expected one affine glTF node transform")
        return Matrix([m[row::4] for row in range(3)])
    offset = _numbers(node.get("translation", (0, 0, 0)), 3)
    scale = _numbers(node.get("scale", (1, 1, 1)), 3)
    x, y, z, w = _numbers(node.get("rotation", (0, 0, 0, 1)), 4)
    n = math.hypot(x, y, z, w)
    if n < 1e-12:
        raise ValueError("zero glTF quaternion")
    x, y, z, w = x/n, y/n, z/n, w/n
    rotation = Matrix([
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w), 0],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w), 0],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y), 0],
    ])
    return Matrix.translate(*offset) @ rotation @ Matrix.scale(*scale)


def _accessor(doc, buffer, key, *, position, limit):
    acc = _index(doc["accessors"], key)
    view = _index(doc["bufferViews"], acc["bufferView"])
    if view["buffer"] != 0 or "sparse" in acc or acc.get("normalized"):
        raise ValueError("expected a dense, embedded glTF geometry accessor")
    if position:
        if acc["type"] != "VEC3" or acc["componentType"] != 5126:
            raise ValueError("expected float32 glTF positions")
        layout = struct.Struct("<3f")
    else:
        if acc["type"] != "SCALAR" or acc["componentType"] not in INDEX_FORMATS:
            raise ValueError("expected unsigned glTF indices")
        layout = struct.Struct(INDEX_FORMATS[acc["componentType"]])
    count = acc["count"]
    stride = view.get("byteStride", layout.size)
    start = view.get("byteOffset", 0)
    offset = acc.get("byteOffset", 0)
    size = view["byteLength"]
    if (any(type(v) is not int or v < 0 for v in (count, stride, start, offset, size))
            or not 0 < count <= limit or not layout.size <= stride <= 252
            or start + size > len(buffer) or offset + (count-1) * stride + layout.size > size):
        raise ValueError("glTF geometry accessor exceeds its buffer or mesh budget")
    return (layout.unpack_from(buffer, start + offset + i * stride) for i in range(count))


def _triangles(indices, mode):
    if mode == 4:
        if len(indices) % 3:
            raise ValueError("incomplete glTF triangle")
        for i in range(0, len(indices), 3):
            yield indices[i], indices[i+1], indices[i+2]
    elif mode in (5, 6):
        for i in range(2, len(indices)):
            a, b = indices[i-2] if mode == 5 else indices[0], indices[i-1]
            if mode == 5 and (a == b or b == indices[i] or indices[i] == a):
                # Repeated indices can intentionally connect two strips.
                continue
            if mode == 5 and i % 2:
                a, b = b, a
            yield a, b, indices[i]
    else:
        raise ValueError("only triangle, strip, and fan glTF primitives are supported")


def _instances(doc):
    nodes = doc.get("nodes", [])
    if not nodes and not doc.get("scenes"):
        for index in range(len(doc["meshes"])):
            yield index, Matrix(), ""
        return
    if doc.get("scenes"):
        roots = _index(doc["scenes"], doc.get("scene", 0)).get("nodes", [])
    else:
        descendants = {i for node in nodes for i in node.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in descendants]
    pending = [(key, Matrix()) for key in reversed(roots)]
    visited = set()
    while pending:
        key, parent = pending.pop()
        node = _index(nodes, key)
        if key in visited:
            raise ValueError("cyclic or multiply parented glTF node")
        visited.add(key)
        if "skin" in node or "EXT_mesh_gpu_instancing" in node.get("extensions", {}):
            raise ValueError("bake skinning or GPU instances before static inspection")
        world = parent @ _transform(node)
        if "mesh" in node:
            yield node["mesh"], world, node.get("name", "")
        pending.extend((child, world) for child in reversed(node.get("children", [])))


def read_scene(doc, buffer, details=None):
    """Return geometry only. UV and material seams must not count as open edges."""
    if doc.get("asset",{}).get("version") != "2.0":
        raise ValueError("Expected a glTF 2.0 asset.")
    if (len(doc["buffers"]) != 1 or type(doc["buffers"][0]["byteLength"]) is not int
            or not 0 < doc["buffers"][0]["byteLength"] <= len(buffer)):
        raise ValueError("expected a single complete glTF buffer")
    buffer = memoryview(buffer)[:doc["buffers"][0]["byteLength"]]
    result = Mesh()
    instances = primitives = 0
    parts = []
    for mesh_id, world, label in _instances(doc):
        src = _index(doc["meshes"], mesh_id)
        instances += 1
        determinant = world.determinant()
        if not math.isfinite(determinant) or determinant == 0:
            raise ValueError("Cannot inspect a singular or non-finite glTF transform.")
        mirrored = determinant < 0
        positions = {}
        first_face = len(result.triangles)
        first_primitive = primitives
        for prim in src["primitives"]:
            if prim.get("targets") or "KHR_draco_mesh_compression" in prim.get("extensions", {}):
                raise ValueError("bake morph targets and expand compressed meshes before inspection")
            primitives += 1
            key = prim["attributes"]["POSITION"]
            if key not in positions:
                base = len(result.vertices)
                for point in _accessor(doc, buffer, key, position=True, limit=MAX_VERTICES-base):
                    x, y, z = world.apply(point)
                    converted = x*1000.0, -z*1000.0, y*1000.0
                    if not all(math.isfinite(c) for c in converted):
                        raise ValueError("nonfinite glTF vertex")
                    result.vertices.append(converted)
                positions[key] = base, len(result.vertices) - base
            base, count = positions[key]
            if "indices" in prim:
                values = _accessor(doc, buffer, prim["indices"], position=False,
                                   limit=3*(MAX_TRIANGLES-len(result.triangles)))
                indices = [index for index, in values]
            else:
                indices = range(count)
            if len(indices) < 3:
                raise ValueError("empty glTF primitive")
            if prim.get("mode",4)==5 and max(indices)>=count:
                raise ValueError("glTF strip index out of range")
            for a, b, c in _triangles(indices, prim.get("mode", 4)):
                if max(a, b, c) >= count or len(result.triangles) >= MAX_TRIANGLES:
                    raise ValueError("glTF index out of range or too many triangles")
                if mirrored:
                    b, c = c, b
                result.triangles.append((base+a, base+b, base+c))
        if first_face == len(result.triangles):
            raise ValueError("Empty glTF mesh in active scene.")
        if details is not None and len(parts) < 32:
            part = dict(name=" ".join(str(label or src.get("name") or mesh_id).split())[:80],
                        triangles=len(result.triangles)-first_face,
                        primitives=primitives-first_primitive)
            if len(doc.get("nodes",[])) > 1 or len(doc["meshes"]) > 1:
                used = {v for i in range(first_face, len(result.triangles)) for v in result.triangles[i]}
                lower = [min(result.vertices[v][i] for v in used) for i in range(3)]
                upper = [max(result.vertices[v][i] for v in used) for i in range(3)]
                part["size_mm"] = [round(b-a,5) for a,b in zip(lower,upper)]
                part["center_mm"] = [round((b+a)*.5,5) for a,b in zip(lower,upper)]
            parts.append(part)
    if not result.triangles:
        raise ValueError("the active glTF scene contains no triangles")
    if details is not None:
        details.update(mesh_instances=instances, primitives=primitives, parts=parts,
                       parts_omitted=instances-len(parts),source_triangles=len(result.triangles))
    return result
