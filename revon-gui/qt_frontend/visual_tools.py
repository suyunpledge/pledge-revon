"""Read-only desktop observations for model tools, with bounded local rendering."""
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

from revon.route_capabilities import deployment_capabilities
from revon.secrets import read_public_bytes, redact
from revon.visual_input import image_data, MAX_BYTES, supports_vision
from .local_tool_runtime import ToolFailure, _new_output, workspace_path
from .office_workspace import OfficeWorkspace
from .productivity_tools import attachment_path, obj

REFERENCE = re.compile(r'[a-f0-9]{32}/[^/\\]+')
PAGE = {'type': 'integer', 'minimum': 1, 'description': 'Page or slide number, starting at 1.'}
PATH = {'type': 'string', 'description': 'Workspace-relative path, or the attachment reference from a tool receipt.'}


def tools(provider, *, chat=False):
    model = provider.get('model', '')
    try:
        caps = deployment_capabilities(provider.get('baseURL', ''), model, provider.get('routeCapabilities', {}),
                                       provider.get('modelCapabilities', {}).get(model, {}),
                                       wire=provider.get('wire', 'openai'), adapt=provider.get('adapt', True))
        vision = supports_vision(caps, model, provider.get('modelKinds', {}).get(model) or provider.get('modelKindId', ''))
    except (AttributeError, ValueError):
        vision = False
    catalog = {}
    if vision:
        desc = ('View a PNG, JPEG or WebP from this conversation.' if chat
                else 'Inspect a current conversation image attachment or a workspace PNG, JPEG or WebP.')
        catalog['view_image'] = desc, obj({'path': PATH}, 'path')
        if not chat:
            catalog['office_render'] = ('Inspect a saved Office page, slide or worksheet chart as a PNG with '
                'built-in VisFunc layout audit (overlaps, clipping and chart readability). '
                'For spreadsheets page is the sheet number (2 for T2.chart).',
                obj({'id': {'type': 'string', 'description': 'File ID from office_list.'}, 'page': PAGE}, 'id'))
    if not chat:
        from revon.model3d import visfunc
        from revon.model3d import visfunc_layers
        catalog['model3d_visfunc'] = (visfunc.DESCRIPTION + ' Work accepts uploaded image references.',
                                     obj(visfunc.FIELDS, 'path', 'width_mm'))
        catalog['model3d_trace_layers'] = (visfunc_layers.DESCRIPTION,
                                          obj(visfunc_layers.FIELDS, 'path'))
        from .image_removal import REGIONS
        from .object_layout import OBJECT_LAYOUT
        catalog['file_fingerprint'] = ('Read the SHA-256 of a public workspace file for a before/after preservation check.',
                                       obj({'path': PATH}, 'path'))
        catalog['verify_selection_pixels'] = (
            'Read-only pixel audit of an existing candidate against its original using the saved actual selection. '
            'Use directly for independent verification; no script or image generation is needed. Returns the exact '
            'outside-mask difference count, up to 16 zero-based (x,y) coordinates and previews the candidate.',
            obj({'source': {'type': 'string', 'description': 'Original workspace image path.'},
                 'target': {'type': 'string', 'description': 'Candidate workspace image path (corrected file or copy).'},
                 'mask': {'type': 'string', 'description': 'Saved .selection.png path. Omit for the original '
                          'corrected filename; for a renamed copy use the original correction’s mask_path.'}},
                'source', 'target'))
        catalog['inspect_image_space'] = (
            'Local VisFunc estimates of relative depth and occlusion in one photo. 单图空间、前后、纵深和遮挡。'
            'First call with path ONLY. Get sampled point IDs and original pixel coordinates. Then pass the same path, '
            'scene_id and queries. Points are not object identities. Use inspect_image_layout for counts or left/right. '
            'Never infer metres, click positions or a certain answer from weak evidence.',
            obj({'path': {'type': 'string', 'description': 'Work PNG attachment ref, workspace PNG/JPEG/WebP or '
                          'VisFunc monocular/1 JSON (planes/1 reads its base scene only).'},
                 'scene_id': {'type': 'string', 'description': 'Copy from the overview when querying point IDs.'},
                 'queries': {'type': 'array', 'maxItems': 6, 'items': {'type': 'string', 'maxLength': 72},
                             'description': 'Exact strings only. For a boundary pair (a,b) query front:a:b for depth '
                             'and cover:a:b for occlusion. Replace a,b with the returned numeric IDs. '
                             'Also accepts point:a and near:anchor:a:b. No labels or explanatory text.'}}, 'path'))
        catalog['inspect_image_layout'] = (
            'Observe objects, colors, counts and positions in an existing workspace image or uploaded Work PNG using local VisFunc. '
            'For open questions, omit target counts and read the observed boxes and colors. '
            'Read-only: show the original in the sidebar and report observed counts and mismatches. '
            'Use the same path on follow-up; omit count for unrestricted quantities.',
            obj({'path': {'type': 'string', 'description': 'Uploaded PNG reference from this conversation or existing workspace image path.'},
                 'object_layout': OBJECT_LAYOUT}, 'path', 'object_layout'))
        coordinate = {'type': 'integer', 'minimum': 0, 'description': 'Zero-based pixel coordinate.'}
        catalog['restore_selection_pixel'] = (
            'Restore exactly the explicitly requested failed outside-mask pixel from the original into a new PNG. '
            'The workbench binds the files and selected coordinate from the failed receipt. '
            'Call once with {} for the resolved point, or supply both x and y for an explicit coordinate.',
            obj({'x': coordinate, 'y': coordinate}))
        catalog['remove_extra_image_object'] = (
            'On explicit request, remove one extra object in a named quadrant of an existing workspace image '
            'on solid or directional backgrounds. When the wood grain turns or a full matching patch is missing, '
            'it redraws only the selection from visible fibers locally and verifies every pixel outside the mask. '
            'Give the counts that should REMAIN in final_layout. '
            'Identify the extra instance locally with VisFunc, preserve the original and other objects, '
            'recheck the saved PNG and preview the verified correction. No image generation service is used. '
            'If the object cannot be isolated report the limitation; do not regenerate the image.',
            obj({'path': {'type': 'string', 'description': 'Existing workspace image path.'},
                 'destination': {'type': 'string', 'description': 'A new workspace output folder.'},
                 'group': {'type': 'string', 'description': 'Copy the exact id from final_layout.objects for the group with one extra instance.'},
                 'region': {'type': 'string', 'enum': list(REGIONS)},
                 'final_layout': {**OBJECT_LAYOUT, 'description': 'Required result AFTER removing one object. '
                                  'For two red objects reduced to one, the red group has count 1. '
                                  'Keep requested relations between the remaining objects.'}},
                'path', 'destination', 'group', 'region', 'final_layout'))
        catalog['read_pdf'] = ('Read embedded text of one workspace PDF page; returns page count.',
                               obj({'path': PATH, 'page': PAGE}, 'path'))
    return {'keystone_' + key: ({'type': 'function', 'function': {'name': 'keystone_' + key,
            'description': desc, 'parameters': schema}}, ('visual', key)) for key, (desc, schema) in catalog.items()}


def _office_visfunc_audit(doc, state, page):
    """Run VisFunc layout_audit on the rendered Office page/slide/chart for actionable agent feedback."""
    from .office_charts import layout_audit
    kind = doc.get('kind')
    if kind == 'spreadsheet':
        audit = dict((state.get('chartScene') or {}).get('audit') or {})
        return audit or None
    if kind == 'presentation':
        order = state.get('slideOrder') or []
        if not 1 <= page <= len(order):
            return None
        slide_id = order[page - 1]
        fields = state.get('fields') or {}
        design = state.get('slideDesign') or {}
        layouts = design.get('layouts') or {}
        layout_name = fields.get(f'{slide_id}.layout') or 'content'
        has_right = bool(fields.get(f'{slide_id}.right'))
        has_table = bool(fields.get(f'{slide_id}.table'))
        embedded_chart = (state.get('embedded') or {}).get(f'{slide_id}.chart')
        variant = int(has_right) + 2 * int(has_table or bool(embedded_chart))
        scenes = layouts.get(layout_name) or layouts.get('content') or ()
        if not scenes or variant >= len(scenes):
            return None
        scene = scenes[variant]
        boxes = {}
        for role, box in (scene.get('boxes') or {}).items():
            key = slide_id if role == 'title' else f'{slide_id}.{role}'
            if fields.get(key):
                x, y, w, h = box[:4]
                boxes[role] = (x, y, x + w, y + h)
        if has_table:
            tx, ty, tw, th = (54, 225, 400, 265) if embedded_chart else scene.get('table', (54, 225, 852, 265))
            boxes['table'] = (tx, ty, tx + tw, ty + th)
        if embedded_chart:
            cx, cy, cw, ch = (470, 225, 436, 265) if has_table else scene.get('table', (54, 225, 852, 265))
            boxes['chart'] = (cx, cy, cx + cw, cy + ch)
        audit = dict(layout_audit(boxes, 960, 540), method='VisFunc slide box layout audit', slide=slide_id)
        chart_audit = (embedded_chart or {}).get('audit') if isinstance(embedded_chart, dict) else None
        if isinstance(chart_audit, dict):
            audit['chart_overlaps'] = list(chart_audit.get('overlaps') or [])
            audit['chart_clipped'] = list(chart_audit.get('clipped') or [])
        return audit
    if kind == 'document':
        embedded = state.get('embedded') or {}
        overlaps, clipped = [], []
        for field, chart in embedded.items():
            ca = chart.get('audit') if isinstance(chart, dict) else None
            if not isinstance(ca, dict):
                continue
            for pair in ca.get('overlaps') or ():
                overlaps.append(f'{field}:{pair}')
            for item in ca.get('clipped') or ():
                clipped.append(f'{field}:{item}')
        if embedded:
            return {'method': 'VisFunc document chart audit', 'charts': len(embedded),
                    'overlaps': overlaps, 'clipped': clipped}
    return None


def _visfunc_summary(audit):
    if not isinstance(audit, dict):
        return ''
    overlaps = list(audit.get('overlaps') or []) + list(audit.get('chart_overlaps') or [])
    clipped = list(audit.get('clipped') or []) + list(audit.get('chart_clipped') or [])
    if not overlaps and not clipped:
        return ' VisFunc 版式核验通过（无标签或区块重叠/越界）。'
    issues = []
    if overlaps:
        issues.append(f'{len(overlaps)} 处重叠')
    if clipped:
        issues.append(f'{len(clipped)} 处越界截断')
    return ' VisFunc 检出 ' + '、'.join(issues) + '，建议调整标题、图例或版式后再复核。'


def render(state, number, cancel):
    payload = json.dumps([state, number], ensure_ascii=True).encode('ascii')
    if len(payload) > 6 * 1024 * 1024:
        raise ValueError('单次渲染的办公内容过大。')
    worker = Path(__file__).with_name('office_preview_process.py')
    with subprocess.Popen([sys.executable, str(worker)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
        deadline = time.monotonic() + 22
        try:
            while not cancel.is_set() and time.monotonic() < deadline:
                try:
                    raw, _ = process.communicate(payload, timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    payload = None
            else:
                raise ValueError('渲染已取消或超时。')
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    result = json.loads(raw)
    if process.returncode or 'error' in result:
        raise ValueError(result.get('error', '渲染失败。'))
    return base64.b64decode(result['image'], validate=True), result['pages']


def pdf_text(path, number, workspace):
    from .input_source import source, pdf_document
    if path.suffix.lower() != '.pdf':
        raise ValueError('请提供 PDF 文件。')
    with source(path, root=workspace) as stream, pdf_document(stream) as pdf:
        count = pdf.pageCount()
        if not 1 <= number <= count:
            raise ValueError('PDF 未能打开或页码超出范围。')
        content = pdf.getAllText(number - 1).text() or '这页没有可提取的文本。'
    return {'ok': True, 'content': redact(content[:16000]), 'meta': {'page': number, 'pages': count, 'truncated': len(content) > 16000}}


def call(target, args, workspace, folder, cancel, *, chat=False, uploads=None, scene_reader=None):
    key = target[1]
    try:
        if cancel.is_set():
            raise ValueError('操作已取消。')
        page = args.get('page', 1)
        if type(page) is not int or page < 1:
            raise ValueError('页码从 1 开始。')
        if key == 'view_image':
            from .work_png import REFERENCE as PNG_REFERENCE, snapshot_path, model_view
            reference = args.get('path', '')
            if not isinstance(reference, str):
                raise ValueError('请提供图片路径。')
            snapshot = PNG_REFERENCE.fullmatch(reference)
            if snapshot:
                if reference not in (uploads or {}):
                    raise ValueError('只能查看当前对话中已发送的图片附件。')
                path = snapshot_path(folder, reference)
                root = folder
            elif REFERENCE.fullmatch(reference):
                path = attachment_path(folder, reference)
                root = folder
            elif chat:
                raise ValueError('Chat 只能查看本对话的图片附件。')
            else:
                path = workspace_path(workspace, reference)
                root = workspace
            expected = snapshot[1] if snapshot else None
            image = (image_data(path, root=root, expected_sha256=expected)
                     if path.suffix.lower() in ('.png', '.jpg', '.jpeg') and path.stat().st_size <= MAX_BYTES
                     else model_view(path, root, expected))
            return {'ok': True, 'content': '图片已提供给模型。', '_visual_observation': image}
        if chat:
            raise ValueError('请进入 Work 后读取办公文件。')
        if key == 'file_fingerprint':
            from hashlib import sha256
            path = workspace_path(workspace, args.get('path'))
            digest = sha256(read_public_bytes(path, root=workspace, limit=32 * 1024 * 1024)).hexdigest()
            return {'ok': True, 'content': digest, 'sha256': digest, 'path': str(path)}
        if key == 'verify_selection_pixels':
            from .selection_pixels import verify
            return verify(workspace, args, cancel)
        if key == 'restore_selection_pixel':
            from .pixel_restore import restore
            return restore(workspace, args, cancel)
        if key == 'remove_extra_image_object':
            from .image_removal import remove_extra
            return remove_extra(workspace, args, cancel)
        if key in ('model3d_visfunc', 'model3d_trace_layers'):
            from revon.model3d import visfunc, visfunc_layers
            from hashlib import sha256
            from .image_space import image_source
            from .work_png import LIMIT
            path, root, expected = image_source(workspace, folder, uploads, args.get('path'))
            raw = read_public_bytes(path, limit=LIMIT if expected else visfunc.LIMIT, root=root)
            if expected and sha256(raw).hexdigest() != expected:
                raise ValueError('上传的图片快照已改变，请重新添加。')
            if key == 'model3d_visfunc':
                recipe = visfunc.measure(raw, args, cancel)
                return {'ok': True, 'content': visfunc.content(recipe)}
            recipe = visfunc_layers.measure(raw, args, cancel)
            guide_bytes = recipe.pop('guide_image_bytes', None)
            out = {'ok': True, 'content': visfunc.content(recipe)}
            if guide_bytes:
                out['_visual_observation'] = ('image/jpeg', base64.b64encode(guide_bytes).decode('ascii'))
            return out
        if key == 'inspect_image_space':
            from .image_space import SceneReader
            return (scene_reader or SceneReader()).inspect(workspace, folder, uploads, args, cancel)
        if key == 'inspect_image_layout':
            from .object_layout import inspect_existing
            from .work_png import REFERENCE as PNG_REFERENCE, snapshot_path
            ref = args.get('path')
            if isinstance(ref, str) and PNG_REFERENCE.fullmatch(ref):
                if ref not in (uploads or {}):
                    raise ValueError('只能核验当前对话中已发送的图片附件。')
                return inspect_existing(snapshot_path(folder, ref), folder, args.get('object_layout'), cancel,
                                        expected=PNG_REFERENCE.fullmatch(ref)[1], filename=Path(uploads[ref]).name,
                                        reference=ref)
            return inspect_existing(workspace_path(workspace, ref), workspace, args.get('object_layout'), cancel)
        if key == 'read_pdf':
            return pdf_text(workspace_path(workspace, args.get('path')), page, workspace)
        if key != 'office_render':
            raise ValueError('未知的视觉工具。')
        from .office_controller import editor_state
        doc = OfficeWorkspace(workspace).read_for_tool(args.get('id'))
        if doc['kind'] == 'spreadsheet':
            from .office_formats import indices
            field = f'T{page}.chart'
            if field not in doc['fields']:
                raise ValueError('当前工作表没有图表。请先用 office_read 查看 charts。')
            scene = editor_state(doc, field)['chartScene']
            if not scene['audit']['plotted']:
                raise ValueError('当前图表没有可绘制的数据。')
            state = {'kind': doc['kind'], 'chartScene': redact(scene),
                     'sheetCount': max(indices(doc['fields'], 'T'))}
        else:
            state = {k: v for k, v in editor_state(doc).items()
                     if k in ('fields', 'kind', 'slideOrder', 'slideDesign', 'embedded')}
            state['fields'] = redact({k: v for k, v in state['fields'].items() if not k.endswith('.notes')})
            state['embedded'] = redact(state['embedded'])
        bitmap, total = render(state, page, cancel)
        if len(bitmap) > MAX_BYTES:
            raise ValueError('渲染结果超过图片大小限制。')
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        exports = workspace_path(folder, 'exports')
        exports.mkdir(exist_ok=True)
        identifier = uuid.uuid4().hex
        name = f'page-{page}.png'
        with _new_output(exports, identifier) as (stage, dest):
            (stage / name).write_bytes(bitmap)
            image = image_data(stage / name, root=exports)
            if cancel.is_set():
                raise ValueError('操作已取消。')
        visfunc_audit = _office_visfunc_audit(doc, state, page)
        meta = {'attachment': identifier + '/' + name, 'version': doc['version'], 'page': page, 'pages': total}
        if visfunc_audit is not None:
            meta['visfunc_audit'] = visfunc_audit
        return {'ok': True, 'content': '已渲染并提供页面图片。' + _visfunc_summary(visfunc_audit),
                '_visual_observation': image, 'meta': meta}
    except (OSError, ValueError, KeyError, TypeError, ToolFailure) as exc:
        return {'ok': False, 'error': str(exc), 'meta': {'execution_state': 'not_started'}}
