"""Guide and file verification for orthographic turnaround sheets.

The inspector registers to the sheet's independent subject centres and feet.
It never changes the model, moves a view to maximise its score or fits X/Y
independently. Source regions and measurements use original image pixels.
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import math
import re

from .view_sheet import VIEWS, _auto_detect_4_views, _border_fg_mask, validate_boxes

VIEW_BOX_SCHEMA = {
    "type":"object","required":list(VIEWS),"additionalProperties":False,
    "description":"Original [left,top,right,bottom] (right/bottom exclusive) per view. Omit for a single horizontal row.",
    "properties":{name:{"type":"array","minItems":4,"maxItems":4,"items":{"type":"integer"}} for name in VIEWS}
}
SHEET_SCHEMA = {
    "type":"object","additionalProperties":False,"required":["view_boxes_px","source_sha256","height_mm"],
    "description":"Exact turnaround from model3d_trace_layers. Set reference_image and output path, omit script.",
    "properties":{"view_boxes_px":VIEW_BOX_SCHEMA, "source_sha256":{"type":"string"},
                  "height_mm":{"type":"number","minimum":1,"maximum":3000},
                  "left_faces":{"type":"string","enum":["left","right"]},
                  "preserve_front_props":{"type":"boolean"}}
}
LABELS = dict(front="正面",left="左侧",back="背面",right="右侧")


def _validate_options(options, raw=None):
    if (not isinstance(options,dict) or set(options)-set(SHEET_SCHEMA['properties'])
            or not set(SHEET_SCHEMA['required']) <= set(options)):
        raise ValueError("turnaround 需要本轮分析的 view_boxes_px、source_sha256 和 height_mm。")
    digest=options["source_sha256"]
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("缺少有效的原图摘要。")
    if raw is not None and sha256(raw).hexdigest()!=digest:
        raise ValueError("四视图参考图已变化，请从当前附件重新分析。")
    height=options["height_mm"]
    if type(height) not in (int,float) or not 1 <= height <= 3000:
        raise ValueError("展示高度必须在 1 到 3000 毫米之间。")
    facing=options.get("left_faces","left")
    keep=options.get("preserve_front_props",True)
    if facing not in ("left","right") or type(keep) is not bool:
        raise ValueError("请检查左侧视图朝向和正面道具选项。")
    return dict(view_boxes_px=validate_boxes(options["view_boxes_px"]),source_sha256=digest,
                height_mm=height,left_faces=facing,preserve_front_props=keep)


def prepare_turnaround(args):
    """Expand only validated data into a fixed Blender program before authorisation."""
    if "turnaround" not in args:
        return args
    if "script" in args or "mask_edits" in args:
        raise ValueError("四视图建模需单独使用 turnaround，不能同时提交脚本或单图选区。")
    if not isinstance(args.get("reference_image"),str) or not args["reference_image"].strip():
        raise ValueError("请指定分析过的 reference_image 和输出 path。")
    opts = _validate_options(args["turnaround"])
    height=opts["height_mm"]
    if not isinstance(args.get("expect",{}),dict):
        raise ValueError("expect 应为对象。")
    expect={"size":[None,None,height],"watertight":True,"tolerance":.02,**args.get("expect",{})}
    code=(
        "import hashlib as _hash\n"
        "with open(REFERENCE_IMAGE,'rb') as _reference:\n"
        "    _sha = _hash.sha256()\n"
        "    for _chunk in iter(lambda: _reference.read(1024*1024), b''):\n"
        "        _sha.update(_chunk)\n"
        f"if _sha.hexdigest() != {opts['source_sha256']!r}:\n"
        "    raise ValueError('Reference changed after four-view registration. Analyse it again.')\n"
        "kit.clear_scene()\n"
        "kit.make_turnaround_4view_figurine('Turnaround', REFERENCE_IMAGE, "
        f"view_boxes_px={opts['view_boxes_px']!r}, target_height_m={height/1000.!r}, "
        f"left_faces={opts['left_faces']!r}, asymmetric_front_prop={opts['preserve_front_props']!r})\n"
        "kit.export_model(OUT_GLB, stl_path=OUT_STL or None, blend_path=OUT_BLEND or None)\n"
        "kit.render_four_views(OUT_PREVIEW, views_mode='turnaround')\n"
    )
    out={k:v for k,v in args.items() if k!="turnaround"}
    return {**out,"script":code,"expect":expect}


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise ValueError("已取消四视图分析。")


def _sources(raw,boxes,cancel):
    import numpy as np
    import cv2 as cv
    from PIL import Image

    _check(cancel)
    with Image.open(BytesIO(raw),formats=("PNG","JPEG","WEBP")) as src:
        if src.width*src.height>48_000_000 or getattr(src,'is_animated',False):
            raise ValueError("请选择不超过 4800 万像素的静态设定图。")
        if src.getexif().get(274,1)!=1:
            raise ValueError("请先将包含方向标记的设定图另存为正向 PNG，以免视图坐标错位。")
        size=src.size
        src.thumbnail((2048,2048),Image.Resampling.LANCZOS)
        pixels=np.asarray(src.convert("RGBA"))
    h,w=pixels.shape[:2]
    sx,sy=size[0]/w,size[1]/h
    rgb=pixels[:,:,:3].astype(np.float32)/255.
    alpha=pixels[:,:,3].astype(np.float32)/255. if (pixels[:,:,3]<128).any() else None
    if boxes is None:
        detected=_auto_detect_4_views(rgb,alpha)
        boxes={key:[round(p*scale) for p,scale in zip(box,(sx,sy,sx,sy))] for key,box in detected.items()}
    boxes=validate_boxes(boxes,size)
    rows={}
    for name,(l,t,r,b) in boxes.items():
        _check(cancel)
        x,y,right,bottom=round(l/sx),round(t/sy),round(r/sx),round(b/sy)
        if min(right-x,bottom-y)<12:
            raise ValueError("单个视图分辨率过低，请裁去无关空白。")
        fg=_border_fg_mask(rgb[y:bottom,x:right],alpha[y:bottom,x:right] if alpha is not None else None)
        u,v,bw,bh=cv.boundingRect(fg.astype("uint8"))
        if min(bw,bh)<10 or fg.sum()<.03*fg.size or fg.mean()>.95:
            raise ValueError(LABELS[name]+"无法分出清晰主体，请检查前景和背景。")
        if (fg[0].any() or fg[-1].any() or fg[:,0].any() or fg[:,-1].any()):
            raise ValueError(LABELS[name]+"可能裁掉了边缘，请给主体四周留白。")
        # A robust head/upper torso centre is less sensitive to raised props.
        iy,ix=np.where(fg)
        sel=ix[(iy>=v+.19*bh)&(iy<=v+.43*bh)]
        mid=float(np.median(sel))+.5 if len(sel) else u+.5*bw
        rows[name]=dict(mask=fg[v:v+bh,u:u+bw],x=x+u,y=y+v,center=mid-u,
                        width=bw,height=bh,box=(x,y,right,bottom))
    return size,pixels,boxes,rows,(sx,sy)


def _pair(a,b):
    import cv2 as cv
    import numpy as np
    # One shared pixel scale and baseline. Only horizontal registration is
    # allowed when comparing *two reference views*.
    shrink=min(1.,360./max(a["height"],b["height"],a["width"],b["width"]))
    def crop(row):
        return cv.resize(row['mask'].astype('uint8'),
                         (round(row['width']*shrink),round(row['height']*shrink)),interpolation=cv.INTER_NEAREST)>0
    m,n=crop(a),crop(b)[:,::-1]
    pad=round(.2*max(m.shape[1],n.shape[1]))+3
    w=max(m.shape[1],n.shape[1])+2*pad
    h=max(m.shape[0],n.shape[0])
    fixed=np.zeros((h,w),bool)
    x1=(w-m.shape[1])//2
    x2=(w-n.shape[1])//2
    fixed[-m.shape[0]:,x1:x1+m.shape[1]]=m
    shifts=sorted(range(-pad,pad+1),key=abs)
    best=max(shifts,key=lambda i:np.count_nonzero(n & fixed[-n.shape[0]:,x2+i:x2+i+n.shape[1]]))
    moving=np.zeros_like(fixed)
    moving[-n.shape[0]:,x2+best:x2+best+n.shape[1]]=n
    common=int(np.count_nonzero(moving&fixed))
    union=int(np.count_nonzero(moving|fixed))
    return dict(iou=round(common/max(1,union),5),
                missing_in_opposite=round(1.-common/max(1,int(fixed.sum())),5),
                extra_in_opposite=round(1.-common/max(1,int(moving.sum())),5),
                height_drift=round(abs(a["height"]-b["height"])/max(a["height"],b["height"]),5))


def guide(raw,args,cancel=None):
    import cv2 as cv
    import numpy as np
    from PIL import Image

    if set(args)-{"mode","path","view_boxes_px","height_mm","left_faces","preserve_front_props"}:
        raise ValueError("四视图分析仅接收原图、视图框、高度、朝向与正面道具选项。")
    size,pixels,boxes,rows,(sx,sy)=_sources(raw,args.get("view_boxes_px"),cancel)
    opts=_validate_options(dict(source_sha256=sha256(raw).hexdigest(),height_mm=args.get("height_mm",150.),
                  view_boxes_px=boxes,left_faces=args.get("left_faces","left"),
                  preserve_front_props=args.get("preserve_front_props",True)))
    image=np.ascontiguousarray(pixels[:,:,:3])
    subjects={}
    for name,row in rows.items():
        x0,y0,x1,y1=row["box"]
        x,y=row["x"],row["y"]
        subjects[name]=[round(x*sx),round(y*sy),round((x+row["width"])*sx),round((y+row["height"])*sy)]
        cv.rectangle(image,(x0,y0),(x1-1,y1-1),(68,236,219),2)
        label=name.upper()
        extent,_=cv.getTextSize(label,cv.FONT_HERSHEY_SIMPLEX,.6,1)
        cv.rectangle(image,(x0,y0),(x0+extent[0]+10,y0+23),(11,33,56),-1)
        cv.putText(image,label,(x0+4,y0+17),cv.FONT_HERSHEY_SIMPLEX,.6,(159,255,244),1,cv.LINE_AA)
    pairs={"front_back":_pair(rows["front"],rows["back"]),"left_right":_pair(rows["left"],rows["right"])}
    warnings=[]
    for label,pair in pairs.items():
        if pair["iou"]<.88 or pair["height_drift"]>.06:
            warnings.append(("正背面" if label=="front_back" else "左右两侧")+
                "的镜像剪影有较大差异。请核对手臂、道具及姿势，按用户明确要求确定主视角。")
    _check(cancel)
    img=Image.fromarray(image)
    img.thumbnail((1420,1420),Image.Resampling.LANCZOS)
    out=BytesIO()
    img.save(out,"JPEG",quality=92)
    return dict(mode="turnaround",source_size=list(size),source_sha256=opts["source_sha256"],
                origin="manual" if args.get("view_boxes_px") is not None else "assumed_front_left_back_right",
                subjects_px=subjects,comparisons=pairs,warnings=warnings,turnaround=opts,
                height_assumed="height_mm" not in args,guide_image_bytes=out.getvalue(),
                next_step="先看引导图确认四个视角与姿势，默认显示高度 150 mm。将相同的图片引用和 turnaround 分别作为 "
                          "model3d_blender 的 reference_image 和 turnaround，另给输出 path，无需脚本。"
                          "成品用 model3d_inspect 的 reference={path,turnaround} 独立对照四面。")


def compare_export(mesh,raw,reference,cancel=None):
    """Four independent projections of the file with a shared scale and no per-view stretching."""
    import numpy as np
    from .render import _basis, visible_samples
    from .reference_metrics import compare_masks

    if set(reference)-{"path","turnaround","min_iou","max_p95_px"}:
        raise ValueError("四视图复核只接收 path、turnaround、min_iou 和 max_p95_px。")
    if not mesh.triangles:
        raise ValueError("没有可投影的三角面。")
    opts=_validate_options(reference["turnaround"],raw)
    size,_,boxes,rows,(sx,sy)=_sources(raw,opts["view_boxes_px"],cancel)
    scale=opts["height_mm"]/(max(v["height"] for v in rows.values())*sy)
    xyz=np.array(mesh.vertices,np.float64)
    faces=np.array(mesh.triangles,np.int32)
    issues=[]
    scores={}
    for name,row in rows.items():
        _check(cancel)
        axis=name
        if opts["left_faces"]=="left":
            axis={"left":"right","right":"left"}.get(name,name)
        position=xyz@np.asarray(_basis(axis),np.float64).T
        xy=position[:,:2]/[scale*sx,-scale*sy]+[row["center"],row["height"]]
        extent=np.array([row["width"],row["height"]],np.float64)
        lower=np.minimum(np.floor(xy.min(axis=0)),0.)-2
        upper=np.maximum(np.ceil(xy.max(axis=0)),extent)+2
        span=upper-lower
        if not np.isfinite(span).all() or max(span)>4096 or span.prod()>5_000_000:
            raise ValueError("投影尺寸与参考图严重不符，请核对模型单位、原点和展示高度。")
        w,h=map(int,span)
        target=np.zeros((h,w),dtype="uint8")
        l,t=map(int,-lower)
        target[t:t+row["height"],l:l+row["width"]]=row["mask"]
        xx,yy=(xy-lower).astype(np.float32).T
        depth=np.full((h,w),-np.inf,np.float32)
        for _ in visible_samples(xx,yy,position[:,2].astype(np.float32),faces,depth,np,
                                 cull=False,cancel=cancel):
            pass
        match=compare_masks(target,np.isfinite(depth),source_origin=((row['x']-l)*sx,(row['y']-t)*sy),
                            pixel_scale=(sx,sy))
        match["anchor_px"]=[round((row["x"]+row["center"])*sx,3),round((row["y"]+row["height"])*sy,3)]
        scores[name]=match
        if "min_iou" in reference and match["iou"]<reference["min_iou"]:
            issues.append(f"{LABELS[name]}轮廓重合 {match['iou']:.2%}，低于要求的 {reference['min_iou']:.2%}。")
        if "max_p95_px" in reference and match["boundary_p95_px"]>reference["max_p95_px"]:
            issues.append(f"{LABELS[name]}轮廓偏差 P95 为 {match['boundary_p95_px']:g} 像素，超过要求。")
    weakest=min(scores,key=lambda k:scores[k]["iou"])
    return dict(view=weakest,outline=scores[weakest],views=scores,source_size=list(size),
                source_sha256=opts["source_sha256"],calibration="shared_display_height",
                alignment="upper_body_center_and_floor",display_height_mm=opts["height_mm"],
                mm_per_pixel=round(scale,9),mask_method="turnaround_silhouettes",
                issues=issues)
