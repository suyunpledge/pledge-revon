"""Window-scoped Windows accessibility actions that never request desktop input."""
from contextlib import contextmanager
from functools import cache
import hashlib
import json
import time

from ._vendor.visfunc.ui_elements import CONTROL_TYPES
from ._vendor.visfunc.human_verification import from_controls


# Some Qt providers expose a writable ValuePattern on ordinary command buttons.
_NON_TEXT_ROLES = {'button', 'split_button', 'checkbox', 'radio_button', 'menu_item',
                   'tab_item', 'hyperlink', 'title_bar'}
_SELECTION_ROLES = {'radio_button', 'list_item', 'tab_item', 'tree_item'}


@cache
def _automation_types():
    # Cache only the Python type definitions. Interfaces belong to this operation's COM apartment.
    import comtypes.client
    return comtypes.client.GetModule('UIAutomationCore.dll')


def _value_digest(value):
    return hashlib.sha256(value.encode('utf-8', 'surrogatepass')).hexdigest()


def _menu_action(role, available, state):
    # ExpandCollapseState: Collapsed, Expanded, PartiallyExpanded, LeafNode.
    if role == 'menu_item' and available is True:
        return {0: 'expand', 1: 'collapse', 2: 'expand'}.get(state)


def _wait_for_readback(matches, refresh, clock, sleep):
    """Poll the bound pattern. An occluded browser can need one accessibility refresh."""
    from .computer_effects import wait_for_event
    start = clock()
    deadline = start + 1.5
    refreshed = False
    # Providers may publish a new state one UI frame after returning from dispatch.
    # Detect short delays promptly, then keep the original long-poll cadence.
    delays = iter((.01, .015, .025))
    while not matches():
        now = clock()
        if now >= deadline:
            raise RuntimeError('操作已派发，尚未读回预期状态。请检查目标，避免重复操作。')
        if refresh is not None and now - start >= .25:
            refreshed = refresh()
            refresh = None
            if refreshed:
                continue
        wait_for_event(min(next(delays, .05), deadline - now), sleep)
    return 'scroll_into_view' if refreshed else None


def _act_on_pattern(handle, op, observed, before_input, *, radio_toggle=None, refresh=None,
                    clock=time.monotonic, sleep=time.sleep):
    """Dispatch once. Verify stateful actions on the same UIA pattern, never on adjacent controls."""
    if op == 'invoke':
        before_input()
        handle.Invoke()
        return 'dispatched_with_post_observation'

    if op == 'toggle':
        prop, perform = 'CurrentToggleState', handle.Toggle
        # UIA supports three states; the provider decides its toggle cycle.
        expected = {0, 1, 2} - {observed}
    elif op == 'select':
        prop, perform, expected = 'CurrentIsSelected', handle.Select, {True}
    elif op == 'expand':
        prop, perform, expected = 'CurrentExpandCollapseState', handle.Expand, {1}
    elif op == 'collapse':
        prop, perform, expected = 'CurrentExpandCollapseState', handle.Collapse, {0}
    else:
        raise ValueError('Unsupported background control pattern')

    current = getattr(handle, prop)
    if current != observed:
        raise ValueError('目标控件状态已变化，请重新观察。')
    if op == 'select' and current:
        return 'already_in_state'
    if op == 'select' and radio_toggle is not None:
        if radio_toggle.CurrentToggleState != 0:
            raise ValueError('目标单选按钮的勾选与选中状态不一致，请重新观察。')
        # Qt Select animates the button. Toggle applies immediately; the same
        # radio's SelectionItem pattern still verifies the actual selection.
        perform = radio_toggle.Toggle
    before_input()
    perform()
    _wait_for_readback(lambda: getattr(handle, prop) in expected, refresh, clock, sleep)
    return op + '_readback'


def _set_value(handle, text, before_input, *, observed_digest=None, refresh=None,
               clock=time.monotonic, sleep=time.sleep):
    if handle.CurrentIsReadOnly:
        raise ValueError('文本框已变为只读。')
    current = handle.CurrentValue
    if not isinstance(current, str) or (observed_digest is not None and _value_digest(current) != observed_digest):
        raise ValueError('目标文本已变化，请重新观察。')
    if current == text:
        return 'already_in_state'
    before_input()
    handle.SetValue(text)
    return _wait_for_readback(lambda: handle.CurrentValue == text, refresh, clock, sleep)


@contextmanager
def window_controls(hwnd, pid, *, edge_page=False, verify_document=None):
    """Keep the exact observed COM elements alive until approval revalidation/dispatch finishes."""
    import comtypes

    # The Qt service runs each operation on a worker thread. Balance its COM
    # initialization and keep apartment-bound interfaces within this operation.
    comtypes.CoInitialize()
    try:
        yield from _snapshot(hwnd, pid, edge_page, verify_document)
    finally:
        comtypes.CoUninitialize()


def _edge_document(window, client, uia, pid):
    condition = client.CreateAndCondition(
        client.CreatePropertyCondition(uia.UIA_ProcessIdPropertyId, pid),
        client.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, uia.UIA_DocumentControlTypeId))
    documents = window.FindAll(uia.TreeScope_Descendants, condition)
    title = window.CurrentName
    matches = []
    for i in range(documents.Length):
        document = documents.GetElement(i)
        name = document.CurrentName
        if name and (title == name or title.startswith(name + ' - ') or title.startswith(name + ' – ')):
            matches.append(document)
    if len(matches) != 1:
        raise ValueError('Edge 尚未提供当前网页的唯一控件树。请先选中目标标签页，待网页加载后再切回前台应用，并重新观察。')
    return matches[0]


def _cached_children(element):
    children = element.GetCachedChildren()
    if children:
        for index in range(children.Length):
            yield children.GetElement(index)


def _control_tree(window, client, uia, condition, cache):
    """Read a fresh filtered subtree in one UIA call and preserve provider order."""
    from comtypes import COMError
    cache.TreeFilter = condition
    cache.TreeScope = uia.TreeScope_Descendants
    try:
        root = window.BuildUpdatedCache(cache)
        nodes = []
        stack = [_cached_children(root)] if root else []
        while stack:
            child = next(stack[-1], None)
            if child is None:
                stack.pop()
                continue
            nodes.append(child)
            if len(nodes) == 257:  # One lookahead distinguishes a full page from truncation.
                break
            stack.append(_cached_children(child))
        if nodes:
            return nodes
    except COMError as exc:
        # A stale root, a disconnected provider or a timeout needs a new observation.
        if (exc.hresult & 0xffffffff) in (0x80040201, 0x80010108, 0x80131505):
            raise
    # Some proxies reject caching descendants or return an empty cached hierarchy
    # despite supporting flat enumeration. This fallback never dispatches an action.
    cache.TreeFilter = client.ControlViewCondition
    cache.TreeScope = uia.TreeScope_Element
    found = window.FindAllBuildCache(uia.TreeScope_Descendants, condition, cache)
    return [found.GetElement(index) for index in range(min(found.Length, 257))]


def _edge_prompt(document, client, uia, public):
    """Static prompts have no action pattern. Do not mix them into the 256 action slots."""
    condition = client.CreateAndCondition(public, client.CreateAndCondition(
        client.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, uia.UIA_TextControlTypeId),
        client.CreatePropertyCondition(uia.UIA_IsOffscreenPropertyId, False)))
    request = client.CreateCacheRequest()
    request.TreeScope = uia.TreeScope_Element
    request.AddProperty(uia.UIA_NamePropertyId)
    labels = document.FindAllBuildCache(uia.TreeScope_Descendants, condition, request)
    return from_controls({'name': labels.GetElement(i).CachedName}
                         for i in range(min(labels.Length, 512)))


def _snapshot(hwnd, pid, edge_page=False, verify_document=None):
    import comtypes.client
    uia = _automation_types()

    targets = {}
    try:
        client = comtypes.client.CreateObject(uia.CUIAutomation8, interface=uia.IUIAutomation2)
        client.AutoSetFocus = False
        if client.AutoSetFocus:
            raise RuntimeError('Windows 未能关闭辅助功能自动聚焦。')
        client.ConnectionTimeout = 1500
        client.TransactionTimeout = 2500
        window = client.ElementFromHandle(hwnd)
        if window.CurrentProcessId != pid or window.CurrentNativeWindowHandle != hwnd:
            raise ValueError('所选窗口已变化，请重新选择。')
        if edge_page:
            browser = window
            window = _edge_document(window, client, uia, pid)
            document_id = tuple(window.GetRuntimeId())
            if verify_document:
                verify_document(document_id)

            def check_document():
                active = _edge_document(browser, client, uia, pid)
                if tuple(active.GetRuntimeId()) != document_id:
                    raise ValueError('Edge 当前网页已变化，请重新核对目标网页。')
        properties = ('RuntimeId', 'Name', 'ControlType', 'ProcessId', 'IsEnabled', 'IsPassword',
                      'IsInvokePatternAvailable', 'IsTogglePatternAvailable',
                      'IsSelectionItemPatternAvailable', 'IsValuePatternAvailable',
                      'ToggleToggleState', 'SelectionItemIsSelected', 'ValueIsReadOnly', 'ValueValue',
                      'IsExpandCollapsePatternAvailable', 'ExpandCollapseExpandCollapseState')
        ids = {name: getattr(uia, 'UIA_' + name + 'PropertyId') for name in properties}
        cache = client.CreateCacheRequest()
        for prop in ids.values():
            cache.AddProperty(prop)
        own_process = client.CreatePropertyCondition(uia.UIA_ProcessIdPropertyId, pid)
        public_controls = client.CreateAndCondition(own_process, client.CreateAndCondition(
            client.CreatePropertyCondition(ids['IsPassword'], False),
            client.CreatePropertyCondition(ids['IsEnabled'], True)))
        patterns = [('toggle', 'IsTogglePatternAvailable'), ('select', 'IsSelectionItemPatternAvailable'),
                    ('invoke', 'IsInvokePatternAvailable'), ('value', 'IsValuePatternAvailable')]
        supported = [client.CreatePropertyCondition(ids[prop], True) for _, prop in patterns]
        menu = client.CreatePropertyCondition(ids['ControlType'], uia.UIA_MenuItemControlTypeId)
        expandable = client.CreatePropertyCondition(ids['IsExpandCollapsePatternAvailable'], True)
        supported.append(client.CreateAndCondition(menu, expandable))
        condition = supported[0]
        for other in supported[1:]:
            condition = client.CreateOrCondition(condition, other)
        condition = client.CreateAndCondition(public_controls, condition)
        found = _control_tree(window, client, uia, condition, cache)
        elements, values = [], {}
        for element in found[:256]:
            def get(name):
                return element.GetCachedPropertyValue(ids[name])
            if element.CachedProcessId != pid or element.CachedIsPassword or not element.CachedIsEnabled:
                continue
            runtime_id = get('RuntimeId')
            if not isinstance(runtime_id, (list, tuple)) or not runtime_id:
                continue
            ref = 'uia:' + '.'.join(str(n) for n in runtime_id)
            if ref in targets:
                raise ValueError('窗口返回了重复控件标识，请重新读取控件。')
            role = CONTROL_TYPES.get(element.CachedControlType, 'control')
            operations = {}
            row = {'ref': ref, 'class': role, 'name': str(element.CachedName or '')[:256]}
            menu_action = None
            if role == 'menu_item':
                menu_state = get('ExpandCollapseExpandCollapseState')
                menu_action = _menu_action(role, get('IsExpandCollapsePatternAvailable'), menu_state)
                if menu_action:
                    operations[menu_action] = menu_action
                    row['expand_state'] = menu_state
            for op, available in patterns:
                if op == 'value' and role in _NON_TEXT_ROLES:
                    continue
                if get(available) != True:
                    continue
                if op == 'value':
                    if get('ValueIsReadOnly') == False:
                        # Keep the value out of the agent response and approval, but
                        # detect concurrent edits, including same-length replacements.
                        value = get('ValueValue')
                        if isinstance(value, str):
                            operations['type_text'] = op
                            values[ref] = _value_digest(value)
                else:
                    if not menu_action:
                        if op == 'select' and role in _SELECTION_ROLES:
                            operations['click'] = op
                        else:
                            operations.setdefault('click', op)
                    if op == 'toggle':
                        row['checked'] = get('ToggleToggleState')
                    if op == 'select':
                        row['selected'] = get('SelectionItemIsSelected')
            if operations:
                row['actions'] = list(operations)
                elements.append(row)
                targets[ref] = (element, operations, row)
        state = {'elements': elements, 'truncated': len(found) > 256,
                 '_value_revision': hashlib.sha256(json.dumps(list(values.items())).encode()).hexdigest(),
                 '_value_digests': values}
        if edge_page:
            # Building a large tree may outlive the active tab. Do not publish a
            # tree for a document that ceased being selected during enumeration.
            if _edge_prompt(window, client, uia, public_controls):
                state['human_verification'] = True
            check_document()
            state['document_ref'] = document_id

        def dispatch(ref, action, text, before_input):
            element, operations, row = targets[ref]
            if element.CurrentProcessId != pid or element.CurrentIsPassword or not element.CurrentIsEnabled:
                raise ValueError('后台控件已变化，请重新观察。')
            op = operations[action]
            pattern = {'toggle': 'Toggle', 'select': 'SelectionItem', 'invoke': 'Invoke',
                       'value': 'Value', 'expand': 'ExpandCollapse', 'collapse': 'ExpandCollapse'}[op]
            raw = element.GetCurrentPattern(getattr(uia, 'UIA_' + pattern + 'PatternId'))
            handle = raw.QueryInterface(getattr(uia, 'IUIAutomation' + pattern + 'Pattern'))

            def start_input():
                from ._vendor.visfunc.ui_elements import desktop_state
                if desktop_state() != 'interactive':
                    raise PermissionError('交互桌面不可用，已停止后台输入。')
                if edge_page:
                    check_document()
                if (element.CurrentProcessId != pid or element.CurrentIsPassword
                        or not element.CurrentIsEnabled or element.CurrentControlType != element.CachedControlType):
                    raise ValueError('目标控件已变化，请重新观察。')
                before_input()

            def refresh():
                raw_scroll = element.GetCurrentPattern(uia.UIA_ScrollItemPatternId)
                if not raw_scroll:
                    return False
                scroll = raw_scroll.QueryInterface(uia.IUIAutomationScrollItemPattern)
                start_input()
                scroll.ScrollIntoView()
                return True

            refresh_state = refresh if edge_page else None
            if op == 'value':
                return _set_value(handle, text, start_input, observed_digest=values[ref], refresh=refresh_state)
            state_field = {'toggle': 'checked', 'select': 'selected',
                           'expand': 'expand_state', 'collapse': 'expand_state'}.get(op)
            observed = row.get(state_field)
            radio_toggle = None
            if (op == 'select' and row['class'] == 'radio_button' and observed == False
                    and row.get('checked') == 0 and element.CurrentFrameworkId == 'Qt'):
                raw_toggle = element.GetCurrentPattern(uia.UIA_TogglePatternId)
                if raw_toggle:
                    radio_toggle = raw_toggle.QueryInterface(uia.IUIAutomationTogglePattern)
            return _act_on_pattern(handle, op, observed, start_input, radio_toggle=radio_toggle,
                                   refresh=refresh_state)

        if not edge_page:
            # Use the same PID, enabled, non-password and supported-pattern
            # filters as a full read. A hit merely schedules a fresh tree.
            def name_probe(name, ref):
                named = client.CreateAndCondition(condition, client.CreatePropertyCondition(ids['Name'], name))
                def search():
                    return bool(window.FindFirst(uia.TreeScope_Descendants, named))

                # Some providers rename the button itself without sending a
                # WinEvent. A scoped lookup on that element can wake the full
                # reader sooner. Never use it as proof, or to infer disappearance.
                control, operations, _ = targets[ref]
                def renamed():
                    return bool(control.FindFirst(uia.TreeScope_Element, named))
                return search, renamed if operations.get('click') == 'invoke' else None
            dispatch.name_probe = name_probe
        try:
            yield state, dispatch
        finally:
            # The caller can keep dispatch alive until after COM teardown.
            if not edge_page:
                del dispatch.name_probe
    finally:
        targets.clear()
