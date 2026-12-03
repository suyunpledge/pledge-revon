"""One task clarification, answered by the host's selected respondent."""
import json

from .secrets import redact


NAME = 'ask_question'
GUIDANCE = ('When a missing preference or implementation choice materially changes the task, '
            'call ask_question on its own with one self-contained question. Wait for the answer before taking other actions. '
            'Include relevant facts and optional alternatives. An answer from the user or the designated '
            'decision model resolves this choice. Use it to continue without asking for the same choice again. '
            'Use the normal approval flow for permissions. Never ask for credentials.')
SCHEMA = {'type': 'function', 'function': {
    'name': NAME, 'description': GUIDANCE,
    'parameters': {'type': 'object', 'properties': {
        'question': {'type': 'string', 'description': 'The single decision needed to proceed.',
                     'minLength': 1, 'maxLength': 2000},
        'options': {'type': 'array', 'description': 'Optional suggested answers. Free text is allowed.',
                    'maxItems': 8, 'items': {'type': 'string', 'minLength': 1, 'maxLength': 300}}},
        'required': ['question'], 'additionalProperties': False}}}


USER_ANSWER_TIMED_OUT = object()


class DecisionCancelled(Exception):
    """The host closed a pending question without an answer."""


class _UnresolvedDecision(RuntimeError):
    """The respondent reported an unavailable fact or an incompatible constraint."""


def decision_mode(rows):
    config = next((r.get('config') or {} for r in rows if r.get('id') == 'planning'), {})
    mode = config.get('decisionMode', 'auto')
    if mode not in ('auto', 'user'):
        raise ValueError('请选择有效的决策模式。')
    return mode


def _text(value, limit, label):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f'{label}须为 1–{limit} 字的文本。')
    return value.strip()


def normalize_question(arguments):
    if not isinstance(arguments, dict) or set(arguments) - {'question', 'options'}:
        raise ValueError('问题参数只接受 question 和 options。')
    question = _text(arguments.get('question'), 2000, '问题')
    options = arguments.get('options', [])
    if not isinstance(options, list) or len(options) > 8:
        raise ValueError('建议答案最多 8 项。')
    choices = [_text(option, 300, '选项') for option in options]
    if len(set(choices)) != len(choices):
        raise ValueError('建议答案不能重复。')
    return {'question': question, 'options': choices}


def _model_answer(text, options):
    text = _text(text, 8000, '模型回答')
    if text in options:  # An exact option label is already unambiguous.
        return text
    if text.startswith('```') and text.endswith('```') and '\n' in text:
        text = text.split('\n', 1)[1][:-3].strip()
    result = json.loads(text)
    if isinstance(result, dict):
        if options and set(result) == {'choice'}:
            choice = result['choice']
            if type(choice) is int and 1 <= choice <= len(options):
                return options[choice - 1]
        if not options and set(result) == {'answer'}:
            answer = _text(result['answer'], 4000, '模型回答')
            if not answer.endswith(('?', '？')) and not any(
                    token in answer.casefold() for token in ('<tool_call', '<function=', '<invoke ')):
                return answer
        if set(result) == {'unresolved'}:
            reason = _text(result['unresolved'], 4000, '原因')
            raise _UnresolvedDecision('模型无法根据已有信息决策：' + redact(reason))
    raise ValueError('模型没有给出有效的决策答案。')


def resolve_decision(arguments, *, mode, task, ask_user, ask_model, recent_requests=()):
    question = normalize_question(arguments)
    if mode == 'user':
        answer = ask_user(question['question'], question['options'])
        if answer is None:
            raise DecisionCancelled('已取消回答')
        if answer is USER_ANSWER_TIMED_OUT:
            origin = {'source': 'user_timeout'}
            return {'ok': True, 'content': json.dumps({**origin, 'answer': '',
                    'guidance': '用户在五分钟内未回答。请结合原任务自行判断，继续可执行的步骤，无须重复提问。需要授权的操作仍须单独审批。'},
                    ensure_ascii=False), 'meta': {**origin, 'execution_state': 'completed'}}
        origin = {'source': 'user'}
    elif mode == 'auto':
        # Include the user's task, never the executor's full tool history or attachments.
        brief = str(task or '')
        if len(brief) > 6000:
            brief = brief[:3000] + '\n…\n' + brief[-3000:]
        context = {'task': brief}
        if recent_requests:
            context['earlier_user_requests'] = [text[:600] for text in recent_requests[-3:]]
        options = question['options']
        contract = ('从候选项选一个最合适的，返回 {"choice":序号}，序号从 1 开始。'
                    if options else '自行作出具体决定，返回 {"answer":"你的简短回答"}。')
        system = ('你是被委托作答的决策者。执行助手已经把问题交给你，正在等待你的决定。'
                  '背景中的“先询问”“创建文件”等是给执行助手的任务，仅用于理解取舍。'
                  '先判断是在制定一个新选择，还是在核实一个已经存在的事实。'
                  '命名、选格式、给新作品定风格等都属于制定选择。没有偏好、没有示例或没有额外材料，'
                  '正表示选择权交给你；满足明确约束即可。多个候选同样可行就选第一项。'
                  '只有用户明确要求匹配既有事实时，才需要获取相应证据。'
                  '例如“给活动选一个代号”可以立刻定；“查出活动原先登记的代号”才需要登记记录。'
                  '不得额外假设有匹配画面、现实属性或猜测用户个人喜好的要求。'
                  '只能输出决定，不能再向用户或工具提问、执行操作或授予权限。'
                  '如果确实缺少核实明确事实所需的信息，或决定违反已知硬性条件，返回 {"unresolved":"原因"}。')
        prompt = ('任务背景（供参考）\n' + json.dumps(context, ensure_ascii=False)
                  + '\n现在请你回答这个问题：' + question['question'])
        if options:
            prompt += '\n候选项：' + json.dumps(dict(enumerate(options, 1)), ensure_ascii=False)
        prompt += '\n' + contract + '只输出一个 JSON 对象。'
        for attempt in range(2):
            raw, source, model = ask_model([{'role': 'system', 'content': system},
                                            {'role': 'user', 'content': prompt}])
            if source not in ('planning_model', 'current_model'):
                raise ValueError('决策模型来源无效。')
            try:
                answer = _model_answer(raw, options)
                break
            except _UnresolvedDecision:
                if attempt or not options:
                    raise
                prompt += ('\n请复核：用户明确要求核实什么既有事实？如果只是要制定一个新的选择，'
                           '你有权选择，多个方案同样可行就取第一项。只有任务明确要求的事实确实缺失时才返回 unresolved。')
            except ValueError:
                if attempt:
                    raise ValueError('决策模型连续两次未给出有效回答。') from None
                prompt += '\n上次回复格式无效。请现在直接作决定。' + contract
        origin = {'source': source, 'model': model}
    else:
        raise ValueError('请选择有效的决策模式。')
    answer = redact(_text(answer, 4000, '回答'))
    return {'ok': True, 'content': json.dumps({**origin, 'answer': answer}, ensure_ascii=False),
            'meta': {**origin, 'execution_state': 'completed'}}
