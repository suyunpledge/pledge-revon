"""Measure image-guided contours and construct verified, colored relief assemblies."""
from hashlib import sha256
from io import BytesIO
import math
from . import photo_outline

DESCRIPTION = (
    'VisFunc 层叠精细建模。Trace an uploaded image into independently rounded front-view parts. '
    'Use the attached image as reference. Give approximate part polygons in oriented image pixels '
    'for face, hair, limbs, wings or base, with thickness_mm, depth_mm (rounding on each side) '
    'and offset_mm (positive toward the front camera). VisFunc refines the rough contours against the '
    'original pixels and preserves visible face, fabric and lettering detail on the front of GLB/glTF. '
    'For an isolated transparent PNG, omit layers to trace alpha. Height sets the display scale. '
    'Keep the returned spec reference unchanged when calling model3d_build. '
    'Occluded surfaces and thickness of a single photograph must be estimated.'
)
FIELDS = {
    'path': {'type':'string', 'description':'Current image attachment reference or workspace image path.'},
    'height_mm': {'type':'number', 'minimum':1,'maximum':3000,'description':'Display height of the selected subject.'},
    'layers': {'type':'array','maxItems':24,'items':{
        'type':'object', 'additionalProperties':False, 'required':['name','outline','thickness_mm','depth_mm','offset_mm'],
        'properties':{
            'name': {'type':'string','maxLength':60},
            'outline': {'type':'array','minItems':3,'maxItems':180,'items':{'type':'array','minItems':2,'maxItems':2,
                         'items':{'type':'number'}},'description':'Simple, ordered boundary in original image x,y pixels.'},
            'thickness_mm': {'type':'number','minimum':.15,'maximum':200},
            'depth_mm': {'type':'number','minimum':0,'maximum':100},
            'offset_mm': {'type':'number','minimum':-400,'maximum':400},
        }
    }},
}


def _num(value, low, high, label):
    if type(value) not in (int,float) or not low <= value <= high:
        raise ValueError(f'{label} 须在 {low} 至 {high} 范围内。')
    return float(value)


def measure(raw, args, cancel):
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    from . import analyze, compile_spec, decode, encode

    if set(args) - set(FIELDS):
        raise ValueError('未知的层叠建模参数。')
    height = _num(args.get('height_mm'),1,3000,'展示高度')
    given = args.get('layers')
    if given is not None and (not isinstance(given,list) or not 1 <= len(given) <= 24):
        raise ValueError('请提供 1 至 24 个独立层。')
    if cancel.is_set():
        raise ValueError('操作已取消。')
    try:
        with Image.open(BytesIO(raw), formats=('PNG','JPEG','WEBP')) as source:
            if source.width*source.height > 48_000_000 or getattr(source,'is_animated',False):
                raise ValueError('请选择不超过 4800 万像素的静态图片。')
            with ImageOps.exif_transpose(source) as image:
                width_px, height_px = image.size
                image.thumbnail((1152,1152), Image.Resampling.LANCZOS)
                pixels = np.asarray(image.convert('RGBA'))
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('无法解码参考图。') from exc

    h,w = pixels.shape[:2]
    scale_x, scale_y = w/width_px,h/height_px
    if min(h,w) < 16:
        raise ValueError('图片尺寸过小，无法细化轮廓。')
    if given is None:
        alpha = (pixels[:,:,3]>=128).astype('uint8')
        contours, hierarchy = cv2.findContours(alpha,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
        if (len(contours)!=1 or hierarchy is None or not (pixels[:,:,3]<128).any()
                or alpha[[0,-1]].any() or alpha[:,[0,-1]].any()):
            raise ValueError('自动描边需要四周透明且只有一个实心连通剪影的 PNG。复杂原图请传各部件的轮廓。')
        auto = cv2.approxPolyDP(contours[0],1.1,True).reshape(-1,2)
        given = [dict(name='透明图剪影', outline=(auto/[scale_x,scale_y]).tolist(),
                      thickness_mm=max(.15,min(8,height*.04)), depth_mm=min(40,height*.08), offset_mm=0)]

    outlines, rows, masks = [], [], []
    for layer in given:
        if cancel.is_set():
            raise ValueError('操作已取消。')
        if not isinstance(layer,dict) or set(layer)!={'name','outline','thickness_mm','depth_mm','offset_mm'}:
            raise ValueError('每层须填写名称、轮廓、厚度、鼓起量和前后位置。')
        name = layer['name']
        if not isinstance(name,str) or not name.strip() or len(name)>60 or name in [row['name'] for row in rows]:
            raise ValueError('部件名称须非空、唯一且不超过 60 字。')
        raw_outline = layer['outline']
        if not isinstance(raw_outline,list) or not 3<=len(raw_outline)<=180:
            raise ValueError(f'{name} 的轮廓须含 3 至 180 个点。')
        points = []
        for pt in raw_outline:
            if not isinstance(pt,list) or len(pt)!=2:
                raise ValueError(f'{name} 的轮廓点须为 [x,y]。')
            # Image-edge coordinates can be expressed at the outer pixel boundary.
            x = _num(pt[0],-1,width_px,'x')
            y = _num(pt[1],-1,height_px,'y')
            points.append((max(0,min(width_px-1,x)),max(0,min(height_px-1,y))))
        pts = np.array(points)
        pts *= [scale_x,scale_y]
        mask = photo_outline.painted(pts, (h,w))
        path = np.rint(pts).astype('int32')
        if cv2.contourArea(path) < 10:
            raise ValueError(f'{name} 的可见面积不足，无法建模。')
        core = (cv2.erode(mask,np.ones((3,3),'uint8'))>0)&(pixels[:,:,3]>=128)
        used = pixels[core,:3]
        if not len(used):
            raise ValueError(f'{name} 的轮廓内没有有效颜色。')
        color = (np.median(used,axis=0)/255).round(4).tolist()
        rows.append(dict(name=name, color=color,
                         thickness=_num(layer['thickness_mm'],.15,200,'厚度'),
                         depth=_num(layer['depth_mm'],0,100,'鼓起量'),offset=_num(layer['offset_mm'],-400,400,'深度偏移')))
        outlines.append(pts)
        masks.append(mask)

    initial = np.bitwise_or.reduce(masks)
    target, method = photo_outline.foreground(pixels, masks)
    silhouette = photo_outline.polygon(target)
    if silhouette is not None and method == 'pixels':
        refined, retained = photo_outline.partition(target, masks, rows)
        if retained:
            rows = retained
            outlines = refined
        else:
            target, method = initial, 'outline'
    elif silhouette is None:
        target, method = initial, 'outline'
    if cancel.is_set():
        raise ValueError('操作已取消。')
    joined = np.vstack(outlines)
    lo,hi = joined.min(axis=0),joined.max(axis=0)
    ratio_z = height/(hi[1]-lo[1])
    ratio_x = ratio_z * scale_y/scale_x
    children = []
    for pts,row in zip(outlines,rows):
        # Keep subdivision work predictable on drawings with many traced points.
        children.append(dict(op='relief', outline=np.stack(((pts[:,0]-lo[0])*ratio_x,(hi[1]-pts[:,1])*ratio_z),axis=1).tolist(),
                             detail=2 if len(pts)>36 or len(rows)>10 else 3, **row))
    spec = dict(units='mm', model=dict(op='assembly',children=children))
    spec['front_surface'] = photo_outline.texture(pixels, target, (lo[0],hi[1]), (ratio_x,ratio_z))
    mesh,_ = compile_spec(spec)
    if cancel.is_set():
        raise ValueError('操作已取消。')
    encoded = encode(mesh,'stl')
    decoded = decode(encoded,'stl')
    expect = dict(watertight=True, shells=len(rows), size=[float(round((hi[0]-lo[0])*ratio_x,5)),None,height],tolerance=.02)
    report = analyze(decoded,units='mm',expect=expect,purpose='visual')
    if not report['passed']:
        raise ValueError('轮廓生成的网格未通过封闭性或尺寸验证，请检查自交、重复轮廓或重合部件。')
    proj = np.zeros((h,w),'uint8')
    xyz = np.asarray(decoded.vertices)
    uv = np.rint(np.stack((xyz[:,0]/ratio_x+lo[0], hi[1]-xyz[:,2]/ratio_z),axis=-1)).astype('int32')
    for tri in decoded.triangles:
        cv2.fillConvexPoly(proj,uv[list(tri)],1)
    return dict(spec=spec, expect=expect, layers=[dict(name=r['name'], color=r['color']) for r in rows],
                source_size=[width_px,height_px], mm_per_pixel=float(round(ratio_z*scale_y,8)),
                projection_iou=photo_outline.overlap(proj,target), silhouette_method=method,
                seed_iou=photo_outline.overlap(initial,target),
                source_mapping=[float(lo[0]/scale_x),float(hi[1]/scale_y)],
                source_sha256=sha256(raw).hexdigest(), stl_geometry_sha256=sha256(encoded[80:]).hexdigest(),
                triangles=len(decoded.triangles),
                interpretation='正面 IoU 相对本次分割参考掩膜。五官、衣褶等来自原图投影材质。侧面、背面与厚度为单图推断。')
