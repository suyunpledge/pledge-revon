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

    def test_receipt_for_other_target_or_mask_cannot_satisfy_check(self):
        s = {'edit': {'source': 'a.png', 'target': 'b.png', 'mask': 'mask.png', 'before': '1',
                      'after': '2', 'mask_hash': '3'}}
        receipt = dict(source='a.png', target='b.png', mask='mask.png', source_sha256='1', target_sha256='2',
                       mask_sha256='3', outside_pixels=123, different_pixels=0)
        for key in ('source', 'target', 'mask', 'source_sha256', 'target_sha256', 'mask_sha256'):
            self.assertIsNone(a.bind_audit(s, {'ok': True, 'pixel_audit': {**receipt,key:'wrong'}}))
        self.assertEqual(a.bind_audit(s, {'ok': True, 'pixel_audit': receipt}), {'outside':123,'different':0})

