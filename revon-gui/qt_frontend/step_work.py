"""Build stable Step 3.7 Work requests without sharing any state between sessions."""

from dataclasses import replace
import json

from revon import decisions, stepfun


def enabled(provider):
    return bool(provider and provider.get('adapt', True) and provider.get('model') == 'step-3.7-flash'
                and stepfun.plan_model(provider.get('baseURL', ''), provider['model'], provider.get('wire', 'openai')))


_AUDIT_FIELDS = frozenset(('action_id', 'request_digest', 'event_id', 'run_id', 'parent_run_id', 'task_id',
                           'protocol_version'))
# Some other read-only tools return IDs that act as user-facing handles. Only
# project gateway file observations, never writes, MCP responses or approvals.
_READS = frozenset('keystone_' + n for n in ('read_file', 'read_range', 'list_dir', 'file_outline',
                                               'grep', 'find_files', 'artifact_read', 'artifact_grep'))


def _canonical(value):
    """Canonical JSON object keys; preserve arrays, including ordered examples and defaults."""
    if isinstance(value, dict):
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


def _describe_button_call(fn):
    """Edit only the detached Step wire schema, including the follow-up shape."""
    fields = fn.get('parameters', {}).get('properties', {})
    if 'expect' not in fields:
        return
    fn['description'] = ('操作已授权窗口中的控件，使用最新观察中的引用。普通按钮只传 observation_id、ref 和 action="click"，省略 expect。'
                         '点击是动作，不能用作状态。按钮派发后检查回执，结果不明时不要重试。'
                         '复选框、选择项和菜单会自动读回。type_text 替换整个输入值。')
    for props in (fields, fields.get('then', {}).get('items', {}).get('properties', {})):
        if 'expect' in props and 'state' in props['expect'].get('properties', {}):
            props['expect']['description'] = (
                '可选，仅用于明确可验证的结果。普通按钮省略整个字段。'
                '只有 appeared/disappeared 需要 name，填写将出现或消失的控件名。')
            props['expect']['properties']['state']['description'] = '仅选枚举中的可观察状态，不填动作或其过去式。'


def button_observation(grant, response):
    """Keep only the ordinary buttons from a successful live background read."""
    if not grant or not response.get('ok') or response.get('meta', {}).get('execution_state') != 'completed':
        return None
    try:
        view = json.loads(response['content'])
        if (view.get('input_mode') != 'background' or not isinstance(view.get('observation_id'), str)
                or not view['observation_id']):
            return None
        rows = view['state']['elements']
        if len({row['ref'] for row in rows}) != len(rows):
            return None
        buttons = {row['ref']: row.get('name') for row in rows
                   if row.get('class') == 'button' and row.get('actions') == ['click']
                   and row.get('enabled', True) is True
                   and not {'checked', 'selected', 'expand_state'}.intersection(row)}
        return grant, view['observation_id'], buttons
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return None


def adapt_button_click(args, grant, observed):
    """A redundant action echo is not evidence. Never weaken an intermediate step."""
    if (not observed or not isinstance(args, dict) or observed[0] != grant
            or args.get('observation_id') != observed[1]):
        return args
    tail = args.get('then')
    if 'then' in args and (not isinstance(tail, list) or not tail):
        return args
    step = tail[-1] if tail else args
    if not isinstance(step, dict) or step.get('action') != 'click':
        return args
    ref, expect = step.get('ref'), step.get('expect')
    if (not isinstance(ref, str) or ref not in observed[2] or not isinstance(expect, dict)
            or expect.get('state') != 'clicked' or set(expect) - {'state', 'name'}):
        return args
    if 'name' in expect and (not isinstance(expect['name'], str) or not expect['name'].strip()
                             or expect['name'] != observed[2][ref]):
        return args
    plain = {k: v for k, v in step.items() if k != 'expect'}
    return {**args, 'then': [*tail[:-1], plain]} if tail else plain


def catalog(rows, local):
    """Project the *current*, permission-filtered tools. Never reuse another session's rows."""
    native, extensions, readers = [], [], set()
    for row in rows or ():
        wire = _canonical({k: v for k, v in row.items() if k != 'x-keystone-meta'})
        fn = wire['function']
        name = fn['name']
        if name == 'computer_act' and name in local:
            target = local[name][1]
            if isinstance(target, tuple) and len(target) == 3 and target[:2] == ('service', name) and target[2]:
                _describe_button_call(fn)
        meta = row.get('x-keystone-meta') or {}
        if name in _READS and name not in local and isinstance(meta, dict) and meta.get('read_only') is True:
            readers.add(name)
        # The full decision policy, including credentials and approvals, stays
        # in the system message. Checklist guidance lives on its own tool only.
        if name == decisions.NAME and name not in local and fn.get('description') == decisions.GUIDANCE:
            fn['description'] = 'Ask one question and wait for a decision before proceeding.'
        params = fn.get('parameters')
        required = params.get('required') if isinstance(params, dict) else None
        if isinstance(required, list) and all(isinstance(k, str) for k in required):
            params['required'] = sorted(required)
        # The desktop already sorts each set. Changes to local/MCP entries
        # should not disturb the gateway declarations or the built-in controls.
        (extensions if name in local else native).append(wire)
    return (native + extensions or None), readers


def _read_result(message):
    """Compact only completed gateway reads. Keep evidence, warnings and the native call ID."""
    if not isinstance(message.content, str) or '"request_digest"' not in message.content:
        return message
    try:
        result = json.loads(message.content)
    except (ValueError, RecursionError):
        return message
    if not isinstance(result, dict) or result.get('ok') is not True or result.get('error'):
        return message
    meta = result.get('meta')
    if (not isinstance(meta, dict) or meta.get('execution_state') != 'completed'
            or meta.get('authorization') != 'allow' or meta.get('error_code')
            or not meta.get('action_id') or not meta.get('request_digest')):
        return message
    result['meta'] = {k: v for k, v in meta.items() if k not in _AUDIT_FIELDS}
    if result['meta'].get('error_code') == '':
        del result['meta']['error_code']
    if result.get('error') == '':
        del result['error']
    return replace(message, content=json.dumps(result, ensure_ascii=False, separators=(',', ':')))


def repeated_reads(calls, checkpoint, readers):
    """Only coalesce an exact replay of the preceding audited, read-only batch."""
    if not checkpoint or len(checkpoint) != len(calls):
        return ()
    results = []
    for call, (name, args, result) in zip(calls, checkpoint):
        fn = call['function']
        if name not in readers or fn['name'] != name or result.get('error') or result['meta'].get('error_code'):
            return ()
        # All calls have gone through prepare_calls. Preserve types (False != 0)
        # and order-sensitive lists, even when the model regenerates IDs.
        if json.dumps(json.loads(fn['arguments']), sort_keys=True) != json.dumps(args, sort_keys=True):
            return ()
        results.append(result)
    return results


def model_messages(current, readers):
    """Leave saved messages, approvals, undo and resume checkpoints byte-for-byte intact."""
    if not readers:
        return current
    pending = set()
    projected = []
    for message in current:
        if message.role != 'tool':
            pending.clear()
        if message.role == 'assistant':
            for call in message.tool_calls or ():
                if not isinstance(call, dict) or not isinstance(call.get('function'), dict):
                    continue
                name, identifier = call['function'].get('name'), call.get('id')
                if (isinstance(name, str) and name in readers
                        and isinstance(identifier, str) and identifier):
                    pending.add(identifier)
        elif (message.role == 'tool' and isinstance(message.tool_call_id, str)
              and message.tool_call_id in pending):
            pending.remove(message.tool_call_id)
            message = _read_result(message)
        projected.append(message)
    return projected
