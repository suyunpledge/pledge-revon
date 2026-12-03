"""Persist an unanswered desktop decision as a complete native tool exchange."""
import json

from revon.decisions import NAME, normalize_question
from revon.secrets import redact
from revon_client import ChatMessage, GatewayError, GenerationCancelled


def _encode(result):
    return json.dumps(result, ensure_ascii=False)


def record_pending(messages, question_call):
    """Defer every other call: its arguments were generated before the answer."""
    assistant_index = len(messages) - 1
    for call in messages[assistant_index].tool_calls:
        pending = call['id'] == question_call['id']
        meta = {'execution_state': 'not_started'}
        reason = '问题尚未得到回答。' if pending else '请取得本批问题的答案后，再决定是否调用此工具。'
        reply = ChatMessage('tool', _encode({'ok': False, 'error': reason, 'meta': meta}),
                            tool_call_id=call['id'], decision_state='pending' if pending else '')
        messages.append(reply)
        if pending:
            placeholder = reply
    return assistant_index, question_call, placeholder


def _last_question(messages, state):
    """Look only at the terminal assistant batch, without crossing user turns."""
    start = len(messages)
    while start and messages[start - 1].role == 'tool':
        start -= 1
    if start == 0 or start == len(messages) or messages[start - 1].role != 'assistant':
        return None
    marked = [m for m in messages[start:] if m.decision_state == state and m.tool_call_id]
    if len(marked) != 1:
        return None
    reply, = marked
    batch = messages[start - 1].tool_calls
    if not isinstance(batch, list):
        return None
    calls = [c for c in batch
             if isinstance(c, dict) and c.get('id') == reply.tool_call_id]
    if len(calls) == 1:
        fn = calls[0].get('function')
        if isinstance(fn, dict) and fn.get('name') == NAME and isinstance(fn.get('arguments'), str):
            return start - 1, calls[0], reply
    return None


def pending_for_resume(messages):
    return _last_question(messages, 'pending')


def _answered(result):
    if not isinstance(result, dict) or result.get('ok') is not True:
        return False
    meta = result.get('meta')
    return (isinstance(meta, dict) and meta.get('source') in ('user', 'user_timeout', 'planning_model', 'current_model')
            and meta.get('execution_state') == 'completed'
            and isinstance(result.get('content'), str) and bool(result['content'].strip()))


def resolve(pending, messages, callback, cancel):
    index, call, reply = pending
    if cancel.is_set():
        raise GenerationCancelled('已停止等待决策。')
    if callback is None:
        raise GatewayError('此会话有一个待回答的问题。请启用提问工具后继续。')
    try:
        question = normalize_question(json.loads(call['function']['arguments']))
    except ValueError as exc:
        result = {'ok': False, 'error': str(exc), 'meta': {'execution_state': 'not_started'}}
    else:
        history = messages[:index]
        previous = _last_question(history, 'answered')
        result = None
        if previous:
            try:
                previous_question = normalize_question(json.loads(previous[1]['function']['arguments']))
                prior_result = json.loads(previous[2].content)
            except (TypeError, ValueError, RecursionError):
                pass
            else:
                if question == previous_question and _answered(prior_result):
                    result = prior_result
        if result is None:
            result = redact(callback(question, history, cancel))
        if not _answered(result):
            if cancel.is_set():
                raise GenerationCancelled('已停止等待决策。')
            error = result.get('error') if isinstance(result, dict) else None
            raise GatewayError(str(error or '没有收到决策回答。可点继续重新回答。'))
    reply.content = _encode(result)
    reply.decision_state = 'answered' if result['ok'] else ''
    return result
