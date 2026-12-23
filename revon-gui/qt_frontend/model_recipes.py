"""Turn-local VisFunc recipes. A handle supplies only geometry, never write authority."""
import json
from hashlib import sha256

BUILD = 'keystone_model3d_build'
TRACE = 'keystone_model3d_trace_layers'


class ModelRecipes:
    def __init__(self):
        self.measured = {}
        self.proof = None

    def remember(self, response):
        data = json.loads(response['content'])
        key = sha256(response['content'].encode()).hexdigest()[:20]
        self.measured[key] = data
        if len(self.measured) > 8:
            del self.measured[next(iter(self.measured))]
        view = dict(spec={'visfunc': key}, expect=data['expect'], layers=data['layers'],
                    mm_per_pixel=data['mm_per_pixel'], projection_iou=data['projection_iou'],
                    source_size=data['source_size'], triangles=data['triangles'],
                    interpretation=data['interpretation'], silhouette_method=data['silhouette_method'],
                    seed_to_mask_iou=data['seed_iou'], model_origin_xy_px=data['source_mapping'],
                    next_step='原样传 spec 引用给 model3d_build，purpose=visual，主路径用 GLB，按需附加 STL。')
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
            raise ValueError('轮廓引用无效或已过期，请先用 model3d_trace_layers 重新测量。')
        data = self.measured[key]
        return {'expect':data['expect'], **args, 'spec':data['spec']}

    def record(self, args, response):
        self.proof = None
        meta = response.get('meta') or {}
        if not response.get('ok') or meta.get('checks_passed') is not True:
            return
        for data in self.measured.values():
            if args.get('spec') != data['spec']:
                continue
            expected = data['expect']
            for f in meta.get('files', []):
                stl = f.get('format') == 'stl' and f.get('stl_geometry_sha256') == data['stl_geometry_sha256']
                observed = f.get('reread_geometry') or {}
                size = observed.get('size_mm') or []
                layered = (f.get('format') in ('glb','gltf') and f.get('reread_checks_passed') is True
                           and observed.get('watertight') is True and observed.get('shells') == expected['shells']
                           and len(size) == 3 and all(wanted is None or abs(actual-wanted) <= expected['tolerance']
                                                     for actual,wanted in zip(size,expected['size'])))
                if f.get('reread_ok') is True and (stl or layered):
                    self.proof = (data, f['path'], f['sha256'])
                    return
