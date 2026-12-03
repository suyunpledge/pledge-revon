"""Work chat tool boundary; no UI, permission grants or automatic retries."""
import json
from revon import toolwire
from revon.secrets import redact
from revon.decisions import NAME as QUESTION_TOOL


def completed_tool_checkpoint(messages):
    """Return the last complete native batch backed by gateway or desktop receipts."""
    start = len(messages)
    while start and messages[start - 1].role == 'tool':
        start -= 1
    if not start or start == len(messages) or messages[start - 1].role != 'assistant':
        return []
    calls = messages[start - 1].tool_calls
    if not isinstance(calls, list) or len(calls) != len(messages) - start:
        return []
    seen, checkpoint = set(), []
    for call, reply in zip(calls, messages[start:]):
        identifier = reply.tool_call_id
        if (not isinstance(call, dict) or not isinstance(identifier, str) or not identifier
                or identifier != call.get('id') or identifier in seen):
            return []
        seen.add(identifier)
        try:
            name = call['function']['name']
            args = json.loads(call['function']['arguments'])
            result = json.loads(reply.content)
            meta = result['meta']
            if not (result['ok'] is True and isinstance(meta, dict) and meta.get('execution_state') == 'completed'
                    and isinstance(name, str) and isinstance(args, dict)):
                return []
        except (KeyError, TypeError, ValueError):
            return []
        gateway = (meta.get('authorization') == 'allow' and
                   all(isinstance(meta.get(k), str) and meta[k] for k in ('action_id', 'request_digest')))
        decision = (name == QUESTION_TOOL and reply.decision_state == 'answered'
                    and meta.get('source') in ('user', 'planning_model', 'current_model'))
        if not (gateway or decision):
            return []
        checkpoint.append((name, args, result))
    return checkpoint


def prepare_calls(rows, *, model=""):
    """Validate the complete native batch before dispatching any call."""
    if not isinstance(rows, list):
        raise ValueError('Tool calls must be a list')
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('function'), dict):
            raise ValueError('Invalid tool call function')
    message = {'tool_calls': rows}
    calls = toolwire.parse_tool_calls(message, model=model)
    normalized = toolwire.normalize_native_calls([c.to_raw() for c in calls], 'openai')
    return toolwire.replay_assistant_message(message, '', normalized, 'openai')['tool_calls']


def invoke(args, dispatch):
    """A lost/malformed receipt is unknown, never a safely retryable failure."""
    try:
        json.dumps(args, allow_nan=False)
        valid = isinstance(args, dict) and not args.get('_truncated') and '_raw' not in args
    except (TypeError, ValueError, RecursionError):
        valid = False
    if not valid:
        return {'ok': False, 'error': '参数不完整，请重新生成完整 JSON 对象。',
                'meta': {'execution_state': 'not_started', 'error_code': 'invalid_arguments'}}
    try:
        response = dispatch()
        if not isinstance(response, dict) or type(response.get('ok')) is not bool:
            raise ValueError('工具返回值缺少布尔 ok')
        response = json.loads(json.dumps(response, allow_nan=False))
        meta = response.get('meta')
        if meta is not None and not isinstance(meta, dict):
            raise ValueError('工具返回值 meta 必须是对象')
        response['meta'] = meta or {}
        response['meta'].setdefault('execution_state', 'completed' if response['ok'] else 'unknown')
        if response['meta']['execution_state'] == 'unknown':
            response['ok'] = False
        return redact(response)
    except Exception as exc:
        return {'ok': False, 'error': redact(f'{type(exc).__name__}: {exc}'),
                'meta': {'execution_state': 'unknown', 'error_code': 'tool_outcome_unknown',
                         'run_id': getattr(exc, 'run_id', ''), 'action_id': getattr(exc, 'action_id', '')}}
