"""Screenshot-bound pointer and keyboard input. No guessed desktop position or replay."""
from collections import Counter
from contextlib import ExitStack
import json
import uuid
import weakref

from .computer_win32 import CoordinateNotStarted, keyboard_events, parse_key
from .computer_visfunc import VerificationRequired
from .policy import Mode
from .runtime_lock import named_resource_lock, LockCancelled
from .tools import ToolResult

READ_NAMES = frozenset({'computer_observe','computer_screenshot','computer_vision'})
CLICK_NAME = 'computer_click'
TYPE_NAME = 'computer_type'
KEY_NAME = 'computer_key'
INPUT_NAMES = frozenset({CLICK_NAME,TYPE_NAME,KEY_NAME})
POINTER_ACTIONS = ('click','double_click','right_click','scroll_up','scroll_down','move','drag')
_STATE = ('target','width','height','rect','client_rect','dpi','client_sha256')
# Keystrokes go to the focused control, not a pixel, and a blinking caret changes the
# client hash between captures; the window identity and geometry must still match.
_GEOMETRY = _STATE[:-1]


def screenshot_content(frame, ctx):
    """Keep the next action's observation ID inline even on a crowded window."""
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

    payload = {k: v for k, v in frame.items() if k != 'png'}
    text = encode(payload)
    limit = ctx.extras.get('artifact_inline_limit', 4000)
    local = payload.get('local') or {}
    controls = local.get('controls')
    if len(text) <= limit or not controls:
        return text

    # A unique label and role already locate the control. Keep IDs for ambiguous ones.
    selectors = [(row['role'], ''.join(row['label'].split()).casefold()) for row in controls]
    counts = Counter(selectors)
    compact = [dict(row) for row in controls]
    for row, selector in zip(compact, selectors):
        if selector[1] and counts[selector] == 1:
            row.pop('id', None)
    payload['local'] = {**local, 'controls': compact}
    text = encode(payload)
    if len(text) <= limit:
        return text

    visible = []
    payload['local'].update(controls=visible, truncated=True)
    remaining = limit - len(encode(payload))
    for row in sorted(compact, key=lambda r: (not r.get('focused'), not r.get('selected'),
                                              not r.get('enabled'), r['role'] == 'text')):
        size = len(encode(row)) + bool(visible)
        if size <= remaining:
            visible.append(row)
            remaining -= size
    return encode(payload)


def _reason_ok(args):
    return (isinstance(args.get('reason'),str) and args['reason'].strip() and
            len(args['reason']) <= 500 and '\0' not in args['reason'])


class VisualClickSession:
    def __init__(self, computer):
        self.computer = computer
        self.observations = weakref.WeakKeyDictionary()

    def remember(self, frame, scope, *, allow_input=True):
        """Pixels stay with the caller, only bounded snapshot metadata is retained."""
        with self.computer._lock:
            self.observations.pop(scope,None)
            if frame.get('target') == self.computer.driver.target_id:
                self.computer.check_verification(frame=frame)
            if not all(key in frame for key in _STATE):
                return {**frame, 'clickable':False}
            if frame['target'] != self.computer.driver.target_id:
                raise ValueError('Screenshot belongs to a different window')
            if not allow_input or frame.get('black_client'):
                # A display ID correlates the preview without arming a pointer or keyboard action.
                return {**frame, 'clickable': False, 'observation_id': uuid.uuid4().hex,
                        'coordinate_space': 'screenshot_pixels'}
            meta = {key:frame[key] for key in _STATE}
            meta.update(observation_id=uuid.uuid4().hex, captured_at=self.computer.clock())
            keyboard_target = getattr(self.computer.driver, 'keyboard_target', None)
            if keyboard_target is not None:
                meta['keyboard_target'] = keyboard_target()
            self.observations[scope] = meta
            return {**frame, 'observation_id':meta['observation_id'], 'clickable':True,
                    'coordinate_space':'screenshot_pixels', 'expires_in':self.computer.ttl}

    @staticmethod
    def failure(code, message, unknown=False):
        return ToolResult(False,error=message,meta={'error_code':code,
            'execution_state':'unknown' if unknown else 'not_started'}), None

    def click(self, args, ctx, approve):
        return self._guarded(self._click, args, ctx, approve)

    def type_text(self, args, ctx, approve):
        return self._guarded(self._keyboard, args, ctx, approve, 'type')

    def press_key(self, args, ctx, approve):
        return self._guarded(self._keyboard, args, ctx, approve, 'key')

    def _guarded(self, method, args, ctx, approve, *extra):
        try:
            with self.computer.operation(ctx.cancellation) as token:
                self.computer.check_verification()
                return method(args, ctx, approve, token, *extra)
        except VerificationRequired:
            return self.computer.verification_failure(), None
        except LockCancelled as exc:
            return self.failure('cancelled', str(exc))

    def _stopped(self, ctx):
        return lambda: (self.computer.revoked.is_set() or
                        ctx.cancellation is not None and ctx.cancellation.is_set())

    def _consume(self, scope, observation_id):
        before = self.observations.get(scope)
        if before is not None and before['observation_id'] == observation_id:
            return self.observations.pop(scope)
        return None

    def _click(self, args, ctx, approve, token):
        computer = self.computer
        stopped = self._stopped(ctx)
        action = args.get('action','click')
        coords = ('x','y','end_x','end_y') if action == 'drag' else ('x','y')
        radius = args.get('track_radius', 0)
        allowed = {*coords, 'observation_id', 'reason', 'action', 'amount', 'track_radius'}
        if (not {'observation_id','reason'} <= set(args) <= allowed or
                any(type(args.get(k)) is not int for k in coords) or not _reason_ok(args) or
                action not in POINTER_ACTIONS or
                type(radius) is not int or not 0 <= radius <= 40 or
                'track_radius' in args and action not in ('click','move','drag') or
                action == 'drag' and (args['x'],args['y']) == (args['end_x'],args['end_y']) or
                'amount' in args and (not action.startswith('scroll') or type(args['amount']) is not int
                                      or not 1 <= args['amount'] <= 10)):
            return self.failure('invalid_arguments','Use an observation ID, integer screenshot pixels, a short reason '
                                'and an optional action. Drag needs distinct end_x/end_y. track_radius 0-40 only '
                                'for move, click or drag. amount (1-10) only with scroll_up/scroll_down')
        motion = getattr(computer.driver, 'pointer_session', None) if action in ('click','move','drag') else None
        if (action in ('move', 'drag') or radius) and not motion:
            return self.failure('unsupported_target','This driver does not support pointer motion')
        if ctx.policy.mode in {Mode.READ_ONLY,Mode.PLAN}:
            return self.failure('policy_denied','This mode does not permit coordinate input')
        with computer._lock:
            before = self._consume(ctx.secret_scope, args['observation_id'])
            if before is None:
                return self.failure('stale_observation','Capture or analyze this window again before clicking')
            if any(not 0 <= args[k] < before['width' if k.endswith('x') else 'height'] for k in coords):
                return self.failure('invalid_coordinates','Pointer endpoint is outside the screenshot')
            if stopped(): return self.failure('cancelled','Click cancelled before preparation')
            if computer.clock()-before['captured_at'] > computer.ttl:
                return self.failure('stale_observation','Screenshot has expired; capture again')
            try:
                frame = computer.driver.screenshot(cancelled=token)
                if any(frame.get(k) != before[k] for k in _GEOMETRY):
                    return self.failure('stale_observation', 'Window geometry or target changed; capture again')
                if frame.get('client_sha256') != before['client_sha256']:
                    return self.failure('stale_observation', 'Window content changed; capture again')
                prepared = computer.driver.prepare_coordinate(frame,args['x'],args['y'])
                end = (computer.driver.prepare_coordinate(frame,args['end_x'],args['end_y'])
                       if action == 'drag' else None)
                approved = approve is not None and approve(computer.driver.target_id,dict(args),frame,token)
                if stopped(): return self.failure('cancelled','Click cancelled during approval')
                if not approved:
                    return self.failure('approval_required','Coordinate click was not approved')
            except Exception as exc:
                if stopped(): return self.failure('cancelled','Click cancelled during preparation')
                return self.failure('preparation_failed',str(exc))
            with named_resource_lock('computer-input','desktop',cancelled=token), ExitStack() as stack:
                try:
                    takeover, gesture = stack.enter_context(motion()) if motion else (None, None)
                except (OSError, CoordinateNotStarted) as exc:
                    return self.failure('preparation_failed', str(exc))
                def interrupted():
                    return stopped() or (takeover is not None and takeover.is_set())

                result, after = self._confirmed(before,args,ctx,prepared,interrupted,token,end,gesture,stack)
                if takeover is not None and takeover.is_set():
                    computer.revoke()
                    return self.failure('user_takeover', '用户已接管鼠标，本次前台授权已撤销。请勿重试，需用户重新选择窗口。',
                                        result.meta.get('execution_state') != 'not_started')
                return result, after

    def _confirmed(self,before,args,ctx,prepared,stopped,token,end,gesture,stack):
        computer=self.computer
        try:
            if stopped(): return self.failure('cancelled','Click cancelled before activation')
            if computer.clock()-before['captured_at'] > computer.ttl:
                return self.failure('stale_observation','Screenshot expired before activation')
            activate=getattr(computer.driver,'activate_for_click',None)
            if activate is not None: activate(cancelled=token)
            frame=computer.driver.screenshot(cancelled=token)
            if (computer.clock()-before['captured_at'] > computer.ttl or
                    any(frame.get(k) != before[k] for k in _STATE)):
                return self.failure('stale_observation','Screenshot changed or expired during approval/activation')
            if computer.driver.prepare_coordinate(frame,args['x'],args['y'])!=prepared:
                return self.failure('stale_observation','Native click target changed during approval')
            if end and computer.driver.prepare_coordinate(frame,args['end_x'],args['end_y']) != end:
                return self.failure('stale_observation','Drop target changed during approval')
        except Exception as exc:
            if stopped(): return self.failure('cancelled','Click cancelled before dispatch')
            return self.failure('preparation_failed',str(exc))
        if stopped(): return self.failure('cancelled','Click cancelled before dispatch')
        self.observations.clear()
        computer._observations.clear()
        extra = {k:args[k] for k in ('action','amount') if k in args and args.get('action','click') != 'click'}
        try:
            if gesture:
                trace = gesture(prepared, frame, token=token, action=args.get('action','click'),
                                end=end, radius=args.get('track_radius', 0))
            else:
                computer.driver.coordinate_click(prepared,frame,cancelled=token,**extra)
                trace = None
        except CoordinateNotStarted as exc:
            if stopped(): return self.failure('cancelled','Click cancelled before dispatch')
            return self.failure('target_changed',str(exc))
        except Exception as exc:
            return self.failure('coordinate_outcome_unknown',str(exc),True)
        stack.close()
        result, after = self._finish(before,ctx,stopped,token,'send_input')
        if trace:
            result.meta['motion'] = trace
        return result, after

    def _finish(self, before, ctx, stopped, token, dispatch):
        """Post-input screenshot is a fresh observation, so the next step can chain on it."""
        if stopped():
            return self.failure('cancelled_after_dispatch','Input may have completed; inspect target',True)
        try:
            driver = self.computer.driver
            capture = getattr(driver, 'observed_screenshot', driver.screenshot)
            after = capture(cancelled=token)
            if stopped(): return self.failure('cancelled_after_dispatch','Input may have completed; inspect target',True)
            if after.get('target') != before['target'] or not all(key in after for key in _STATE):
                raise ValueError('Cannot verify the selected window after input')
            after = self.remember(after,ctx.secret_scope)
            content = screenshot_content(after, ctx)
            if stopped():
                self.observations.pop(ctx.secret_scope, None)
                return self.failure('cancelled_after_dispatch','Input may have completed; inspect target',True)
            return ToolResult(True,content,meta={'execution_state':'completed',
                'verification':'post_screenshot', 'dispatch':dispatch,
                'changed':after['client_sha256']!=before['client_sha256']}), after
        except VerificationRequired:
            return self.computer.verification_failure(dispatched=True), None
        except Exception as exc:
            self.observations.pop(ctx.secret_scope, None)
            if stopped(): return self.failure('cancelled_after_dispatch','Input may have completed; inspect target',True)
            return self.failure('coordinate_outcome_unknown',str(exc),True)

    def _keyboard_args(self, args, kind):
        """Returns (approval args, input events) or raises ValueError. Nothing is dispatched."""
        if kind == 'type':
            if set(args) != {'observation_id','text','reason'}:
                raise ValueError('Use observation_id, text and a short reason')
            text = args['text']
            if not isinstance(text,str) or not text or len(text) > 2000 or '\0' in text:
                raise ValueError('Text must be 1-2000 characters')
            return dict(args), keyboard_events(text=text)
        if not {'observation_id','key','reason'} <= set(args) <= {'observation_id','key','reason','repeat'}:
            raise ValueError('Use observation_id, key, optional repeat and a short reason')
        repeat = args.get('repeat',1)
        if type(repeat) is not int or not 1 <= repeat <= 20:
            raise ValueError('repeat must be an integer from 1 to 20')
        canonical,_,_ = parse_key(args['key'])
        return {**args,'key':canonical,'repeat':repeat}, keyboard_events(key=canonical,repeat=repeat)

    def _keyboard(self, args, ctx, approve, token, kind):
        computer = self.computer
        stopped = self._stopped(ctx)
        label = 'Typing' if kind == 'type' else 'Key press'
        if not isinstance(args.get('observation_id'),str) or not _reason_ok(args):
            return self.failure('invalid_arguments','Use an observation ID and a short reason')
        try:
            shown, events = self._keyboard_args(args, kind)
        except ValueError as exc:
            return self.failure('invalid_arguments',str(exc))
        if ctx.policy.mode in {Mode.READ_ONLY,Mode.PLAN}:
            return self.failure('policy_denied','This mode does not permit keyboard input')
        if getattr(computer.driver,'keyboard_input',None) is None:
            return self.failure('unsupported_target','This target does not accept keyboard input')
        with computer._lock:
            before = self._consume(ctx.secret_scope, args['observation_id'])
            if before is None:
                return self.failure('stale_observation','Capture or analyze this window again before typing')
            if stopped(): return self.failure('cancelled',f'{label} cancelled before preparation')
            if computer.clock()-before['captured_at'] > computer.ttl:
                return self.failure('stale_observation','Screenshot has expired; capture again')
            try:
                frame = computer.driver.screenshot(cancelled=token)
                if any(frame.get(k) != before[k] for k in _GEOMETRY):
                    return self.failure('stale_observation','Window moved, resized or changed; capture again')
                approved = approve is not None and approve(computer.driver.target_id,shown,frame,token)
                if stopped(): return self.failure('cancelled',f'{label} cancelled during approval')
                if not approved:
                    return self.failure('approval_required',f'{label} was not approved')
            except Exception as exc:
                if stopped(): return self.failure('cancelled',f'{label} cancelled during preparation')
                return self.failure('preparation_failed',str(exc))
            with named_resource_lock('computer-input','desktop',cancelled=token):
                try:
                    if stopped(): return self.failure('cancelled',f'{label} cancelled before activation')
                    if computer.clock()-before['captured_at'] > computer.ttl:
                        return self.failure('stale_observation','Screenshot expired before activation')
                    computer.driver.activate_for_keyboard(cancelled=token)
                    capture = getattr(computer.driver, 'observed_screenshot', computer.driver.screenshot)
                    frame = capture(cancelled=token)
                    computer.check_verification(frame=frame)
                    if (computer.clock()-before['captured_at'] > computer.ttl or
                            any(frame.get(k) != before[k] for k in _GEOMETRY)):
                        return self.failure('stale_observation','Window changed or expired during approval/activation')
                except VerificationRequired:
                    return computer.verification_failure(), None
                except Exception as exc:
                    if stopped(): return self.failure('cancelled',f'{label} cancelled before dispatch')
                    return self.failure('preparation_failed',str(exc))
                if stopped(): return self.failure('cancelled',f'{label} cancelled before dispatch')
                self.observations.clear()
                computer._observations.clear()
                try:
                    options = {'expected_target': before['keyboard_target']} if before.get('keyboard_target') else {}
                    computer.driver.keyboard_input(frame,events,cancelled=token,**options)
                except CoordinateNotStarted as exc:
                    if stopped(): return self.failure('cancelled',f'{label} cancelled before dispatch')
                    return self.failure('target_changed',str(exc))
                except Exception as exc:
                    return self.failure('keyboard_outcome_unknown',str(exc),True)
                return self._finish(before,ctx,stopped,token,'send_input')
