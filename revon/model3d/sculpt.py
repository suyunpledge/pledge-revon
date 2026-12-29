"""Unified continuous depth-field 3D figurine sculpting from a single reference image.

The visible surface uses a source mask, bounded contrast relief and registered texture.
Thickness, the rear volume and hidden details are estimates.
"""
from __future__ import annotations

from io import BytesIO
import math

from .mesh import Mesh


def _is_hair_region(name: str) -> bool:
    low = (name or '').lower()
    if any(k in low for k in ('flower', 'ornament', 'hairpin', '发饰', '发夹', '头饰')):
        return False
    return any(k in low for k in ('hair', 'bang', '头发', '发束', '长发', '刘海'))


def _hair_3d_crown_flow(vx, vz, hair_mask_u8):
    """Estimate a continuous, downward flow in annotated rear hair regions."""
    import cv2
    import numpy as np

    ys, xs = np.nonzero(hair_mask_u8 > 127)
    if len(ys) < 16:
        return np.zeros_like(vx, dtype=np.float32)

    x_vals = vx[ys, xs]
    z_vals = vz[ys, xs]
    x_crown = float(0.5 * (x_vals.min() + x_vals.max()))
    z_top = float(z_vals.max())
    z_bot = float(z_vals.min())
    rx = max(float(0.5 * (x_vals.max() - x_vals.min())), 1.0)
    # Infer longitude from the broad crown, not the relief of the face beneath
    # the hair. Local bumps must not reverse the direction of a strand.
    z_drop = np.clip((z_top - vz) / max(z_top - z_bot, 1.0), 0.0, 1.0)
    width = rx * (.5 + .5*np.sqrt(np.clip(z_drop*3.,0.,1.)))
    phi = np.arcsin(np.clip((vx - x_crown)/width, -.98, .98))
    drape_wave = 0.14 * np.sin(z_drop * 5.0 + phi * 2.0)

    # Fine, subtle, natural hair locks (not oversized beach-ball ribs!)
    strands = (
        0.55 * np.cos(18.0 * (phi + drape_wave))
        + 0.30 * np.cos(34.0 * (phi - 0.5 * drape_wave) + 0.8)
        + 0.15 * np.sin(10.0 * phi)
    )
    # Fade smoothly right at the crown pin-point (r_horiz -> 0) and outside the hair mask
    crown_fade = np.clip(z_drop*9., 0., 1.) * np.clip((1. - z_drop)*5., 0., 1.)
    soft_mask = cv2.GaussianBlur((hair_mask_u8 > 127).astype(np.float32), (9, 9), 0)
    return (strands * crown_fade * soft_mask).astype(np.float32)


def _make_clean_region_back(cropped_rgb, fg_mask, region_masks):
    """Build a zero-motion-blur uniform-color material map for back, top, and side surfaces.

    Each semantic region gets ONE clean, uniform median interior color (excluding dark ink
    lines and sky borders), so stretching across 3D depth NEVER produces motion-blur streaks.
    """
    import cv2
    import numpy as np

    h, w = fg_mask.shape[:2]
    fg = fg_mask > 127
    gray = cv2.cvtColor(cropped_rgb, cv2.COLOR_RGB2GRAY)
    eroded = cv2.erode(fg_mask, np.ones((5, 5), np.uint8), iterations=2) > 127
    if not eroded.any():
        eroded = fg
    non_ink = eroded & (gray >= 85)

    def sample_clean_color(mask_bool, fallback):
        sel = mask_bool & non_ink
        if sel.sum() < 20:
            sel = mask_bool & eroded
        if sel.sum() < 8:
            sel = mask_bool & fg
        if sel.sum() < 1:
            return fallback
        return np.median(cropped_rgb[sel], axis=0).astype(np.float32)

    base_col = sample_clean_color(fg, np.array([218.0, 206.0, 228.0], dtype=np.float32))
    out = np.broadcast_to(base_col[None, None, :], (h, w, 3)).copy()

    for rmask_full, is_slab_r, rname in region_masks:
        mb = rmask_full > 127
        if mb.sum() < 16:
            continue
        col = sample_clean_color(mb, base_col)
        if is_slab_r:
            w_r = (rmask_full.astype(np.float32) / 255.0)[:, :, None]
        else:
            w_r = (cv2.GaussianBlur(rmask_full.astype(np.float32) / 255.0, (15, 15), 0))[:, :, None]
        out = out * (1.0 - w_r) + col[None, None, :] * w_r

    out = np.clip(out, 0, 255).astype(np.uint8)
    if not fg.all():
        # Extend each material beyond its local UV rim. Smoothed vertices
        # otherwise sample the global background colour in the atlas.
        distance, nearest = cv2.distanceTransformWithLabels(
            (~fg).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        band = (~fg) & (distance <= 24.)
        if band.any():
            colours = np.empty((int(nearest.max())+1,3), np.uint8)
            colours[0] = base_col
            colours[nearest[fg]] = out[fg]
            out[band] = colours[nearest[band]]
    return out


def _active_cells(foreground, size, cv, np):
    """Sample cell areas instead of requiring four interior corner pixels."""
    density = cv.resize(foreground, size, interpolation=cv.INTER_AREA)
    count, labels, stats, _ = cv.connectedComponentsWithStats((density >= 119).astype("uint8"), connectivity=4)
    if count < 2:
        raise ValueError("前景网格有效面积不足。")
    areas = stats[1:, cv.CC_STAT_AREA]
    best = int(areas.argmax())
    if areas.sum() - areas[best] > max(16, areas[best]*.035):
        raise ValueError("主体在网格上分成多个独立部件，请提高 grid_res 或改用分层建模。")
    active = labels == best+1
    from .grid_shell import resolve_point_contacts
    return resolve_point_contacts(active, density)


def _fine_relief(image, distance, slabs, amount, cv, np):
    """Band-pass detail on the organic front surface, gated away from the rim."""
    if not amount:
        return np.zeros_like(distance)
    grey = cv.cvtColor(image, cv.COLOR_RGB2GRAY)
    reduced = cv.resize(grey, distance.shape[::-1], interpolation=cv.INTER_AREA).astype("float32")
    near = cv.GaussianBlur(reduced, (0,0), .55)
    broad = cv.GaussianBlur(reduced, (0,0), 1.85)
    influence = np.clip((distance - 2.) / 2.5, 0., 1.) * (1.-slabs)
    return np.tanh((near-broad) / 49.) * influence * amount


def sculpt_from_image(raw_image: bytes, height_mm: float, regions: list[dict],
                      subject_mask_fn, grid_res: int = 256, detail_mm=None, cancel=None, *, texture=True,
                      mask_edits=None) -> tuple[Mesh, dict]:
    """Build a single watertight sculpted 3D mesh from the foreground silhouette + depth regions."""
    import cv2
    import numpy as np
    from PIL import Image

    if not 1 <= height_mm <= 3000 or type(grid_res) is not int or not 80 <= grid_res <= 320:
        raise ValueError("高度应为 1 至 3000 mm，grid_res 应为 80 至 320 的整数。")
    if type(texture) is not bool:
        raise ValueError('texture 应为布尔值。')
    if detail_mm is None:
        detail_mm = min(.22, .0015*height_mm)
    if type(detail_mm) not in (int,float) or not 0 <= detail_mm <= 1:
        raise ValueError("detail_mm 须为 0 至 1 毫米。")
    if not isinstance(regions,list) or len(regions)>36:
        raise ValueError("一次最多支持 36 个深度区域。")

    def check():
        if cancel and cancel.is_set():
            raise ValueError("操作已取消。")
    check()
    from .visfunc_layers import reference_pixels
    source_size, rgba, fg_full, mask_method = reference_pixels(raw_image, subject_mask_fn, mask_edits)
    height_px, width_px = rgba.shape[:2]
    pixel_scale = np.array([width_px, height_px]) / source_size
    rgb_full = rgba[:, :, :3]
    if fg_full is None or cv2.countNonZero(fg_full) < 100:
        raise ValueError('未能从参考图中提取前景主体，请检查图片对比度。')

    # Crop tightly around the foreground subject
    ys, xs = np.nonzero(fg_full > 127)
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    crop_w, crop_h = x1 - x0, y1 - y0
    ratio = height_mm / max(crop_h, 1)
    width_mm = crop_w * ratio

    # Keep the mesh budget bounded independently of input image size.
    gh = max(32, round(grid_res*crop_h/max(crop_h,crop_w)))
    gw = max(32, round(grid_res*crop_w/max(crop_h,crop_w)))
    limit = min(1., math.sqrt(44500 / (gh*gw)))
    gh, gw = int(gh*limit)+1, int(gw*limit)+1
    fg_crop = fg_full[y0:y1, x0:x1]
    cell_active = _active_cells(fg_crop, (gw-1,gh-1), cv2, np)
    padded = np.pad(cell_active, 1)
    vert_used = padded[:-1,:-1] | padded[:-1,1:] | padded[1:,:-1] | padded[1:,1:]
    fg_grid = vert_used.astype(np.uint8)
    dist = cv2.distanceTransform(np.pad(fg_grid, 1), cv2.DIST_L2, 5)[1:-1,1:-1]
    check()
    dist_max = float(dist.max()) or 1.0
    edge_soft = np.clip(dist / max(16.0, dist_max * 0.55), 0.0, 1.0)
    edge_pillow = np.sqrt(np.clip(2.0 * edge_soft - edge_soft * edge_soft, 0.0, 1.0))
    slab_edge = np.sqrt(np.clip(dist / 2.2, 0.0, 1.0))

    # Base continuous 3D depth fields (in mm; negative Y = front toward camera, positive Y = back)
    # Default: gentle 3D volume of ~18mm front/back centered at y=0
    y_center = np.zeros((gh, gw), dtype=np.float32)
    front_bulge = np.full((gh, gw), 7.0, dtype=np.float32)
    back_bulge = np.full((gh, gw), 7.0, dtype=np.float32)
    rear_envelope = np.zeros((gh, gw), dtype=np.float32)
    hidden = np.zeros_like(rear_envelope)
    slab_rear = np.full_like(rear_envelope, -np.inf)
    is_slab = np.zeros((gh, gw), dtype=np.float32)

    sx = (gw - 1) / max(crop_w - 1, 1)
    sy = (gh - 1) / max(crop_h - 1, 1)
    gx_coord = np.linspace(0.0, width_mm, gw, dtype=np.float32)[None, :]
    gz_coord = np.linspace(height_mm, 0.0, gh, dtype=np.float32)[:, None]
    subject_cx = width_mm * 0.5

    # Apply each semantic sculpting region smoothly onto the continuous depth field
    region_masks_crop = []
    sampled_regions = []
    skipped_regions = []
    hair_grid_mask = np.zeros((gh, gw), dtype=np.uint8)
    # Positive offset moves a region towards the front. Preserve the order of
    # equal-depth annotations, while keeping rear hair from overwriting eyes.
    owners = np.full((gh,gw),-1,dtype=np.int16)
    for reg in sorted(regions, key=lambda r: float(r.get('offset_mm', 0.))):
        check()
        pts = np.asarray(reg['outline'], dtype=np.float64) * pixel_scale
        poly_g = np.stack(((pts[:, 0] - x0) * sx, (pts[:, 1] - y0) * sy), axis=1)
        rmask = np.zeros((gh, gw), dtype=np.uint8)
        cv2.fillPoly(rmask, [np.rint(poly_g).astype(np.int32)], 255)
        rmask = cv2.bitwise_and(rmask, fg_grid * 255)
        if cv2.countNonZero(rmask) < 4:
            skipped_regions.append(str(reg.get('name','')))
            continue

        profile = reg.get('profile', 'dome')
        rname = str(reg.get('name', ''))
        # Record crop-space mask for clean uniform per-region side/back material colors
        poly_c = np.stack((pts[:, 0] - x0, pts[:, 1] - y0), axis=1)
        rmask_c = np.zeros((crop_h, crop_w), dtype=np.uint8)
        cv2.fillPoly(rmask_c, [np.rint(poly_c).astype(np.int32)], 255)
        rmask_c = cv2.bitwise_and(rmask_c, fg_crop)
        pixels = int(cv2.countNonZero(rmask_c))
        if pixels == 0:
            skipped_regions.append(rname)
            continue
        region_masks_crop.append((rmask_c, profile == 'slab', rname))
        owners[rmask>0] = len(sampled_regions)
        sampled_regions.append(dict(name=rname, sampled_vertices=int(cv2.countNonZero(rmask)),
                                    foreground_pixels=pixels))
        if _is_hair_region(rname):
            hair_grid_mask = np.maximum(hair_grid_mask, rmask)

        # Keep depth proportions sculptural and smooth (avoid extreme cliff steps across face)
        offset = max(-18.0, min(24.0, float(reg.get('offset_mm', 0.0))))
        thick = max(2.0, min(48.0, float(reg.get('thickness_mm', 14.0))))
        depth = max(0.0, min(14.0, float(reg.get('depth_mm', 6.0))))
        back_d = float(reg.get('back_depth_mm', depth * 0.9 if profile == 'dome' else (0.0 if profile == 'slab' else depth * 0.3)))
        back_d = max(0.0, min(16.0, back_d))
        # Only bend thin bevel membranes (wings) strongly; keep dome head/body naturally round
        raw_bend = float(reg.get('bend_y_mm', 0.0))
        bend_y = max(-30.0, min(30.0, raw_bend)) if profile == 'bevel' else max(-8.0, min(8.0, raw_bend * 0.3))
        tilt_y = max(-14.0, min(14.0, float(reg.get('tilt_y_mm', 0.0))))

        settings = dict(offset_mm=offset, thickness_mm=thick, depth_mm=depth, back_depth_mm=back_d,
                        bend_y_mm=bend_y, tilt_y_mm=tilt_y)
        adjusted = {k: round(v, 5) for k,v in settings.items() if k in reg and reg[k] != v}
        if adjusted:
            sampled_regions[-1]['adjusted_mm'] = adjusted

        # Local pillow inside this semantic region
        rdist = cv2.distanceTransform((rmask > 127).astype(np.uint8), cv2.DIST_L2, 5).astype(np.float32)
        rmax = float(rdist.max()) or 1.0
        if profile == 'slab':
            local_h = np.clip(rdist / max(1.5, rmax * 0.08), 0.0, 1.0)
            feather_k = 3
        elif profile == 'bevel':
            local_h = np.clip(rdist / max(2.0, rmax * 0.25), 0.0, 1.0) ** 0.7
            feather_k = 5
        else:  # dome
            local_h = np.sqrt(np.clip(1.0 - (1.0 - rdist / rmax) ** 2, 0.0, 1.0))
            feather_k = 15

        # Feathered blending weight (0..1) so adjacent organic regions merge seamlessly with ZERO cliffs!
        feather_k = min(feather_k, max(3, 2*int(rmax*.65)+1))
        w_mask = cv2.GaussianBlur(rmask.astype(np.float32) / 255.0, (feather_k, feather_k), 0)
        w_mask = np.clip(w_mask * 1.15, 0.0, 1.0) * fg_grid

        # Region 3D curvature (bend_y around subject_cx for wings; tilt_y for tail)
        ry, rx = np.nonzero(rmask > 127)
        rz_min, rz_max = float(gz_coord[ry.max(), 0]), float(gz_coord[ry.min(), 0])
        rcz = 0.5 * (rz_min + rz_max)
        rrz = max(0.5 * (rz_max - rz_min), 1.0)
        rx_min, rx_max = float(gx_coord[0, rx.min()]), float(gx_coord[0, rx.max()])
        max_tx = max(abs(rx_min - subject_cx), abs(rx_max - subject_cx), 1.0)

        shift_y = np.zeros((gh, gw), dtype=np.float32)
        if bend_y != 0.0:
            tx = (gx_coord - subject_cx) / max_tx
            shift_y = shift_y + bend_y * (tx * tx)
        if tilt_y != 0.0:
            tz = (gz_coord - rcz) / rrz
            shift_y = shift_y + tilt_y * tz

        target_yc = -offset + shift_y
        target_fb = (thick * 0.5) + depth * local_h
        target_bb = (thick * 0.5) + back_d * local_h

        # A nearer annotation can hide the front, but is not evidence of a
        # cavity on the unseen side. Retain the rear envelope of underlying
        # volumes, including when their visible area drops to zero.
        rear_surface = target_yc + target_bb * (slab_edge if profile == 'slab' else edge_pillow)
        rear_envelope = np.maximum(rear_envelope, w_mask * rear_surface)
        if profile == 'slab':
            # Preserve the solid under a label, sign or panel. The farthest
            # actual backing surface wins; no arbitrary zero-depth plane.
            slab_rear = np.where(w_mask >= .999, np.maximum(slab_rear, rear_surface), slab_rear)
        if profile != 'slab' and offset > 0:
            hidden = np.maximum(hidden, w_mask)

        y_center = y_center * (1.0 - w_mask) + target_yc * w_mask
        front_bulge = front_bulge * (1.0 - w_mask) + target_fb * w_mask
        back_bulge = back_bulge * (1.0 - w_mask) + target_bb * w_mask
        is_slab = is_slab * (1. - w_mask) + (w_mask if profile == 'slab' else 0.)

    for i,row in enumerate(sampled_regions):
        row['exposed_fraction'] = round(float((owners==i).sum())/row['sampled_vertices'], 4)
        if row['exposed_fraction'] < .1:
            row['warning'] = '大部分采样点被前层覆盖，请确认遮挡顺序。'

    # Smooth organic zones gently so there are ZERO jagged steps or face creases, while keeping slabs crisp
    y_center_sm = cv2.GaussianBlur(y_center, (13, 13), 0)
    fb_sm = cv2.GaussianBlur(front_bulge, (13, 13), 0)
    bb_sm = cv2.GaussianBlur(back_bulge, (13, 13), 0)
    y_center = y_center * is_slab + y_center_sm * (1.0 - is_slab)
    front_bulge = front_bulge * is_slab + fb_sm * (1.0 - is_slab)
    back_bulge = back_bulge * is_slab + bb_sm * (1.0 - is_slab)

    # Taper thickness with true spherical equator for organic parts, crisp bevel for slabs.
    # For organic parts, keep rim thickness minimal so front & back join as one continuous round sphere.
    taper = edge_pillow * (1.0 - is_slab) + slab_edge * is_slab
    # Soften the transition right at the 1-cell rim so there is no sharp knife-edge flange
    y_front = y_center - np.maximum(0.25, front_bulge * taper)
    y_back = y_center + np.maximum(0.25, back_bulge * taper)
    if hidden.any():
        core = np.minimum(dist * (height_mm/max(1, gh-1)) * .72, height_mm*.073)
        rear = np.maximum(y_back, np.maximum(rear_envelope,core))
        influence = cv2.dilate(hidden, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13,13)))
        influence = cv2.GaussianBlur(np.clip(influence*2.,0.,1.), (9,9), 0)
        mask = np.clip((dist - .8)/3.,0.,1.) * (1.-is_slab) * influence
        rear = cv2.GaussianBlur(rear, (11,11), 0)
        y_back += mask * np.maximum(0., rear-y_back)
    # Gently smooth y_front & y_back inside organic regions to eliminate any local ripples
    yf_sm = cv2.GaussianBlur(y_front, (5, 5), 0)
    yb_sm = cv2.GaussianBlur(y_back, (5, 5), 0)
    org = (1.0 - is_slab) * (dist > 1.2)
    y_front = y_front * (1.0 - org * 0.65) + yf_sm * (org * 0.65)
    y_back = y_back * (1.0 - org * 0.65) + yb_sm * (org * 0.65)

    check()
    fine = _fine_relief(rgb_full[y0:y1,x0:x1], dist, is_slab, detail_mm, cv2, np)
    y_front = np.minimum(y_front - fine, y_back - .1)

    # Build 2D coordinate arrays and smooth the outer pixel-staircase boundary into a crisp
    # continuous curve so top & side views have ZERO corrugated barcode stripes!
    vx_grid = np.broadcast_to(gx_coord, (gh, gw)).copy()
    vz_grid = np.broadcast_to(gz_coord, (gh, gw)).copy()
    padded_c = np.pad(cell_active, 1, mode='constant', constant_values=False)
    interior_v = padded_c[:-1, :-1] & padded_c[:-1, 1:] & padded_c[1:, :-1] & padded_c[1:, 1:]
    boundary_v = vert_used & (~interior_v)

    # Build boundary adjacency along exposed cell edges for smooth 1D curve fairing
    b_adj = {}
    ch_n0, cw_n0 = cell_active.shape
    cy0, cx0 = np.nonzero(cell_active)
    def _add_bedge(p0, p1):
        b_adj.setdefault(p0, set()).add(p1)
        b_adj.setdefault(p1, set()).add(p0)
    for r, c in zip(cy0.tolist(), cx0.tolist()):
        if r == 0 or not cell_active[r - 1, c]:
            _add_bedge((r, c), (r, c + 1))
        if r == ch_n0 - 1 or not cell_active[r + 1, c]:
            _add_bedge((r + 1, c + 1), (r + 1, c))
        if c == 0 or not cell_active[r, c - 1]:
            _add_bedge((r + 1, c), (r, c))
        if c == cw_n0 - 1 or not cell_active[r, c + 1]:
            _add_bedge((r, c + 1), (r + 1, c + 1))

    # Round pixel stair-steps without erasing narrow points.
    for _ in range(2):
        nxt_x = vx_grid.copy()
        nxt_z = vz_grid.copy()
        for (r, c), nbrs in b_adj.items():
            if len(nbrs) == 2:
                (r1, c1), (r2, c2) = tuple(nbrs)
                nxt_x[r, c] = 0.5 * vx_grid[r, c] + 0.25 * (vx_grid[r1, c1] + vx_grid[r2, c2])
                nxt_z[r, c] = 0.5 * vz_grid[r, c] + 0.25 * (vz_grid[r1, c1] + vz_grid[r2, c2])
        vx_grid, vz_grid = nxt_x, nxt_z

    # Relax 1-ring interior vertices near the smoothed boundary so quads stay well-shaped
    for _ in range(2):
        near = interior_v & (dist <= 3.0)
        ny_i, nx_i = np.nonzero(near)
        nxt_x = vx_grid.copy()
        nxt_z = vz_grid.copy()
        for r, c in zip(ny_i.tolist(), nx_i.tolist()):
            nxt_x[r, c] = 0.5 * vx_grid[r, c] + 0.125 * (vx_grid[r - 1, c] + vx_grid[r + 1, c] + vx_grid[r, c - 1] + vx_grid[r, c + 1])
            nxt_z[r, c] = 0.5 * vz_grid[r, c] + 0.125 * (vz_grid[r - 1, c] + vz_grid[r + 1, c] + vz_grid[r, c - 1] + vz_grid[r, c + 1])
        vx_grid, vz_grid = nxt_x, nxt_z

    # Derive UVs from the smoothed geometry instead of the original grid.
    vx_used, vz_used = vx_grid[vert_used], vz_grid[vert_used]
    vx_grid = (vx_grid-vx_used.min()) * (width_mm/max(float(np.ptp(vx_used)),1e-8))
    vz_grid = (vz_grid-vz_used.min()) * (height_mm/max(float(np.ptp(vz_used)),1e-8))
    u_grid = np.clip(vx_grid/width_mm,0.,1.)
    v_grid = np.clip(1. - vz_grid/height_mm,0.,1.)
    check()

    # Sculpt subtle, true-3D gravity-draped hair locks radiating from the TOP crown (X,Y plane)
    # onto the back hair surface so top view radiates from the crown & side view drapes vertically!
    if cv2.countNonZero(hair_grid_mask) > 24:
        hair_flow = _hair_3d_crown_flow(vx_grid, vz_grid, hair_grid_mask)
        y_back = y_back + hair_flow * taper * min(.55, .0037*height_mm)
    y_back = np.maximum(np.maximum(y_front + .1, y_back), slab_rear)

    # Build side-by-side texture atlas: [LEFT: crisp front photo | RIGHT: zero-streak uniform region colors]
    # Softly feather the outer 4px ink border of the front photo into clean_back so the equator
    # transition from front to side/back is completely seamless (no hard seam line!).
    cropped_rgb = rgb_full[y0:y1, x0:x1]
    if texture:
        # Farther layers supply the rear colour at an overlap.
        clean_back = _make_clean_region_back(cropped_rgb, fg_crop, reversed(region_masks_crop))
        fg_dist_c = cv2.distanceTransform((fg_crop > 127).astype(np.uint8), cv2.DIST_L2, 5).astype(np.float32)
        border_blend = np.clip((fg_dist_c - 1.5) / 4.5, 0.0, 1.0)[:, :, None]
        feathered_front = np.clip(cropped_rgb.astype(np.float32) * border_blend + clean_back.astype(np.float32) * (1.0 - border_blend), 0, 255).astype(np.uint8)
        front_im = Image.fromarray(feathered_front)
        back_im = Image.fromarray(clean_back)
        front_im.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        back_im = back_im.resize(front_im.size, Image.Resampling.LANCZOS)
        tw, th = front_im.size
        atlas = Image.new('RGB', (tw * 2, th))
        atlas.paste(front_im, (0, 0))
        atlas.paste(back_im, (tw, 0))
        buf = BytesIO()
        atlas.save(buf, format='PNG', compress_level=4)
        texture_png = buf.getvalue()
    else:
        tw = th = 1
        texture_png = None

    # Allocate front & back geometric vertices (1-to-1 clean manifold grid + explicit rim walls)
    f_idx = np.full((gh, gw), -1, dtype=np.int32)
    b_idx = np.full((gh, gw), -1, dtype=np.int32)
    f_clean_idx = np.full((gh, gw), -1, dtype=np.int32)
    vertices = []
    uvs = []
    colors = []
    if texture:
        back_grid_rgb = cv2.resize(clean_back, (gw, gh), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0

    uy, ux = np.nonzero(vert_used)
    for r, c in zip(uy.tolist(), ux.tolist()):
        x = float(vx_grid[r, c])
        z = float(vz_grid[r, c])
        col = tuple(float(v) for v in back_grid_rgb[r, c]) if texture else None
        u_front = min(.5-.25/tw, max(.25/tw, .5*float(u_grid[r,c])))
        u_back = u_front + .5
        v_uv = min(1.-.5/th, max(.5/th, float(v_grid[r,c])))

        fi = len(vertices)
        vertices.append((x, float(y_front[r, c]), z))
        uvs.append((u_front, v_uv))
        colors.append(col)
        f_idx[r, c] = fi

        bi = len(vertices)
        vertices.append((x, float(y_back[r, c]), z))
        uvs.append((u_back, v_uv))
        colors.append(col)
        b_idx[r, c] = bi

    def get_front_clean(r, c):
        if not texture:
            return int(f_idx[r, c])
        idx = int(f_clean_idx[r, c])
        if idx < 0:
            fi = int(f_idx[r, c])
            idx = len(vertices)
            vertices.append(vertices[fi])
            uvs.append((uvs[fi][0]+.5, uvs[fi][1]))
            colors.append(colors[fi])
            f_clean_idx[r, c] = idx
        return idx

    from .mesh import tri_normal, length

    def add_front_tri(r0, c0, r1, c1, r2, c2):
        i0, i1, i2 = int(f_idx[r0, c0]), int(f_idx[r1, c1]), int(f_idx[r2, c2])
        # Keep the original front colour through sharp interior folds.
        min_d = min(float(dist[r0, c0]), float(dist[r1, c1]), float(dist[r2, c2]))
        if not texture or min_d > 2.5:
            triangles.append((i0, i1, i2))
            return
        fn = tri_normal(vertices[i0], vertices[i1], vertices[i2])
        fl = length(fn)
        ny = (fn[1] / fl) if fl > 1e-12 else -1.0
        if ny < -0.58:
            triangles.append((i0, i1, i2))
        else:
            triangles.append((get_front_clean(r0, c0), get_front_clean(r1, c1), get_front_clean(r2, c2)))

    triangles = []
    cy, cx = np.nonzero(cell_active)
    ch_n, cw_n = cell_active.shape
    for r, c in zip(cy.tolist(), cx.tolist()):
        add_front_tri(r, c, r + 1, c, r + 1, c + 1)
        add_front_tri(r, c, r + 1, c + 1, r, c + 1)
        b_tl, b_tr = int(b_idx[r, c]), int(b_idx[r, c + 1])
        b_bl, b_br = int(b_idx[r + 1, c]), int(b_idx[r + 1, c + 1])
        triangles.append((b_tl, b_br, b_bl))
        triangles.append((b_tl, b_tr, b_br))
        # Stitch watertight rim quads along every exposed cell boundary edge (using clean pastel UV)
        # Top edge (r, c) -> (r, c+1)
        if r == 0 or not cell_active[r - 1, c]:
            f0, f1 = get_front_clean(r, c), get_front_clean(r, c + 1)
            b0, b1 = b_tl, b_tr
            triangles.append((f0, f1, b1)); triangles.append((f0, b1, b0))
        # Bottom edge (r+1, c+1) -> (r+1, c)
        if r == ch_n - 1 or not cell_active[r + 1, c]:
            f0, f1 = get_front_clean(r + 1, c + 1), get_front_clean(r + 1, c)
            b0, b1 = b_br, b_bl
            triangles.append((f0, f1, b1)); triangles.append((f0, b1, b0))
        # Left edge (r+1, c) -> (r, c)
        if c == 0 or not cell_active[r, c - 1]:
            f0, f1 = get_front_clean(r + 1, c), get_front_clean(r, c)
            b0, b1 = b_bl, b_tl
            triangles.append((f0, f1, b1)); triangles.append((f0, b1, b0))
        # Right edge (r, c+1) -> (r+1, c+1)
        if c == cw_n - 1 or not cell_active[r, c + 1]:
            f0, f1 = get_front_clean(r, c + 1), get_front_clean(r + 1, c + 1)
            b0, b1 = b_tr, b_br
            triangles.append((f0, f1, b1)); triangles.append((f0, b1, b0))

    check()
    mesh = Mesh(vertices=vertices, triangles=triangles, colors=colors if texture else [], uvs=uvs if texture else [], texture_png=texture_png)
    from .reference_metrics import compare_masks
    # Project the final smoothed vertices, not the pre-mesh grid, into the
    # foreground crop. Only the forward-facing triangles contribute area.
    faces = np.asarray(triangles, dtype=np.int32)
    xyz = np.asarray(vertices, dtype=np.float32)
    xy = np.stack((xyz[:,0]/ratio-.5, crop_h-xyz[:,2]/ratio-.5), axis=1)
    a, b, c = xy[faces].transpose(1,0,2)
    front = (b[:,0]-a[:,0])*(c[:,1]-a[:,1]) < (b[:,1]-a[:,1])*(c[:,0]-a[:,0])
    projected = np.zeros((crop_h, crop_w), dtype=np.uint8)
    for tri in np.rint(xy[faces[front]]).astype(np.int32):
        cv2.fillConvexPoly(projected, tri, 1)
    comparison = compare_masks(fg_crop, projected, mm_per_pixel=ratio,
                               source_origin=np.array([x0,y0])/pixel_scale, pixel_scale=1/pixel_scale)
    meta = {
        'width_mm': round(width_mm, 5),
        'height_mm': round(height_mm, 5),
        'crop_xyxy': [round(float(v),4) for v in np.array([x0,y0,x1,y1])/np.tile(pixel_scale,2)],
        'sampled_regions': sampled_regions,
        'skipped_regions': skipped_regions,
        'detail_mm': round(float(detail_mm),5),
        'detail_rms_mm': round(float(np.sqrt(np.mean(fine[vert_used]**2))),6),
        'texture_size_px': [tw,th] if texture else None,
        'outline_check': comparison,
        'mask_method': mask_method,
        'mask_edits_applied': len(mask_edits or []),
        'touches_frame': [edge for edge,p in (('top',fg_full[0]), ('bottom',fg_full[-1]),
                         ('left',fg_full[:,0]), ('right',fg_full[:,-1])) if p.any()],
        'mm_per_pixel': round(float(ratio * pixel_scale[1]), 8),
        'depth_extent_mm': [round(float(y_front[vert_used].min()),4), round(float(y_back[vert_used].max()),4)],
        'min_front_back_mm': round(float((y_back-y_front)[vert_used].min()),5),
        'grid': [gw, gh],
        'triangles': len(triangles),
    }
    return mesh, meta
