"""Silhouette measurements in a fixed camera and pixel frame."""


def compare_masks(reference, projected, *, mm_per_pixel=None, source_origin=(0, 0), pixel_scale=(1, 1)):
    import cv2 as cv
    import numpy as np

    target = np.asarray(reference, dtype=bool)
    actual = np.asarray(projected, dtype=bool)
    if target.ndim != 2 or actual.shape != target.shape or not target.any() or not actual.any():
        raise ValueError("Both silhouettes must occupy the same non-empty image frame.")
    common = int(np.count_nonzero(target & actual))
    area, visible = int(target.sum()), int(actual.sum())
    result = dict(iou=round(common/(area+visible-common), 6),
                  source_coverage=round(common/area, 6),
                  excess_fraction=round((visible-common)/visible, 6))
    # Padding includes straight edges flush against the crop and inside boundaries.
    kernel = np.ones((3, 3), dtype=np.uint8)
    def edge(mask):
        eroded = cv.erode(mask.astype("uint8"), kernel, borderType=cv.BORDER_CONSTANT, borderValue=0)
        return mask & (eroded == 0)

    ref_edge, out_edge = edge(target), edge(actual)
    deviations = []
    worst = -1
    for name, src, dst in (("reference", ref_edge, out_edge), ("model", out_edge, ref_edge)):
        delta = cv.distanceTransform((~dst).astype("uint8"), cv.DIST_L2, 5)[src]
        deviations.append(delta)
        peak = int(delta.argmax())
        if delta[peak] > worst:
            worst = float(delta[peak])
            y, x = np.nonzero(src)
            location = [round(float(source_origin[i] + (float(coordinate[peak])+.5)*pixel_scale[i]-.5), 2)
                        for i, coordinate in enumerate((x,y))]
            result["largest_gap"] = {"from": name, "source_xy": location}
    errors = np.concatenate(deviations)
    native_scale = float(np.mean(pixel_scale))
    p95 = float(np.percentile(errors,95))
    result["boundary_mean_px"] = round(float(errors.mean())*native_scale, 4)
    result["boundary_p95_px"] = round(p95*native_scale, 4)
    result["boundary_max_px"] = round(worst*native_scale, 4)
    if mm_per_pixel is not None:
        result["boundary_p95_mm"] = round(p95*mm_per_pixel, 5)
        result["boundary_max_mm"] = round(worst*mm_per_pixel, 5)
    return result


def _reference_mask(raw, options, cv, np):
    from .visfunc_layers import reference_pixels

    kind = options.get("foreground", "subject")
    if kind == "subject":
        size, _, mask, method = reference_pixels(raw, edits=options.get("mask_edits"))
    elif kind in ("alpha", "dark", "light", "auto"):
        if options.get("mask_edits"):
            raise ValueError("Use foreground=subject to apply mask_edits.")
        from types import SimpleNamespace
        from .visfunc import _mask
        size, rgba, _, _ = reference_pixels(raw, lambda rgb: None)
        mask = np.zeros(rgba.shape[:2], np.uint8)
        raster = SimpleNamespace(width=mask.shape[1], height=mask.shape[0], samples=rgba.tobytes())
        crop, (x, y, r, b) = _mask(raster, kind, np, cv)
        mask[y:b, x:r] = crop
        method = "orthographic_" + kind
    else:
        raise ValueError("foreground must be subject, alpha, auto, dark or light.")
    if mask is None or not mask.any():
        raise ValueError("No usable reference silhouette. Check the subject with a guide first.")
    return size, mask, method


def _detail_regions(boxes, size, reference, projected, depth, cv, np):
    if not isinstance(boxes, list) or len(boxes) > 12:
        raise ValueError("Provide up to 12 detail boxes.")
    h,w = projected.shape
    regions = []
    for box in boxes:
        if not (isinstance(box,list) and len(box)==4 and all(type(v) is int for v in box)
                and 0<=box[0]<box[2]<=size[0] and 0<=box[1]<box[3]<=size[1]):
            raise ValueError("Detail boxes use original [left,top,right,bottom] pixels.")
        x,y,r,b = [round(v*f) for v,f in zip(box, (w/size[0],h/size[1])*2)]
        region = dict(box_xyxy=box)
        a, m = reference[y:b,x:r]>0, projected[y:b,x:r]
        if m.size == 0:
            region["status"] = "smaller_than_sample"
        elif not a.any() and not m.any():
            region["status"] = "empty"
        else:
            # A fully occupied tile carries no silhouette evidence about its
            # internal eyes, lettering or creases. Report surface depth instead.
            if not (a.all() and m.all()):
                region['outline_iou'] = round(float((a&m).sum()/(a|m).sum()),5)
            else:
                region["status"] = "interior_only"
            if m.any():
                local = depth[y:b,x:r][m]
                q = np.percentile(local, [5,95])
                region["depth_p05_p95_mm"] = [round(float(z),4) for z in q]
                region["visible_depth_span_mm"] = round(float(q[1]-q[0]),4)
        regions.append(region)
    return regions


def measure_readback(mesh, raw, options, cancel=None):
    """Project actual exported triangles at one isotropic scale. No best-fit rotation or stretching."""
    from hashlib import sha256
    import cv2 as cv
    import numpy as np
    from .render import _basis, visible_samples

    if set(options) - {"path","view","foreground","mask_edits","mm_per_pixel","origin_px",
                       "detail_boxes_px","min_iou","max_p95_px","turnaround"}:
        raise ValueError("Unknown model reference option.")
    view = options.get("view","front")
    if view not in ("front","top","back","left","right"):
        raise ValueError("Select front, top, right, left or back.")
    for key, low, high in (("min_iou",0,1), ("max_p95_px",0,1e6), ("mm_per_pixel",1e-7,1e5)):
        if key in options and (type(options[key]) not in (int,float) or not low <= options[key] <= high):
            raise ValueError(f"Invalid {key}.")
    if not mesh.triangles:
        raise ValueError("The export has no triangles to compare.")
    if "turnaround" in options:
        from .turnaround import compare_export
        return compare_export(mesh,raw,options,cancel)
    size, ref, method = _reference_mask(raw, options, cv, np)
    h,w = ref.shape
    # Inference may resize large photos, but inputs and reported errors use
    # the original oriented image pixels, never the analysis thumbnail.
    scale = np.array([size[0]/w,size[1]/h])
    x,y,bw,bh = cv.boundingRect(ref)
    position = np.asarray(mesh.vertices, np.float64) @ np.array(_basis(view)).T
    xy = position[:,:2] * [1.,-1.]
    lo,hi = xy.min(axis=0),xy.max(axis=0)
    if (hi-lo).min() < 1e-8:
        raise ValueError("No visible projected area on this axis.")
    pitch = options.get("mm_per_pixel")
    if pitch is None:
        pitch = float((hi-lo)[1]/(bh*scale[1]))
    origin = options.get("origin_px")
    if origin is not None:
        if ("mm_per_pixel" not in options or not isinstance(origin,list) or len(origin)!=2 or
                not all(type(v) in (int,float) and abs(v)<1e7 for v in origin)):
            raise ValueError("origin_px needs a calibrated mm_per_pixel and two source coordinates.")
    else:
        origin = np.array([x+.5*bw, y+.5*bh])*scale - (lo+hi)*.5/pitch
    projected = (xy/pitch + origin)/scale
    if not np.isfinite(projected).all() or np.abs(projected).max() > 1e7:
        raise ValueError("Invalid reference scale or vertex position.")
    outside = bool((projected.min(axis=0) < -.5).any() or (projected.max(axis=0)>[w+.5,h+.5]).any())
    z = np.full((h,w),-np.inf,np.float32)
    sx,sy = projected.astype(np.float32).T
    faces = np.asarray(mesh.triangles,np.int32)
    for _ in visible_samples(sx,sy,position[:,2].astype(np.float32),faces,z,np,cull=False,cancel=cancel):
        pass
    occupied = np.isfinite(z)
    mm = pitch*scale.mean() if "mm_per_pixel" in options else None
    outline = compare_masks(ref, occupied, mm_per_pixel=mm, pixel_scale=scale)
    evidence = dict(view=view, source_sha256=sha256(raw).hexdigest(), mask_method=method,
                    source_size=list(size), sample_size=[w,h], outside_frame=outside,
                    calibration=("known_pitch" if "mm_per_pixel" in options else "shape_only_fit_height"),
                    alignment=("fixed_origin" if "origin_px" in options else "centered"),
                    mm_per_pixel=round(float(pitch),9),
                    origin_px=[round(float(v),4) for v in origin], outline=outline,
                    details=_detail_regions(options.get("detail_boxes_px", []),size,ref,occupied,z,cv,np))
    issues = []
    if outside:
        issues.append("投影超出画面，请检查比例和投影原点。")
    if "min_iou" in options and outline["iou"] < options["min_iou"]:
        issues.append(f"轮廓重合度 {outline['iou']:.3%}，低于要求的 {options['min_iou']:.3%}。")
    if "max_p95_px" in options and outline["boundary_p95_px"] > options["max_p95_px"]:
        issues.append(f"轮廓偏差 P95 为 {outline['boundary_p95_px']} 像素，超过要求的 {options['max_p95_px']} 像素。")
    evidence["issues"] = issues
    return evidence
