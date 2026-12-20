"""Plan several background actions in one turn; execute each through the normal policy path."""
import json

from .computer_effects import predict, validate_expectation

LIMIT = 6


def sequence_schema(spec):
    schema = spec.schema
    fields = {k:v for k,v in schema['properties'].items() if k != 'observation_id'}
    item = {'type':'object', 'properties':fields, 'required':['ref','action'], 'additionalProperties':False}
    return {**schema, 'properties':{**schema['properties'], 'then':{
        'type':'array', 'minItems':1, 'maxItems':LIMIT-1, 'items':item,
        'description':'Optional ordered follow-ups on distinct controls in this same observation. '
                      'Only continue on verified effects. Put unverified button invocations last. '
                      'Each action retains its own permissions, review and fresh readback.'}}}


def _check_step(step, state):
    if not isinstance(step, dict) or set(step) - {'ref','action','text','expect'}:
        raise ValueError('Each next step must be an action on an existing ref')
    row = next((r for r in state['elements'] if r['ref'] == step.get('ref')), None)
    if not row or step.get('action') not in row['actions']:
        raise ValueError('Control unavailable or unsupported operation')
    text = step.get('text', '')
    if (not isinstance(text, str) or len(text) > 10000 or '\0' in text
            or (step['action'] == 'type_text') != ('text' in step)):
        raise ValueError('Only type_text accepts and requires text')
    if 'expect' in step:
        validate_expectation(step['expect'], step['action'], row, state)
    return row


def _witness(step, view):
    """UIA hides editable values from public rows; compare their private witness too."""
    state, values = view
    ref = step['ref']
    row = next((r for r in state['elements'] if r['ref'] == ref), None)
    if not row or (step['action'] == 'type_text' and ref not in values):
        raise ValueError('Control or value witness is unavailable')
    return row, values.get(ref)


def run_sequence(args, current, execute):
    """Neither model text nor an event can supply a follow-up observation ID."""
    completed = []
    steps = []

    def stop(message, partial=None):
        result = partial or {'ok':False, 'error':message, 'meta':{
            'error_code':'sequence_stopped', 'execution_state':'not_started'}}
        meta = result['meta']
        if completed:
            meta['execution_state'] = 'unknown'
            result['error'] = f"已有 {len(completed)} 步返回，已停止后续操作。请核对结果，勿重放整组。 " + result['error']
        meta['sequence'] = {'completed':completed, 'planned':len(steps),
                            'stopped_at':min(len(completed)+1, len(steps) or 1)}
        return result

    tail = args.get('then')
    if not isinstance(tail, list) or not 1 <= len(tail) < LIMIT:
        return stop('Use one to five follow-up controls')
    steps = [{k:v for k,v in args.items() if k not in ('observation_id','then')}, *tail]
    obs_id = args.get('observation_id')
    first = current(obs_id)
    if not first:
        return stop('Observe the background window again')
    try:
        anchors = [_check_step(step, first[0]) for step in steps]
        if len({r['ref'] for r in anchors}) != len(steps):
            return stop('Do not repeat a control in one sequence')
        for step, row in zip(steps[:-1], anchors):
            if predict(step['action'], row) == 'invoke' and 'expect' not in step:
                return stop('An intermediate button needs a checkable effect')
        pending = [_witness(step, first) for step in steps]
    except ValueError as exc:
        return stop(str(exc))
    established = []
    for index, step in enumerate(steps):
        try:
            result = execute(dict(step, observation_id=obs_id))
        except Exception:
            # Never turn a lost response from an input into permission to replay it.
            return stop('', {'ok':False, 'error':'控件操作回执中断，请先核对状态。',
                             'meta':{'execution_state':'unknown','error_code':'computer_outcome_unknown'}})
        if not result.get('ok'):
            return stop('', result)
        effect = result['meta'].get('effect') or {}
        completed.append({'action':step['action'], 'verified':bool(effect.get('verified')),
                          'verification':result['meta'].get('verification'),
                          'event_hits':effect.get('event_hits', 0)})
        last = len(completed) == len(steps)
        if not last and not effect.get('verified'):
            return stop('The last effect is unconfirmed')
        # A final invoke may legitimately close or reset the form. All earlier
        # fields must have survived through the snapshot used to authorize it.
        op = predict(step['action'], anchors[index])
        if last and op == 'invoke':
            result['meta']['sequence'] = {'completed':completed, 'planned':len(steps)}
            return result
        try:
            obs_id = json.loads(result['content'])['observation_id']
        except (ValueError, TypeError, KeyError):
            return stop('Missing fresh observation')
        view = current(obs_id)
        if not view or view[0].get('document_ref') != first[0].get('document_ref'):
            return stop('Stale or revoked control observation')
        try:
            for ordinal, saved in established:
                try:
                    intact = _witness(steps[ordinal], view) == saved
                except ValueError:
                    intact = False
                if not intact:
                    completed[ordinal].update(verified=False, invalidated=True)
                    return stop(f'第 {ordinal+1} 步已核验的字段再次变化，请重新核对。')
            if last:
                result['meta']['sequence'] = {'completed':completed, 'planned':len(steps)}
                return result
            if op in ('value', 'toggle', 'selected'):
                established.append((index, _witness(step, view)))
            for future in range(index + 1, len(steps)):
                if _witness(steps[future], view) != pending[future]:
                    return stop('后续控件或已有填写内容发生变化，已保留当前内容。')
            _check_step(steps[index + 1], view[0])
        except ValueError as exc:
            return stop(str(exc))
