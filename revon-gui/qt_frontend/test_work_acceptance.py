import copy
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from revon_client import ChatMessage, CompletionResult
from . import work_acceptance as a
from .conversation import run
from .visual_tools import call, tools


class PreservationTests(unittest.TestCase):
    def test_read_only_followup_retries_missing_layout_once_without_replaying_edit(self):
        box = {'label': 'boat', 'color': 'red', 'bbox_px': [0, 1, 8, 9], 'corroborated': True}
        request = {'objects': [{'id': 'r', 'color': 'red'}], 'relations': []}
        state = {'requirements': [{'kind': 'positions', 'text': '保留位置'}], 'editing': True,
                 'edit': dict(source='a', target='b', mask='m', before='1', after='2', mask_hash='3',
                              requested=request, pixel_change={'point': [0, 0]}, survivors=[box], check={})}
        pixels = dict(source='a', target='b', mask='m', source_sha256='1', target_sha256='2',
                      mask_sha256='3', outside_pixels=10, different_pixels=0)
        for model_reads, digest in ((False, '2'), (True, '2'), (True, 'wrong'), (True, None)):
            with self.subTest(model_reads=model_reads, digest=digest):
                calls = []
                class Client:
                    def list_tools(self, **opts): return []
                    def stream_chat(self, messages, **opts):
                        if model_reads and not calls:
                            return CompletionResult('', tool_calls=[{'id': 'read', 'type': 'function', 'function':
                                {'name': a.LAYOUT, 'arguments': '{}'}}])
                        return CompletionResult('已完成')
                def dispatch(target, args, cancel):
                    calls.append(target[1])
                    if target[1] == 'verify_selection_pixels':
                        return {'ok': True, 'pixel_audit': pixels}
                    self.assertEqual(target[1], 'inspect_image_layout')
                    if digest is None:
                        return {'ok': False, 'error': '本地视觉模型推理超时', 'meta': {'execution_state': 'not_started'}}
                    return {'ok': True, 'files': ['b'], 'object_report': {'selected_sha256': digest,
                        'requested': request, 'checks': [{'observations': [box]}]}}
                previous = ChatMessage('user', '修复像素', work_checks=copy.deepcopy(state))
                latest = ChatMessage('user', '继续补验，只核验，不要改图。')
                result = run(Client(), [previous, latest], model='test', effort=None, cancel=threading.Event(),
                             authorize=lambda *_:None, mcp=(tools({}),dispatch), chunk=lambda _:None,
                             checkpoint=lambda _:None, status=lambda _:None, next_round=lambda:None)
                self.assertEqual(calls, ['inspect_image_layout', 'verify_selection_pixels'])
                self.assertEqual(latest.work_checks['last_review'][0]['verified'], digest == '2')
                readonly = next(r for r in latest.work_checks['last_review'] if r['condition'] == '不要改图')
                self.assertTrue(readonly['verified'])
                following = a.open_checks([latest, ChatMessage('user', '继续这个任务')])
                self.assertNotIn('不要改图', [r['text'] for r in following['requirements']])
                if digest is None:
                    self.assertIn('本地视觉模型推理超时', result.text)

    def test_file_digest_uses_authorized_baseline_and_final_readback(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'notes.md'
            path.write_text('keep', encoding='utf-8')
            for change in (False, True):
                with self.subTest(change=change):
                    calls, history, chunks = [], [], []
                    class Client:
                        def list_tools(self, **opts):
                            return []
                        def stream_chat(self, messages, **opts):
                            if change:
                                path.write_text('different', encoding='utf-8')
                            opts['on_chunk']('确认全部成功')
                            return CompletionResult('确认全部成功')
                    def dispatch(target, args, cancel):
                        return call(target, args, root, None, cancel)
                    rows = [ChatMessage('user', '保留 notes.md 不变')]
                    result = run(Client(), rows, model='m', effort=None, cancel=threading.Event(),
                                 authorize=lambda n, *_: calls.append(n), mcp=(tools({}), dispatch),
                                 chunk=chunks.append, checkpoint=history.append, next_round=lambda: None, status=lambda _: None)
                    self.assertEqual(calls, [a.DIGEST, a.DIGEST])
                    self.assertEqual(chunks, [])
                    self.assertEqual('已验证' in result.text, not change)
                    if change:
                        self.assertNotIn('确认全部成功', result.text)
                    restored = ChatMessage.from_session_dict(history[-1][0].to_session_dict())
                    self.assertNotIn('work_checks', restored.to_dict())
                    self.assertEqual(restored.work_checks['last_review'][0]['verified'], not change)
                    continued = a.open_checks([restored, ChatMessage('user', '继续补验')])
                    self.assertEqual(continued['baseline'], restored.work_checks['baseline'])
                    self.assertIsNone(a.open_checks([restored, ChatMessage('user', '查询天气')]))

    def test_pending_or_successful_edit_cannot_repeat_on_resume(self):
        user = ChatMessage('user', '只移除左下红船，保留原图，红蓝各一艘，红船在蓝船左侧，选区外不变，不要重新生成整图。')
        s = a.open_checks([user])
        self.assertEqual({r['kind'] for r in s['requirements']}, {'original','counts','relation','outside','local'})
        args = {'path': 'original.png', 'region': 'bottom_left'}
        a.check_action(s, a.EDIT, args)
        for state in ({'edit_pending': True}, {'edit': {'target': 'new.png'}}):
            saved = copy.deepcopy(user)
            saved.work_checks.update(state)
            reopened = ChatMessage.from_session_dict(saved.to_session_dict())
            for name in (a.EDIT, 'keystone_generate_image'):
                with self.assertRaises(PermissionError):
                    a.check_action(a.open_checks([reopened]), name, args)

    def test_legacy_interrupted_turn_cannot_rebaseline_or_repeat_an_uncertain_edit(self):
        user = ChatMessage('user', '移除左下红船，保留原图，保留 notes.md 不变')
        call = {'id':'old', 'function':{'name':a.EDIT,'arguments':'{"path":"a.png"}'}}
        result = a.open_checks([user, ChatMessage('assistant','',tool_calls=[call])])
        self.assertTrue(result['edit_pending'])
        self.assertEqual(result['baseline'], {'notes.md':None})
        with self.assertRaises(PermissionError):
            a.check_action(result, a.EDIT, {'path':'a.png', 'region':'bottom_left'})

    def test_delivery_fills_one_missing_audit_and_reuses_it_after_reading_digest(self):
        raw = {'source':'a.png', 'target':'b.png', 'mask':'mask.png', 'source_sha256':'1',
               'target_sha256':'2', 'mask_sha256':'3', 'outside_pixels':123, 'different_pixels':0}
        state = {'requirements':[{'kind':'outside','text':'选区外不变'}], 'editing': True,
                 'edit': {'source':'a.png','target':'b.png','mask':'mask.png','before':'1','after':'2','mask_hash':'3'}}
        for model_calls_audit in (False, True):
            calls = []
            class Client:
                sent = False
                def list_tools(self, **opts): return []
                def stream_chat(self, messages, **opts):
                    if self.sent or not model_calls_audit:
                        return CompletionResult('核验完成')
                    self.sent = True
                    return CompletionResult('', tool_calls=[
                        {'id':name, 'type':'function', 'function':{'name':name,'arguments':'{}'}}
                        for name in (a.PIXELS, a.DIGEST)])
            def dispatch(target,args,cancel):
                calls.append(target[1])
                return {'ok':True, 'pixel_audit':raw} if target[1]=='verify_selection_pixels' else {'ok':True,'sha256':'1'}
            msg = ChatMessage('user','继续', work_checks=copy.deepcopy(state))
            result = run(Client(), [msg], model='test', effort=None, cancel=threading.Event(), resuming=True,
                         authorize=lambda *_:None, mcp=(tools({}),dispatch), chunk=lambda _:None,
                         checkpoint=lambda _:None, status=lambda _:None, next_round=lambda:None)
            self.assertEqual(calls.count('verify_selection_pixels'), 1)
            self.assertIn('差异 0', result.text)

    def test_changed_candidate_rechecked_on_resume_without_model_or_second_edit(self):
        from hashlib import sha256
        from PIL import Image
        from .selection_pixels import save_selection, sidecar

        class Client:
            def list_tools(self, **_):
                return []
            def stream_chat(self, *_args, **_opts):
                raise AssertionError('A stale receipt must be checked before model execution')

        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            source, target = root / 'source.png', root / 'target.png'
            mask = sidecar(target)
            image = Image.new('RGB', (12, 10), (16, 22, 33))
            image.save(source)
            source_hash = sha256(source.read_bytes()).hexdigest()
            mask_hash = save_selection(mask, Image.new('L', (1, 1), 255), (1, 1, 2, 2), image.size, source_hash)
            image.putpixel((1, 1), (7, 8, 9))
            image.save(target)
            expected = sha256(target.read_bytes()).hexdigest()
            edit = dict(source=str(source), target=str(target), mask=str(mask), before=source_hash,
                        after=expected, mask_hash=mask_hash, kept=True)
            for outside, allowed in ((True, True), (False, True), (True, False)):
                with self.subTest(outside=outside, pixels_enabled=allowed):
                    candidate = image.copy()
                    candidate.putpixel((9, 3) if outside else (1, 1), (17, 22, 33))
                    candidate.save(target)
                    current = sha256(target.read_bytes()).hexdigest()
                    task = ChatMessage('user', '继续', work_checks={'edit':edit, 'editing':True,
                        'requirements':[{'kind':k,'text':k} for k in ('outside','original','positions')]})
                    calls = []
                    def dispatch(tool, args, cancel):
                        calls.append(tool[1])
                        return call(tool, args, root, None, cancel)
                    reply = run(Client(), [task], model='test', effort=None, cancel=threading.Event(), resuming=True,
                                authorize=lambda *_:None, mcp=(tools({}),dispatch), chunk=lambda _:None,
                                tool_filter=lambda n: allowed or n != a.PIXELS, checkpoint=lambda _:None,
                                status=lambda _:None, next_round=lambda:None).text
                    self.assertEqual(calls, ['file_fingerprint'] + (['verify_selection_pixels'] if allowed else []))
                    self.assertIn('验收未通过', reply)
                    self.assertIn('旧回执已失效', reply)
                    self.assertEqual('(9, 3)' in reply, outside and allowed)
                    statuses = {r['condition']: r['status'] for r in task.work_checks['last_review']}
                    self.assertEqual(statuses['positions'], 'unverified')
                    self.assertEqual(statuses['original'], 'verified' if allowed else 'unverified')
                    self.assertEqual(statuses['outside'], ('failed' if outside else 'verified') if allowed else 'unverified')
                    restored = ChatMessage.from_session_dict(task.to_session_dict())
                    self.assertEqual(restored.work_checks['last_pixel_failure']['changed_target_sha256'], current)
                    self.assertEqual(sha256(target.read_bytes()).hexdigest(), current)

    def test_receipt_for_other_target_or_mask_cannot_satisfy_check(self):
        s = {'edit': {'source': 'a.png', 'target': 'b.png', 'mask': 'mask.png', 'before': '1',
                      'after': '2', 'mask_hash': '3'}}
        receipt = dict(source='a.png', target='b.png', mask='mask.png', source_sha256='1', target_sha256='2',
                       mask_sha256='3', outside_pixels=123, different_pixels=0)
        for key in ('source', 'target', 'mask', 'source_sha256', 'target_sha256', 'mask_sha256'):
            self.assertIsNone(a.bind_audit(s, {'ok': True, 'pixel_audit': {**receipt,key:'wrong'}}))
        self.assertEqual(a.bind_audit(s, {'ok': True, 'pixel_audit': receipt}), {'outside':123,'different':0})

