"""Present native background receipts to the desktop user."""

_ACTIONS = {'observe': '读取控件', 'page': '读取下一页', 'type_text': '填写', 'click': '执行',
            'expand': '展开', 'collapse': '收起', 'act': '后台操作'}
_ROLES = {'edit': '输入框', 'button': '按钮', 'checkbox': '复选框', 'radio_button': '单选按钮',
          'list_item': '列表项', 'menu_item': '菜单项', 'combobox': '下拉框', 'tab_item': '标签页'}
_EVIDENCE = {'named_effect_readback': '已核实预期控件变化',
             'value_readback': '已读回填写的值', 'toggle_readback': '已读回勾选状态',
             'select_readback': '已读回选中状态', 'expand_readback': '已读回展开状态',
             'collapse_readback': '已读回收起状态', 'already_in_state': '原状态已满足，跳过派发',
             'dispatched_with_post_observation': '已派发，业务结果待核对'}
_PHASES = {'queue': '等待', 'validate': '检查引用', 'approval': '审批', 'revalidate': '复核控件',
           'dispatch_readback': '执行与读回', 'await_effect': '等待控件变化',
           'observe_after': '刷新控件', 'observe': '读取', 'page': '分页'}
_STATES = {'selected': ('未选中', '已选中'), 'checked': ('未勾选', '已勾选', '部分勾选'),
           'expand_state': ('已收起', '已展开', '部分展开', '叶节点')}


def describe_control_step(result):
    meta = result.get('meta') or {}
    if not isinstance(meta, dict):
        return ''
    sequence = meta.get('sequence')
    prefix = ''
    if isinstance(sequence, dict) and isinstance(sequence.get('completed'), list):
        steps = sequence['completed']
        count = sum(isinstance(item, dict) and item.get('verified') is True for item in steps)
        planned = sequence.get('planned') or len(steps)
        prefix = f'连续操作 · 已核验 {count}/{planned} 步'
        if not result.get('ok'):
            prefix += '，后续已停止'
    trace = meta.get('control_trace')
    if not isinstance(trace, dict):
        return prefix
    action, total, phases = trace.get('action'), trace.get('total_ms'), trace.get('phases_ms')
    if not isinstance(action, str) or action not in _ACTIONS or type(total) not in (int, float) or not isinstance(phases, dict):
        return ''
    role = trace.get('role')
    control = trace.get('control_id')
    role_label = _ROLES.get(role, '控件') if isinstance(role, str) else ''
    target = ' '.join(filter(None, [role_label, control if isinstance(control, str) else '']))
    if not result.get('ok'):
        evidence = ('可能已执行，请核对目标' if trace.get('dispatched') else '未派发')
    elif action in ('observe', 'page'):
        evidence = '已读取'
    else:
        evidence = _EVIDENCE.get(meta.get('verification'), '已返回')
    before, after = trace.get('before'), trace.get('after')
    change = ''
    if isinstance(before, dict) and isinstance(after, dict):
        for key, names in _STATES.items():
            first, last = before.get(key), after.get(key)
            if all(type(v) in (int, bool) and 0 <= v < len(names) for v in (first, last)):
                change = names[last] if first == last else names[first] + ' → ' + names[last]
                break
    if prefix:
        title = f'{prefix} · {evidence}'
    else:
        title = ' · '.join(filter(None, [_ACTIONS[action], target, change, evidence, f'{total:g} ms']))
    if isinstance(trace.get('event_hits'), int) and trace['event_hits'] > 0:
        title += ' · 收到窗口事件'
    timings = '，'.join(f'{label} {phases[key]:g} ms' for key, label in _PHASES.items()
                       if type(phases.get(key)) in (int, float))
    return title + '\n' + timings
