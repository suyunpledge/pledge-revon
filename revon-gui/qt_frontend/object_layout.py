"""Object count and spatial contracts for one generated image."""
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import re

from PIL import Image
from revon.http_transport import RequestCancelled
from revon.secrets import read_public_bytes, redact
from .local_tool_runtime import ToolFailure
from .object_recognition import COLORS, local_vision_model, observations

RELATIONS = ('left_of', 'right_of', 'above', 'below')
STR = {'type': 'string'}
OBJECT_LAYOUT = {'type': 'object', 'description': 'Use for user-specified count or spatial constraints. '
                 'Omit for free composition. For position alone, send objects with id, label and optional color only, '
                 'plus relations. For example, "birds above trees, any number" has no count fields. '
                 'Use one common class label for every color of the same object. IDs link relations. '
                 'A relation orders the two groups. If every group of a class has an exact count, '
                 'all visible instances of that class count, including unexpected colors.',
                 'required': ['objects'], 'additionalProperties': False, 'properties': {
                     'objects': {'type': 'array', 'maxItems': 6, 'items': {'type': 'object',
                         'required': ['id', 'label'], 'additionalProperties': False, 'properties': {
                             'id': STR, 'label': STR, 'count': {'type': 'integer', 'minimum': 1, 'maximum': 8,
                                 'description': 'Exact requested count. Omit to require presence without limiting quantity.'},
                             'color': {'type': 'string', 'enum': ['any', *COLORS]}}}},
                     'relations': {'type': 'array', 'maxItems': 8, 'items': {'type': 'object',
                         'required': ['subject', 'relation', 'target'], 'additionalProperties': False,
                         'properties': {'subject': STR, 'relation': {'type': 'string', 'enum': list(RELATIONS)},
                                        'target': STR}}}}}


def normalize(raw):
    if not isinstance(raw, dict) or raw.keys() - {'objects', 'relations'}:
        raise ToolFailure('物体约束需要 objects 和可选的 relations。')
    groups, relations = raw.get('objects'), raw.get('relations', [])
    if not isinstance(groups, list) or not 1 <= len(groups) <= 6 or not isinstance(relations, list) or len(relations) > 8:
        raise ToolFailure('请提供 1–6 组物体和最多 8 条空间关系。')
    ids, categories, items = set(), set(), []
    for group in groups:
        if not isinstance(group, dict) or group.keys() - {'id', 'label', 'color', 'count'}:
            raise ToolFailure('物体描述格式无效。')
        key, label, count = (group.get(k) for k in ('id', 'label', 'count'))
        color = group.get('color', 'any')
        if (not isinstance(key, str) or not re.fullmatch(r'[\w-]{1,40}', key) or key in ids
                or not isinstance(label, str) or not 1 <= len(label.strip()) <= 60
                or redact(label) != label or 'SECRET_REF' in label
                or ('count' in group and (type(count) is not int or not 1 <= count <= 8))
                or color not in ('any', *COLORS)):
            raise ToolFailure('请检查物体的唯一 ID、类别、颜色和数量。')
        label = label.strip().casefold()
        if any(c == label and (k == color or 'any' in (k, color)) for c, k in categories):
            raise ToolFailure('同类别的颜色分组不能重叠。')
        ids.add(key)
        categories.add((label, color))
        item = {'id': key, 'label': label, 'color': color}
        if count is not None:
            item['count'] = count
        items.append(item)
    if sum(g.get('count', 1) for g in items) > 8:
        raise ToolFailure('一次最多核验 8 个物体。')
    for edge in relations:
        if (not isinstance(edge, dict) or set(edge) != {'subject', 'relation', 'target'}
                or any(not isinstance(v, str) for v in edge.values()) or edge['subject'] not in ids
                or edge['target'] not in ids or edge['subject'] == edge['target'] or edge['relation'] not in RELATIONS):
            raise ToolFailure('空间关系必须使用有效的物体 ID 和方向。')
    return {'objects': items, 'relations': relations}


def _matches(group, obj):
    return obj['label'] == group['label'] and group['color'] in ('any', obj['color'])


def _unexpected_objects(groups, rows):
    open_labels = {group['label'] for group in groups if 'count' not in group}
    return [row for row in rows if row['label'] not in open_labels
            and not any(_matches(group, row) for group in groups)]


def _ordered(a, relation, b):
    # VisFunc spatial.evaluate_relation uses the edges of the corroborated boxes.
    if relation == 'left_of':
        return a[2] <= b[0]
    if relation == 'right_of':
        return b[2] <= a[0]
    if relation == 'above':
        return a[3] <= b[1]
    return b[3] <= a[1]


def assessment(image, layout, model, cancel):
    rows = observations(image, sorted({g['label'] for g in layout['objects']}), model, cancel)
    grouped = {g['id']: [r['bbox_px'] for r in rows if r['corroborated'] and _matches(g, r)] for g in layout['objects']}
    counts = {k: len(v) for k, v in grouped.items()}
    checks = []
    for edge in layout['relations']:
        left, right = grouped[edge['subject']], grouped[edge['target']]
        checks.append({**edge, 'satisfied': bool(left and right and all(
            _ordered(a, edge['relation'], b) for a in left for b in right))})
    complete = all(r['corroborated'] for r in rows) and bool(rows)
    verified = (complete and not _unexpected_objects(layout['objects'], rows)
                and all(counts[g['id']] == g['count'] if 'count' in g else counts[g['id']] > 0
                        for g in layout['objects'])
                and all(e['satisfied'] for e in checks))
    return {'status': 'verified' if verified else ('mismatch' if complete else 'unconfirmed'),
            'model': model, 'observations': rows, 'counts': counts, 'relations': checks}


def image_snapshot(path, workspace, *, for_edit=False, exact_rgba=False):
    raw = read_public_bytes(path, limit=24 * 1024 * 1024, root=workspace)
    with Image.open(BytesIO(raw), formats=('PNG', 'JPEG', 'WEBP')) as source:
        if source.width * source.height > 16 * 1024 * 1024 or getattr(source, 'is_animated', False):
            raise ToolFailure('请提供不超过 16 兆像素的静态图片。')
        if for_edit and (source.mode != 'RGB' or 'transparency' in source.info or source.getexif().get(274, 1) != 1):
            raise ToolFailure('定点移除需要按原始方向存储的不透明 RGB 图片。')
        if exact_rgba and (source.getexif().get(274, 1) != 1 or source.mode not in ('1', 'L', 'LA', 'P', 'RGB', 'RGBA')
                           or (source.format == 'PNG' and raw[24] > 8)):
            raise ToolFailure('逐像素核验支持原始方向存储、每通道最多 8 位的图片。')
        image = source.convert('RGBA' if exact_rgba else 'RGB')
    return image, sha256(raw).hexdigest()


def inspect_existing(path, workspace, constraints, cancel, *, expected=None, filename=None, reference=None):
    layout = normalize(constraints)
    image, digest = image_snapshot(path, workspace)
    if expected is not None and digest != expected:
        raise ToolFailure('上传的 PNG 快照已改变，请重新添加。')
    try:
        check = assessment(image, layout, local_vision_model(cancel), cancel)
    except RequestCancelled:
        raise
    except (HTTPException, OSError, ValueError, KeyError, TypeError) as exc:
        raise ToolFailure('本地视觉识别未完成，未取得可核验的结果。') from exc
    report = {'original_file': filename or path.name, 'selected_file': filename or path.name,
              'original_sha256': digest, 'selected_sha256': digest, 'requested': layout,
              'checks': [check], 'repair': 'none', 'verified': check['status'] == 'verified'}
    return {'ok': True, 'content': summary(report, path.parent, reference=reference),
            'object_report': report, 'files': [reference or str(path)], 'width': image.width, 'height': image.height}


def _paint_colors(image, assignments):
    # Restrict the hue substitution to saturated source-color pixels inside each corroborated box.
    import cv2
    import numpy as np
    hue = {'red': 0, 'orange': 15, 'yellow': 29, 'green': 60, 'blue': 114, 'purple': 140, 'pink': 163}
    pixels = np.array(image.convert('RGB'))
    swatches, regions = {}, []
    for row, target in assignments:
        color = row['color']
        if color not in hue or target not in hue:
            return None
        x0, y0, x1, y1 = row['bbox_px']
        tile = pixels[y0:y1, x0:x1]
        hsv = cv2.cvtColor(tile, cv2.COLOR_RGB2HSV)
        distance = (hsv[:,:,0].astype('int32') - hue[color] + 90) % 180 - 90
        mask = (abs(distance) <= 18) & (hsv[:,:,1] >= 52) & (hsv[:,:,2] >= 32)
        if mask.mean() < .04:
            return None
        # Measure hue on the circle around each source color. Red straddles 0/179.
        swatches[color] = (hue[color] + int(np.median(distance[mask]))) % 180
        regions.append((tile, hsv, mask, color, target))
    for tile, hsv, mask, color, target in regions:
        shift = swatches[target] - swatches[color]
        hsv[:,:,0][mask] = (hsv[:,:,0][mask].astype('int32') + shift) % 180
        tile[mask] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)[mask]
    return Image.fromarray(pixels)


def repair(image, layout, report, edit_crop):
    items, rows = layout['objects'], report['observations']
    counts = report['counts']
    if report['status'] != 'mismatch':
        return None, 'insufficient_evidence'
    # Two correctly identified colors in reversed order can be corrected without inference.
    if len(items) == len(rows) == 2 and len(layout['relations']) == 1 and all(counts[g['id']] == g.get('count', 1) == 1 for g in items):
        edge = layout['relations'][0]
        groups = {g['id']: g for g in items}
        a, b = [next(r for r in rows if _matches(groups[edge[k]], r)) for k in ('subject','target')]
        if a['label'] == b['label'] and _ordered(b['bbox_px'], edge['relation'], a['bbox_px']):
            changed = _paint_colors(image, [(a,b['color']), (b,a['color'])])
            if changed is not None:
                return changed, 'local_recolor'
    missing = [g for g in items for _ in range(max(0, g.get('count', 1) - counts[g['id']]))]
    extras = _unexpected_objects(items, rows)
    for g in items:
        if 'count' in g:
            matches = [r for r in rows if _matches(g, r)]
            extras.extend(matches[g['count']:])
    w, h = image.size
    if len(extras) == 1 and len(missing) <= 1:
        row = extras[0]
        x0, y0, x1, y1 = row['bbox_px']
        padx, pady = max(8,(x1-x0)//8), max(8,(y1-y0)//8)
        roi = (max(0,x0-padx), max(0,y0-pady), min(w,x1+padx), min(h,y1+pady))
        keep = [r for r in rows if r is not row]
        instruction = 'Remove the visible extra object and restore the surrounding background.'
        if missing:
            instruction = 'Replace the foreground object with one ' + missing[0]['color'] + ' ' + missing[0]['label']
    elif len(missing) == 1 and not extras:
        g = missing[0]
        keep = rows
        candidates = [(0,0,w//2,h), (w-w//2,0,w,h), (0,0,w,h//2), (0,h-h//2,w,h)]
        def fits(box):
            for edge in layout['relations']:
                for other in items:
                    anchors = [r['bbox_px'] for r in rows if _matches(other,r)]
                    if edge['subject'] == g['id'] and edge['target'] == other['id'] and not all(_ordered(box,edge['relation'],b) for b in anchors):
                        return False
                    if edge['target'] == g['id'] and edge['subject'] == other['id'] and not all(_ordered(b,edge['relation'],box) for b in anchors):
                        return False
            return True
        roi = next((box for box in candidates if fits(box) and not any(_overlap(box,r['bbox_px']) for r in keep)), None)
        instruction = 'Add exactly one ' + g['color'] + ' ' + g['label'] + ' in this area, matching the lighting and scale.'
    else:
        return None, 'no_isolated_region'
    if (not roi or (roi[2]-roi[0])*(roi[3]-roi[1]) > w*h//2 or any(_overlap(roi,r['bbox_px']) for r in keep)):
        return None, 'no_isolated_region'
    edited = edit_crop(image.crop(roi), instruction)
    corrected = image.convert('RGB').copy()
    corrected.paste(edited.resize((roi[2]-roi[0],roi[3]-roi[1]), Image.Resampling.LANCZOS), roi[:2])
    return corrected, 'crop_edit'


def _overlap(a,b):
    return min(a[2],b[2]) > max(a[0],b[0]) and min(a[3],b[3]) > max(a[1],b[1])


def verify_output(path, layout, model, cancel, edit_crop, status):
    source_hash = sha256(path.read_bytes()).hexdigest()
    evidence = {'original_file': path.name, 'original_sha256': source_hash, 'requested': layout,
                'checks': [], 'repair': 'none'}
    selected = path
    try:
        with Image.open(path) as source:
            if source.width * source.height > 16 * 1024 * 1024 or getattr(source, 'is_animated', False):
                raise ValueError('unsupported raster')
            image = source.convert('RGB')
        status('VisFunc 正在核验原图的物体数量和位置…')
        first = assessment(image, layout, model, cancel)
        evidence['checks'].append(first)
        if first['status'] == 'mismatch':
            status('正在定位可单独修正的区域…')
            changed, evidence['repair'] = repair(image, layout, first, edit_crop)
            if changed is not None:
                status('VisFunc 正在重新核验局部修正版…')
                second = assessment(changed, layout, model, cancel)
                evidence['checks'].append(second)
                if second['status'] == 'verified':
                    selected = path.with_name(path.stem + '-corrected.png')
                    changed.save(selected)
        evidence['verified'] = evidence['checks'][-1]['status'] == 'verified'
    except RequestCancelled:
        raise
    except (HTTPException, OSError, ValueError, KeyError, TypeError, ToolFailure) as exc:
        evidence.update(verified=False, error='核验或局部修正未完成（' + type(exc).__name__ + '）。')
    evidence['selected_file'] = selected.name
    evidence['selected_sha256'] = source_hash if selected == path else sha256(selected.read_bytes()).hexdigest()
    return selected, evidence


def summary(report, destination, *, reference=None):
    selected = report['selected_file']
    checks = report['checks']
    check = (checks[-1] if selected != report['original_file'] else checks[0]) if checks else {}
    positions = '、'.join(f"{obj['color']} {obj['label']} {obj['bbox_px']}"
                         for obj in check.get('observations', []) if obj['corroborated'])
    requested = report['requested']
    checks_requested = ['精确数量' if all('count' in g for g in requested['objects']) else '指定物体']
    if requested.get('relations'):
        checks_requested.append('空间关系')
    outcome = '与'.join(checks_requested) + ('已通过核验' if report['verified'] else '未通过核验')
    total = sum(bool(obj['corroborated']) for obj in check.get('observations', []))
    differences = []
    if check.get('status') == 'mismatch':
        for group in requested['objects']:
            if 'count' in group:
                actual = check['counts'][group['id']]
                delta = actual - group['count']
                if delta:
                    differences.append(f"{group['color']} {group['label']} 要求 {group['count']}，实测 {actual}，"
                                       f"{'多' if delta > 0 else '少'} {abs(delta)}")
    details = '。'.join(differences)
    source = f'{selected}（{reference}）' if reference else f'{destination}/{selected}'
    return f"{outcome}。{details + '。' if details else ''}已复核 {total} 个可见物体：{positions or '无可靠位置'}。文件 {source}。"
