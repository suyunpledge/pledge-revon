"""Measure image-guided contours and construct verified, textured 3D relief assemblies."""
from hashlib import sha256
from io import BytesIO
from collections import OrderedDict
from threading import Lock
from time import monotonic
import math

from .turnaround import VIEW_BOX_SCHEMA

DESCRIPTION = (
    'VisFunc 原图分析及建模。四视图设定稿优先使用 mode="turnaround"，自动分离主体并检查不同姿势。'
    '单图 mode="guide" 标出原图坐标、主体范围和细节密集区。'
    '用 focus_xyxy 可复查局部，坐标始终按原图像素。若绿色轮廓缺块或混入背景，'
    '用 mask_edits 在 guide 核对，再将同样的修正传给 sculpt。'
    'mode="sculpt" 根据前景和语义区域生成连续曲面，height_mm 为展示高度，grid_res 调节采样，'
    'detail_mm 控制正面浅浮雕。mode="trace" 按独立多边形分层。'
    '将结果中的建模引用和 expect 交给 model3d_build。单图厚度和背面均为推断。'
)

FIELDS = {
    'path': {'type': 'string', 'description': 'Current image attachment reference or workspace image path.'},
    'height_mm': {'type': 'number', 'minimum': 1, 'maximum': 3000, 'description': 'Display height of the selected subject in mm.'},
    'focus_xyxy': {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'integer'},
                   'description': 'Guide only: crop [left,top,right,bottom] in oriented source pixels.'},
    'mask_edits': {'type': 'array', 'maxItems': 16,
                   'description': 'Optional ordered foreground corrections for guide/sculpt in ORIGINAL pixel coordinates. Only affects model selection, not the original image.',
                   'items': {'type': 'object', 'additionalProperties': False, 'required': ['op','outline'],
                             'properties': {'op': {'type':'string','enum':['include','exclude']},
                                            'outline': {'type':'array','minItems':3,'maxItems':120,
                                                        'items': {'type':'array','minItems':2,'maxItems':2,
                                                                  'items': {'type':'number'}}}}}},
    'grid_res': {'type': 'integer','minimum':80,'maximum':320,
                 'description': 'Sculpt grid long edge, default 256, capped by total mesh budget.'},
    'detail_mm': {'type': 'number','minimum':0,'maximum':1,
                  'description': 'Sculpt front relief amplitude in mm from local contrast. Zero disables.'},
    'view_boxes_px': VIEW_BOX_SCHEMA,
    'left_faces': {'type':'string','enum':['left','right'],'description':'Direction of the character in the left-labelled view.'},
    'preserve_front_props': {'type':'boolean','description':'Preserve a large prop present in the front view alone, default true.'},
    'mode': {'type': 'string', 'enum': ['sculpt', 'trace', 'guide', 'turnaround'],
             'description': 'guide = labelled source pixels, silhouette and detail windows. sculpt = continuous inferred relief. trace requires thickness_mm, depth_mm and offset_mm for every layer.'},
    'clip_to_subject': {'type': 'boolean',
                        'description': 'Clip layer outlines against the CV-extracted pixel-exact foreground subject mask to eliminate background bleed and preserve crisp tips (default true).'},
    'snap_edges': {'type': 'boolean',
                   'description': 'Gently snap internal polygon vertices onto nearby strong ink/silhouette edges (default true).'},
    'texture': {'type': 'boolean',
                'description': 'Embed front-projected reference image as PBR baseColorTexture in GLB (default true).'},
    'layers': {'type': 'array', 'maxItems': 36, 'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['name', 'outline'],
        'properties': {
            'name': {'type': 'string', 'maxLength': 60},
            'outline': {'type': 'array', 'minItems': 3, 'maxItems': 180,
                        'items': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': {'type': 'number'}},
                        'description': 'Simple, ordered boundary in original image x,y pixels.'},
            'thickness_mm': {'type': 'number', 'minimum': .15, 'maximum': 200},
            'depth_mm': {'type': 'number', 'minimum': 0, 'maximum': 100},
            'offset_mm': {'type': 'number', 'minimum': -400, 'maximum': 400},
            'profile': {'type': 'string', 'enum': ['dome', 'bevel', 'slab'],
                        'description': 'dome (smooth rounded clay, default), bevel (flat top + chamfered rim), slab (crisp pedestal/plaque).'},
            'back_depth_mm': {'type': 'number', 'minimum': 0, 'maximum': 100,
                              'description': 'Optional rear bulge depth in mm.'},
            'bend_y_mm': {'type': 'number', 'minimum': -80, 'maximum': 80,
                          'description': '3D wrap curvature in mm (positive curves left/right edges backward +Y around a 3D head/body/wings so top & side views look round instead of flat slices!).'},
            'tilt_y_mm': {'type': 'number', 'minimum': -80, 'maximum': 80,
                          'description': '3D vertical lean in mm (positive leans top backward +Y, negative leans top forward -Y, e.g. tail curving forward around stone).'},
            'detail': {'type': 'integer', 'minimum': 1, 'maximum': 4,
                       'description': 'Subdivision level 1..4 (default 3 for hero layers, 2 for dense polygons).'},
        }
    }},
}


def _num(value, low, high, label):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{label} 须在 {low} 至 {high} 范围内。')
    return float(value)


def _extract_subject_mask(rgb_work, roi_rect=None):
    """Extract a pixel-accurate foreground subject mask using GrabCut."""
    import cv2
    import numpy as np

    h, w = rgb_work.shape[:2]
    # Run GrabCut on a <=640px working copy for speed (<0.4s) then upsample cleanly.
    scale = min(1.0, 640.0 / max(h, w))
    sw, sh = max(32, int(round(w * scale))), max(32, int(round(h * scale)))
    small = cv2.resize(rgb_work, (sw, sh), interpolation=cv2.INTER_AREA) if scale < 1.0 else rgb_work
    sh, sw = small.shape[:2]
    mask = np.zeros((sh, sw), np.uint8)
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    if roi_rect is not None:
        rx, ry, rw, rh = [int(round(v * scale)) for v in roi_rect]
        rx = max(2, min(sw - 10, rx))
        ry = max(2, min(sh - 10, ry))
        rw = max(8, min(sw - rx - 2, rw))
        rh = max(8, min(sh - ry - 2, rh))
        rect = (rx, ry, rw, rh)
    else:
        rect = (max(2, int(sw * 0.06)), max(2, int(sh * 0.02)),
                max(8, int(sw * 0.88)), max(8, int(sh * 0.96)))
    try:
        cv2.setRNGSeed(36)
        cv2.grabCut(small, mask, rect, bgd, fgd, 4, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return None
    fg = np.where((mask == 1) | (mask == 3), 255, 0).astype(np.uint8)
    if fg.mean() < 8.0:
        return None
    num, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    if num <= 1:
        return None
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    fg = (labels == best).astype(np.uint8) * 255
    # Fill tiny internal holes (e.g. bright highlights inside subject) while keeping outer silhouette crisp.
    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(fg)
    cv2.drawContours(filled, contours, -1, 255, -1)
    if scale < 1.0:
        filled = cv2.resize(filled, (w, h), interpolation=cv2.INTER_LINEAR)
        filled = (filled >= 128).astype(np.uint8) * 255
        # Refine only uncertain border pixels at the guide resolution.
        if w*h <= 2_000_000 and roi_rect is None:
            rad = max(2, int(round(3/scale)))
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*rad+1, 2*rad+1))
            band = np.where(filled, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype("uint8")
            band[cv2.erode(filled, kernel)>0] = cv2.GC_FGD
            band[cv2.dilate(filled, kernel)==0] = cv2.GC_BGD
            if (band==cv2.GC_FGD).any() and (band==cv2.GC_BGD).any():
                cv2.grabCut(np.ascontiguousarray(rgb_work), band, None, bgd, fgd, 1, cv2.GC_INIT_WITH_MASK)
                curves, _ = cv2.findContours(band%2, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if curves:
                    filled.fill(0)
                    cv2.drawContours(filled, [max(curves,key=cv2.contourArea)], -1, 255, -1)
    return filled


_mask_lock = Lock()
_recent_masks = OrderedDict()


def _base_mask(raw, rgb, np):
    """Keep at most four bit masks for guide/detail/sculpt, never a photo or edited selection."""
    now = monotonic()
    key = (sha256(raw).digest(), rgb.shape[:2])
    with _mask_lock:
        expired = [k for k,(until,_) in _recent_masks.items() if until <= now]
        for k in expired:
            del _recent_masks[k]
        item = _recent_masks.get(key)
        if item is not None:
            _recent_masks.move_to_end(key)
    if item is not None:
        h,w = rgb.shape[:2]
        return np.unpackbits(np.frombuffer(item[1],dtype=np.uint8),count=h*w).reshape(h,w)*255
    mask = _extract_subject_mask(rgb)
    if mask is not None:
        packed = np.packbits(mask != 0).tobytes()
        with _mask_lock:
            _recent_masks[key] = (now+180., packed)
            while len(_recent_masks) > 4:
                _recent_masks.popitem(last=False)
    return mask


def reference_pixels(raw, mask_fn=_extract_subject_mask, edits=None):
    """Keep the full guide, native sculpt and Blender on the same oriented foreground."""
    import numpy as np
    from PIL import Image, ImageOps
    with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as source:
        if source.width * source.height > 48_000_000 or getattr(source, "is_animated", False):
            raise ValueError("请选择不超过 4800 万像素的静态图片。")
        with ImageOps.exif_transpose(source) as image:
            size = image.size
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            rgba = np.asarray(image.convert("RGBA"))
    if (rgba[:, :, 3] < 128).any():
        mask, method = (rgba[:, :, 3] >= 128).astype("uint8") * 255, "alpha"
    else:
        rgb = np.ascontiguousarray(rgba[:, :, :3])
        mask = _base_mask(raw,rgb,np) if mask_fn is _extract_subject_mask else mask_fn(rgb)
        method = "foreground_estimate"
    if edits is not None:
        if not isinstance(edits, list) or len(edits) > 16:
            raise ValueError("mask_edits 最多支持 16 条修正。")
        if edits:
            import cv2 as cv
            if mask is None:
                mask = np.zeros(rgba.shape[:2], np.uint8)
                method = "manual"
            h,w = mask.shape
            for i, edit in enumerate(edits,1):
                if not isinstance(edit,dict) or set(edit) != {"op","outline"} or edit["op"] not in ("include","exclude"):
                    raise ValueError(f"第 {i} 条修正需使用 include 或 exclude，并提供 outline。")
                points = edit["outline"]
                if not isinstance(points,list) or not 3 <= len(points) <= 120:
                    raise ValueError(f"第 {i} 条修正需要 3 至 120 个原图坐标。")
                for p in points:
                    if not (isinstance(p,list) and len(p)==2 and
                            all(type(v) in (int,float) and 0 <= v < limit for v,limit in zip(p,size))):
                        raise ValueError(f"第 {i} 条修正超出原图或坐标无效。")
                poly = np.rint((np.asarray(points)+.5)*(np.asarray([w,h])/size)-.5).astype("int32")
                if cv.contourArea(poly) < 1:
                    raise ValueError(f"第 {i} 条修正没有有效面积。")
                cv.fillPoly(mask,[poly],255 if edit["op"]=="include" else 0)
            if not mask.any():
                raise ValueError("修正后没有保留任何前景。")
            if method != "manual":
                method += "_corrected"
    return size, rgba, mask, method


def blender_mask_prelude(raw, filename, edits=None):
    """Bind a compact, immutable silhouette to the exact reference used by the script."""
    import base64
    import zlib
    import numpy as np
    size, _, mask, method = reference_pixels(raw, edits=edits)
    if mask is None or not mask.any():
        raise ValueError("无法识别主体，建议先用透明底图片，或指定独立的部件轮廓。")
    packed = zlib.compress(np.packbits(mask != 0).tobytes(), 4)
    payload = base64.b64encode(packed).decode("ascii")
    return (f"kit.bind_reference_mask({str(filename)!r}, {sha256(raw).hexdigest()!r}, "
            f"{size!r}, {mask.shape!r}, {payload!r}, {method!r})\n")


def render_guide_grid(raw: bytes):
    """Preserve the original JPEG, width, height API for desktop extensions."""
    result = _guide_report(raw)
    return result["guide_image_bytes"], *result["source_size"]


def _guide_report(raw: bytes, focus=None, edits=None):
    """Label the guide in oriented source coordinates, including a magnified crop."""
    import cv2 as cv
    import numpy as np
    from PIL import Image, ImageOps

    if focus is None:
        (width, height), pixels, original_mask, method = reference_pixels(raw, edits=edits)
        box = [0, 0, width, height]
        tile = Image.fromarray(pixels)
        tile.thumbnail((1280,1280), Image.Resampling.LANCZOS)
        rgba = np.asarray(tile)
    else:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as source:
            if source.width*source.height > 48_000_000 or getattr(source,"is_animated",False):
                raise ValueError("请选择不超过 4800 万像素的静态图片。")
            image = ImageOps.exif_transpose(source)
            width, height = image.size
            if focus is not None and (not isinstance(focus, list) or len(focus)!=4 or
                    not all(type(v) is int for v in focus) or not 0 <= focus[0] < focus[2] <= width
                    or not 0 <= focus[1] < focus[3] <= height):
                raise ValueError("focus_xyxy 应为原图范围内的 [左,上,右,下] 像素坐标。")
            box = focus or [0,0,width,height]
            if min(box[2]-box[0], box[3]-box[1]) < 16:
                raise ValueError("分析区域短边至少为 16 像素。")
            tile = image.crop(box)
            factor = min(3., 1024/max(tile.size))
            tile = tile.resize(tuple(max(1,round(n*factor)) for n in tile.size), Image.Resampling.LANCZOS)
            rgba = np.asarray(tile.convert("RGBA"))
            image.close()
        (_, _), _, original_mask, method = reference_pixels(raw, edits=edits)
    rgb = np.ascontiguousarray(rgba[:,:,:3])
    h,w = rgb.shape[:2]
    x0,y0,x1,y1 = box
    sx,sy = w/(x1-x0),h/(y1-y0)
    step = next((v for v in (20,25,50,100,150,200,250,500,1000,2000) if v*min(sx,sy) >= 56), 2500)
    data = dict(mode="guide", source_size=[width,height], focus_xyxy=box, grid_step_px=step,
                source_sha256=sha256(raw).hexdigest(), guide_size=[w,h])
    has_alpha = bool((rgba[:,:,3] < 128).any())
    mask = None
    if original_mask is not None:
        rh,rw = original_mask.shape
        xi = np.minimum(rw-1, ((x0+(np.arange(w)+.5)/sx)*rw/width).astype(int))
        yi = np.minimum(rh-1, ((y0+(np.arange(h)+.5)/sy)*rh/height).astype(int))
        mask = original_mask[np.ix_(yi,xi)]
    data["mask_edits_applied"] = len(edits or [])
    if mask is not None and mask.any():
        x,y,bw,bh = cv.boundingRect(mask)
        data["subject_bbox_px"] = [x0+round(x/sx),y0+round(y/sy),x0+round((x+bw)/sx),y0+round((y+bh)/sy)]
        data["mask_method"] = method
        if focus is None:
            l,t,dw,dh = cv.boundingRect(original_mask)
            rh,rw = original_mask.shape
            data["subject_bbox_px"] = [round(l*width/rw),round(t*height/rh),
                                       round((l+dw)*width/rw),round((t+dh)*height/rh)]
            data["touches_frame"] = [edge for edge,samples in (
                ("left",original_mask[:,0]), ("right",original_mask[:,-1]),
                ("top",original_mask[0]), ("bottom",original_mask[-1])) if samples.any()]
        data["foreground_fraction"] = round(cv.countNonZero(mask)/(w*h),5)
        curves, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        main = max(curves,key=cv.contourArea)
        shape = cv.approxPolyDP(main, .003*cv.arcLength(main, True),True).reshape(-1,2)
        data["contour_px"] = [[x0+round(u/sx),y0+round(v/sy)] for u,v in shape[::max(1,math.ceil(len(shape)/48))]]
    else:
        data["mask_method"] = "unsegmented"
    # Local edge density highlights candidate details without inventing labels.
    gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    edges = cv.Canny(cv.GaussianBlur(gray,(0,0),1.25), 36, 88)
    if mask is not None:
        edges = cv.bitwise_and(edges, cv.erode(mask,np.ones((5,5),"uint8")))
    radius = max(8,min(w,h)//11)
    density = cv.boxFilter(edges, cv.CV_32F, (2*radius+1,)*2, borderType=cv.BORDER_CONSTANT)
    detail_boxes = []
    # Distribute the first three picks across the object's height. A textured
    # plinth should not consume the entire inspection budget of a portrait.
    bounds = cv.boundingRect(mask) if mask is not None and mask.any() else (0,0,w,h)
    for i in range(6):
        top = bounds[1]+bounds[3]*i//3 if i<3 else 0
        bottom = bounds[1]+bounds[3]*(i+1)//3 if i<3 else h
        if bottom <= top:
            continue
        _,peak,_,(x,y) = cv.minMaxLoc(density[top:bottom])
        y += top
        if peak < 3:
            if i<3:
                continue
            break
        detail_boxes.append([x0+round(max(0,x-radius)/sx), y0+round(max(0,y-radius)/sy),
                             x0+round(min(w,x+radius+1)/sx), y0+round(min(h,y+radius+1)/sy)])
        cv.circle(density,(x,y),radius*2,0,-1)
    data["detail_boxes_px"] = detail_boxes
    if has_alpha:
        rgb = np.where((rgba[:,:,3]>=128)[:,:,None],rgb,240).astype("uint8")
    if mask is not None and mask.any():
        cv.drawContours(rgb,curves,-1,(0,230,174),1,cv.LINE_AA)
    overlay = rgb.copy()
    for x in range((-x0)%step,x1-x0,step):
        px = round(x*sx)
        cv.line(overlay,(px,0),(px,h-1),(45,184,255),1,cv.LINE_AA)
    for y in range((-y0)%step,y1-y0,step):
        py = round(y*sy)
        cv.line(overlay,(0,py),(w-1,py),(245,163,76),1,cv.LINE_AA)
    rgb = cv.addWeighted(rgb,.62,overlay,.38,0)
    def label(x,y,value,color):
        size = cv.getTextSize(str(value),cv.FONT_HERSHEY_SIMPLEX,.47,1)[0]
        cv.rectangle(rgb,(x,y),(x+size[0]+6,y+17),(14,20,29),-1)
        cv.putText(rgb,str(value),(x+3,y+13),cv.FONT_HERSHEY_SIMPLEX,.47,color,1,cv.LINE_AA)
    for x in range((-x0)%step,x1-x0,step):
        if x*sx<w-38:
            label(round(x*sx),0,x+x0,(102,217,255))
    for y in range((-y0)%step,y1-y0,step):
        if 18<y*sy<h-18:
            label(0,round(y*sy),y+y0,(255,208,134))
    out = BytesIO()
    Image.fromarray(rgb).save(out,"JPEG",quality=92,subsampling=0)
    data["guide_image_bytes"] = out.getvalue()
    data["next_step"] = "坐标按原图左上角计。可用 focus_xyxy 复查细节框。绿线是前景估计，密集边缘仅提示细节位置。"
    return data


def _snap_outline(pts, grad_mag, scale_x, scale_y, width_px, height_px, radius=9):
    """Gently snap polygon vertices to nearby strong ink/silhouette edges if non-self-intersecting."""
    import numpy as np
    from . import profiles

    h, w = grad_mag.shape[:2]
    snapped = []
    for x, y in pts:
        cx, cy = int(round(x * scale_x)), int(round(y * scale_y))
        x0, x1 = max(0, cx - radius), min(w - 1, cx + radius)
        y0, y1 = max(0, cy - radius), min(h - 1, cy + radius)
        patch = grad_mag[y0:y1 + 1, x0:x1 + 1]
        if patch.size == 0 or float(patch.max()) < 28.0:
            snapped.append([float(x), float(y)])
            continue
        yy, xx = np.mgrid[y0:y1 + 1, x0:x1 + 1]
        dist = np.hypot(xx - cx, yy - cy)
        score = patch / (1.0 + 0.22 * dist)
        best = int(np.argmax(score))
        by, bx = divmod(best, patch.shape[1])
        nx = min(max(0.0, (x0 + bx) / scale_x), width_px - 1.0)
        ny = min(max(0.0, (y0 + by) / scale_y), height_px - 1.0)
        snapped.append([nx, ny])

    cleaned = profiles.clean([tuple(p) for p in snapped])
    if len(cleaned) >= 3 and not profiles.self_intersects(cleaned):
        return np.array(cleaned, dtype=np.float64)
    return pts


def apply_front_texture(mesh, raw_image: bytes, uv_map: dict):
    """Project reference image onto front-facing triangles and clean layer swatches onto sides/back.

    This eliminates dark ink-outline zebra stretching on side walls and back faces while
    keeping full-resolution reference detail (eyes, folds, plaque text) on the front 3D relief.
    """
    import numpy as np
    from PIL import Image, ImageOps
    from .mesh import tri_normal, length

    x_min = float(uv_map['x_min'])
    x_max = float(uv_map['x_max'])
    z_min = float(uv_map['z_min'])
    z_max = float(uv_map['z_max'])
    crop = uv_map['crop_xyxy']
    span_x = max(x_max - x_min, 1e-6)
    span_z = max(z_max - z_min, 1e-6)

    with Image.open(BytesIO(raw_image), formats=('PNG', 'JPEG', 'WEBP')) as source:
        with ImageOps.exif_transpose(source) as image:
            iw, ih = image.size
            c0 = max(0, min(iw - 1, int(math.floor(crop[0]))))
            c1 = max(0, min(ih - 1, int(math.floor(crop[1]))))
            c2 = max(c0 + 1, min(iw, int(math.ceil(crop[2]))))
            c3 = max(c1 + 1, min(ih, int(math.ceil(crop[3]))))
            cropped = image.convert('RGB').crop((c0, c1, c2, c3))
            cropped.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            cw, ch = cropped.size

    # Build a 24px-tall solid-color palette strip along the bottom for clean side/back faces.
    palette_colors = []
    color_to_slot = {}
    default_col = (0.72, 0.74, 0.78)
    for col in (mesh.colors or [default_col]):
        key = (round(col[0], 3), round(col[1], 3), round(col[2], 3))
        if key not in color_to_slot:
            color_to_slot[key] = len(palette_colors)
            palette_colors.append(key)
    if not palette_colors:
        color_to_slot[default_col] = 0
        palette_colors.append(default_col)

    strip_h = 24
    atlas = Image.new('RGB', (cw, ch + strip_h))
    atlas.paste(cropped, (0, 0))
    arr = np.asarray(atlas).copy()
    n_slots = max(1, len(palette_colors))
    for slot, (r, g, b) in enumerate(palette_colors):
        sx0 = int(slot * cw / n_slots)
        sx1 = max(sx0 + 1, int((slot + 1) * cw / n_slots))
        arr[ch:ch + strip_h, sx0:sx1] = (int(r * 255), int(g * 255), int(b * 255))
    buf = BytesIO()
    Image.fromarray(arr).save(buf, format='PNG', optimize=True)
    mesh.texture_png = buf.getvalue()

    total_h = float(ch + strip_h)
    img_v_scale = (ch - 2.0) / total_h
    img_v_offset = 1.0 / total_h
    strip_v = (ch + strip_h * 0.5) / total_h

    # Split vertices into front-projected vs side/back-swatch so UV seams stay crisp.
    old_verts = mesh.vertices
    old_colors = mesh.colors
    new_verts = []
    new_colors = []
    new_uvs = []
    new_tris = []
    front_map = {}
    side_map = {}

    for a, b, c in mesh.triangles:
        va, vb, vc = old_verts[a], old_verts[b], old_verts[c]
        fn = tri_normal(va, vb, vc)
        fl = length(fn)
        ny = (fn[1] / fl) if fl > 1e-12 else 0.0
        # Project photo texture onto front-facing surfaces (ny < -0.52, within ~58 deg of camera)
        # so top-view and side-view silhouettes render as clean, smooth sculpted material colors
        # instead of grazing-angle stretched black ink smears!
        is_front = ny < -0.52
        tri_out = []
        for idx in (a, b, c):
            col = old_colors[idx] if old_colors else default_col
            if is_front:
                slot_v = front_map.get(idx)
                if slot_v is None:
                    slot_v = len(new_verts)
                    front_map[idx] = slot_v
                    x, y, z = old_verts[idx]
                    u = min(0.998, max(0.002, (x - x_min) / span_x))
                    v_norm = min(1.0, max(0.0, (z_max - z) / span_z))
                    v = img_v_offset + v_norm * img_v_scale
                    new_verts.append((x, y, z))
                    if old_colors:
                        new_colors.append(col)
                    new_uvs.append((u, v))
            else:
                ckey = (round(col[0], 3), round(col[1], 3), round(col[2], 3))
                skey = (idx, ckey)
                slot_v = side_map.get(skey)
                if slot_v is None:
                    slot_v = len(new_verts)
                    side_map[skey] = slot_v
                    p_slot = color_to_slot.get(ckey, 0)
                    u = (p_slot + 0.5) / n_slots
                    new_verts.append(old_verts[idx])
                    if old_colors:
                        new_colors.append(col)
                    new_uvs.append((u, strip_v))
            tri_out.append(slot_v)
        new_tris.append((tri_out[0], tri_out[1], tri_out[2]))

    mesh.vertices = new_verts
    mesh.triangles = new_tris
    if old_colors:
        mesh.colors = new_colors
    mesh.uvs = new_uvs
    return mesh


def measure(raw, args, cancel):
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    from . import analyze, compile_spec, decode, encode

    if set(args) - set(FIELDS):
        raise ValueError('未知的层叠建模参数。')
    # The original layered API supplied all five fields and no mode or
    # sculpt options. Keep those saved plans usable, with explicit modes
    # taking precedence in current sessions.
    legacy_fields = {'name','outline','thickness_mm','depth_mm','offset_mm'}
    legacy = (set(args) <= {'layers','path','height_mm'} and isinstance(args.get('layers'),list)
              and bool(args['layers']) and all(isinstance(r,dict) and set(r)==legacy_fields for r in args['layers']))
    mode = args.get('mode', 'trace' if legacy else 'sculpt')
    if mode == "turnaround":
        from .turnaround import guide
        return guide(raw,args,cancel)
    if mode not in ('sculpt', 'trace', 'guide'):
        raise ValueError('mode 仅支持 sculpt、trace、guide 或 turnaround。')
    if {"left_faces","view_boxes_px","preserve_front_props"}.intersection(args):
        raise ValueError("视图框、朝向和正面道具选项仅用于 turnaround。")

    if cancel is not None and cancel.is_set():
        raise ValueError("操作已取消。")
    if mode == "guide":
        return _guide_report(raw, args.get("focus_xyxy"), args.get("mask_edits"))
    if "focus_xyxy" in args:
        raise ValueError("focus_xyxy 只用于 guide 局部分析。")
    if mode == "trace" and ("grid_res" in args or "detail_mm" in args):
        raise ValueError("grid_res 和 detail_mm 只用于 sculpt。")
    if mode == "trace" and "mask_edits" in args:
        raise ValueError("mask_edits 用于 guide 或 sculpt。trace 请直接指定每一层的轮廓。")

    if mode == 'sculpt':
        from . import sculpt as _sculpt
        height = _num(args.get('height_mm'), 1, 3000, '展示高度')
        given = args.get('layers', [])
        if not isinstance(given, list) or len(given) > 36:
            raise ValueError('sculpt 模式请提供 0 至 36 个语义深度区域（推荐 8~14 个）。')
        if cancel is not None and cancel.is_set():
            raise ValueError('操作已取消。')
        with Image.open(BytesIO(raw), formats=('PNG', 'JPEG', 'WEBP')) as source:
            if source.width*source.height > 48_000_000 or getattr(source, 'is_animated', False):
                raise ValueError("请选择不超过 4800 万像素的静态图片。")
            with ImageOps.exif_transpose(source) as image:
                width_px, height_px = image.size
        clean_regions = []
        for idx_r, reg in enumerate(given):
            if not isinstance(reg, dict) or not {'name', 'outline'} <= set(reg):
                raise ValueError(f'第 {idx_r + 1} 个区域须包含 name 和 outline。')
            if (not isinstance(reg['name'], str) or not reg['name'].strip() or len(reg['name']) > 60
                    or not isinstance(reg['outline'],list) or not 3 <= len(reg['outline']) <= 180):
                raise ValueError(f'第 {idx_r + 1} 个区域须提供有效名称与 3 至 180 个轮廓点。')
            if reg.get('profile', 'dome') not in ('dome','bevel','slab'):
                raise ValueError(f'{reg["name"]} 的 profile 无效。')
            pts = []
            for pt in reg['outline']:
                if not isinstance(pt, list) or len(pt) != 2:
                    raise ValueError(f'{reg["name"]} 的轮廓点须为 [x,y]。')
                px = _num(pt[0], -20, width_px + 20, f'{reg["name"]}.x')
                py = _num(pt[1], -20, height_px + 20, f'{reg["name"]}.y')
                pts.append([min(max(0.0, px), width_px - 1.0), min(max(0.0, py), height_px - 1.0)])
            if len(pts) < 3:
                raise ValueError(f'{reg["name"]} 至少需要 3 个轮廓点。')
            clean_regions.append({
                'name': str(reg['name']),
                'outline': pts,
                'profile': reg.get('profile', 'dome'),
                'offset_mm': _num(reg.get('offset_mm', 0.), -400, 400, 'offset_mm'),
                'thickness_mm': _num(reg.get('thickness_mm', 14.), .15, 200, 'thickness_mm'),
                'depth_mm': _num(reg.get('depth_mm', 6.), 0, 100, 'depth_mm'),
                **{k: _num(reg[k], low, high, k) for k, low, high in (
                    ('back_depth_mm',0,100),('bend_y_mm',-80,80),('tilt_y_mm',-80,80)) if k in reg},
            })
        grid_res = args.get('grid_res', 256)
        texture = args.get('texture', True)
        if type(texture) is not bool:
            raise ValueError('texture 应为布尔值。')
        mesh, smeta = _sculpt.sculpt_from_image(raw, height, clean_regions, _extract_subject_mask,
                                                grid_res=grid_res, detail_mm=args.get('detail_mm'), texture=texture,
                                                mask_edits=args.get('mask_edits'), cancel=cancel)
        encoded = encode(mesh, 'stl')
        decoded = decode(encoded, 'stl')
        expect = dict(watertight=True, shells=1, size=[smeta['width_mm'], None, smeta['height_mm']], tolerance=.05)
        report = analyze(decoded, units='mm', expect=expect, purpose='visual')
        if not report['passed']:
            detail = '; '.join(report.get('problems', []) or ['geometry check failed'])
            raise ValueError(f'连续深度场雕塑未通过水密检查：{detail}')
        spec = dict(
            units='mm',
            sculpt=dict(
                texture_image=args.get('path'),
                height_mm=height,
                source_sha256=sha256(raw).hexdigest(),
                grid_res=grid_res,
                texture=texture,
                **({'mask_edits':args['mask_edits']} if args.get('mask_edits') else {}),
                detail_mm=smeta['detail_mm'],
                regions=clean_regions,
            ),
        )
        return dict(
            mode='sculpt',
            spec=spec,
            expect=expect,
            regions=[{'name': r['name'], 'profile': r['profile']} for r in clean_regions],
            source_size=[width_px, height_px],
            size_mm=report['bbox']['size'],
            projection_iou=smeta['outline_check']['iou'],
            mm_per_pixel=smeta['mm_per_pixel'],
            analysis=smeta,
            triangles=len(decoded.triangles),
            shells=1,
            watertight=True,
            textured=texture,
            source_sha256=sha256(raw).hexdigest(),
            stl_geometry_sha256=sha256(encoded[80:]).hexdigest(),
            interpretation='IoU 比较网格正投影和原图前景掩膜。正面浅浮雕由明暗细节估算，侧背深度为推断。请核对跳过的区域和最大偏差位置。',
        )

    height = _num(args.get('height_mm'), 1, 3000, '展示高度')
    clip_to_subject = not legacy and bool(args.get('clip_to_subject', True))
    snap_edges = not legacy and bool(args.get('snap_edges', True))
    use_texture = bool(args.get('texture', True))
    given = args.get('layers')
    if given is not None and (not isinstance(given, list) or not 1 <= len(given) <= 36):
        raise ValueError('请提供 1 至 36 个独立层。')
    if cancel is not None and cancel.is_set():
        raise ValueError('操作已取消。')
    try:
        with Image.open(BytesIO(raw), formats=('PNG', 'JPEG', 'WEBP')) as source:
            if source.width * source.height > 48_000_000 or getattr(source, 'is_animated', False):
                raise ValueError('请选择不超过 4800 万像素的静态图片。')
            with ImageOps.exif_transpose(source) as image:
                width_px, height_px = image.size
                image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                pixels = np.asarray(image.convert('RGBA'))
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('无法解码参考图。') from exc

    h, w = pixels.shape[:2]
    scale_x, scale_y = w / width_px, h / height_px
    if min(h, w) < 16:
        raise ValueError('图片尺寸过小，无法细化轮廓。')

    subject_mask = None
    if clip_to_subject and given is not None:
        if (pixels[:, :, 3] < 128).any():
            subject_mask = (pixels[:, :, 3] >= 128).astype(np.uint8) * 255
        else:
            subject_mask = _extract_subject_mask(pixels[:, :, :3])

    # Edge magnitude map for gentle ink/silhouette snapping.
    grad_mag = None
    if snap_edges and given is not None:
        gray = cv2.cvtColor(pixels[:, :, :3], cv2.COLOR_RGB2GRAY)
        blur = cv2.GaussianBlur(gray, (3, 3), 0)
        gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)
        grad_mag = cv2.magnitude(gx, gy)

    if given is None:
        alpha = (pixels[:, :, 3] >= 128).astype('uint8')
        contours, hierarchy = cv2.findContours(alpha, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if (len(contours) != 1 or hierarchy is None or not (pixels[:, :, 3] < 128).any()
                or alpha[[0, -1]].any() or alpha[:, [0, -1]].any()):
            raise ValueError('自动描边需要四周透明且只有一个实心连通剪影的 PNG。复杂原图请先用 mode="guide" 看坐标，再传各部件轮廓。')
        auto = cv2.approxPolyDP(contours[0], 1.1, True).reshape(-1, 2)
        given = [dict(name='透明图剪影', outline=(auto / [scale_x, scale_y]).tolist(),
                      thickness_mm=max(.15, min(8, height * .04)), depth_mm=min(40, height * .08), offset_mm=0)]

    allowed_layer_keys = {'name', 'outline', 'thickness_mm', 'depth_mm', 'offset_mm', 'profile', 'back_depth_mm', 'bend_y_mm', 'tilt_y_mm', 'detail'}
    ignorable_keys = {'comment', 'color', 'note', 'description'}
    outlines, rows = [], []
    for idx_layer, layer in enumerate(given):
        if cancel is not None and cancel.is_set():
            raise ValueError('操作已取消。')
        if not isinstance(layer, dict):
            raise ValueError(f'第 {idx_layer + 1} 层必须是 JSON 对象。')
        missing = {'name', 'outline', 'thickness_mm', 'depth_mm', 'offset_mm'} - set(layer)
        if missing:
            raise ValueError(f'第 {idx_layer + 1} 层缺少必填字段：{sorted(missing)}。')
        extra = set(layer) - allowed_layer_keys - ignorable_keys
        if extra:
            raise ValueError(f'图层 {layer.get("name", idx_layer + 1)} 包含未知字段：{sorted(extra)}。')
        name = layer['name']
        if not isinstance(name, str) or not name.strip() or len(name) > 60 or name in [row['name'] for row in rows]:
            raise ValueError('部件名称须非空、唯一且不超过 60 字。')
        raw_outline = layer['outline']
        if not isinstance(raw_outline, list) or not 3 <= len(raw_outline) <= 180:
            raise ValueError(f'{name} 的轮廓须含 3 至 180 个点。')
        points = []
        for pt in raw_outline:
            if not isinstance(pt, list) or len(pt) != 2:
                raise ValueError(f'{name} 的轮廓点须为 [x,y]。')
            px = _num(pt[0], -2, width_px + 2, f'{name}.x')
            py = _num(pt[1], -2, height_px + 2, f'{name}.y')
            points.append((min(max(0.0, px), width_px - 1.0), min(max(0.0, py), height_px - 1.0)))
        pts = np.array(points, dtype=np.float64)
        if subject_mask is not None:
            # Always clip layer polygon against the pixel-exact foreground subject mask so
            # background sky/foliage never leaks into any layer.
            poly_mask = np.zeros((h, w), dtype=np.uint8)
            cv2.fillPoly(poly_mask, [np.rint(pts * [scale_x, scale_y]).astype(np.int32)], 255)
            clipped = cv2.bitwise_and(poly_mask, subject_mask)
            if cv2.countNonZero(clipped) < 16:
                raise ValueError(f'图层 "{name}" 的坐标落在背景区域，请对照坐标网格修正该层轮廓位置。')
            cnts, _ = cv2.findContours(clipped, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if cnts:
                largest = max(cnts, key=cv2.contourArea)
                perim = cv2.arcLength(largest, True)
                from . import profiles
                clipped_ok = False
                for mult in (1.0, 1.6, 2.5, 4.0, 6.5, 10.0):
                    eps = max(1.2, 0.0028 * perim * mult)
                    approx = cv2.approxPolyDP(largest, eps, True).reshape(-1, 2)
                    cand = profiles.clean([(float(p[0]) / scale_x, float(p[1]) / scale_y) for p in approx])
                    if 3 <= len(cand) <= 120 and not profiles.self_intersects(cand):
                        pts = np.array(cand, dtype=np.float64)
                        clipped_ok = True
                        break
                if not clipped_ok:
                    hull = cv2.convexHull(largest).reshape(-1, 2)
                    cand = profiles.clean([(float(p[0]) / scale_x, float(p[1]) / scale_y) for p in hull])
                    if len(cand) >= 3:
                        pts = np.array(cand, dtype=np.float64)
        elif grad_mag is not None:
            pts = _snap_outline(pts, grad_mag, scale_x, scale_y, width_px, height_px)
        path_i = np.rint(pts * [scale_x, scale_y]).astype('int32')
        mask = np.zeros((h, w), dtype='uint8')
        cv2.fillPoly(mask, [path_i], 1)
        if cv2.contourArea(path_i) < 10:
            raise ValueError(f'{name} 的可见面积不足，无法建模。')
        core = (cv2.erode(mask, np.ones((3, 3), 'uint8')) > 0) & (pixels[:, :, 3] >= 128)
        used = pixels[core, :3]
        if not len(used):
            used = pixels[mask > 0, :3]
        if not len(used):
            raise ValueError(f'{name} 的轮廓内没有有效颜色。')
        color = (np.median(used, axis=0) / 255).round(4).tolist()
        profile = layer.get('profile', 'dome')
        if profile not in ('dome', 'bevel', 'slab'):
            raise ValueError(f'{name} 的 profile 须为 dome、bevel 或 slab。')
        row = dict(
            name=name,
            color=color,
            thickness=_num(layer['thickness_mm'], .15, 200, f'{name}.thickness_mm'),
            depth=_num(layer['depth_mm'], 0, 100, f'{name}.depth_mm'),
            offset=_num(layer['offset_mm'], -400, 400, f'{name}.offset_mm'),
            profile=profile,
        )
        if 'back_depth_mm' in layer:
            row['back_depth'] = _num(layer['back_depth_mm'], 0, 100, f'{name}.back_depth_mm')
        if 'bend_y_mm' in layer:
            row['bend_y'] = _num(layer['bend_y_mm'], -80, 80, f'{name}.bend_y_mm')
        if 'tilt_y_mm' in layer:
            row['tilt_y'] = _num(layer['tilt_y_mm'], -80, 80, f'{name}.tilt_y_mm')
        if 'detail' in layer:
            d = layer['detail']
            if type(d) is not int or not 1 <= d <= 4:
                raise ValueError(f'{name} 的 detail 须为 1..4 的整数。')
            row['detail'] = d
        rows.append(row)
        outlines.append(pts)

    # Older recipes describe coarse seed polygons. Preserve the calibrated
    # source-image comparison from the desktop release. Explicit trace and
    # sculpt plans retain their own clipping, mask edits and UV mapping.
    from . import photo_outline
    method = 'pixels' if subject_mask is not None else 'outline'
    if legacy:
        masks = [photo_outline.painted(p * [scale_x, scale_y], (h, w)) for p in outlines]
        seed = np.bitwise_or.reduce(masks)
        subject_mask, method = photo_outline.foreground(pixels, masks)
        if method == 'pixels' and photo_outline.polygon(subject_mask) is not None:
            refined, retained = photo_outline.partition(subject_mask, masks, rows)
            if retained:
                outlines = [np.asarray(p) / [scale_x, scale_y] for p in refined]
                rows = retained
            else:
                subject_mask, method = seed, 'outline'
        elif method != 'alpha' or not subject_mask.any():
            subject_mask, method = seed, 'outline'
        if cancel is not None and cancel.is_set():
            raise ValueError('操作已取消。')
    lo = np.vstack(outlines).min(axis=0)
    hi = np.vstack(outlines).max(axis=0)
    ratio = height / max(hi[1] - lo[1], 1e-6)
    width_mm = round(float((hi[0] - lo[0]) * ratio), 5)
    subject_cx = round(width_mm * 0.5, 4)
    children = []
    for pts, row in zip(outlines, rows):
        item = dict(row)
        default_detail = 2 if len(pts) > 40 or len(rows) > 16 else 3
        item.setdefault('detail', default_detail)
        if item.get('bend_y', 0.0) != 0.0:
            item['bend_center_x'] = subject_cx
        child = dict(
            op='relief',
            outline=np.stack(((pts[:, 0] - lo[0]) * ratio, (hi[1] - pts[:, 1]) * ratio), axis=1).round(4).tolist(),
            **item,
        )
        # Validate each layer independently so any problematic polygon is named clearly.
        try:
            single_mesh, _ = compile_spec(dict(units='mm', model=child))
            single_rep = analyze(single_mesh, units='mm', expect=dict(watertight=True), purpose='visual')
            if not single_rep['passed']:
                raise ValueError('; '.join(single_rep.get('problems', []) or ['non-watertight']))
        except Exception as exc:
            raise ValueError(f'图层 "{row["name"]}" 轮廓几何校验失败：{exc}。请简化或修正该层 outline。') from None
        children.append(child)

    spec = dict(units='mm', model=dict(op='assembly', children=children))
    if legacy:
        spec['front_surface'] = photo_outline.texture(
            pixels, subject_mask, (lo[0]*scale_x, hi[1]*scale_y), (ratio/scale_x, ratio/scale_y))
    elif use_texture and isinstance(args.get('path'), str):
        spec['texture_image'] = args['path']
        spec['source_sha256'] = sha256(raw).hexdigest()
        spec['uv_map'] = dict(
            x_min=0.0,
            x_max=width_mm,
            z_min=0.0,
            z_max=round(height, 5),
            crop_xyxy=[round(float(lo[0]), 2), round(float(lo[1]), 2),
                       round(float(hi[0]), 2), round(float(hi[1]), 2)],
        )

    mesh, _ = compile_spec(spec)
    if cancel is not None and cancel.is_set():
        raise ValueError('操作已取消。')
    encoded = encode(mesh, 'stl')
    decoded = decode(encoded, 'stl')
    expect = dict(watertight=True, size=[width_mm, None, height], tolerance=.05)
    report = analyze(decoded, units='mm', expect=expect, purpose='visual')
    if not report['passed']:
        detail = '; '.join(report.get('problems', []) or ['geometry check failed'])
        raise ValueError(f'轮廓生成的网格未通过验证（{detail}），请检查自交或退化轮廓。')
    target = np.zeros((h, w), 'uint8')
    for p in outlines:
        cv2.fillPoly(target, [np.rint(p * [scale_x, scale_y]).astype('int32')], 1)
    proj = np.zeros((h, w), 'uint8')
    xyz = np.asarray(decoded.vertices)
    uv = np.rint(np.stack(((xyz[:, 0] / ratio + lo[0]) * scale_x, (hi[1] - xyz[:, 2] / ratio) * scale_y), axis=-1)).astype('int32')
    for tri in decoded.triangles:
        cv2.fillConvexPoly(proj, uv[list(tri)], 1)
    score = photo_outline.overlap(proj, subject_mask if legacy else target)
    from .reference_metrics import compare_masks
    reference = subject_mask if subject_mask is not None else target
    comparison = compare_masks(reference, proj, mm_per_pixel=ratio/scale_y,
                               pixel_scale=(1/scale_x,1/scale_y))
    return dict(
        spec=spec,
        expect=expect,
        layers=[dict(name=r['name'], color=r['color'], profile=r['profile']) for r in rows],
        source_size=[width_px, height_px],
        mm_per_pixel=round(ratio, 8),
        projection_iou=score,
        outline_check=comparison,
        comparison_target='foreground_estimate' if method != 'outline' else 'provided_contours',
        silhouette_method=method,
        **({'seed_iou': photo_outline.overlap(seed, subject_mask)} if legacy else {}),
        source_mapping=[float(lo[0]),float(hi[1])],
        textured=use_texture,
        edges_snapped=snap_edges,
        source_sha256=sha256(raw).hexdigest(),
        stl_geometry_sha256=sha256(encoded[80:]).hexdigest(),
        triangles=len(decoded.triangles),
        interpretation=('projection_iou 记录正投影与参考掩膜的重合度，seed_iou 记录原始标注与同一掩膜的重合度。背面与厚度由输入推断。'
                        if legacy else 'projection_iou 为分层轮廓的重合度。outline_check 独立记录与 comparison_target 的差异。背面与厚度由输入推断。'),
    )
