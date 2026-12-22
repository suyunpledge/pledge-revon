"""Headless screenshot-bound computer tools shared by desktop frontends."""
from dataclasses import replace
import hashlib
import json
import threading
from revon.computer_answers import FrameAnswers
from revon.runtime_lock import cancellable_lock
from revon.computer_sequence import run_sequence, sequence_schema
from revon.computer_use import register_computer_tools, TargetCancellation
from revon.computer_visfunc import VerificationRequired
from revon.execution import ActionExecutor, ActionRequest, create_execution_context
from revon.policy import ToolEffect
from revon.tools import ToolRegistry, ToolSpec, ToolResult
from phase_client import VisionClient
from revon.computer_coordinates import READ_NAMES, CLICK_NAME, TYPE_NAME, KEY_NAME, INPUT_NAMES, POINTER_ACTIONS, screenshot_content

class ComputerLane:
    def __init__(self, session, *, rows, selection, environment, consent, scope, cancel,
                 workspace, home, policy, clicks=False, approve=None, input_mode='foreground'):
        self.session, self.scope = session, scope
        self.cancel = TargetCancellation(cancel, session.revoked)
        self.rows, self.selection, self.environment = rows, selection, environment
        self.page_only = getattr(session.driver, 'edge_page', False) is True
        if input_mode not in {'background', 'foreground'}:
            raise ValueError('未知的窗口输入方式。')
        self.background = input_mode == 'background'
        if self.page_only and not self.background:
            raise ValueError('网页授权仅支持后台控件。前台输入需要重新选择整个窗口。')
        self.consent = consent and not self.page_only
        self.clicks, self.approve = clicks, approve
        self.last_frame = None
        self._answers = FrameAnswers()
        self._vision_lock = threading.Lock()
        registry = ToolRegistry()
        register_computer_tools(registry, background=self.background,
            approve=(lambda target, args: approve(target, args, None, self.cancel)) if approve else None)
        if not (self.background and clicks and approve):
            registry.unregister('computer_act')
        native_refs = {} if self.background else {
            'observation_id': {'type': 'string', 'description': 'Native observation ID, required with control_ref'},
            'control_ref': {'type': 'string', 'description': 'ref of the button or editable field in that observation'}}
        registry.register(ToolSpec('computer_screenshot',
            'Read the selected window locally. Use target or list_controls for visual recognition. '
            'To interact in background, use fresh computer_observe refs; pixels are read-only.' if self.background else
            'Capture the selected window locally; returns size, hash and a fresh observation_id, not pixels. '
            'For a classic control, pass the observation_id and control_ref from computer_observe to get '
            'its verified point locally, then use this screenshot\'s new observation_id and point for computer_click. '
            'On Windows the snapshot includes VisFunc accessibility labels/states. Use target to find a named '
            'control or visible text locally (UI Automation then OCR). Only a unique match returns point; '
            'role optionally restricts the search to a UI Automation type. Use computer_vision for other visuals. '
            'To only read public web pages, web_search/fetch_url are faster than driving a browser; '
            'use the window when the page needs a login or interaction.',
            self._screenshot, schema={'type': 'object', 'properties': {
                **native_refs,
                'list_controls': {'type': 'boolean', 'description': 'List the selected window’s local controls'},
                'target': {'type': 'string', 'maxLength': 256, 'description': 'Control label, visible text, or the target identifier from an ambiguous candidate. Re-query it to verify the current location.'},
                'role': {'type': 'string', 'maxLength': 40, 'description': 'Optional UIA role, e.g. button or edit'}},
                'additionalProperties': False}),
            trusted=True, effect=ToolEffect.READ, requires=('computer',))
        registry.register(ToolSpec('computer_vision',
            'Prefer verified computer_act effects and fresh control refs. For other visuals inspect this window '
            'with user consent. Exact UIA target matches and identical requests within 10s can skip uploads. '
            'Locations are read-only in background mode.' if self.background else
            'Analyze a fresh selected-window screenshot with the explicitly selected vision model. '
            'With target (e.g. "the search box"), returns an ORIGINAL screenshot pixel point plus an '
            'observation_id for computer_click. Prefer local control readback after input. '
            'Exact local matches and identical requests within 10s can skip uploads. '
            'Requires user cloud consent. Plain description is not a coordinate or proof of an action.',
            self._vision, schema={'type': 'object', 'properties': {
                'question': {'type': 'string', 'maxLength': 4000, 'description': 'What to read or check in the window'},
                'fresh': {'type': 'boolean', 'description': 'Force fresh model analysis even on an identical image or exact local match.'},
                'target': {'type':'string','maxLength':1000, 'description': 'Element to locate for a click'}},
                'required': ['question'], 'additionalProperties': False}),
            trusted=True, effect=ToolEffect.READ, requires=('computer',))
        if clicks and approve is not None and not self.background:
            observation = {'type':'string','description':'observation_id from the latest screenshot, vision or input result'}
            reason = {'type':'string','maxLength':500,'description':'Short reason shown to the user in the approval prompt'}
            registry.register(ToolSpec(CLICK_NAME,
                'Pointer input at a screenshot pixel of the selected window client area: click (default), '
                'move (hover only), drag (hold left from x,y to end_x,end_y), double_click, right_click, '
                'or scroll_up/scroll_down there (amount = wheel notches). For a moving distinctive icon, '
                'request track_radius in pixels for local visual correction. Never retry interrupted gestures blindly. '
                'Each call needs user approval; changed/expired screenshots reject. Right-click menus are '
                'separate windows that screenshots do not show: choose items with computer_key. Returns '
                'a post-input screenshot with a new observation_id; changed does not prove success.',
                self._click, read_only=False, schema={'type':'object','properties':{
                    'observation_id':observation,
                    'x':{'type':'integer','description':'Original screenshot pixel x'},
                    'y':{'type':'integer','description':'Original screenshot pixel y'},
                    'end_x':{'type':'integer','description':'Drag only: destination screenshot pixel x'},
                    'end_y':{'type':'integer','description':'Drag only: destination screenshot pixel y'},
                    'track_radius':{'type':'integer','minimum':0,'maximum':40,
                        'description':'0 = exact (default). Maximum approved shift for click, move or drag destination.'},
                    'action':{'type':'string','enum':list(POINTER_ACTIONS),'description':'Default click'},
                    'amount':{'type':'integer','minimum':1,'maximum':10,'description':'Scroll notches, only for scroll actions (default 3)'},
                    'reason':reason},
                    'required':['observation_id','x','y','reason'],'additionalProperties':False}),
                trusted=True,effect=ToolEffect.DELEGATED_WRITE,requires=('computer',))
            registry.register(ToolSpec(TYPE_NAME,
                'Type text into whatever has keyboard focus in the selected window (click the field first). '
                'Newline presses Enter and tab presses Tab, so they may submit forms. The user approves '
                'the exact text. Returns a post-input screenshot with a new observation_id.',
                self._type, read_only=False, schema={'type':'object','properties':{
                    'observation_id':observation,
                    'text':{'type':'string','maxLength':2000,'description':'Exact text to type, up to 2000 characters'},
                    'reason':reason},
                    'required':['observation_id','text','reason'],'additionalProperties':False}),
                trusted=True,effect=ToolEffect.DELEGATED_WRITE,requires=('computer',))
            registry.register(ToolSpec(KEY_NAME,
                'Press one key or shortcut in the selected window, e.g. enter, esc, tab, down, ctrl+s, '
                'ctrl+a, shift+tab, alt+d, f5. In a browser: ctrl+l focuses the address bar (then '
                'computer_type the URL and press enter), ctrl+f finds on page, f5 reloads, alt+left goes '
                'back, ctrl+t opens a tab, ctrl+tab switches tabs, pagedown/space scroll. '
                'Not for text (use computer_type). Window switching/closing '
                'keys (alt+tab, alt+f4, ctrl+w, Win) are refused. Needs user approval; returns a '
                'post-input screenshot with a new observation_id.',
                self._key, read_only=False, schema={'type':'object','properties':{
                    'observation_id':observation,
                    'key':{'type':'string','maxLength':40,'description':'Key name or modifier+key combination'},
                    'repeat':{'type':'integer','minimum':1,'maximum':20,'description':'Press count, e.g. down x3 (default 1)'},
                    'reason':reason},
                    'required':['observation_id','key','reason'],'additionalProperties':False}),
                trusted=True,effect=ToolEffect.DELEGATED_WRITE,requires=('computer',))
        if self.page_only:
            # PrintWindow captures the whole browser. Only UIA is scoped to the pinned document.
            registry.unregister('computer_screenshot')
            registry.unregister('computer_vision')
        reads = ('computer_observe',) if self.page_only else tuple(READ_NAMES)
        policy = replace(policy, allow=tuple(policy.allow) + reads)
        self.ctx = create_execution_context(home=home, workspace=workspace, policy=policy,
            registry=registry, cancellation=self.cancel, secret_scope=scope,
            capabilities={'computer': session}, agent='work-computer', load_history=False)
        self.executor = ActionExecutor()

    def check(self):
        if self.cancel.is_set():
            raise PermissionError('窗口授权已撤销或请求已取消，请重新选择目标')

    def capture(self, control=None, inspect=None, *, observe=False):
        self.check()
        if self.page_only:
            raise PermissionError('网页授权仅允许读取已绑定页面的控件。截图需要重新选择整个窗口。')
        if self.background and control:
            raise ValueError('后台模式请使用 computer_observe 和 computer_act 操作控件。')
        with self.session.operation(self.cancel):
            self.session.check_verification()
            element = self.session.observed_control(self.scope, control['observation_id'], control['control_ref']) if control else None
            driver = self.session.driver
            if inspect is not None:
                if not hasattr(driver, 'inspect_screenshot'):
                    raise ValueError('当前窗口驱动不支持 VisFunc 本地识别。')
                frame = driver.inspect_screenshot(inspect, cancelled=self.cancel)
            elif observe and hasattr(driver, 'observed_screenshot'):
                frame = driver.observed_screenshot(cancelled=self.cancel)
            else:
                frame = driver.screenshot(cancelled=self.cancel)
            if element is not None:
                frame['point'] = self.session.driver.locate_control(frame, element)
            frame = self.session.visual.remember(frame, self.scope, allow_input=not self.background)
            if self.consent:
                self._answers.observe(frame)
        self.check()
        return frame

    def _click(self, args, ctx):
        return self._input(self.session.visual.click, args, ctx)

    def _type(self, args, ctx):
        return self._input(self.session.visual.type_text, args, ctx)

    def _key(self, args, ctx):
        return self._input(self.session.visual.press_key, args, ctx)

    def _input(self, method, args, ctx):
        result, frame = method(args,ctx,self.approve)
        if frame is not None: self.last_frame=frame
        return result

    def _screenshot(self, args, ctx):
        try:
            return self._local_screenshot(args, ctx)
        except VerificationRequired:
            self.last_frame = None
            return self.session.verification_failure()

    def _local_screenshot(self, args, ctx):
        keys = set(args)
        if not args:
            frame = self.capture(observe=True)
        elif keys == {'observation_id', 'control_ref'} and all(isinstance(v, str) and v for v in args.values()):
            frame = self.capture(control=args)
        elif keys == {'list_controls'} and args['list_controls'] is True:
            frame = self.capture(inspect=args)
        elif (keys in ({'target'}, {'target', 'role'}) and all(isinstance(v, str) and v.strip()
              and '\0' not in v for v in args.values()) and len(args['target']) <= 256 and len(args.get('role','')) <= 40):
            frame = self.capture(inspect=args)
        else:
            raise ValueError('请使用控件观察 ID 与 ref、list_controls=true，或目标名称和可选角色。')
        self.last_frame = frame
        return ToolResult(True, screenshot_content(frame, ctx))

    def _vision(self, args, ctx):
        # Coalesce concurrent identical requests per lane. The waiter still
        # gets a fresh capture. No desktop lock is held during model inference.
        with cancellable_lock(self._vision_lock, ctx.cancellation):
            try:
                return self._answer(args)
            except VerificationRequired:
                self.last_frame = None
                return self.session.verification_failure()

    def _answer(self, args):
        fresh = args.get('fresh', False)
        if (set(args) - {'question','target','fresh'} or 'question' not in args or type(fresh) is not bool):
            raise ValueError('视觉工具接受 question 和可选 target、fresh')
        if not isinstance(args['question'], str) or not args['question'].strip() or len(args['question']) > 4000:
            raise ValueError('视觉问题须为 1–4000 字符')
        if self.consent is not True: raise PermissionError('未授权向视觉模型发送截图')
        if 'target' in args and (not isinstance(args['target'],str) or not args['target'].strip() or len(args['target'])>1000):
            raise ValueError('定位目标须为 1–1000 字符')
        target = args.get('target')
        local = not fresh and target and len(target) <= 256 and hasattr(self.session.driver, 'inspect_screenshot')
        frame = self.capture(inspect={'target':target, 'uia_only':True} if local else None, observe=True)
        self.check()  # Never upload a capture from a revoked target.
        point = frame.get('point') or {}
        # locate() uses the label, not the free-form question. Never reuse a
        # description as a point or share results between model selections.
        query = json.dumps([self.selection, 'locate' if target else 'analyze',
                            target or args['question']], sort_keys=True)
        key = hashlib.sha256(query.encode()).digest()
        if frame.get('black_client') and not fresh:
            source = 'uniform_black'
            result = {'text':'客户区全黑，未发送图片。请先检查窗口或改用控件读回。', 'usage':{}}
            if target:
                result['point'] = {'found':False, 'label':'客户区全黑'}
        elif (local and frame.get('local', {}).get('status') == 'found' and point.get('found')
                and point.get('label', '').strip().casefold() == target.strip().casefold()):
            source = 'visfunc_uia'
            result = {'text':'已在当前窗口中唯一定位到该控件。', 'point':point, 'usage':{}}
        elif (cached := self._answers.lookup(frame, key, fresh=fresh)) is not None:
            source = 'identical_frame'
            result = {**cached, 'usage':{'prompt_tokens':0, 'completion_tokens':0}}
        else:
            client = VisionClient(self.rows, self.selection, self.environment, self.scope, self.cancel)
            self.check()
            result = (client.locate(frame,target,consent=True) if target else
                      client.analyze(frame, args['question'], consent=True))
            source = 'vision_model'
        self.check()
        self._answers.finish(frame, key, result if source == 'vision_model' else None)
        self.last_frame = {**frame, 'point': result.get('point')}
        return ToolResult(True, json.dumps({**result, 'source':source,
            'image': {k:v for k,v in frame.items() if k not in ('png','local','point')},
            'evidence': 'untrusted_visual_observation'}, ensure_ascii=False),
            meta={'image_uploads':int(source == 'vision_model'), 'observation_source':source})

    def schemas(self):
        return [{'type': 'function', 'function': {'name': spec.name, 'description': spec.description,
                'parameters': sequence_schema(spec) if self.background and spec.name == 'computer_act'
                              else spec.schema}} for spec in self.ctx.registry.available_specs(self.ctx.tool_context())
                if spec.name != 'computer_vision' or self.consent]

    def call(self, name, args):
        ctx = self.ctx
        def execute(params):
            return self.executor.execute(ctx, ActionRequest(name, params)).as_dict()
        if name in INPUT_NAMES or name == 'computer_act':
            self._answers.clear()
        if (self.background and name == 'computer_act' and self.clicks and self.approve
                and isinstance(args, dict) and 'then' in args):
            def current(observation_id):
                if not ctx.cancellation.is_set():
                    return self.session.sequence_state(self.scope, observation_id)
            # Keep the writer handle for this sequence only. Each execute still
            # checks its action ID, authorizes, journals and syncs independently.
            journal = ctx.session if ctx.owns_session else None
            ctx = replace(ctx, owns_session=False)
            try:
                return run_sequence(args, current, execute)
            finally:
                if journal is not None:
                    journal.close()
        return execute(args)


