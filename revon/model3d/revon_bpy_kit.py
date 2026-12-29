"""Blender 4.5+ Python sculpting & studio-preview toolkit for Revon's model3d_blender tool.

Provides clean, high-level primitives so an LLM agent can build true multi-part
3D figurines, characters, cascading hair locks, curved horns, dragon wings,
chiseled granite pedestals, and embossed bronze plaques in Blender without boilerplate.

Coordinate convention: metres, Z up, -Y is front (facing the front camera).
A 150 mm figurine spans Z in [0.0, 0.150] metres.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path
import bpy
import bmesh
from mathutils import Vector, Euler, noise as bl_noise


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1.0
    if scene.world is None:
        scene.world = bpy.data.worlds.new("World")


def set_smooth(obj):
    if obj.type != 'MESH' or not obj.data:
        return
    for poly in obj.data.polygons:
        poly.use_smooth = True


def add_subsurf(obj, levels=2, render_levels=2):
    mod = obj.modifiers.new(name="Subsurf", type='SUBSURF')
    mod.levels = levels
    mod.render_levels = render_levels
    return mod


def assign_material(obj, mat):
    if obj.data is None:
        return
    if len(obj.data.materials) == 0:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat


def make_pbr_material(name, color=(0.85, 0.80, 0.90), roughness=0.45, metallic=0.0,
                      subsurface=0.0, specular=0.45):
    """Create a clean Principled BSDF PBR material (exports natively to GLB)."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color[:3], 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = subsurface
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular
    return mat


def make_stone_material(name, color=(0.56, 0.50, 0.45), roughness=0.88, bump_strength=0.25):
    """Procedural granite/limestone PBR material with natural mineral speckle & micro-bump."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.25

    tc = nodes.new("ShaderNodeTexCoord")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 90.0
    noise.inputs["Detail"].default_value = 10.0
    noise.inputs["Roughness"].default_value = 0.72
    links.new(tc.outputs["Object"], noise.inputs["Vector"])

    ramp = nodes.new("ShaderNodeValToRGB")
    c_dark = tuple(max(0.0, c * 0.62) for c in color[:3]) + (1.0,)
    c_light = tuple(min(1.0, c * 1.18) for c in color[:3]) + (1.0,)
    ramp.color_ramp.elements[0].position = 0.28
    ramp.color_ramp.elements[0].color = c_dark
    ramp.color_ramp.elements[1].position = 0.72
    ramp.color_ramp.elements[1].color = c_light
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = 0.0015
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_bronze_material(name="Bronze", color=(0.36, 0.25, 0.14), metallic=0.80, roughness=0.38):
    """Aged brushed bronze PBR material for plaques & rivets."""
    return make_pbr_material(name, color=color, roughness=roughness, metallic=metallic)


def make_image_uv_material(name, image_path, roughness=0.52, specular=0.28):
    """Standard UV-mapped Image Texture PBR material (exports 100% cleanly to GLB)."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular

    img = bpy.data.images.load(str(Path(image_path).resolve()), check_existing=True)
    try:
        img.pack()
    except Exception:
        pass
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.extension = 'EXTEND'
    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def make_projected_material(name, image_path, x_min, x_max, z_min, z_max,
                            fallback_color=(0.88, 0.83, 0.92), roughness=0.52,
                            front_threshold=-0.20):
    """Front-camera planar image projection blended cleanly into solid PBR on sides/back.

    Tip: prefer `ImageCoordMapper` + `make_sculpted_part_from_polygon()` when possible,
    because explicit UV slots export identically to both Blender EEVEE and external GLB viewers.
    """
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.28

    img = bpy.data.images.load(str(Path(image_path).resolve()), check_existing=True)
    try:
        img.pack()
    except Exception:
        pass

    geom = nodes.new("ShaderNodeNewGeometry")
    sep_pos = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geom.outputs["Position"], sep_pos.inputs["Vector"])

    map_u = nodes.new("ShaderNodeMapRange")
    map_u.clamp = True
    map_u.inputs["From Min"].default_value = float(x_min)
    map_u.inputs["From Max"].default_value = float(x_max)
    map_u.inputs["To Min"].default_value = 0.0
    map_u.inputs["To Max"].default_value = 1.0
    links.new(sep_pos.outputs["X"], map_u.inputs["Value"])

    map_v = nodes.new("ShaderNodeMapRange")
    map_v.clamp = True
    map_v.inputs["From Min"].default_value = float(z_min)
    map_v.inputs["From Max"].default_value = float(z_max)
    map_v.inputs["To Min"].default_value = 0.0
    map_v.inputs["To Max"].default_value = 1.0
    links.new(sep_pos.outputs["Z"], map_v.inputs["Value"])

    comb_uv = nodes.new("ShaderNodeCombineXYZ")
    links.new(map_u.outputs["Result"], comb_uv.inputs["X"])
    links.new(map_v.outputs["Result"], comb_uv.inputs["Y"])

    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.extension = 'EXTEND'
    links.new(comb_uv.outputs["Vector"], tex.inputs["Vector"])

    sep_n = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geom.outputs["Normal"], sep_n.inputs["Vector"])

    front_mask = nodes.new("ShaderNodeMapRange")
    front_mask.clamp = True
    front_mask.inputs["From Min"].default_value = float(front_threshold)
    front_mask.inputs["From Max"].default_value = float(front_threshold - 0.35)
    front_mask.inputs["To Min"].default_value = 0.0
    front_mask.inputs["To Max"].default_value = 1.0
    links.new(sep_n.outputs["Y"], front_mask.inputs["Value"])

    mix = nodes.new("ShaderNodeMix")
    mix.data_type = 'RGBA'
    mix.inputs["A"].default_value = (*fallback_color[:3], 1.0)
    links.new(front_mask.outputs["Result"], mix.inputs["Factor"])
    links.new(tex.outputs["Color"], mix.inputs["B"])
    links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    return mat


_reference_masks = {}


def bind_reference_mask(image_path, digest, original_size, mask_shape, packed, method):
    """Reuse VisFunc's oriented source mask in the isolated Blender process."""
    import base64
    import hashlib
    import numpy as np
    import zlib
    path = Path(image_path).resolve()
    with path.open("rb") as source:
        sha = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024*1024), b""):
            sha.update(chunk)
        if sha.hexdigest() != digest:
            raise ValueError("The reference changed. Re-analyse the original image.")
    h, w = mask_shape
    if not (0 < h <= 2048 and 0 < w <= 2048):
        raise ValueError("Invalid silhouette size.")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(base64.b64decode(packed, validate=True), (w*h + 7)//8 + 1)
    if not decoder.eof or len(raw) != (w*h + 7)//8:
        raise ValueError("Truncated silhouette.")
    fg = np.unpackbits(np.frombuffer(raw, dtype=np.uint8), count=w*h).reshape(h, w).astype(bool)
    _reference_masks[path] = (tuple(original_size), fg, method)


class ImageCoordMapper:
    """Exact linear mapping between reference image pixels (px, py) and Blender world (x, z) metres.

    Eliminates coordinate guesswork and guarantees sub-pixel alignment between 3D sculpted
    parts and the reference image texture. Also computes a fast border-connected foreground
    mask so loose polygons around horns/wings/hair never capture sky or background trees.
    """

    def __init__(self, image_path: str, subject_bbox_px: tuple[float, float, float, float],
                 target_height_m: float = 0.150, z_base: float = 0.0):
        self.image_path = str(Path(image_path).resolve())
        img = bpy.data.images.load(self.image_path, check_existing=True)
        self.img_w = float(img.size[0])
        self.img_h = float(img.size[1])
        self._img = img
        self._fg_mask = None
        self.mask_method = "blender_fallback"
        bound = _reference_masks.get(Path(self.image_path))
        if bound is not None:
            size, fg, self.mask_method = bound
            if size != (self.img_w, self.img_h):
                raise ValueError("Reference orientation mismatch. Export a physically oriented PNG first.")
            self._fg_mask = (fg, 1, *fg.shape, None)
        x0, y0, x1, y1 = [float(v) for v in subject_bbox_px]
        if not (0 <= x0 < x1 <= self.img_w and 0 <= y0 < y1 <= self.img_h and target_height_m > 0):
            raise ValueError("Check reference dimensions, subject_bbox_px and positive height.")
        self.bbox = (x0, y0, x1, y1)
        self.cx_px = 0.5 * (x0 + x1)
        self.y_bottom_px = y1
        self.z_base = float(z_base)
        self.scale = float(target_height_m) / max(1.0, (y1 - y0))
        self.x_min = (0.0 - self.cx_px) * self.scale
        self.x_max = (self.img_w - self.cx_px) * self.scale
        self.z_min = self.z_base + (self.y_bottom_px - self.img_h) * self.scale
        self.z_max = self.z_base + (self.y_bottom_px - 0.0) * self.scale

    def _get_fg_mask(self, resolution=416):
        """Compute & cache a foreground mask (True = subject, False = sky/foliage/bg) via border flood-fill."""
        if self._fg_mask is not None and self._fg_mask[4] in (None, resolution):
            return self._fg_mask
        import numpy as np
        from collections import deque

        w, h = int(self.img_w), int(self.img_h)
        px = np.empty(w * h * 4, dtype=np.float32)
        self._img.pixels.foreach_get(px)
        rgba = px.reshape((h, w, 4))[::-1]
        if (rgba[...,3] < .5).any():
            self._fg_mask = (rgba[...,3] >= .5, 1, h, w, resolution)
            return self._fg_mask
        step = max(1, max(w,h) // resolution)
        small = rgba[::step, ::step, :3]
        sh, sw, _ = small.shape
        border = np.concatenate([small[0], small[-1], small[:,0], small[:,-1]])
        distance = np.linalg.norm(border - np.median(border, axis=0), axis=1)
        if np.quantile(distance, .85) < .06:
            from revon_turnaround import _border_fg_mask
            fg = _border_fg_mask(small, bg_tol=.055)
            self._fg_mask = (fg, step, sh, sw, resolution)
            return self._fg_mask

        visited = np.zeros((sh, sw), dtype=bool)
        is_bg = np.zeros((sh, sw), dtype=bool)
        q = deque()
        for x in range(sw):
            visited[0, x] = True
            is_bg[0, x] = True
            q.append((0, x))
        for y in range(int(sh * 0.86)):
            for x in (0, sw - 1):
                if not visited[y, x]:
                    visited[y, x] = True
                    is_bg[y, x] = True
                    q.append((y, x))

        r = small[:, :, 0]
        g = small[:, :, 1]
        b = small[:, :, 2]
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        # Strong dark ink outline barrier (stops flood-fill at character silhouette)
        is_ink = lum < 0.28
        # Clear outdoor background cues: blue sky, green/olive foliage connected to border
        is_sky = (b > r + 0.06) & (b > 0.42)
        is_foliage = ((g > b + 0.028) & (g > 0.09) & (r < g + 0.12)) | ((g > b + 0.04) & (r < 0.36) & (g < 0.42))

        while q:
            cy, cx = q.popleft()
            c0 = small[cy, cx]
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < sh and 0 <= nx < sw and not visited[ny, nx]:
                    if is_ink[ny, nx]:
                        continue
                    diff = float(np.abs(small[ny, nx] - c0).sum())
                    # Allow flood-fill through sky, foliage, or smooth border-connected background regions
                    if diff < 0.18 or is_sky[ny, nx] or is_foliage[ny, nx]:
                        visited[ny, nx] = True
                        is_bg[ny, nx] = True
                        q.append((ny, nx))

        # Remove outdoor clutter only when it matches the surrounding border.
        for cue in ((g > b + .045) & (g > r*.96) & (g > .14),
                    (b > r + .10) & (b > .52) & (g > r+.03)):
            border_coverage = np.concatenate([cue[0],cue[-1],cue[:,0],cue[:,-1]]).mean()
            if border_coverage > .08:
                is_bg |= cue
        fg = ~is_bg
        # 1-pixel closing to seal tiny pinholes inside bright highlights
        padded = np.pad(fg, 1, mode='constant', constant_values=False)
        neigh = (padded[:-2, 1:-1].astype(np.int8) + padded[2:, 1:-1].astype(np.int8)
                 + padded[1:-1, :-2].astype(np.int8) + padded[1:-1, 2:].astype(np.int8))
        fg = fg | (neigh >= 3)

        self._fg_mask = (fg, step, sh, sw, resolution)
        return self._fg_mask

    def is_foreground_xz(self, x: float, z: float) -> bool:
        """Return True if world (x, z) falls on the foreground subject (not sky/foliage bg)."""
        fg, _, h, w, _ = self._get_fg_mask()
        px = (x/self.scale + self.cx_px) * w / self.img_w
        py = (self.y_bottom_px - (z-self.z_base)/self.scale) * h / self.img_h
        return 0 <= px < w and 0 <= py < h and bool(fg[int(py), int(px)])

    def sample_grid(self, x, z):
        import numpy as np
        fg, _, h, w, _ = self._get_fg_mask()
        ix = np.floor((x/self.scale + self.cx_px) * (w / self.img_w)).astype(int)
        iy = np.floor((self.y_bottom_px - (z-self.z_base)/self.scale) * (h / self.img_h)).astype(int)
        # Use the last interior pixel for a vertex on the image boundary.
        return fg[np.ix_(np.clip(iy, 0, h-1), np.clip(ix, 0, w-1))]

    def px_to_xz(self, px: float, py: float) -> tuple[float, float]:
        x = (float(px) - self.cx_px) * self.scale
        z = self.z_base + (self.y_bottom_px - float(py)) * self.scale
        return (x, z)

    def px_len(self, pixels: float) -> float:
        return float(pixels) * self.scale

    def xz_to_uv(self, x: float, z: float) -> tuple[float, float]:
        u = (x - self.x_min) / max(1e-9, self.x_max - self.x_min)
        v = (z - self.z_min) / max(1e-9, self.z_max - self.z_min)
        return (max(0.0, min(1.0, u)), max(0.0, min(1.0, v)))

    def make_front_material(self, name="FrontRefUV", roughness=0.52):
        """UV-mapped reference material (exports natively to GLB)."""
        return make_image_uv_material(name, self.image_path, roughness=roughness)

    def make_projected_material(self, name="FrontProjected", fallback_color=(0.88, 0.84, 0.92), roughness=0.52):
        """World-space projected material with exact image bounds."""
        return make_projected_material(
            name, self.image_path, self.x_min, self.x_max, self.z_min, self.z_max,
            fallback_color=fallback_color, roughness=roughness,
        )


def make_image_mapper(image_path, subject_bbox_px, target_height_m=0.150, z_base=0.0) -> ImageCoordMapper:
    """Create an ImageCoordMapper from image_path and subject pixel bbox (x0, y0, x1, y1)."""
    return ImageCoordMapper(image_path, subject_bbox_px, target_height_m=target_height_m, z_base=z_base)


def _point_in_poly_and_dist(px, py, poly):
    """Return (inside: bool, min_dist_to_edge: float) for 2D point and closed polygon."""
    n = len(poly)
    inside = False
    min_d2 = 1e18
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        dx, dy = xj - xi, yj - yi
        l2 = dx * dx + dy * dy
        if l2 > 1e-12:
            t = max(0.0, min(1.0, ((px - xi) * dx + (py - yi) * dy) / l2))
            qx, qy = xi + t * dx, yi + t * dy
            d2 = (px - qx) ** 2 + (py - qy) ** 2
            if d2 < min_d2:
                min_d2 = d2
        j = i
    return inside, math.sqrt(min_d2)


def _grid_support(inside, centers=None):
    """Sample faces separately from vertices, retaining small features at the rim."""
    import numpy as np
    from grid_shell import resolve_point_contacts

    coverage = (inside[:-1, :-1].astype(np.int16) + inside[1:, 1:]
                + inside[1:, :-1] + inside[:-1, 1:])
    if centers is not None:
        coverage += centers.astype(np.int16) * 2
    active = resolve_point_contacts(coverage >= 3, coverage)
    if not active.any():
        raise ValueError("No valid surface in the selected outline. Refine its bounds or grid.")
    padded = np.pad(active.astype(np.int16), 1)
    adjacent = padded[:-1, :-1] + padded[1:, 1:] + padded[1:, :-1] + padded[:-1, 1:]
    return active, adjacent > 0, adjacent < 4


def _close_grid(bm, cells, front, back, smooth_factors):
    """Distinct front/back vertices and an explicit rim, even at single-cell tips."""
    import numpy as np

    near, far = [], []
    h, w = cells.shape
    for i, j in zip(*np.nonzero(cells)):
        z, x = int(i), int(j)
        corners = ((z, x), (z, x+1), (z+1, x+1), (z+1, x))
        near.append(bm.faces.new([front[p] for p in corners]))
        far.append(bm.faces.new([back[p] for p in reversed(corners)]))
        for k, (nz, nx) in enumerate(((z-1, x), (z, x+1), (z+1, x), (z, x-1))):
            if 0 <= nz < h and 0 <= nx < w and cells[nz, nx]:
                continue
            a, b = corners[k], corners[(k+1) % 4]
            far.append(bm.faces.new((front[b], front[a], back[a], back[b])))
    for factor in smooth_factors:
        bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=factor,
                              use_axis_x=True, use_axis_y=True, use_axis_z=True)
    # Flip the connected shell as a unit. Per-face tests break shared edges at folds.
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()
    if any(not e.is_manifold or not e.is_contiguous for e in bm.edges):
        bm.free()
        raise ValueError("The sculpt grid is not a closed oriented shell.")
    return near, far


def _finish_grid(name, mapper, bm, near, far, front_mat, side_back_mat,
                 dist, cutoff, origin, steps):
    mesh = bpy.data.meshes.new(name)
    if front_mat is not None:
        mesh.materials.append(front_mat)
    if side_back_mat is not None:
        mesh.materials.append(side_back_mat)
    if front_mat is not None and side_back_mat is not None:
        nz, nx = dist.shape
        for face in near:
            c = face.calc_center_median()
            x = max(0, min(nx-1, round((c.x-origin[0])/steps[0])))
            z = max(0, min(nz-1, round((c.z-origin[1])/steps[1])))
            # Restrict the clean back material to the grazing rim. Interior folds
            # may have steep normals but must not lose their reference colours.
            face.material_index = int(dist[z, x] < 1.5 and face.normal.y >= cutoff)
        for face in far:
            face.material_index = 1
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    uv = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        poly.use_smooth = True
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            uv.data[li].uv = mapper.xz_to_uv(co.x, co.z)
    return obj


def make_sculpted_part_from_polygon(
    name: str,
    poly_px: list[tuple[float, float]],
    mapper: ImageCoordMapper,
    y_center: float = 0.0,
    thickness: float = 0.012,
    front_bulge: float = 0.65,
    back_bulge: float = 0.35,
    front_mat=None,
    side_back_mat=None,
    grid_res: int = 44,
    front_normal_cutoff: float = -0.22,
    tilt_x_deg: float = 0.0,
    tilt_z_deg: float = 0.0,
    clip_background: bool = True,
):
    """Build a smooth, pillowed, watertight 3D sculpted part from a 2D pixel polygon.

    - Converts `poly_px` to exact world (X, Z) via `mapper`.
    - When `clip_background=True` (default), clips out border-connected sky/foliage pixels
      so loose polygons around horns/wings/hair never leak background onto the 3D part.
    - Creates a smooth domed front (`-Y`) and rounded back (`+Y`) with zero pinch seam.
    - Assigns exact planar UVs so `front_mat` (image texture) displays crisp illustration
      details on front-facing faces while `side_back_mat` (clean solid PBR) keeps side edges
      and back faces 100% free of outline wrapping or blur!
    """
    import numpy as np

    if len(poly_px) < 3 or not 8 <= grid_res <= 384 or not thickness > 0:
        raise ValueError("Use a polygon of 3+ points, positive thickness and grid_res 8..384.")
    poly_xz = [mapper.px_to_xz(px, py) for (px, py) in poly_px]
    xs = [p[0] for p in poly_xz]
    zs = [p[1] for p in poly_xz]
    x0, x1 = min(xs), max(xs)
    z0, z1 = min(zs), max(zs)
    w = max(x1 - x0, 1e-4)
    h = max(z1 - z0, 1e-4)
    nx = max(14, int(round(grid_res * (w / max(w, h)))))
    nz = max(14, int(round(grid_res * (h / max(w, h)))))
    step_x = w / nx
    step_z = h / nz

    # Evaluate inside polygon (+ optional foreground mask) on regular grid
    inside_grid = np.zeros((nz + 1, nx + 1), dtype=bool)
    dist_grid = np.zeros((nz + 1, nx + 1), dtype=np.float64)
    for iz in range(nz + 1):
        z = z0 + iz * step_z
        for ix in range(nx + 1):
            x = x0 + ix * step_x
            ins, d = _point_in_poly_and_dist(x, z, poly_xz)
            if ins and clip_background:
                ins = mapper.is_foreground_xz(x, z)
            inside_grid[iz, ix] = ins
            dist_grid[iz, ix] = d if ins else 0.0

    # If clip_background clipped everything (e.g., an all-dark part), fall back to polygon only
    if not inside_grid.any() and clip_background:
        for iz in range(nz + 1):
            z = z0 + iz * step_z
            for ix in range(nx + 1):
                x = x0 + ix * step_x
                ins, d = _point_in_poly_and_dist(x, z, poly_xz)
                inside_grid[iz, ix] = ins
                dist_grid[iz, ix] = d if ins else 0.0

    max_d = float(dist_grid.max())
    if max_d < 1e-6:
        return make_ellipsoid(name, ((x0 + x1) * 0.5, y_center, (z0 + z1) * 0.5),
                              (w * 0.5, thickness * 0.5, h * 0.5), material=side_back_mat or front_mat)

    norm_d = np.clip(dist_grid / max_d, 0.0, 1.0)
    dome = np.power(norm_d, 0.42)

    cell_active, used, is_boundary = _grid_support(inside_grid)
    rim = min(thickness * .04, min(step_x, step_z) * .20)
    bm = bmesh.new()
    front_v = {}
    back_v = {}
    half_t = thickness * 0.5
    f_amp = thickness * front_bulge
    b_amp = thickness * back_bulge

    for iz in range(nz + 1):
        z = z0 + iz * step_z
        for ix in range(nx + 1):
            if not used[iz, ix]:
                continue
            x = x0 + ix * step_x
            if is_boundary[iz, ix]:
                front_v[(iz, ix)] = bm.verts.new((x, y_center - rim, z))
                back_v[(iz, ix)] = bm.verts.new((x, y_center + rim, z))
            else:
                d_val = float(dome[iz, ix])
                vf = bm.verts.new((x, y_center - max(half_t * 0.12, f_amp * d_val), z))
                vb = bm.verts.new((x, y_center + max(half_t * 0.12, b_amp * d_val), z))
                front_v[(iz, ix)] = vf
                back_v[(iz, ix)] = vb

    front, back = _close_grid(bm, cell_active, front_v, back_v, (.42, .27))
    obj = _finish_grid(name, mapper, bm, front, back, front_mat, side_back_mat,
                       dist_grid / min(step_x, step_z), front_normal_cutoff, (x0, z0), (step_x, step_z))
    mesh = obj.data
    if tilt_x_deg != 0.0 or tilt_z_deg != 0.0:
        cx, cz = (x0 + x1) * 0.5, (z0 + z1) * 0.5
        for v in mesh.vertices:
            p = Vector((v.co.x - cx, v.co.y - y_center, v.co.z - cz))
            p.rotate(Euler((math.radians(tilt_x_deg), 0.0, math.radians(tilt_z_deg)), 'XYZ'))
            v.co = Vector((p.x + cx, p.y + y_center, p.z + cz))
        mesh.update()

    return obj


def make_unified_front_figurine(
    name: str,
    mapper: ImageCoordMapper,
    character_bbox_px: tuple[float, float, float, float],
    depth_regions: list[tuple[list[tuple[float, float]], float, float]] | None = None,
    y_base: float = 0.0,
    thickness: float = 0.022,
    front_mat=None,
    side_back_mat=None,
    grid_res: int = 180,
    front_normal_cutoff: float = -0.36,
):
    """Build ONE seamless, gap-free, high-resolution 3D-sculpted character front from the reference image!

    - Automatically extracts the exact pixel-accurate foreground silhouette inside `character_bbox_px`
      (e.g., excluding the pedestal below `y1`, and stripping sky/trees/background automatically).
    - Applies smooth Gaussian-blended 3D depth relief from `depth_regions`:
      each entry is `(poly_px, y_offset_m, extra_bulge_m)` where negative `y_offset_m` pushes
      foreground features (chin-hand, bangs, knee) forward toward `-Y`, and positive `y_offset_m`
      sweeps background features (wings, rear hair, tail) back toward `+Y`.
    - Assigns exact planar UVs + `front_mat` to front-facing faces and clean solid `side_back_mat`
      to side edges and back faces (ZERO gaps, ZERO occluding spheres, ZERO black-outline smearing!).
    - Pair with real 3D Blender rear volume (rear hair locks, 3D horns, 3D wing spars, 3D tail,
      chiseled granite pedestal & embossed bronze plaque) for studio-grade 360-degree quality!
    """
    import numpy as np

    cx0, cy0, cx1, cy1 = [float(v) for v in character_bbox_px]
    if not (0 <= cx0 < cx1 <= mapper.img_w and 0 <= cy0 < cy1 <= mapper.img_h
            and thickness > 0 and 32 <= grid_res <= 384):
        raise ValueError("Check character_bbox_px, positive thickness and grid_res 32..384.")
    x0, z1 = mapper.px_to_xz(cx0, cy0)
    x1, z0 = mapper.px_to_xz(cx1, cy1)
    w = max(x1 - x0, 1e-4)
    h = max(z1 - z0, 1e-4)
    nx = max(32, int(round(grid_res * (w / max(w, h)))))
    nz = max(32, int(round(grid_res * (h / max(w, h)))))
    step_x = w / nx
    step_z = h / nz

    inside_grid = mapper.sample_grid(x0 + np.arange(nx+1)*step_x, z0 + np.arange(nz+1)*step_z)
    if not inside_grid.any():
        raise ValueError("No foreground found inside character_bbox_px. Check the guide or supply a cutout.")

    # Keep only the largest connected foreground component inside character_bbox_px
    from collections import deque
    comp_id = np.zeros((nz + 1, nx + 1), dtype=np.int32)
    best_cid, best_sz = 0, 0
    cid = 0
    for iz in range(nz + 1):
        for ix in range(nx + 1):
            if inside_grid[iz, ix] and comp_id[iz, ix] == 0:
                cid += 1
                q = deque([(iz, ix)])
                comp_id[iz, ix] = cid
                cnt = 0
                while q:
                    rz, rx = q.popleft()
                    cnt += 1
                    for dz, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        nz2, nx2 = rz + dz, rx + dx
                        if 0 <= nz2 <= nz and 0 <= nx2 <= nx and inside_grid[nz2, nx2] and comp_id[nz2, nx2] == 0:
                            comp_id[nz2, nx2] = cid
                            q.append((nz2, nx2))
                if cnt > best_sz:
                    best_sz = cnt
                    best_cid = cid
    if best_cid > 0:
        inside_grid = (comp_id == best_cid)

    # Compute fast BFS Euclidean-like distance to silhouette boundary
    dist = np.full((nz + 1, nx + 1), 1e9, dtype=np.float64)
    q = deque()
    for iz in range(nz + 1):
        for ix in range(nx + 1):
            if not inside_grid[iz, ix]:
                dist[iz, ix] = 0.0
                q.append((iz, ix))
            elif iz == 0 or iz == nz or ix == 0 or ix == nx:
                dist[iz, ix] = 0.5
                q.append((iz, ix))
    while q:
        rz, rx = q.popleft()
        d0 = dist[rz, rx]
        for dz, dx, w_step in ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                               (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)):
            nz2, nx2 = rz + dz, rx + dx
            if 0 <= nz2 <= nz and 0 <= nx2 <= nx:
                nd = d0 + w_step
                if nd < dist[nz2, nx2]:
                    dist[nz2, nx2] = nd
                    q.append((nz2, nx2))

    max_d = max(1.0, float(dist[inside_grid].max()))
    norm_d = np.clip(dist / max_d, 0.0, 1.0)
    dome = np.power(norm_d, 0.46)

    # Evaluate semantic depth_regions (smoothly blurred so parts never tear or step sharply)
    y_shift = np.zeros((nz + 1, nx + 1), dtype=np.float64)
    bulge_add = np.zeros((nz + 1, nx + 1), dtype=np.float64)
    if depth_regions:
        for entry in depth_regions:
            poly_px, y_off, b_extra = entry[0], float(entry[1]), float(entry[2]) if len(entry) > 2 else 0.0
            poly_xz = [mapper.px_to_xz(px, py) for (px, py) in poly_px]
            pxs = [p[0] for p in poly_xz]; pzs = [p[1] for p in poly_xz]
            rx0, rx1 = min(pxs), max(pxs)
            rz0, rz1 = min(pzs), max(pzs)
            ix0 = max(0, int((rx0 - x0) / step_x) - 1)
            ix1 = min(nx, int((rx1 - x0) / step_x) + 1)
            iz0 = max(0, int((rz0 - z0) / step_z) - 1)
            iz1 = min(nz, int((rz1 - z0) / step_z) + 1)
            for iz in range(iz0, iz1 + 1):
                z = z0 + iz * step_z
                for ix in range(ix0, ix1 + 1):
                    if not inside_grid[iz, ix]:
                        continue
                    x = x0 + ix * step_x
                    ins, _ = _point_in_poly_and_dist(x, z, poly_xz)
                    if ins:
                        y_shift[iz, ix] = y_off
                        bulge_add[iz, ix] = b_extra
        # 4-pass separable box blur inside foreground for silky-smooth 3D transitions
        for _ in range(4):
            for arr in (y_shift, bulge_add):
                p = np.pad(arr, 1, mode='edge')
                arr[:] = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + 2.0 * arr) / 6.0

    # Active cells
    centers = mapper.sample_grid(x0 + (np.arange(nx)+.5)*step_x,
                                 z0 + (np.arange(nz)+.5)*step_z)
    cell_active, used, is_boundary = _grid_support(inside_grid, centers)
    rim = min(thickness * .04, min(step_x, step_z) * .20)
    bm = bmesh.new()
    front_v = {}
    back_v = {}
    f_amp = thickness * 0.52
    b_amp = thickness * 0.65
    for iz in range(nz + 1):
        z = z0 + iz * step_z
        for ix in range(nx + 1):
            if not used[iz, ix]:
                continue
            x = x0 + ix * step_x
            yc = y_base + float(y_shift[iz, ix])
            if is_boundary[iz, ix]:
                front_v[(iz, ix)] = bm.verts.new((x, yc - rim, z))
                back_v[(iz, ix)] = bm.verts.new((x, yc + rim, z))
            else:
                d_val = float(dome[iz, ix])
                b_ext = float(bulge_add[iz, ix])
                vf = bm.verts.new((x, yc - max(0.0008, (f_amp + b_ext) * d_val), z))
                vb = bm.verts.new((x, yc + max(0.0008, b_amp * d_val), z))
                front_v[(iz, ix)] = vf
                back_v[(iz, ix)] = vb

    front, back = _close_grid(bm, cell_active, front_v, back_v, (.38, .25))
    return _finish_grid(name, mapper, bm, front, back, front_mat, side_back_mat,
                        dist, front_normal_cutoff, (x0, z0), (step_x, step_z))


def _make_ellipse_profile(name, aspect_y=0.55, segs=12):
    """Create a closed elliptical curve profile for flat ribbon-like hair locks."""
    cdata = bpy.data.curves.new(name=name, type='CURVE')
    cdata.dimensions = '2D'
    sp = cdata.splines.new('POLY')
    sp.points.add(segs - 1)
    for i in range(segs):
        a = 2.0 * math.pi * i / segs
        sp.points[i].co = (math.cos(a), math.sin(a) * aspect_y, 0.0, 1.0)
    sp.use_cyclic_u = True
    pobj = bpy.data.objects.new(name, cdata)
    bpy.context.collection.objects.link(pobj)
    pobj.hide_render = True
    pobj.hide_viewport = True
    return pobj


def make_curve_strand(name, points_xyz, radii, material=None, bevel_res=6,
                      tilt_deg=0.0, flatten_y=1.0, resolution=14):
    """Build a smooth 3D tapered tube or ribbon strand (hair lock, horn, tail, ahoge, arm).

    `points_xyz`: list of (x, y, z) in metres.
    `radii`: list of radius in metres for each control point.
    `flatten_y`: <1.0 (e.g. 0.45) creates a sleek flat-oval ribbon cross-section for anime hair locks!
    """
    curve_data = bpy.data.curves.new(name=name, type='CURVE')
    curve_data.dimensions = '3D'
    curve_data.resolution_u = resolution
    curve_data.use_fill_caps = True

    prof_obj = None
    if abs(flatten_y - 1.0) > 0.05:
        prof_obj = _make_ellipse_profile(f"_{name}_prof", aspect_y=max(0.18, min(1.0, float(flatten_y))))
        curve_data.bevel_mode = 'OBJECT'
        curve_data.bevel_object = prof_obj
    else:
        curve_data.bevel_depth = 1.0
        curve_data.bevel_resolution = bevel_res

    spline = curve_data.splines.new('NURBS')
    spline.points.add(len(points_xyz) - 1)
    for i, ((x, y, z), r) in enumerate(zip(points_xyz, radii)):
        spline.points[i].co = (float(x), float(y), float(z), 1.0)
        spline.points[i].radius = max(0.0002, float(r))
        spline.points[i].tilt = math.radians(tilt_deg)
    spline.use_endpoint_u = True
    spline.order_u = min(4, len(points_xyz))

    obj = bpy.data.objects.new(name, curve_data)
    bpy.context.collection.objects.link(obj)
    if prof_obj is not None:
        # Convert to mesh so profile helper can be removed cleanly before GLB export
        bpy.ops.object.select_all(action='DESELECT')
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.convert(target='MESH')
        obj.select_set(False)
        bpy.data.objects.remove(prof_obj, do_unlink=True)
        set_smooth(obj)
    if material is not None:
        assign_material(obj, material)
    return obj


def make_hair_cape_locks(
    name_prefix: str,
    crown_xyz: tuple[float, float, float],
    width_x: float,
    drop_z: float,
    back_bulge_y: float = 0.017,
    count: int = 9,
    hair_mats: list | None = None,
    wave_amp: float = 0.0036,
    flatten_y: float = 0.50,
    side_locks: bool = True,
):
    """Sculpt a cohesive, organic anime PVC figurine hair volume for Back & Side views!

    Instead of stiff vertical barcode strips or a bald dome, builds:
    1. A smooth hemispherical crown + flowing bell-shaped inner hair cape covering the entire
       back of the head down to the mid/lower back (zero bare egg gaps!).
    2. Lush, chunky, S-curved overlapping sculpted hair locks radiating smoothly from the
       rounded crown (embedded into the skull dome — no flat blocky top!) and flaring into
       pointed tapered tips.
    3. Optional sweeping side-temple locks (`side_locks=True`) that bridge the front character
       and rear hair cape seamlessly in the Side view!
    """
    cx, cy, cz = [float(v) for v in crown_xyz]
    mats = hair_mats if isinstance(hair_mats, (list, tuple)) and len(hair_mats) > 0 else [hair_mats]
    base_mat = mats[1 % len(mats)]
    light_mat = mats[0]
    shadow_mat = mats[-1]
    objs = []

    # 1. Compact inner skull core + inner hair cape (sits slightly INSIDE the outer sculpted locks
    #    so locks ride cleanly ON TOP of the crown from apex to tips — ZERO bare bald dome!)
    crown_r_x = width_x * 0.42
    crown_r_z = min(drop_z * 0.30, width_x * 0.40)
    crown_center_z = cz - crown_r_z * 0.72
    crown_y_c = cy + back_bulge_y * 0.15
    crown_r_y = back_bulge_y * 0.72
    crown_cap = make_ellipsoid(
        f"{name_prefix}_CrownCore",
        (cx, crown_y_c, crown_center_z),
        (crown_r_x, crown_r_y, crown_r_z),
        material=shadow_mat,
        segments=28,
        rings=18,
    )
    objs.append(crown_cap)

    cape_h = drop_z * 0.76
    cape_center_z = cz - drop_z * 0.50
    cape = make_ellipsoid(
        f"{name_prefix}_InnerCape",
        (cx, cy + back_bulge_y * 0.28, cape_center_z),
        (width_x * 0.44, back_bulge_y * 0.66, cape_h * 0.54),
        rotation_deg=(6.0, 0.0, 0.0),
        material=shadow_mat,
        segments=28,
        rings=20,
    )
    objs.append(cape)

    # 2. Chunky, organically curved S-wave sculpted hair locks riding ON TOP of the crown apex
    #    all the way over the skull and cascading down to pointed tips (PVC figurine hair sculpt!)
    for tier in range(2):
        n = count if tier == 0 else max(5, count - 2)
        y_outer = back_bulge_y * (0.98 if tier == 0 else 1.16)
        w_scale = 1.0 if tier == 0 else 0.88
        for i in range(n):
            u = (i / max(1, n - 1)) * 2.0 - 1.0  # -1 .. +1 across width
            asym = 0.05 * math.sin(i * 2.1 + tier * 1.3)
            len_fac = (0.98 - 0.14 * (u * u) + asym) * (0.96 if tier == 0 else 1.02)
            lock_drop = drop_z * len_fac
            ang = u * 1.26

            # Point 0: tucked smoothly at the crown apex so locks flow out seamlessly with zero bumps
            x0 = cx + u * (width_x * 0.05)
            y0 = cy + back_bulge_y * (0.24 if tier == 0 else 0.30)
            z0 = cz - 0.001 - 0.002 * (u * u)

            # Point 1: arching OVER the upper-back curvature of the skull (outside crown_cap!)
            x1 = cx + math.sin(ang) * (width_x * 0.36 * w_scale)
            y1 = cy + math.cos(ang * 0.72) * (y_outer * 0.94) + 0.002
            z1 = cz - lock_drop * 0.16

            # Point 2: mid-head / shoulder sweep with gentle organic S-wave
            wave_dir = 1.0 if (i + tier) % 2 == 0 else -1.0
            x2 = cx + math.sin(ang) * (width_x * 0.47 * w_scale) + wave_amp * 0.75 * wave_dir
            y2 = cy + math.cos(ang * 0.74) * (y_outer * 1.08)
            z2 = cz - lock_drop * 0.46

            # Point 3: lower back flare
            x3 = cx + math.sin(ang) * (width_x * 0.54 * w_scale) - wave_amp * 0.65 * wave_dir
            y3 = cy + math.cos(ang * 0.70) * (y_outer * 1.02) + 0.0025
            z3 = cz - lock_drop * 0.76

            # Point 4: crisp tapered anime hair tip curling gently outward
            x4 = cx + math.sin(ang) * (width_x * 0.59 * w_scale) + wave_amp * 0.55 * wave_dir + 0.003 * u
            y4 = cy + math.cos(ang * 0.68) * (y_outer * 0.88) + 0.004
            z4 = cz - lock_drop

            base_r = (width_x / max(4, n)) * (1.06 if tier == 0 else 0.76)
            radii = [
                base_r * 0.22,
                base_r * 0.96,
                base_r * 1.10,
                base_r * 0.76,
                max(0.0005, base_r * 0.14),
            ]
            mat = light_mat if (i + tier) % 2 == 0 else base_mat
            obj = make_curve_strand(
                f"{name_prefix}_t{tier}_{i}",
                [(x0, y0, z0), (x1, y1, z1), (x2, y2, z2), (x3, y3, z3), (x4, y4, z4)],
                radii,
                material=mat,
                flatten_y=flatten_y,
                resolution=16,
            )
            objs.append(obj)

    # 3. Flowing side-temple locks bridging front face and back cape smoothly in Side view
    if side_locks:
        for sx in (-1.0, 1.0):
            for k in range(2):
                y_off = -0.003 + k * 0.007
                s_drop = drop_z * (0.72 if k == 0 else 0.86)
                pts = [
                    (cx + sx * width_x * 0.24, cy + y_off, cz - 0.004),
                    (cx + sx * width_x * 0.45, cy + y_off + 0.002, cz - s_drop * 0.28),
                    (cx + sx * width_x * 0.49, cy + y_off + 0.003, cz - s_drop * 0.62),
                    (cx + sx * width_x * 0.54, cy + y_off - 0.002, cz - s_drop),
                ]
                sr = width_x * (0.095 if k == 0 else 0.11)
                radii = [sr * 0.40, sr * 0.95, sr * 0.78, max(0.0005, sr * 0.16)]
                obj = make_curve_strand(
                    f"{name_prefix}_Side_{'L' if sx < 0 else 'R'}_{k}",
                    pts,
                    radii,
                    material=light_mat if k == 0 else base_mat,
                    flatten_y=0.52,
                    resolution=14,
                )
                objs.append(obj)

    return objs


def make_dragon_wing(
    name: str,
    root_xyz: tuple[float, float, float],
    span_x: float = 0.026,
    height_z: float = 0.028,
    sweep_y: float = 0.014,
    side: int = 1,
    bone_mat=None,
    membrane_mat=None,
    thickness: float = 0.0016,
):
    """Build a razor-sharp, concave-scalloped 3D bat/dragon wing with arched bone spars & membrane.

    Unlike Subsurf-melted oval paddles, this constructs crisp pointed wing tips and authentic
    concave scalloped webbing between 3 bone ribs — looking sharp from Front, 3/4, Side, AND Back!
    `side`: +1 for right wing (+X), -1 for left wing (-X).
    """
    rx, ry, rz = [float(v) for v in root_xyz]
    s = 1.0 if side >= 0 else -1.0
    objs = []

    # Key anatomical wing landmarks (normalized so total height == height_z: +0.52 above root, -0.48 below)
    root = Vector((rx, ry, rz))
    elbow = Vector((rx + s * span_x * 0.34, ry + sweep_y * 0.35, rz + height_z * 0.30))
    wrist = Vector((rx + s * span_x * 0.68, ry + sweep_y * 0.68, rz + height_z * 0.52))
    tip_outer = Vector((rx + s * span_x * 1.05, ry + sweep_y * 1.05, rz - height_z * 0.38))
    tip_mid = Vector((rx + s * span_x * 0.64, ry + sweep_y * 0.76, rz - height_z * 0.48))
    tip_inner = Vector((rx + s * span_x * 0.28, ry + sweep_y * 0.44, rz - height_z * 0.34))
    root_low = Vector((rx, ry + sweep_y * 0.10, rz - height_z * 0.24))

    # 1. Arched leading-edge wing bone spar + 3 finger ribs
    b_mat = bone_mat or membrane_mat
    r_base = max(0.0009, min(span_x, height_z) * 0.068)
    objs.append(make_curve_strand(
        f"{name}_LeadingBone",
        [tuple(root), tuple(elbow), tuple(wrist), tuple(tip_outer)],
        [r_base * 1.15, r_base * 0.95, r_base * 0.85, r_base * 0.18],
        material=b_mat,
        flatten_y=0.75,
        resolution=12,
    ))
    for idx, tip in enumerate((tip_mid, tip_inner)):
        mid_pt = wrist.lerp(tip, 0.5) + Vector((0.0, sweep_y * 0.08, 0.0))
        objs.append(make_curve_strand(
            f"{name}_Rib_{idx}",
            [tuple(wrist), tuple(mid_pt), tuple(tip)],
            [r_base * 0.65, r_base * 0.42, r_base * 0.14],
            material=b_mat,
            flatten_y=0.80,
            resolution=10,
        ))

    # 2. Concave-scalloped triangulated thin membrane (NO Catmull-Clark blobbing!)
    def _scallop(p_a: Vector, p_b: Vector, pull_toward: Vector, steps: int = 6):
        ctrl = p_a.lerp(p_b, 0.5).lerp(pull_toward, 0.36)
        pts = []
        for k in range(steps + 1):
            t = k / steps
            pt = ((1 - t) ** 2) * p_a + 2 * (1 - t) * t * ctrl + (t ** 2) * p_b
            pts.append(pt)
        return pts

    bm = bmesh.new()
    # Build 3 crisp fan-triangulated web panels with concave bottom scallops
    panels = [
        (wrist, tip_outer, tip_mid, wrist),
        (wrist, tip_mid, tip_inner, wrist),
        (elbow, tip_inner, root_low, elbow),
    ]
    # Add upper-inner panel bridging root -> elbow -> wrist -> tip_inner
    v_root = bm.verts.new(root)
    v_elbow = bm.verts.new(elbow)
    v_wrist = bm.verts.new(wrist)
    v_rlow = bm.verts.new(root_low)
    v_tinner = bm.verts.new(tip_inner)
    try:
        bm.faces.new((v_root, v_elbow, v_wrist, v_tinner))
    except ValueError:
        pass
    try:
        bm.faces.new((v_root, v_tinner, v_rlow))
    except ValueError:
        pass

    for apex, pa, pb, pull in panels:
        v_apex = bm.verts.new(apex)
        arc = _scallop(pa, pb, pull, steps=6)
        v_arc = [bm.verts.new(p) for p in arc]
        for k in range(len(v_arc) - 1):
            try:
                bm.faces.new((v_apex, v_arc[k], v_arc[k + 1]))
            except ValueError:
                pass

    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0001)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    mesh = bpy.data.meshes.new(f"{name}_Membrane")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    mobj = bpy.data.objects.new(f"{name}_Membrane", mesh)
    bpy.context.collection.objects.link(mobj)
    solid = mobj.modifiers.new(name="Solidify", type='SOLIDIFY')
    solid.thickness = thickness
    solid.offset = 0.0
    set_smooth(mobj)
    if membrane_mat is not None:
        assign_material(mobj, membrane_mat)
    objs.append(mobj)
    return objs


def make_ellipsoid(name, center, scale_xyz, rotation_deg=(0, 0, 0), material=None,
                   segments=28, rings=18):
    """Create a smooth 3D ellipsoid (head core, torso, cheeks, hands, pearls, petals)."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings, radius=1.0, location=center)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale_xyz
    obj.rotation_euler = Euler(tuple(math.radians(a) for a in rotation_deg), 'XYZ')
    set_smooth(obj)
    if material is not None:
        assign_material(obj, material)
    return obj


def make_beveled_box(name, center, size_xyz, bevel_width=0.0012, material=None, rotation_deg=(0, 0, 0)):
    """Create a crisp architectural beveled block (pedestal steps, stone plinth, bronze plaque)."""
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=center)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size_xyz
    obj.rotation_euler = Euler(tuple(math.radians(a) for a in rotation_deg), 'XYZ')
    bpy.ops.object.transform_apply(scale=True)
    if bevel_width > 0:
        bev = obj.modifiers.new(name="Bevel", type='BEVEL')
        bev.width = bevel_width
        bev.segments = 3
    set_smooth(obj)
    if material is not None:
        assign_material(obj, material)
    return obj


def make_sculpted_rock(name, center, size_xyz, noise_amp=0.12, seed=42, material=None,
                       subdivisions=4, flat_bottom=True):
    """Create a realistic chiseled granite boulder / seat rock with organic faceted irregularity."""
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
    obj = bpy.context.active_object
    obj.name = name
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=subdivisions * 2, use_grid_fill=True)
    sx, sy, sz = size_xyz
    offset = Vector((seed * 1.37, seed * 2.11, seed * 0.73))
    for v in bm.verts:
        p = v.co.copy()
        # Slightly taper toward the top like a natural carved stone seat
        taper = 1.0 - 0.14 * max(0.0, p.z + 0.5)
        n1 = bl_noise.noise(p * 2.4 + offset)
        n2 = bl_noise.noise(p * 5.8 + offset * 1.7) * 0.35
        disp = 1.0 + noise_amp * (n1 + n2)
        vx = p.x * sx * taper * disp
        vy = p.y * sy * taper * disp
        vz = p.z * sz * (1.0 + noise_amp * 0.55 * n1)
        if flat_bottom and p.z < -0.42:
            vz = -0.5 * sz
        v.co = Vector((vx, vy, vz))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.location = center
    set_smooth(obj)
    if material is not None:
        assign_material(obj, material)
    return obj


def make_embossed_plaque(center_xyz, width, height, depth, lines,
                         plate_mat, text_mat, stud_mat=None, divider_after=None):
    """Create a beveled bronze plaque with 4 corner rivets, optional divider bar, and 3D embossed lettering."""
    cx, cy, cz = center_xyz
    objs = []
    plate = make_beveled_box("bronze_plaque", (cx, cy, cz), (width, depth, height),
                             bevel_width=min(width, height) * 0.025, material=plate_mat)
    objs.append(plate)
    s_mat = stud_mat or text_mat
    stud_r = min(width, height) * 0.024
    for sx in (-1, 1):
        for sz in (-1, 1):
            stud = make_ellipsoid(
                f"plaque_stud_{sx}_{sz}",
                (cx + sx * (width * 0.44), cy - depth * 0.52, cz + sz * (height * 0.40)),
                (stud_r, stud_r * 0.55, stud_r),
                material=s_mat, segments=12, rings=8,
            )
            objs.append(stud)
    n_lines = max(1, len(lines))
    for i, line in enumerate(lines):
        if not line:
            continue
        t_data = bpy.data.curves.new(name=f"plaque_text_{i}", type='FONT')
        t_data.body = str(line)
        t_data.align_x = 'CENTER'
        t_data.align_y = 'CENTER'
        t_data.size = height * (0.205 if i < 2 else 0.145 if i == 2 else 0.112)
        t_data.extrude = depth * 0.26
        t_data.bevel_depth = depth * 0.032
        t_obj = bpy.data.objects.new(f"plaque_text_{i}", t_data)
        bpy.context.collection.objects.link(t_obj)
        frac = (n_lines - 1) * 0.5 - i
        z_line = cz + frac * (height * 0.215)
        t_obj.location = (cx, cy - depth * 0.62, z_line)
        t_obj.rotation_euler = (math.radians(90), 0.0, 0.0)
        assign_material(t_obj, text_mat)
        objs.append(t_obj)
        if divider_after is not None and i == divider_after:
            bar = make_beveled_box(
                "plaque_divider",
                (cx, cy - depth * 0.53, z_line - height * 0.115),
                (width * 0.68, depth * 0.22, height * 0.016),
                bevel_width=0.0001,
                material=s_mat,
            )
            objs.append(bar)
    return objs


def make_wing_membrane(name, points_3d, thickness=0.0018, material=None):
    """Create a sleek thin 3D wing membrane or dress ruffle sheet from 3D polygon points (sharp tips preserved)."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    verts = [tuple(float(v) for v in p) for p in points_3d]
    faces = [tuple(range(len(verts)))]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    solid = obj.modifiers.new(name="Solidify", type='SOLIDIFY')
    solid.thickness = thickness
    solid.offset = 0.0
    set_smooth(obj)
    if material is not None:
        assign_material(obj, material)
    return obj


def _scene_bounds():
    depsgraph = bpy.context.evaluated_depsgraph_get()
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    found = False
    for obj in bpy.context.scene.objects:
        if obj.type not in ('MESH', 'CURVE', 'FONT') or obj.hide_render:
            continue
        ev = obj.evaluated_get(depsgraph)
        for corner in ev.bound_box:
            w = ev.matrix_world @ Vector(corner)
            lo.x = min(lo.x, w.x); lo.y = min(lo.y, w.y); lo.z = min(lo.z, w.z)
            hi.x = max(hi.x, w.x); hi.y = max(hi.y, w.y); hi.z = max(hi.z, w.z)
            found = True
    if not found:
        return Vector((0, 0, 0)), Vector((0.1, 0.1, 0.15))
    return lo, hi


def setup_studio_lighting(center, span):
    """Scale-invariant 3-point studio SUN lighting + neutral studio backdrop (zero blowout)."""
    scene = bpy.context.scene
    # Remove any old preview lights
    for o in list(bpy.data.objects):
        if o.type == 'LIGHT' and o.name.startswith("RevonStudio_"):
            bpy.data.objects.remove(o, do_unlink=True)

    world = bpy.data.worlds.new("RevonStudioWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.56, 0.59, 0.67, 1.0)
        bg.inputs["Strength"].default_value = 0.65

    def add_sun(name, from_dir, energy, angle_deg, color=(1.0, 1.0, 1.0)):
        ldata = bpy.data.lights.new(name=name, type='SUN')
        ldata.energy = energy
        ldata.angle = math.radians(angle_deg)
        ldata.color = color
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        bpy.context.collection.objects.link(lobj)
        lobj.location = center + Vector(from_dir).normalized() * max(span * 2.0, 0.3)
        direction = -Vector(from_dir).normalized()
        lobj.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
        return lobj

    # Balanced scale-invariant studio rig: crisp shading, zero white clipping
    add_sun("RevonStudio_Key", (0.55, -0.78, 0.85), energy=2.1, angle_deg=22.0, color=(1.0, 0.98, 0.96))
    add_sun("RevonStudio_Fill", (-0.75, -0.55, 0.35), energy=0.85, angle_deg=42.0, color=(0.90, 0.94, 1.0))
    add_sun("RevonStudio_Rim", (0.20, 0.85, 0.70), energy=1.15, angle_deg=26.0, color=(0.96, 0.94, 1.0))


def render_four_views(preview_path, tile_size=480, views_mode="studio"):
    """Render a crisp 2x2 studio contact sheet.

    `views_mode="studio"`: ThreeQuarter | Front / Side | Back (perspective studio cameras).
    `views_mode="turnaround"`: Front | Left / Back | Right (clean orthographic 4-view turnaround!).
    Pure Blender + NumPy + zlib/struct PNG writer (zero PIL dependency inside Blender).
    """
    import struct
    import tempfile
    import zlib
    import numpy as np

    scene = bpy.context.scene
    lo, hi = _scene_bounds()
    center = (lo + hi) * 0.5
    size = hi - lo
    span = max(size.x, size.y, size.z, 0.05)

    setup_studio_lighting(center, span)

    for eng in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE', 'CYCLES'):
        try:
            scene.render.engine = eng
            break
        except Exception:
            continue
    if scene.render.engine == 'BLENDER_EEVEE_NEXT':
        scene.eevee.taa_render_samples = 24
    scene.render.resolution_x = tile_size
    scene.render.resolution_y = tile_size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    for vt in ('AgX', 'Filmic', 'Standard'):
        try:
            scene.view_settings.view_transform = vt
            break
        except Exception:
            continue
    scene.view_settings.exposure = -0.15

    cam_data = bpy.data.cameras.new("RevonPreviewCam")
    if views_mode == "turnaround":
        cam_data.type = 'ORTHO'
        cam_data.ortho_scale = span * 1.16
    else:
        cam_data.lens = 68.0
    cam_obj = bpy.data.objects.new("RevonPreviewCam", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    dist = span * 2.25
    if views_mode == "turnaround":
        views = [
            ("Front", (0.0, -1.0, 0.0)),
            ("Left", (1.0, 0.0, 0.0)),
            ("Back", (0.0, 1.0, 0.0)),
            ("Right", (-1.0, 0.0, 0.0)),
        ]
    else:
        views = [
            ("ThreeQuarter", (0.42, -0.89, 0.14)),
            ("Front", (0.0, -1.0, 0.04)),
            ("Side", (1.0, 0.0, 0.04)),
            ("Back", (0.0, 1.0, 0.08)),
        ]
    W, H = tile_size * 2 + 4, tile_size * 2 + 4
    canvas = np.full((H, W, 4), (0.55, 0.57, 0.62, 1.0), dtype=np.float32)
    with tempfile.TemporaryDirectory() as tmp:
        for idx, (vname, dvec) in enumerate(views):
            v = Vector(dvec).normalized()
            cam_obj.location = center + v * dist
            cam_obj.rotation_euler = (center - cam_obj.location).to_track_quat('-Z', 'Y').to_euler()
            out_png = str(Path(tmp) / f"{vname}.png")
            scene.render.filepath = out_png
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(out_png)
            px = np.empty(tile_size * tile_size * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            bpy.data.images.remove(img)
            tile = px.reshape((tile_size, tile_size, 4))
            col = idx % 2
            row_from_bottom = 1 - (idx // 2)
            ox = 1 + col * (tile_size + 2)
            oy = 1 + row_from_bottom * (tile_size + 2)
            canvas[oy:oy + tile_size, ox:ox + tile_size] = tile

    rgb_u8 = np.clip(np.rint(canvas[::-1, :, :3] * 255.0), 0, 255).astype(np.uint8)
    raw_rows = b"".join(b"\x00" + rgb_u8[y].tobytes() for y in range(H))

    def _chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png_data = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw_rows, 6))
        + _chunk(b"IEND", b"")
    )
    Path(preview_path).parent.mkdir(parents=True, exist_ok=True)
    Path(preview_path).write_bytes(png_data)
    bpy.data.objects.remove(cam_obj, do_unlink=True)
    return {
        "size_mm": [round(size.x * 1000, 2), round(size.y * 1000, 2), round(size.z * 1000, 2)],
        "objects": sum(1 for o in bpy.context.scene.objects if o.type in ('MESH', 'CURVE', 'FONT') and not o.hide_render),
        "materials": len(bpy.data.materials),
    }


def export_model(glb_path, stl_path=None, blend_path=None, preview_path=None, tile_size=480):
    """Export GLB (and optional STL / .blend) + render 4-view studio preview."""
    glb_path = Path(glb_path)
    glb_path.parent.mkdir(parents=True, exist_ok=True)
    if blend_path:
        Path(blend_path).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    bpy.ops.object.select_all(action='DESELECT')
    model_objs = [o for o in bpy.context.scene.objects if o.type in ('MESH', 'CURVE', 'FONT') and not o.hide_render]
    for o in model_objs:
        o.select_set(True)

    export_options = {}
    if model_objs and all(o.get("revon_reference") for o in model_objs):
        # Keep the shader-linked Col attribute on transitions, but avoid
        # writing an entire stream of white factors to texture-only surfaces.
        props = bpy.ops.export_scene.gltf.get_rna_type().properties
        if "export_all_vertex_colors" in props and "export_vertex_color" in props:
            export_options.update(export_all_vertex_colors=False,export_vertex_color="MATERIAL")
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path),
        export_format='GLB',
        use_selection=True,
        export_apply=True,
        export_materials='EXPORT',
        **export_options,
    )
    if len(model_objs)==1 and model_objs[0].get("revon_reference") and glb_path.stat().st_size<=64*1024*1024:
        # Do not touch hand-authored materials, animations or other GLBs.
        if __package__:
            from .compact_sheet import compact_sheet
        else:
            from compact_sheet import compact_sheet
        original=glb_path.read_bytes()
        try:
            compact=compact_sheet(original)
        except (KeyError,ValueError,IndexError,TypeError,AttributeError,struct.error):
            compact=original
        if len(compact)<len(original):
            from tempfile import NamedTemporaryFile
            with NamedTemporaryFile(dir=glb_path.parent,suffix=".tmp",delete=False) as output:
                temporary=Path(output.name)
                output.write(compact)
            try:
                temporary.replace(glb_path)
            finally:
                temporary.unlink(missing_ok=True)
        del compact,original
    if stl_path:
        stl_path = Path(stl_path)
        stl_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.stl_export(filepath=str(stl_path), export_selected_objects=True, global_scale=1000.0)

    if preview_path:
        stats = render_four_views(preview_path, tile_size=tile_size)
    else:
        lo, hi = _scene_bounds()
        size = hi - lo
        stats = {
            "size_mm": [round(size.x * 1000, 2), round(size.y * 1000, 2), round(size.z * 1000, 2)],
            "objects": len(model_objs),
            "materials": len(bpy.data.materials),
        }
    print("REVON_STATS:", stats, flush=True)
    return stats


from revon_turnaround import make_turnaround_4view_figurine  # noqa: E402,F401
