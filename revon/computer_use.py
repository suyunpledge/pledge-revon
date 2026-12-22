"""Host-selected computer target: observe -> single-use ref -> act -> observe.

Drivers own target identity and bounded I/O. No global desktop enumeration,
implicit grants, coordinate guessing, or automatic input retries.
"""
import hashlib
import json
import threading
import time
import uuid
import weakref
from contextlib import contextmanager, nullcontext, ExitStack

from .computer_effects import EXPECT_SCHEMA, Feedback, confirm_named, matches, predict, validate_expectation
from .computer_visfunc import VerificationRequired, verification_prompt

from .runtime_lock import named_resource_lock, cancellable_lock, LockCancelled
from .tools import ToolResult, ToolSpec
from .policy import ToolEffect

NATIVE_ACTIONS = ('click', 'type_text')
BACKGROUND_ACTIONS = (*NATIVE_ACTIONS, 'expand', 'collapse')


def _confirms_readback(action, verification, before, after):
    """An Invoke can close the form. Stateful receipts need the same control in the final tree."""
    if action != 'type_text' and verification not in (
            'toggle_readback', 'select_readback', 'expand_readback', 'collapse_readback', 'already_in_state'):
        return True
    if after is None or before.get('class') != after.get('class'):
        return False
    if action == 'type_text':
        # Drivers with private value witnesses also check the final value in _capture.
        return True
    if verification == 'toggle_readback':
        return after.get('checked') in (0, 1, 2) and after['checked'] != before.get('checked')
    expected = {'select_readback': ('selected', True), 'already_in_state': ('selected', True),
                'expand_readback': ('expand_state', 1), 'collapse_readback': ('expand_state', 0)}
    key, value = expected[verification]
    return after.get(key) == value


class _ControlTrace:
    """Monotonic phases for a single receipt. Never retain field values or control names."""

    def __init__(self, action):
        self.started = self.since = time.perf_counter()
        self.phase = 'queue'
        self.phases = {}
        self.details = {'action': action, 'dispatched': False}

    def next(self, phase):
        now = time.perf_counter()
        self.phases[self.phase] = round((now - self.since) * 1000, 2)
        self.since, self.phase = now, phase

    def control(self, element, grant_id):
        from ._vendor.visfunc.ui_elements import CONTROL_TYPES
        role = element.get('class')
        self.details['role'] = role if role in CONTROL_TYPES.values() else 'control'
        self.details['control_id'] = hashlib.sha256(
            (grant_id + element['ref']).encode('utf-8', 'surrogatepass')).hexdigest()[:10]
        self.state('before', element)

    def state(self, key, element):
        if element:
            values = {field: element[field] for field in ('checked', 'selected', 'expand_state')
                      if type(element.get(field)) in (int, bool) and element[field] in (0, 1, 2, 3)}
            if values:
                self.details[key] = values

    def finish(self, result):
        self.next(None)
        result.meta['control_trace'] = {**self.details, 'phases_ms': self.phases,
                                        'total_ms': round((self.since - self.started) * 1000, 2)}
        return result


class TargetCancellation:
    """Event-like cancellation combining one request and host revocation."""
    def __init__(self, cancel, revoked):
        self.cancel, self.revoked = cancel, revoked

    def is_set(self):
        return self.revoked.is_set() or self.cancel is not None and self.cancel.is_set()

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0: return False
            self.revoked.wait(.05 if remaining is None else min(.05, remaining))
        return True


class ComputerSession:
    def __init__(self, driver, *, approve=None, ttl=30, clock=time.monotonic):
        if not 0 < ttl <= 120:
            raise ValueError('Observation ttl must be in (0, 120]')
        self.driver, self.approve, self.ttl, self.clock = driver, approve, ttl, clock
        self.grant_id = uuid.uuid4().hex
        self._lock = threading.RLock()
        self._revoked = threading.Event()
        self._verification_pending = False
        self._capture_worker = driver.bind_capture() if hasattr(type(driver), 'bind_capture') else None
        self._observations = weakref.WeakKeyDictionary()
        # Private to this grant. Never serialize per-field digests into an observation.
        self._value_witnesses = weakref.WeakKeyDictionary()
        from .computer_coordinates import VisualClickSession
        self.visual = VisualClickSession(self)

    def revoke(self):
        """Host stop/revoke must not wait for a pending approval lock."""
        self._revoked.set()
        if self._capture_worker is not None:
            self._capture_worker.close()

    @property
    def revoked(self):
        """Worker-safe host cancellation signal; revocation never waits for I/O."""
        return self._revoked

    @contextmanager
    def operation(self, cancelled=None):
        token = TargetCancellation(cancelled, self.revoked)
        with cancellable_lock(self._lock, token), named_resource_lock(
                'computer-target', self.driver.target_id, cancelled=token):
            yield token

    @staticmethod
    def _failure(code, message, *, unknown=False):
        return ToolResult(False, error=message, meta={'error_code': code,
            'execution_state': 'unknown' if unknown else 'not_started'})

    def _snapshot(self, background):
        if background:
            return self.driver.background_controls()
        return nullcontext((self.driver.observe(), self.driver.act))

    def check_verification(self, *, state=None, frame=None):
        """Called under the grant lock. Only a fresh user grant can resume input."""
        if (self._verification_pending
                or state is not None and verification_prompt(state)
                or frame is not None and (frame.get('local') or {}).get('status') == 'human_verification_required'):
            self._verification_pending = True
            self._observations.clear()
            self._value_witnesses.clear()
            self.visual.observations.clear()
            raise VerificationRequired()

    def verification_failure(self, *, dispatched=False):
        return self._failure('human_verification_required', str(VerificationRequired()), unknown=dispatched)

    def _capture(self, scope, background=False, *, expected_value=None):
        self.check_verification()
        if background:
            with self.driver.background_controls() as (snapshot, _):
                state = dict(snapshot)
                digests = state.pop('_value_digests', {})
                self.check_verification(state=state)
                if expected_value is not None:
                    ref, value = expected_value
                    if digests.get(ref) != hashlib.sha256(value.encode('utf-8', 'surrogatepass')).hexdigest():
                        raise ValueError('最新观察未能确认同一控件的文本，请重新核对。')
        else:
            state = self.driver.observe()
            self.check_verification(state=state)
        # Capture only JSON contracts; never silently stringify native handles.
        state = json.loads(json.dumps(state, allow_nan=False))
        if (not isinstance(state, dict) or not isinstance(state.get('elements'), list)
                or len(state['elements']) > 256):
            raise ValueError('Invalid computer observation')
        refs = [row.get('ref') for row in state['elements'] if isinstance(row, dict)]
        if len(refs) != len(state['elements']) or any(not isinstance(r, str) or not r for r in refs) or len(set(refs)) != len(refs):
            raise ValueError('Computer observation needs unique element refs')
        if any(not isinstance(row.get('actions'), list) or any(
                not isinstance(action, str) or action not in (BACKGROUND_ACTIONS if background else NATIVE_ACTIONS)
                for action in row['actions']) for row in state['elements']):
            raise ValueError('Computer observation needs explicit supported actions')
        digest = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
        state.pop('_value_revision', None)
        observation = {'observation_id': uuid.uuid4().hex, 'target': self.driver.target_id,
                       'state': state, 'captured_at': self.clock(), 'revision': digest}
        if background:
            observation['input_mode'] = 'background'
        if not state['elements'] or state.get('truncated'):
            # Browsers, Electron and Office draw their own controls; this list cannot see them.
            observation['hint'] = (('Partial background tree. Use only listed refs and follow next_offset when present.'
                                    if state['elements'] else 'No background actions are available in this observation. '
                                    'Do not use foreground input.') if background else
                                   'Native control list is empty or partial for this window. '
                                   'Where available, use computer_screenshot(list_controls=true) or '
                                   'computer_screenshot(target="visible label") for local VisFunc recognition.')
        self._observations[scope] = observation
        if background:
            self._value_witnesses[scope] = (observation['observation_id'], dict(digests))
        else:
            self._value_witnesses.pop(scope, None)
        return observation

    @staticmethod
    def _receipt(ctx, observation, offset=0):
        payload = ctx.secret_scope.protect(observation)
        def encode(data):
            return json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        if payload.get('input_mode') != 'background':
            return encode(payload)
        rows = payload['state']['elements']
        limit = ctx.extras.get('artifact_inline_limit', 4000)
        if offset == 0:
            complete = encode(payload)
            if len(complete) <= limit:
                return complete
        if offset >= len(rows) and offset:
            raise ValueError('Control page changed. Read again from offset 0.')
        page = []
        payload = {**payload, 'state': {**payload['state'], 'elements': page}, 'offset': offset}
        # Measure each protected row once. Account for the comma and cursor digits
        # with this encoder's exact separators so the final receipt stays inline.
        size = len(encode(payload))
        if size > limit:
            raise ValueError('Control observation metadata exceeds the inline receipt budget')
        for index in range(offset, len(rows)):
            end = index + 1
            cursor_size = len(',"next_offset":') + len(str(end)) if end < len(rows) else 0
            size += bool(page) + len(encode(rows[index]))
            if size + cursor_size > limit:
                if not page:
                    raise ValueError('A control exceeds the inline receipt budget')
                payload['next_offset'] = index
                break
            page.append(rows[index])
        return encode(payload)

    def observe(self, ctx, *, background=False, offset=0, observation_id=None):
        trace = _ControlTrace('page' if offset else 'observe') if background else None
        try:
            with self.operation(ctx.cancellation) as token:
                if trace:
                    trace.next('page' if offset else 'observe')
                result = self._observe(ctx, background, offset, observation_id, token)
        except LockCancelled as exc:
            result = self._failure('cancelled', str(exc))
        return trace.finish(result) if trace else result

    def observed_control(self, scope, observation_id, ref):
        with self._lock:
            before = self._observations.get(scope)
            if (not before or before['observation_id'] != observation_id
                    or self.clock() - before['captured_at'] > self.ttl):
                raise ValueError('控件观察已失效，请重新调用 computer_observe。')
            for element in before['state']['elements']:
                if element['ref'] == ref and element['actions']:
                    return element
            raise ValueError('当前观察中没有可操作的对应控件。')

    def _observe(self, ctx, background, offset, observation_id, token):
        with self._lock:
            if self._revoked.is_set():
                return self._failure('capability_revoked', 'Computer capability was revoked')
            if ctx.cancellation is not None and ctx.cancellation.is_set():
                return self._failure('cancelled', 'Computer observation cancelled')
            try:
                if offset:
                    observation = self._observations.get(ctx.secret_scope)
                    if (not background or not observation or observation.get('input_mode') != 'background'
                            or (observation_id is not None and observation['observation_id'] != observation_id)
                            or self.clock() - observation['captured_at'] > self.ttl):
                        return self._failure('stale_observation', 'Control page expired or was replaced. Read again from offset 0.')
                    if offset >= len(observation['state']['elements']):
                        return self._failure('invalid_arguments', 'Offset exceeds the observed control list')
                else:
                    self._observations.pop(ctx.secret_scope, None)
                    observation = self._capture(ctx.secret_scope, background)
                if token.is_set():
                    raise LockCancelled('Computer observation cancelled')
                receipt = self._receipt(ctx, observation, offset)
                if token.is_set():
                    raise LockCancelled('Computer observation cancelled')
                return ToolResult(True, receipt, meta={'execution_state': 'completed'})
            except VerificationRequired:
                return self.verification_failure()
            except Exception as exc:
                self._observations.pop(ctx.secret_scope, None)
                if token.is_set():
                    return self._failure('cancelled', 'Computer observation cancelled')
                return self._failure('observation_failed', str(exc))

    def act(self, args, ctx, *, background=False, approve=None):
        action = args.get('action')
        trace = _ControlTrace(action if action in BACKGROUND_ACTIONS else 'act') if background else None
        try:
            with self.operation(ctx.cancellation) as token, ExitStack() as events:
                if trace:
                    trace.next('validate')
                self.check_verification()
                result = self._act(args, ctx, background, approve, token, trace, events)
        except VerificationRequired:
            result = self.verification_failure()
        except LockCancelled as exc:
            result = self._failure('cancelled', str(exc))
        return trace.finish(result) if trace else result

    def sequence_state(self, scope, observation_id):
        """Preflight only. Execution still consumes and revalidates the live observation."""
        with self._lock:
            obs = self._observations.get(scope)
            if (not self.revoked.is_set() and obs and obs.get('input_mode') == 'background'
                    and obs['observation_id'] == observation_id and self.clock()-obs['captured_at'] <= self.ttl):
                bound, digests = self._value_witnesses.get(scope, (None, {}))
                if bound == observation_id:
                    return obs['state'], digests

    def _act(self, args, ctx, background, approve, token, trace, events):
        allowed = {'observation_id', 'ref', 'action', 'text'}
        if background:
            allowed.add('expect')
        if (set(args) - allowed
                or not isinstance(args.get('action'), str)
                or args.get('action') not in (BACKGROUND_ACTIONS if background else NATIVE_ACTIONS)
                or background and (args.get('action') == 'type_text') != ('text' in args)
                or not isinstance(args.get('ref'), str)
                or not isinstance(args.get('text', ''), str)
                or len(args.get('text', '')) > 10000 or '\0' in args.get('text', '')):
            return self._failure('invalid_arguments', 'Use a current ref and one of its advertised actions')
        with self._lock:
            before = self._observations.get(ctx.secret_scope)
            if (before is None or before['observation_id'] != args.get('observation_id')
                    or background != (before.get('input_mode') == 'background')
                    or self.clock() - before['captured_at'] > self.ttl):
                return self._failure('stale_observation', 'Observe the selected target again before acting')
            del self._observations[ctx.secret_scope]
            witness = self._value_witnesses.pop(ctx.secret_scope, None)
            element = next((row for row in before['state']['elements'] if row['ref'] == args['ref']), None)
            if element is None or args['action'] not in element.get('actions', []):
                return self._failure('unsupported_target', 'Element does not support the requested action')
            expect = args.get('expect')
            if 'expect' in args:
                try:
                    validate_expectation(expect, args['action'], element, before['state'])
                except ValueError as exc:
                    return self._failure('invalid_arguments', str(exc))
            feedback = None
            dispatched = False
            try:
                approver = self.approve if approve is None else approve
                details = dict(args)
                if background:
                    details.update(control=element.get('name', ''), role=element.get('class', ''))
                    trace.control(element, self.grant_id)
                    trace.next('approval')
                if approver is None or not approver(self.driver.target_id, details):
                    return self._failure('approval_required', 'Computer action was not approved by the host')
                if self._revoked.is_set():
                    return self._failure('capability_revoked', 'Computer capability was revoked before input')
                if token.is_set():
                    return self._failure('cancelled', 'Computer action cancelled before dispatch')
                # Approval may wait while the target moves, navigates or changes.
                if trace:
                    trace.next('revalidate')
                expected_value = None
                with self._snapshot(background) as (current, dispatch):
                    self.check_verification(state=current)
                    if background and (witness is None or witness[0] != before['observation_id']
                                       or current.get('_value_digests', {}) != witness[1]):
                        return self._failure('stale_observation', '输入框内容已变化，请重新观察。')
                    if background and '_value_digests' in current:
                        if args['action'] == 'type_text':
                            if args['ref'] not in current['_value_digests']:
                                return self._failure('stale_observation', '控件的文本已不可核验，请重新观察。')
                            expected_value = args['ref'], args['text']
                        current = {k: v for k, v in current.items() if k != '_value_digests'}
                    digest = hashlib.sha256(json.dumps(current, sort_keys=True, allow_nan=False).encode()).hexdigest()
                    if digest != before['revision']:
                        return self._failure('stale_observation', 'Target changed; observe again')

                    def start_input():
                        nonlocal dispatched
                        if token.is_set():
                            raise LockCancelled('Computer action cancelled before input')
                        if self.clock() - before['captured_at'] > self.ttl:
                            raise TimeoutError('Observation expired before input; observe again')
                        self._observations.clear()
                        self._value_witnesses.clear()
                        self.visual.observations.clear()
                        dispatched = True
                        if trace:
                            trace.details['dispatched'] = True
                            feedback.armed = True

                    arguments = (args['ref'], args['action'], args.get('text', ''))
                    if background:
                        prediction = predict(args['action'], element)
                        feedback = Feedback(expect['state'] if expect and 'name' in expect else prediction, token)
                        events.enter_context(feedback.listen(self.driver))
                        trace.details['prediction'] = expect['state'] if expect else prediction
                        trace.next('dispatch_readback')
                        readback = dispatch(*arguments, before_input=start_input)
                        if dispatched and expect and 'name' in expect and hasattr(dispatch, 'name_probe'):
                            trace.next('await_effect')
                            feedback.probe_name(dispatch.name_probe, expect, args['ref'])
                            trace.details['effect_probes'] = feedback.probes
                            trace.details['direct_probes'] = feedback.direct_probes
                    else:
                        start_input()
                        dispatch(*arguments)
                # Cancellation after dispatch must not hide possible effects.
                if trace:
                    trace.next('observe_after')
                if token.is_set():
                    raise LockCancelled('Computer action cancelled')
                if not dispatched and self.clock() - before['captured_at'] > self.ttl:
                    raise TimeoutError('Observation expired during control readback')
                def read_after():
                    return self._capture(ctx.secret_scope, background, expected_value=expected_value)

                if expect and 'name' in expect and dispatched:
                    try:
                        after = confirm_named(read_after, expect, feedback)
                    finally:
                        trace.details['effect_reads'] = feedback.reads
                        trace.details['confirm_gap_ms'] = feedback.confirm_gap_ms
                else:
                    after = read_after()
                    if (background and dispatched and readback == 'dispatched_with_post_observation'
                            and after['revision'] == before['revision']):
                        # UIA Invoke can return before the application delivers its
                        # click. An unchanged tree may still be missing a handoff.
                        # Wait only on this path, then re-read once, never re-invoke.
                        trace.next('settle_invoke')
                        feedback.wait(.16, quiet=True)
                        after = read_after()
                if token.is_set():
                    raise LockCancelled('Computer action cancelled')
                verification = 'post_observation'
                if background:
                    if readback == 'already_in_state':
                        verification = readback
                    elif args['action'] == 'type_text':
                        verification = 'value_readback'
                    else:
                        verification = readback or 'dispatched_with_post_observation'
                    final_element = next((row for row in after['state']['elements'] if row['ref'] == args['ref']), None)
                    trace.state('after', final_element)
                    if (not _confirms_readback(args['action'], readback, element, final_element)
                            or expect and not matches(expect, after['state'], args['ref'])):
                        self._observations.pop(ctx.secret_scope, None)
                        if not dispatched:
                            return self._failure('stale_observation', '控件状态已变化，请重新观察。')
                        return self._failure('computer_outcome_unknown',
                            '最新观察未能确认同一控件仍符合要求。请核对目标，避免重复操作。', unknown=True)
                meta = {
                    'execution_state': 'completed', 'verification': verification,
                    'changed': after['revision'] != before['revision']}
                if feedback:
                    # An Invoke receipt alone proves dispatch, not a business result.
                    if expect and 'name' in expect:
                        meta['verification'] = 'named_effect_readback'
                    verified = bool(expect) or (
                        expected_value is not None if args['action'] == 'type_text' else
                        verification in ('select_readback', 'toggle_readback', 'expand_readback',
                                         'collapse_readback', 'already_in_state'))
                    meta['effect'] = dict(predicted=trace.details['prediction'], verified=verified,
                                          event_hits=feedback.hits, listening=feedback.listening)
                    trace.details['event_hits'] = feedback.hits
                if background and args['action'] == 'type_text' and readback == 'scroll_into_view':
                    meta['readback_refresh'] = readback
                receipt = self._receipt(ctx, after)
                if token.is_set():
                    raise LockCancelled('Computer action cancelled')
                return ToolResult(True, receipt, meta=meta)
            except VerificationRequired:
                return self.verification_failure(dispatched=dispatched)
            except Exception as exc:
                self._observations.pop(ctx.secret_scope, None)
                if not dispatched:
                    if self._revoked.is_set():
                        return self._failure('capability_revoked', 'Computer capability was revoked before input')
                    if isinstance(exc, LockCancelled):
                        return self._failure('cancelled', str(exc))
                    if self.clock() - before['captured_at'] > self.ttl:
                        return self._failure('stale_observation', 'Observation expired; observe again')
                    return self._failure('preparation_failed', str(exc))
                if token.is_set():
                    return self._failure('cancelled_after_dispatch', 'Action may have completed; observe before continuing', unknown=True)
                return self._failure('computer_outcome_unknown', str(exc), unknown=True)


def register_computer_tools(registry, *, background=False, approve=None):
    """Trusted host opt-in only. Missing capability never exposes usable tools."""
    def observe(args, ctx):
        offset = args.get('offset', 0)
        observation_id = args.get('observation_id')
        # Step may put the empty argument object in the optional ID field.
        # Only a first-page read can use this placeholder, never an action.
        if background and offset == 0 and observation_id == '{}':
            observation_id = ''
        if (set(args) - ({'offset', 'observation_id'} if background else set())
                or type(offset) is not int or not 0 <= offset < 256
                or 'observation_id' in args and (not isinstance(observation_id, str)
                                                 or bool(offset) != bool(observation_id))):
            return ComputerSession._failure('invalid_arguments', 'Use {} for a fresh observation. For more controls pass the last next_offset and observation_id.')
        return ctx.extras['computer'].observe(ctx, background=background, offset=offset, observation_id=observation_id)
    def act(args, ctx):
        return ctx.extras['computer'].act(args, ctx, background=background, approve=approve)
    registry.register(ToolSpec('computer_observe',
        'List actionable accessibility controls in the selected background window, with fresh single-use refs. '
        'Omit both arguments for a fresh observation. For the next page pass next_offset as offset and the same observation_id. Use computer_act only for actions listed on a current ref.' if background else
        'List classic native controls (buttons, text boxes) of the host-selected window with fresh refs. '
        'For Qt or other custom windows, use computer_screenshot with list_controls=true or target when available.',
        observe, schema={'type': 'object', 'properties': {
            'offset': {'type': 'integer', 'minimum': 0, 'maximum': 255},
            'observation_id': {'type': 'string', 'description': 'Omit for the first page. Copy the preceding ID only with a positive offset.'}} if background else {},
            'additionalProperties': False}),
        trusted=True, effect=ToolEffect.READ, requires=('computer',))
    registry.register(ToolSpec('computer_act', 'One approved action on the selected control using a current observation/ref. '
        'type_text replaces the entire value. Background checkbox, selection and menu actions read back the target state. '
        'Returns fresh controls. Button effects may arrive asynchronously. If outcome is unknown, inspect '
        'before continuing.' + (' Use expect.state to check a specific result. Use appeared/disappeared with '
        'the exact actionable control name. A verified effect needs no image.' if background else ''),
        act, read_only=False, schema={'type': 'object', 'properties': {
            'observation_id': {'type': 'string'}, 'ref': {'type': 'string'},
            'action': {'type': 'string', 'enum': list(BACKGROUND_ACTIONS if background else NATIVE_ACTIONS)},
            **({'expect': EXPECT_SCHEMA} if background else {}),
            'text': {'type': 'string'}},
            'required': ['observation_id', 'ref', 'action'], 'additionalProperties': False}),
        trusted=True, effect=ToolEffect.DELEGATED_WRITE, requires=('computer',))
