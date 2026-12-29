"""Mesh file formats: STL (binary/ASCII), OBJ, glTF 2.0 (.glb / .gltf).

STL and OBJ are written in millimetres (what slicers assume); glTF in metres
with Y up, as its specification requires. Every writer is paired with a reader
so the tool can re-open what it wrote and prove the file round-trips.
"""
from __future__ import annotations

import base64
import json
import math
import struct
from pathlib import Path

from .mesh import Mesh, tri_normal

FORMATS = {".stl": "stl", ".obj": "obj", ".glb": "glb", ".gltf": "gltf"}


def _unit(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / n, v[1] / n, v[2] / n) if n > 0 else (0.0, 0.0, 0.0)


def stl_binary(mesh: Mesh, name: str = "revon-model3d") -> bytes:
    v = mesh.vertices
    header = (name.encode("ascii", "replace") + b" " * 80)[:80]
    out = [header, struct.pack("<I", len(mesh.triangles))]
    pack = struct.Struct("<12fH").pack
    for a, b, c in mesh.triangles:
        n = _unit(tri_normal(v[a], v[b], v[c]))
        out.append(pack(*n, *v[a], *v[b], *v[c], 0))
    return b"".join(out)


def stl_ascii(mesh: Mesh, name: str = "keystone_model3d") -> bytes:
    v = mesh.vertices
    name = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in name) or "model"
    rows = [f"solid {name}"]
    for a, b, c in mesh.triangles:
        n = _unit(tri_normal(v[a], v[b], v[c]))
        rows.append(f"  facet normal {n[0]:.6e} {n[1]:.6e} {n[2]:.6e}")
        rows.append("    outer loop")
        for p in (v[a], v[b], v[c]):
            rows.append(f"      vertex {p[0]:.6e} {p[1]:.6e} {p[2]:.6e}")
        rows.append("    endloop")
        rows.append("  endfacet")
    rows.append(f"endsolid {name}")
    return ("\n".join(rows) + "\n").encode("ascii")


def obj_text(mesh: Mesh, name: str = "model") -> bytes:
    rows = ["# Pledge revon model3d export (units: mm, Z up)", f"o {name}"]
    rows += [f"v {p[0]:.6f} {p[1]:.6f} {p[2]:.6f}" for p in mesh.vertices]
    rows += [f"f {a + 1} {b + 1} {c + 1}" for a, b, c in mesh.triangles]
    return ("\n".join(rows) + "\n").encode("ascii")


def _smooth_normals(mesh: Mesh) -> list[tuple[float, float, float]]:
    """Compute area-weighted smooth vertex normals in glTF Y-up space."""
    n_verts = len(mesh.vertices)
    if mesh.normals and len(mesh.normals) == n_verts:
        return [(_unit((n[0], n[2], -n[1]))) for n in mesh.normals]
    acc = [[0.0, 0.0, 0.0] for _ in range(n_verts)]
    v = mesh.vertices
    for a, b, c in mesh.triangles:
        fn = tri_normal(v[a], v[b], v[c])
        for idx in (a, b, c):
            acc[idx][0] += fn[0]
            acc[idx][1] += fn[1]
            acc[idx][2] += fn[2]
    out = []
    for nx, ny, nz in acc:
        u = _unit((nx, nz, -ny))
        out.append(u if (u[0] or u[1] or u[2]) else (0.0, 0.0, 1.0))
    return out


def _gltf_parts(mesh: Mesh, mm_per_unit: float = 1.0, front=None):
    s = mm_per_unit / 1000.0  # glTF is metres, Y up: (x, y, z) -> (x, z, -y)
    pos = [(p[0] * s, p[2] * s, -p[1] * s) for p in mesh.vertices]
    vbytes = b"".join(struct.pack("<3f", *p) for p in pos)
    triangles, coated = mesh.triangles, []
    if front is not None:
        triangles = []
        for face in mesh.triangles:
            normal = tri_normal(*(mesh.vertices[i] for i in face))
            (coated if normal[1] < -1e-9 else triangles).append(face)
    front_only = not triangles and bool(coated)
    if front_only:
        triangles = coated
    ibytes = b"".join(struct.pack("<3I", *t) for t in triangles)
    pad = (-len(vbytes)) % 4
    buffer = vbytes + b"\0" * pad + ibytes
    lo = [min(p[k] for p in pos) for k in range(3)] if pos else [0, 0, 0]
    hi = [max(p[k] for p in pos) for k in range(3)] if pos else [0, 0, 0]
    material = {
        "pbrMetallicRoughness": {
            "baseColorFactor": [0.72, 0.74, 0.78, 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.68,
        }
    }
    doc = {
        "asset": {"version": "2.0", "generator": "Pledge revon model3d"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "model"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4, "material": 0}]}],
        "materials": [material],
        "buffers": [{"byteLength": len(buffer)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(vbytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(vbytes) + pad, "byteLength": len(ibytes), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": lo, "max": hi},
            {"bufferView": 1, "componentType": 5125, "count": 3 * len(triangles), "type": "SCALAR"},
        ],
    }
    attributes = doc["meshes"][0]["primitives"][0]["attributes"]
    # Emit smooth vertex normals for sculptural shading in glTF viewers.
    if pos:
        norms = _smooth_normals(mesh)
        nbytes = b"".join(struct.pack("<3f", *n) for n in norms)
        pad_n = (-len(buffer)) % 4
        if pad_n:
            buffer += b"\0" * pad_n
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(buffer), "byteLength": len(nbytes), "target": 34962})
        attributes["NORMAL"] = len(doc["accessors"])
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126,
                                 "count": len(norms), "type": "VEC3"})
        buffer += nbytes
    has_texture = bool(mesh.texture_png) and bool(mesh.uvs) and len(mesh.uvs) == len(mesh.vertices)
    if has_texture:
        uvbytes = b"".join(struct.pack("<2f", float(u), float(v)) for u, v in mesh.uvs)
        pad_u = (-len(buffer)) % 4
        if pad_u:
            buffer += b"\0" * pad_u
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(buffer), "byteLength": len(uvbytes), "target": 34962})
        attributes["TEXCOORD_0"] = len(doc["accessors"])
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126,
                                 "count": len(mesh.uvs), "type": "VEC2"})
        buffer += uvbytes
        pad_t = (-len(buffer)) % 4
        if pad_t:
            buffer += b"\0" * pad_t
        img_bv = len(doc["bufferViews"])
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(buffer), "byteLength": len(mesh.texture_png)})
        buffer += mesh.texture_png
        doc["images"] = [{"bufferView": img_bv, "mimeType": "image/png"}]
        doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}]
        doc["textures"] = [{"sampler": 0, "source": 0}]
        material["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
        material["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
    elif mesh.colors:
        colored = b"".join(struct.pack("<3f", *color) for color in mesh.colors)
        pad_c = (-len(buffer)) % 4
        if pad_c:
            buffer += b"\0" * pad_c
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(buffer), "byteLength": len(colored), "target": 34962})
        attributes["COLOR_0"] = len(doc["accessors"])
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126,
                                 "count": len(mesh.colors), "type": "VEC3"})
        material["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
        buffer += colored
    if coated and has_texture:
        raise ValueError("Use only one texture source per model.")
    if coated:
        buffer = _add_projection(doc, buffer, coated, mesh, front, front_only)
    doc["buffers"][0]["byteLength"] = len(buffer)
    return doc, buffer


def _add_projection(doc, buffer, triangles, mesh, front, front_only):
    def append(data, accessor=None, target=None):
        nonlocal buffer
        view = len(doc["bufferViews"])
        row = {"buffer": 0, "byteOffset": len(buffer), "byteLength": len(data)}
        if target is not None:
            row["target"] = target
        doc["bufferViews"].append(row)
        buffer += data + b"\0" * ((-len(data)) % 4)
        if accessor is None:
            return view
        doc["accessors"].append({"bufferView": view, **accessor})
        return len(doc["accessors"]) - 1

    uv = append(b"".join(struct.pack("<2f", *front.uv(x,z)) for x,_,z in mesh.vertices),
                {"componentType": 5126, "count": len(mesh.vertices), "type": "VEC2"}, 34962)
    inds = 1 if front_only else append(b"".join(struct.pack("<3I", *face) for face in triangles),
                                      {"componentType": 5125, "count": 3 * len(triangles), "type": "SCALAR"}, 34963)
    doc["images"] = [{"bufferView": append(front.jpeg), "mimeType": "image/jpeg", "name": "Reference front"}]
    doc["textures"] = [{"source": 0, "sampler": 0}]
    doc["samplers"] = [{"wrapS": 33071, "wrapT": 33071, "magFilter": 9729, "minFilter": 9729}]
    # The texture already contains the reference lighting. Unlit preserves it and
    # ordinary base-color texturing remains available to importers without the extension.
    doc["extensionsUsed"] = ["KHR_materials_unlit"]
    doc["materials"].append({"pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                             "metallicFactor": 0, "roughnessFactor": 1},
                             "extensions": {"KHR_materials_unlit": {}}})
    primitives = doc["meshes"][0]["primitives"]
    if front_only:
        primitives.clear()
    primitives.append({"attributes": {"POSITION": 0, "TEXCOORD_0": uv},
                       "indices": inds, "mode": 4, "material": 1})
    return buffer


def glb(mesh: Mesh, mm_per_unit: float = 1.0, front=None) -> bytes:
    doc, buffer = _gltf_parts(mesh, mm_per_unit, front)
    js = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    js += b" " * ((-len(js)) % 4)
    buffer += b"\0" * ((-len(buffer)) % 4)
    total = 12 + 8 + len(js) + 8 + len(buffer)
    return (struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(buffer), 0x004E4942) + buffer)


def gltf(mesh: Mesh, mm_per_unit: float = 1.0, front=None) -> bytes:
    doc, buffer = _gltf_parts(mesh, mm_per_unit, front)
    doc["buffers"][0]["uri"] = "data:application/octet-stream;base64," + base64.b64encode(buffer).decode("ascii")
    return json.dumps(doc, indent=1).encode("utf-8")


def encode(mesh: Mesh, fmt: str, *, mm_per_unit: float = 1.0, ascii_stl: bool = False,
           name: str = "model", front=None) -> bytes:
    if fmt in ("stl", "obj") and mm_per_unit != 1.0:
        from .mesh import Matrix
        mesh = mesh.transformed(Matrix.scale(mm_per_unit, mm_per_unit, mm_per_unit))
    if fmt == "stl":
        return stl_ascii(mesh, name) if ascii_stl else stl_binary(mesh, name)
    if fmt == "obj":
        return obj_text(mesh, name)
    if fmt == "glb":
        return glb(mesh, mm_per_unit, front)
    if fmt == "gltf":
        return gltf(mesh, mm_per_unit, front)
    raise ValueError(f"unsupported format {fmt!r}; use one of {sorted(set(FORMATS.values()))}")


# -- readers ------------------------------------------------------------------

def _read_mesh(mesh, details):
    count = len(mesh.triangles)
    try:
        welded = mesh.welded()
    except (ValueError, OverflowError) as exc:
        raise ValueError("Mesh contains a non-finite or out-of-range coordinate.") from exc
    if details is not None:
        details.update(source_triangles=count, collapsed_triangles=count-len(welded.triangles))
    return welded


def _gltf_mesh(doc, buffer, details):
    from .gltf_scene import read_scene
    try:
        return _read_mesh(read_scene(doc, buffer, details), details)
    except (AttributeError, KeyError, IndexError, TypeError, OverflowError, struct.error) as exc:
        raise ValueError("invalid glTF scene structure") from exc


def decode(data: bytes, fmt: str, *, details=None) -> Mesh:
    """Parse file bytes into a mesh in millimetres, Z up."""
    if fmt == "stl":
        if len(data) >= 84:
            count = struct.unpack_from("<I", data, 80)[0]
            if 84 + 50 * count == len(data):
                verts, tris = [], []
                for k in range(count):
                    vals = struct.unpack_from("<12f", data, 84 + 50 * k)
                    base = len(verts)
                    verts += [vals[3:6], vals[6:9], vals[9:12]]
                    tris.append((base, base + 1, base + 2))
                return _read_mesh(Mesh(verts, tris), details)
        text = data.decode("ascii", "replace")
        if not text.lstrip().lower().startswith("solid"):
            raise ValueError("not an STL file (no binary size match and no 'solid' header)")
        verts = []
        for line in text.splitlines():
            parts = line.split()
            if parts and parts[0].lower() == "vertex" and len(parts) == 4:
                verts.append(tuple(float(x) for x in parts[1:]))
        if len(verts) % 3:
            raise ValueError("ASCII STL vertex count is not a multiple of 3")
        tris = [(k, k + 1, k + 2) for k in range(0, len(verts), 3)]
        return _read_mesh(Mesh(verts, tris), details)
    if fmt == "obj":
        verts, tris = [], []
        for line in data.decode("utf-8", "replace").splitlines():
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "v" and len(parts) >= 4:
                verts.append(tuple(float(x) for x in parts[1:4]))
            elif parts[0] == "f" and len(parts) >= 4:
                ids = []
                for token in parts[1:]:
                    k = int(token.split("/")[0])
                    if k == 0:
                        raise ValueError("OBJ face indices cannot be zero")
                    ids.append(k - 1 if k > 0 else len(verts) + k)
                for k in range(1, len(ids) - 1):
                    tris.append((ids[0], ids[k], ids[k + 1]))
        if any(not 0 <= i < len(verts) for t in tris for i in t):
            raise ValueError("OBJ face references a missing vertex")
        return _read_mesh(Mesh(verts, tris), details)
    if fmt == "glb":
        if len(data) < 28:
            raise ValueError("incomplete glb header")
        magic, version, total = struct.unpack_from("<III", data, 0)
        if magic != 0x46546C67 or version != 2 or total != len(data):
            raise ValueError("not a glTF 2.0 binary (bad header or length)")
        jlen, jtype = struct.unpack_from("<II", data, 12)
        if jtype != 0x4E4F534A or jlen + 28 > total:
            raise ValueError("glb first chunk is not JSON")
        doc = json.loads(data[20:20 + jlen])
        off = 20 + jlen
        blen, btype = struct.unpack_from("<II", data, off)
        if btype != 0x004E4942 or off + 8 + blen > total:
            raise ValueError("glb second chunk is not BIN")
        return _gltf_mesh(doc, memoryview(data)[off + 8:off + 8 + blen], details)
    if fmt == "gltf":
        doc = json.loads(data.decode("utf-8"))
        try:
            uri = doc["buffers"][0].get("uri", "")
        except (AttributeError, TypeError, KeyError, IndexError) as exc:
            raise ValueError("Cannot locate embedded glTF buffer") from exc
        if not isinstance(uri,str) or not uri.startswith("data:") or ";base64," not in uri:
            raise ValueError("only embedded (data URI) glTF buffers are supported")
        return _gltf_mesh(doc, base64.b64decode(uri.split(",", 1)[1],validate=True), details)
    raise ValueError(f"unsupported format {fmt!r}")


def format_for(path: str | Path) -> str:
    fmt = FORMATS.get(Path(path).suffix.lower())
    if fmt is None:
        raise ValueError(f"unsupported file extension {Path(path).suffix!r}; use .stl, .obj, .glb or .gltf")
    return fmt
