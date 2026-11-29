"""Work delivery checks. Only the desktop host can bind a check to a tool receipt."""
import copy
import json
import re
from pathlib import Path

from revon.secrets import redact

EDIT = 'keystone_remove_extra_image_object'
RESTORE = 'keystone_restore_selection_pixel'
LAYOUT = 'keystone_inspect_image_layout'
PIXELS = 'keystone_verify_selection_pixels'
DIGEST = 'keystone_file_fingerprint'
READ_ONLY_OBSERVERS = frozenset(('visual', name) for name in
                                ('file_fingerprint', 'verify_selection_pixels', 'inspect_image_layout', 'view_image', 'read_pdf'))
PRESERVE = re.compile(r'保留|保持|不变|不动|别动|不[得要]?[改动]|不能改|不覆盖|维持原样|未变|未改变|没变|unchanged|\b(?:keep|preserve|retain)\b|do not (?:modify|overwrite|change)', re.I)
FOLLOW = re.compile(r'^(?:请|现在|接下来|再|然后|那就|\s)*(?:继续|接着|补验|沿用|对同一|核验刚才|再核验|复核刚才|上一轮|上次的|同一张|resume\b|continue\b|verify the same\b)', re.I)
IMAGE_EDIT = re.compile(r'(?:移除|去掉|去除|删除|擦除|remove|erase).{0,34}(?:船|物体|对象|boat|object|左下|右下|左上|右上)|局部(?:修图|移除)|local image edit', re.I)
SPLIT = re.compile(r'[，,。；;！!\n]|(?<=\.)\s+(?=[A-Z])')
FILE = re.compile(r'(?:\x60([^\x60\n]+\.[\w]{1,12})\x60|(?<![\w/])([a-zA-Z0-9_./\\-]+\.[a-zA-Z][a-zA-Z0-9]{0,10})(?!\w))')
NO_GENERATE = re.compile(r'(?:不|勿|别|禁止|避免|无需).{0,9}(?:生成|提交|重绘)整图|(?:不|勿|别|禁止|避免).{0,6}整图(?:生成|重绘)|(?:no|without|never|do not).{0,12}(?:regenerat|full.image)', re.I)
COLORS = dict(红='red', 蓝='blue', 绿='green', 黄='yellow', 橙='orange', 紫='purple', 粉='pink')
NUMBERS = dict(zip('一二三四五六七八', range(1, 9)))
DIRECTIONS = dict(左='left_of', 右='right_of', 上='above', 下='below')
COLOR = '[' + ''.join(COLORS) + ']'
PAIR_COUNT = re.compile(rf'({COLOR})(?:色|船|和|、)*({COLOR})(?:色|两色|折纸船|船)*各([一二三四五六七八1-8])(艘|个|只)')
PAIR_POSITION = re.compile(rf'({COLOR})[^，,；;]{{0,10}}?(?:在|位于)({COLOR})[^，,；;]{{0,7}}?([左右上下])')

# Treat an explicit positive instruction as a narrowing of a failed edit. A
# coordinate appearing in a question, negation, or audit alone grants no write.
PIXEL_COMMAND = re.compile(
    r'(?:^|[。；;！!\n，,])\s*(?:请|现在|只|仅|仅仅|仅需|只需)*(?:把|将)\s*'
    r'(?:修正版(?:中|的)?|坐标(?:为)?|位于|\s)*[（(]\s*(\d{1,6})\s*[,，]\s*(\d{1,6})\s*[)）]'
    r'\s*(?:处|的|这|个|单|一|\s)*像素(?:值)?(?:恢复|还原)(?:为|成|到)原图(?:中|对应|的|像素|数|值)*'
    r'(?=\s*(?:[。；;！!\n，,]|$))')


def layout_checks(clause):
    count = PAIR_COUNT.search(clause)
    if count:
        a, b, n, unit = count.groups()
        yield {'kind': 'counts', 'colors': [COLORS[a], COLORS[b]], 'count': NUMBERS.get(n) or int(n),
               'boats': unit == '艘'}
    edge = PAIR_POSITION.search(clause)
    if edge:
        a, b, direction = edge.groups()
        yield {'kind': 'relation', 'colors': [COLORS[a], COLORS[b]], 'relation': DIRECTIONS[direction]}


def conditions(text, editing):
    requirements = []
    for clause in SPLIT.split(text):
        clause = clause.strip()
        if not clause:
            continue
        kinds = []
        if editing:
            if re.search(r'(?:选区|掩膜)(?:掩膜)?(?:以)?外|outside the (?:mask|selection)', clause, re.I):
                kinds.append('outside')
            for predicate in layout_checks(clause):
                requirements.append({**predicate, 'text': str(redact(clause))})
            if PRESERVE.search(clause):
                if '原图' in clause or 'original image' in clause.lower():
                    kinds.append('original')
                if '位置' in clause or 'positions' in clause.lower():
                    kinds.append('positions')
            if NO_GENERATE.search(clause):
                kinds.append('local')
        if PRESERVE.search(clause) and not kinds:
            paths = [a or b for a, b in FILE.findall(clause)]
            kinds = ['file:' + p for p in paths] or ['other']
        for kind in kinds:
            requirements.append({'kind': kind, 'text': str(redact(clause))})
    return requirements


def open_checks(messages):
    users = [m for m in messages if m.role == 'user']
    if not users:
        return None
    current = users[-1]
    if current.work_checks is not None:
        return current.work_checks or None
    text = current.user_text or current.content
    if not isinstance(text, str):
        return None
    previous = users[-2].work_checks if len(users) > 1 else None
    points = PIXEL_COMMAND.findall(text)
    point = [int(n) for n in points[0]] if len(points) == 1 else None
    if previous:
        source = previous.get('source_path')
        references_source = source and source in text
        review = previous.get('last_review', [])
        pending = not review or any(not r.get('verified') for r in review)
        same_task = FOLLOW.search(text) or references_source or (point and previous.get('last_pixel_failure')) or (
            pending and re.search(r'刚才|上一步|该文件|其余|剩下|这张|the remaining|previous task', text, re.I))
        if not same_task or re.search(r'新任务|另一个任务|重新开始|start over|new task', text, re.I):
            previous = None
    data = copy.deepcopy(previous) if previous else {}
    data.pop('pixel_request', None)
    data.pop('pixel_error', None)
    if point and data.get('editing') and data.get('edit') and data.get('last_pixel_failure'):
        data['pixel_request'] = point
    editing = bool(data.get('editing') or IMAGE_EDIT.search(text))
    data.pop('request_frame', None)
    data.pop('last_review', None)
    rows = data.get('requirements', [])
    for row in conditions(text, editing):
        if data.get('pixel_request') and row['kind'] == 'other' and re.fullmatch(
                r'(?:其他|其余|其它)(?:所有)?像素(?:都|全部|均)?(?:保持)?不变', row['text']):
            continue
        if row not in rows:
            rows.append(row)
    if data.get('pixel_request'):
        requirement = {'kind': 'pixel', 'point': point, 'text': f'只恢复 ({point[0]}, {point[1]}) 到原图像素值'}
        if requirement not in rows:
            rows.append(requirement)
    if not rows:
        return None
    if editing and not previous:
        paths = [a or b for a, b in FILE.findall(text)]
        image_paths = [p for p in paths if Path(p).suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}]
        if len(image_paths) == 1:
            data['source_path'] = image_paths[0]
        region = re.search(r'(?:移除|去掉|去除|擦除|删除)(?:位于|在)?(左下|右下|左上|右上)', text)
        if region:
            data['region'] = {'左下': 'bottom_left', '右下': 'bottom_right',
                              '左上': 'top_left', '右上': 'top_right'}[region[1]]
    data.update(requirements=rows, editing=editing)
    last_user = max(i for i, m in enumerate(messages) if m.role == 'user')
    restore_legacy_receipts(data, messages[last_user + 1:])
    current.work_checks = data
    return data


def restore_legacy_receipts(state, tail):
    """Older transcripts hold real tool calls, but no pre-edit file fingerprints."""
    pending = {}
    for message in tail:
        if message.role == 'assistant':
            for call in message.tool_calls or ():
                fn = call.get('function') or {}
                if fn.get('name') == EDIT:
                    pending[call.get('id')] = fn.get('arguments')
                if fn.get('name') in ('keystone_generate_image', 'keystone_comfyui_run'):
                    state['generation_attempted'] = True
                for row in state['requirements']:
                    if row['kind'].startswith('file:'):
                        state.setdefault('baseline', {}).setdefault(row['kind'][5:], None)
        if message.role == 'tool' and message.tool_call_id in pending:
            raw_args = pending.pop(message.tool_call_id)
            try:
                args, result = json.loads(raw_args), json.loads(message.content)
                if result.get('ok'):
                    record_edit(state, args, result)
                    if not state.get('edit'):
                        state['edit_pending'] = True
                elif result.get('meta', {}).get('execution_state') != 'not_started':
                    state['edit_pending'] = True
            except (KeyError, ValueError, TypeError, IndexError, AttributeError):
                state['edit_pending'] = True
    if pending:
        state['edit_pending'] = True


def check_action(state, name, arguments):
    kinds = {row['kind'] for row in state['requirements']}
    if state.get('editing') and 'local' in kinds and name in {'keystone_generate_image', 'keystone_comfyui_run'}:
        raise PermissionError('用户限定局部编辑，不能提交整图生成。')
    if name != EDIT or not state.get('editing'):
        return
    if state.get('edit'):
        raise PermissionError('该局部修改已成功，直接核验已保存的修正版：' + state['edit']['target'])
    if state.get('edit_pending'):
        raise PermissionError('已有未确认的编辑，请只读检查输出。')
    if state.get('source_path'):
        actual, expected = Path(str(arguments.get('path', ''))), Path(state['source_path'])
        if actual != expected and (expected.is_absolute() or not actual.is_absolute() or
                                   actual.parts[-len(expected.parts):] != expected.parts):
            raise PermissionError('工具输入与用户指定的原图不匹配。')
    if state.get('region') and arguments.get('region') != state['region']:
        raise PermissionError('局部编辑区域与用户指定的位置不匹配。')


def record_edit(state, arguments, result):
    if state is None or not state['editing'] or not result.get('ok'):
        return
    report = result.get('object_report') or {}
    files = result.get('files') or []
    if report.get('repair') != 'local_removal' or not report.get('verified') or len(files) != 1:
        return
    kept = report.get('kept_in_place')
    if kept is None and len(report.get('checks', [])) == 2:
        from .image_removal import _kept_in_place
        before, after = report['checks']
        original = before.get('observations', [])
        survivors = [r for r in original if r.get('bbox_px') != report.get('removed_bbox_px')]
        kept = len(survivors) + 1 == len(original) and _kept_in_place(survivors, after)
    state['edit'] = {'source': report.get('original_path', arguments['path']), 'target': files[0], 'mask': report['mask_path'],
                     'before': report['original_sha256'], 'after': report['selected_sha256'],
                     'mask_hash': report['aligned_mask_sha256'], 'requested': report['requested'],
                     'check': report['checks'][-1], 'kept': kept is True,
                     'region': arguments.get('region'), 'group': arguments.get('group')}


def bind_audit(state, result, arguments=None):
    edit = state.get('edit')
    a = result.get('pixel_audit') or {}
    if not edit:
        return None
    # Pre-contract edit receipts stored a workspace-relative input. The verifier
    # opens that exact input and returns its absolute path and original digest.
    source, expected = Path(a.get('source', '')), Path(edit['source'])
    source_matches = source == expected or (arguments and Path(arguments.get('source', '')) == expected
                                            and source.is_absolute() and not expected.is_absolute()
                                            and bool(expected.parts) and source.parts[-len(expected.parts):] == expected.parts)
    if not (source_matches and result.get('ok') and a.get('source_sha256') == edit['before']
            and a.get('mask_sha256') == edit['mask_hash'] and Path(a.get('target', '')) == Path(edit['target'])
            and Path(a.get('mask', '')) == Path(edit['mask'])):
        return None
    current = a.get('target_sha256')
    outside, different = a.get('outside_pixels'), a.get('different_pixels')
    if (type(outside) is not int or type(different) is not int or not 0 <= different <= outside
            or not isinstance(current, str) or not current):
        return None
    receipt = {'outside': outside, 'different': different}
    if current != edit['after']:
        if not re.fullmatch('[0-9a-f]{64}', current):
            return None
        receipt['changed_target_sha256'] = current
    if different:
        receipt['coordinates'] = [(p['x'], p['y']) for p in a.get('differences', [])[:16]
                                  if isinstance(p, dict) and type(p.get('x')) is int and type(p.get('y')) is int]
    return receipt


def check_rows(state, audit, files):
    edit = state.get('edit') or {}
    # Layout and survivor positions belong to the original edit result. The
    # mask comparison is a new observation of the current file at that path.
    stale = (audit or {}).get('changed_target_sha256')
    measured = audit is not None and 'different' in audit
    check = {} if stale else edit.get('check', {})
    observed = check.get('observations', [])
    groups = {g['id']: g['color'] for g in edit.get('requested', {}).get('objects', [])}
    relations = {(groups.get(e.get('subject')), e.get('relation'), groups.get(e.get('target')))
                 for e in check.get('relations', []) if e.get('satisfied')}
    values = {'original': '原图 SHA-256 与编辑前一致' if measured else '',
              'outside': f"实际掩膜外 {audit['outside']} 像素，差异 0" if measured and audit['different'] == 0 else '',
              'positions': '保留物体的位置已与原图核对' if measured and not stale and edit.get('kept') else '',

              'local': '已执行局部移除' if edit and not state.get('generation_attempted') else ''}
    if values['local'] and state.get('pixel_request') and edit.get('pixel_change'):
        values['local'] = '沿用上一轮移除结果，本轮仅恢复指定像素'
    rows = []
    for row in state['requirements']:
        kind = row['kind']
        proof = values.get(kind)
        if kind == 'pixel' and measured and not stale:
            change = edit.get('pixel_change') or {}
            if change.get('point') == row['point'] and change.get('output_sha256') == edit.get('after'):
                proof = f"全图仅此点变化，RGBA {change['before']} → {change['after']}"
        if audit and kind == 'counts':
            selected = [r for r in observed if r.get('color') in row['colors'] and r.get('corroborated')]
            if (all(sum(r['color'] == c for r in selected) == row['count'] for c in row['colors'])
                    and (not row['boats'] or all(re.search(r'船|boat|ship', r.get('label', ''), re.I) for r in selected))):
                proof = f"VisFunc 分别识别到 {row['count']} 个"
        if audit and kind == 'relation':
            first, second = row['colors']
            if (first, row['relation'], second) in relations:
                proof = 'VisFunc 已在修正版核对相对位置'
        if kind.startswith('file:'):
            path = kind[5:]
            if files.get(path) and files[path] == state.get('baseline', {}).get(path):
                proof = f'{path} 编辑前后 SHA-256 一致'
        detail = proof or '缺少匹配的工具证据'
        if kind == 'outside' and measured and audit['different']:
            detail = f"实际掩膜外 {audit['outside']} 个像素中有 {audit['different']} 个不同"
            points = '、'.join(f'({x}, {y})' for x, y in audit.get('coordinates', []))
            if points:
                detail += '，从左上角起的差异坐标：' + points
        elif stale and kind in ('counts', 'positions', 'relation'):
            detail = '原布局回执对应修改前的版本'
        status = 'verified' if proof else 'unverified'
        if kind == 'outside' and measured and audit['different']:
            status = 'failed'
        rows.append({'condition': row['text'], 'verified': bool(proof), 'status': status, 'evidence': detail})
    if stale:
        rows.append({'condition': '修正版与编辑回执对应', 'verified': False, 'status': 'failed',
                     'evidence': f"SHA-256 已变化（{edit['after'][:12]} → {stale[:12]}），旧回执已失效"})
    return rows


def final_text(state, rows):
    if any(r['status'] == 'failed' for r in rows):
        heading = '验收未通过。'
    else:
        heading = '逐项核验' if all(r['verified'] for r in rows) else '以下是本轮核验结果，仍有条件未确认。'
    lines = [heading]
    if state.get('edit'):
        lines.append('修正版：' + state['edit']['target'])
    labels = {'verified': '已验证', 'failed': '未通过', 'unverified': '未验证'}
    for row in rows:
        lines.append(f"- {labels[row['status']]} · {row['condition']}（{row['evidence']}）")
    return '\n'.join(lines)
