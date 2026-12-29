"""Turn-local VisFunc recipes. A handle supplies only geometry, never write authority."""
import json
from hashlib import sha256
from pathlib import Path
import re

BUILD = 'keystone_model3d_build'
MEASURE = 'keystone_model3d_visfunc'
TRACE = 'keystone_model3d_trace_layers'


def verified_snapshot(folder, ref):
    from .work_png import REFERENCE, snapshot_path, LIMIT
    from revon.secrets import read_public_bytes
    match = REFERENCE.fullmatch(ref)
    if not folder or not match:
        raise ValueError("无效的图片附件引用。")
    path = snapshot_path(folder, ref)
    data = read_public_bytes(path, root=folder, limit=LIMIT)
    if sha256(data).hexdigest() != match[1]:
        raise ValueError("图片快照已改变，请重新添加。")
    return path, data


def bind_blender(args, folder, refs, endpoint):
    """Resolve only this turn's explicitly referenced uploads before approval."""
    from urllib.parse import urlsplit
    from revon.model3d.visfunc_layers import blender_mask_prelude
    if "turnaround" in args:
        from revon.model3d.turnaround import prepare_turnaround
        options=args["turnaround"]
        args=prepare_turnaround(args)
        from .work_png import REFERENCE
        ref = args["reference_image"]
        match = REFERENCE.fullmatch(ref)
        if match and (ref not in refs or match[1]!=options["source_sha256"]):
            raise ValueError("四视图分析与当前图片附件不一致，请重新分析。")
    script = args.get("script")
    if not isinstance(script, str):
        return args
    prelude = []
    bound = []
    selected = args.get("reference_image")
    if selected is not None and not isinstance(selected,str):
        raise ValueError("reference_image 应为图片附件引用或工作区路径。")
    edits = args.get("mask_edits")
    for ref in refs:
        if ref not in script and selected != ref:
            continue
        if urlsplit(endpoint).hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("附件建模需要本机网关。")
        path, raw = verified_snapshot(folder, ref)
        filename = path.as_posix()
        if selected == ref:
            prelude.append(f"REFERENCE_IMAGE = {filename!r}\n")
        if ("make_image_mapper" in script or "ImageCoordMapper" in script) and (not selected or selected == ref):
            prelude.append(blender_mask_prelude(raw, filename, edits))
            bound.append(ref)
        script = script.replace(ref, filename.replace("'", "\\x27").replace('"', "\\x22"))
    if edits and len(bound) > 1:
        raise ValueError("多图建模时请指定 reference_image，避免把一组修正套用到其他图片。")
    effective = {**args, "script": "".join(prelude) + script}
    if selected in refs:
        effective.pop("reference_image",None)
    if bound:
        effective.pop("mask_edits",None)
    return effective


def inspect_at_gateway(args, folder, refs, endpoint):
    """Send original pixels only when the current turn requested this upload."""
    from base64 import b64encode
    from urllib.parse import urlsplit
    from .work_png import REFERENCE
    from revon.model3d.visfunc import LIMIT
    if "_source" in args:
        raise ValueError("请在 reference.path 填写图片引用。")
    reference = args.get("reference") or {}
    path = reference.get("path") if isinstance(reference,dict) else None
    if not isinstance(path,str) or not REFERENCE.fullmatch(path):
        return args
    if path not in (refs or ()):
        raise ValueError("当前会话未提供这张参考图。")
    if urlsplit(endpoint).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("附件核验需要本机网关。")
    _, raw = verified_snapshot(folder, path)
    if len(raw) > LIMIT:
        raise ValueError("核验参考图超过 24 MiB，请使用工作区中更小的无损图片。")
    return {**args, "_source":{"source_sha256":sha256(raw).hexdigest(),
                               "reference_base64":b64encode(raw).decode("ascii")}}


def _features(profile):
    points = profile.get('points', [])
    if not points:
        return []
    return [[round(2*r, 5), z, end] for (r,z), (r2,end) in zip(points,points[1:])
            if r == r2 and r > 0 and end > z]


def _holes(profile):
    for hole in profile.get('holes', []):
        if hole['shape'] == 'circle':
            yield dict(d_mm=round(2*hole['r'], 5), center_mm=hole['translate'])
        elif hole['shape'] == 'polygon':
            x,y = zip(*hole['points'])
            yield dict(bbox_mm=[min(x),min(y),max(x),max(y)])
        else:
            yield hole


class ModelRecipes:
    def __init__(self):
        self.measured = {}
        self.proof = None
        self.review = None

    def inspected(self, args, response):
        """A stricter, later readback supersedes a successful in-memory check."""
        path = args.get("path")
        if not isinstance(path,str) or not path:
            return
        meta = response.get("meta") or {}
        model = meta.get("model3d") or {}
        digest = model.get("sha256")
        comparison = model.get("reference") or {}
        contact = model.get("contacts") or {}
        requested = args.get("expect")
        check_contact = isinstance(requested,dict) and bool(
            {"contact_groups","contact_tolerance_mm"}.intersection(requested))
        passed = bool(response.get("ok") and meta.get("checks_passed") is True)
        if self.proof and Path(path)==Path(self.proof[1]) and (not passed or digest!=self.proof[2]):
            self.proof = None
        if "reference" not in args and (not check_contact or
                (self.review and self.review["comparison"] and Path(path)==Path(self.review["path"]))):
            if self.review and Path(path)==Path(self.review["path"]) and not passed:
                self.review["passed"] = False
                self.review["problems"] = model.get("problems") or ["后续几何核验失败。"]
                self.review["contacts"] = contact
            return
        proof = comparison.get("outline") if "reference" in args else contact.get("complete")
        self.review = dict(path=path, digest=digest, comparison=comparison,contacts=contact,
                           problems=model.get("problems") or [response.get("error") or "缺少有效的投影回执。"],
                           passed=bool(passed and proof and digest and (not check_contact or contact.get("complete"))))

    def review_text(self, current_sha=None):
        if not self.review:
            return "",None
        item = self.review
        path = Path(item["path"]).name
        comparison = item["comparison"]
        contact = item.get("contacts") or {}
        assembly = ""
        if contact.get("complete"):
            assembly = (f"间隙容差 {contact['tolerance_mm']:g} mm 下，"
                        f"{contact['shells']} 个壳体组成 {contact['groups']} 个接触组。")
            examples=[e for e in contact.get("isolated",[]) if "gap_mm" in e]
            if examples:
                ref=max(examples,key=lambda e:e["gap_mm"])
                assembly+=f"需复查{ref.get('part','独立部件')}，与主体表面间距 {ref['gap_mm']:.4g} mm。"
        if current_sha and current_sha!=item["digest"]:
            return f"{path} 在读回后发生变化，原先的对照结果已失效，请重新核验。",False
        if not item["passed"]:
            cap = 8 if comparison.get("views") else 3
            note = " ".join(str(p)[:190] for p in item["problems"][:cap])
            gap = comparison.get("outline",{}).get("largest_gap",{}).get("source_xy")
            if gap and comparison.get("issues"):
                note += f" 建议复查原图坐标 ({gap[0]:g}, {gap[1]:g}) 附近。"
            return f"{path} 的成品核验未通过。{assembly}{note}",False
        if not comparison and assembly:
            return f"{path} 已读回。{assembly}",True
        view = {"front":"正面","back":"背面","top":"俯视","right":"右侧","left":"左侧"}.get(comparison["view"],"该视角")
        if comparison.get("views"):
            scores = comparison['views']
            values = "、".join(f"{title} {scores[k]['iou']:.2%}" for k,title in
                              (("front","正面"),("left","左侧"),("back","背面"),("right","右侧")))
            return f"{path} 读回后按同一比例对照原图，轮廓重合度为{values}。最需复查的是{view}。{assembly}",True
        mode = ("按给定比例核对" if comparison["calibration"]=="known_pitch"
                else "按高度等比对齐，仅比较形状")
        mask = comparison.get("mask_method","")
        source = ("修正后的前景" if mask.endswith("_corrected") or mask=="manual"
                  else "估计前景" if mask.startswith("foreground") else "参考剪影")
        outline = comparison["outline"]
        msg = (f'{path} 读回时，{view}投影与{source}重合 {outline["iou"]:.2%}，'
               f'95% 的轮廓偏差在 {outline["boundary_p95_px"]:.2f} 像素内。{mode}。')
        return msg,True

    def remember(self, response):
        data = json.loads(response['content'])
        if not isinstance(data, dict) or 'spec' not in data or not isinstance(data.get('spec'), dict):
            # Guide mode (100px coordinate grid) or spec_file mode has no inline 'spec' — pass through cleanly.
            return response
        key = sha256(response['content'].encode()).hexdigest()[:20]
        self.measured[key] = data
        if len(self.measured) > 8:
            del self.measured[next(iter(self.measured))]
        node = data['spec'].get('model') or {'op': data.get('mode','sculpt')}
        view = dict(spec={'visfunc': key}, expect=data['expect'], mode=node['op'],
                    mm_per_pixel=data['mm_per_pixel'], projection_iou=data['projection_iou'],
                    next_step='直接将这里的 spec 对象传给 model3d_build，保留 visfunc 引用。系统自动补全验收参数。'
                              '不要重新描点或猜测尺寸。使用 binary STL 可核验网格与测量是否一致。')
        for field in ('seed_iou','silhouette_method','solved_primitives','outline_check','readback_size_mm','bolt_circles','minimum_web',
                      'source_origin_xy_px','max_fit_error_mm','comparison_target'):
            if field in data:
                view[field] = data[field]
        if node['op'] == 'sculpt':
            view.update(source_size=data['source_size'], triangles=data['triangles'], size_mm=data['size_mm'],
                        analysis=data['analysis'], interpretation=data['interpretation'],
                        next_step='传 spec 引用给 model3d_build，purpose=visual，选择 GLB。先核对未采样区域和轮廓误差。')
        elif node['op'] == 'assembly':
            view.update(layers=data['layers'], source_size=data['source_size'], triangles=data['triangles'],
                        interpretation=data['interpretation'],
                        next_step='原样传 spec 引用给 model3d_build，purpose=visual，主路径用 GLB，按需附加 STL。')
        elif node['op'] == 'revolve':
            profile = node['profile']
            view['diameter_z_start_z_end_mm'] = _features(profile)
        else:
            profile = node['profile']
            view['corner_radius_mm'] = profile.get('radius', 0)
            view['holes_from_lower_left'] = list(_holes(profile))
        return {**response, 'content': json.dumps(view, ensure_ascii=False, separators=(',',':'))}

    def expand(self, args):
        spec = args.get('spec')
        if isinstance(spec, str):
            try:
                spec = json.loads(spec)
            except ValueError:
                return args
        if not isinstance(spec, dict) or 'visfunc' not in spec:
            return args
        key = spec['visfunc']
        if (set(spec) - {'visfunc', 'units'} or spec.get('units', 'mm') != 'mm'
                or not isinstance(key, str) or key not in self.measured):
            raise ValueError('轮廓引用无效或已过期，请重新测量原图。')
        data = self.measured[key]
        return {'expect':data['expect'], **args, 'spec':data['spec']}

    def at_gateway(self, args, folder, endpoint):
        """Attach a verified session snapshot to a local build, never to the transcript."""
        spec = args.get("spec")
        if not folder or not any(item["spec"] is spec for item in self.measured.values()):
            return args
        from .work_png import REFERENCE
        source = spec.get("sculpt", spec)
        ref = source.get("texture_image", "")
        match = REFERENCE.fullmatch(ref)
        if not match:
            return args
        from urllib.parse import urlsplit
        from base64 import b64encode
        if urlsplit(endpoint).hostname not in {"localhost","127.0.0.1","::1"}:
            raise ValueError("附件建模需要本机网关。")
        _, data = verified_snapshot(folder, ref)
        if source.get("source_sha256") != match[1]:
            raise ValueError("参考图快照已变化，请重新添加并测量。")
        from revon.model3d.visfunc import LIMIT as MAX_EMBEDDED
        if len(data) > MAX_EMBEDDED:
            # Scale the pixel coordinates as well as the image. Bound transport
            # even when the user attached a large uncompressed PNG.
            from io import BytesIO
            from PIL import Image, ImageOps
            with Image.open(BytesIO(data)) as image, ImageOps.exif_transpose(image) as oriented:
                w,h = oriented.size
                oriented.thumbnail((2048,2048), Image.Resampling.LANCZOS)
                sx,sy = oriented.width/w,oriented.height/h
                output = BytesIO()
                oriented.convert("RGBA").save(output,"PNG",compress_level=3)
            data = output.getvalue()
            if "regions" in source:
                regions = [{**r, "outline":[[x*sx,y*sy] for x,y in r["outline"]]} for r in source["regions"]]
                source = {**source, "regions":regions}
            if "mask_edits" in source:
                edits = [{**e,"outline":[[x*sx,y*sy] for x,y in e["outline"]]} for e in source["mask_edits"]]
                source = {**source, "mask_edits":edits}
            if "uv_map" in source:
                uv = source["uv_map"]
                crop = [v*f for v,f in zip(uv["crop_xyxy"],(sx,sy,sx,sy))]
                source = {**source, "uv_map":{**uv, "crop_xyxy":crop}}
        source = {**source, "source_sha256":sha256(data).hexdigest(), "reference_base64":b64encode(data).decode("ascii")}
        return {**args, "spec":{**spec,"sculpt":source} if "sculpt" in spec else source}

    def record(self, args, response):
        self.proof = None
        meta = response.get('meta') or {}
        if not response.get('ok') or meta.get('checks_passed') is not True:
            return
        for data in self.measured.values():
            if args.get('spec') != data['spec']:
                continue
            for f in meta.get('files', []):
                stl = f.get('format') == 'stl' and f.get('stl_geometry_sha256') == data['stl_geometry_sha256']
                actual = f.get('reread_geometry') or {}
                size, wanted = actual.get('size_mm') or [], data['expect']
                verified = (f.get('format') in ('glb','gltf') and f.get('reread_checks_passed') is True
                            and actual.get('watertight') is True and len(size)==3
                            and (not data.get('export_sha256') or
                                 data['export_sha256'].get(f['format']) == f.get('sha256'))
                            and all(actual.get(k)==wanted[k] for k in ('shells','through_holes') if k in wanted)
                            and all(v is None or abs(v-obs) <= wanted['tolerance']
                                    for v,obs in zip(wanted['size'],size)))
                if f.get('reread_ok') is True and (stl or verified):
                    self.proof = (data, f['path'], f['sha256'])
                    return

    def evidence(self, rows):
        """Only account for features present in the measured, independently re-read mesh."""
        if self.proof is None:
            return {}
        data, _, _ = self.proof
        node = data['spec'].get('model')
        if not node or node['op'] == 'assembly':
            return {}
        profile = node['profile']
        match_feature = (_shaft_check(node, data['expect']['size'][2]) if node['op']=='revolve'
                         else _plate_check(profile, data['expect']['size'], data['mm_per_pixel']))
        proof = {}
        for row in rows:
            if row['kind'] != 'other':
                continue
            match = re.fullmatch(r'(?:严格|请)?(?:保留|保持)(.+?)(?:不变)?', row['text'])
            if not match:
                continue
            details = [match_feature(term.strip()) for term in re.split('[、和及与]', match[1])]
            if details and all(details):
                ext = self.proof[1].rsplit('.', 1)[-1].upper()
                proof[row['text']] = ext + ' 读回与测量吻合，' + '，'.join(details)
        return proof


def _shaft_check(node, height):
    """Only claim stepped axial features on contiguous, constant-radius bands."""
    bands = _features(node['profile'])
    diameters = [d for d, _, _ in bands]
    continuous = (bool(bands) and bands[0][1]==0 and bands[-1][2]==height
                  and all(a[2]==b[1] for a,b in zip(bands,bands[1:])))
    def verify(term):
        if not continuous or len(set(diameters)) < 2:
            return None
        if re.fullmatch(r'(?:两端|双侧)?(?:挡边|端部凸缘|端板|法兰边)', term):
            if diameters[0] == diameters[-1] == max(diameters):
                return f'两端直径 {diameters[0]:g} mm'
        if re.fullmatch(r'(?:中间|中心|中部)?(?:细轴|芯轴|轴身|轴颈)', term):
            if any(a < height/2 < b and d == min(diameters) for d,a,b in bands):
                return f'中轴直径 {min(diameters):g} mm'
        if re.fullmatch(r'(?:对称|多级|对称多级)?(?:台阶|阶梯|轴肩)', term):
            if '多级' in term and len(set(diameters)) < 3:
                return None
            if '对称' in term and not all(d == e and abs(a+y-height)<1e-4 and abs(b+x-height)<1e-4
                                         for (d,a,b),(e,x,y) in zip(bands,reversed(bands))):
                return None
            return '台阶直径序列 ' + '/'.join(f'{d:g}' for d in diameters) + ' mm'
        return None
    return verify


def _plate_check(profile, size, pitch):
    circles = [h for h in _holes(profile) if 'd_mm' in h]
    w,h,_ = size
    center = [x for x in circles if abs(x['center_mm'][0]-w/2)<.01 and abs(x['center_mm'][1]-h/2)<.01]
    outer = [x for x in circles if x not in center]
    slots = [x for x in profile.get('holes',[]) if x.get('shape')=='rect' and x.get('radius',0)>0
             and max(x['size'])>min(x['size']) and abs(2*x['radius']-min(x['size'])) <= pitch*2]
    def verify(term):
        if term in ('圆角', '外圆角', '四角圆角') and profile.get('radius'):
            return f"圆角 R{profile['radius']:.3f} mm"
        if re.fullmatch(r'(?:中央|中心|中间)(?:大|圆|通)?孔', term) and len(center)==1:
            if '大' not in term or all(center[0]['d_mm']>x['d_mm'] for x in outer):
                return f"中心孔直径 {center[0]['d_mm']:g} mm"
        match = re.fullmatch(r'([一二两三四五六七八1-8])?[个条处]?(安装孔|固定孔|螺栓孔|圆孔|长圆槽|腰形孔|长圆孔)',term)
        if not match:
            return None
        count, kind = match.groups()
        cutouts = slots if kind in ('长圆槽','腰形孔','长圆孔') else circles if kind=='圆孔' else outer
        if not cutouts:
            return None
        if count:
            n = int(count) if count.isdigit() else '一二三四五六七八'.index(count.replace('两','二'))+1
            if len(cutouts)!=n:
                return None
        return f'{len(cutouts)} 个{kind}'
    return verify
