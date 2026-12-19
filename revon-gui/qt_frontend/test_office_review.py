"""End-to-end Work loop with real local files and deterministic model batches."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from revon_client import ChatMessage, CompletionResult, GenerationCancelled
from .conversation import run
from .office_controller import OfficeController
from .office_workspace import OfficeWorkspace
from .test_office_insights import DATA, COLUMN
from .work_acceptance import conditions


class ReviewTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.store = OfficeWorkspace(self.root)
        self.ui = OfficeController(lambda: self.root)
        self.sheet = self.store.create('spreadsheet', '净增量', {**DATA, 'T1.chart': COLUMN})
        self.sheet_id = self.sheet['id']
        self.cancel, self.waiting = Event(), Event()
        self.calls, self.dispatched = [], []
        self.messages = [ChatMessage('user', '修改表格')]
        self.batches = []
        self.saved = []
        self.access = []

    def list_tools(self, **kw):
        return []

    def stream_chat(self, messages, **options):
        self.calls.append(messages)
        if not self.batches:
            return CompletionResult('已处理')
        raw = self.batches.pop(0)
        return CompletionResult('', tool_calls=[
            dict(type='function', id=f'c{len(self.calls)}_{i}',
                 function=dict(name='keystone_office_' + key, arguments=json.dumps(args)))
            for i, (key, args) in enumerate(raw)])

    def dispatch(self, target, args, cancel):
        self.dispatched.append(target[1])
        return self.ui.call(target[1], target[2], args, cancel)

    def execute(self, resuming=False):
        return run(self, self.messages, model='step-3.7-flash', effort=None, cancel=self.cancel,
                   authorize=lambda name, args, _: self.access.append(name), chunk=lambda *_: None,
                   checkpoint=self.saved.append, next_round=lambda: None, step_plan=True,
                   status=lambda s: self.waiting.set() if '等待审核' in s else None,
                   mcp=(self.ui.tools(self.root), self.dispatch), office_review=self.ui.wait_review,
                   resuming=resuming, workspace=str(self.root))

    def batch(self):
        self.batches = [[('apply', dict(id=self.sheet_id, version=1, suggestions={'B3': '19', 'B4': '47'}))]]

    def decide(self, action):
        card = self.store.load(self.sheet_id)['pending'][0]
        self.store.change(self.sheet_id, action, {'id': card['id']})

    def test_no_model_polling_and_readback_after_all_cards(self):
        self.batch()
        self.batches.append(self.batches[0])
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.execute)
            try:
                self.assertTrue(self.waiting.wait(3))
                self.decide('accept')
                self.assertFalse(self.cancel.wait(.35))
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.dispatched, ['office_apply'])
                self.decide('accept')
                future.result(timeout=3)
            finally:
                self.cancel.set()
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.dispatched, ['office_apply'])
        self.assertTrue(json.loads(self.calls[-1][-1].content)['meta']['reused'])
        data = json.loads(json.loads(self.calls[1][-1].content)['content'])
        self.assertEqual((data['version'], data['review'], data['pending']), (4, 'accepted', 0))
        self.assertEqual(set(data['verified_fields']), {'B3', 'B4'})
        self.assertIn('keystone_office_read', self.access)

    def test_cancel_restore_and_reject_without_replay(self):
        self.batch()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.execute)
            try:
                self.assertTrue(self.waiting.wait(3))
            finally:
                self.cancel.set()
            with self.assertRaises(GenerationCancelled):
                future.result(timeout=2)
        self.messages = self.saved[-1]
        self.cancel.clear()
        self.decide('reject')
        self.assertIn('拒绝', self.execute(True).text)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.dispatched, ['office_apply'])

    def test_unrelated_pending_is_not_a_dependency_and_undo_invalidates(self):
        self.store.change(self.sheet_id, 'apply', {'version': 1, 'suggestions': {'A1': 'other'}}, 'ai')
        response = self.ui.call('office_apply', self.root, dict(id=self.sheet_id, version=2,
                                suggestions={'B3': '5'}), self.cancel)
        ids = set(json.loads(response['content'])['awaiting_review'])
        self.assertEqual(len(ids), 1)
        self.store.change(self.sheet_id, 'accept', {'id': next(iter(ids))})
        self.assertEqual(self.ui.wait_review(str(self.root), self.sheet_id, ids, self.cancel)['pending'], 1)
        self.store.change(self.sheet_id, 'undo', {'author': 'ai'})
        with self.assertRaises(ValueError):
            self.ui.wait_review(str(self.root), self.sheet_id, ids, self.cancel)

    def test_resume_after_review_uses_saved_decisions_before_generation(self):
        self.batch()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.execute)
            try:
                self.assertTrue(self.waiting.wait(3))
            finally:
                self.cancel.set()
            with self.assertRaises(GenerationCancelled):
                future.result(timeout=2)
        self.messages = self.saved[-1]
        self.decide('accept')
        self.decide('accept')
        self.cancel.clear()
        self.execute(True)
        self.assertEqual(self.dispatched, ['office_apply'])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.store.load(self.sheet_id)['version'], 4)
        self.assertTrue(any(m.role == 'tool' and 'verified_fields' in m.content for m in self.calls[-1]))

    def linked(self, both=True):
        self.messages = [ChatMessage('user', '插入文档和演示，保留与源表的更新关系。')]
        ref = json.dumps(dict(source=self.sheet_id, version=1, chart='T1.chart'))
        doc = ('create', dict(kind='document', title='简报', fields={'P1.chart': ref}))
        slides = ('create', dict(kind='presentation', title='汇报', fields={'S1.chart': ref}))
        self.batches = [[doc, doc, slides] if both else [doc]]

    def test_repeated_creation_and_native_chart_proof(self):
        self.linked()
        reply = self.execute().text
        self.assertIn('已验证', reply)
        self.assertIn('P1.chart', reply)
        self.assertIn('S1.chart', reply)
        self.assertEqual(self.dispatched, ['office_create']*2 + ['office_read']*2)
        self.assertEqual(len(self.store.recent()), 3)
        self.assertEqual(len(self.calls), 2)

    def test_missing_second_target_or_stale_source_is_not_proof(self):
        self.linked(False)
        self.assertIn('未验证', self.execute().text)
        self.store.change(self.sheet_id, 'apply', dict(version=1, changes=[
            dict(field='B4', before='0', value='2')]))
        doc = next(d for d in self.store.recent() if d['kind'] == 'document')
        self.messages = [ChatMessage('user', '核对文档，保留与源表的关联')]
        self.batches = [[('read', dict(id=doc['id'], chart='P1.chart'))]]
        self.assertIn('不一致', self.execute().text)
        self.assertEqual(conditions('保持与源表实时同步', False)[0]['kind'], 'other')
        self.assertEqual(conditions('保留正文', False)[0]['kind'], 'other')

    def test_valid_version_with_wrong_data_or_prior_turn_is_not_proof(self):
        self.linked()
        self.assertIn('已验证', self.execute().text)
        self.messages.append(ChatMessage('user', '保留与源表的更新关系'))
        self.assertIn('未验证', self.execute().text)
        doc = next(d for d in self.store.recent() if d['kind'] == 'document')
        saved = self.store.load(doc['id'])
        snapshot = json.loads(saved['fields']['P1.chart'])
        snapshot['data']['B2'] = '99'
        saved['fields']['P1.chart'] = json.dumps(snapshot)
        self.store.save(saved)
        self.messages = [ChatMessage('user', '核对文档，保留与源表的更新关系')]
        self.batches = [[('read', dict(id=doc['id'], chart='P1.chart'))]]
        self.assertIn('不一致', self.execute().text)

    def test_alias_conflicts_and_compact_refresh_keep_version_checks(self):
        def tool(operation, **args):
            return self.ui.call('office_' + operation, self.root, args, self.cancel)

        self.assertFalse(tool('create', kind='document', title='简报',
                              fields={'P1.text': 'a', 'P1': 'b'})['ok'])
        for kind, key in [('document', 'sections'), ('presentation', 'slides')]:
            result = tool('create', kind=kind, title='简报', **{key: '[{}]'})
            self.assertFalse(result['ok'])
            self.assertEqual(result['meta']['execution_state'], 'not_started')
        self.assertEqual(len(self.store.recent()), 1)
        ref = json.dumps(dict(source=self.sheet_id, version=1, chart='T1.chart'))
        created = tool('create', kind='presentation', title='汇报', fields={'S1.title': 'a', 'S1.chart': ref})
        doc_id = json.loads(created['content'])['id']
        fields = json.loads(tool('read', id=doc_id)['content'])['fields']
        self.assertEqual(fields['S1'], 'a')
        self.assertEqual(json.loads(fields['S1.chart']), json.loads(ref))
        self.store.change(self.sheet_id, 'apply', dict(version=1, changes=[
            dict(field='B4', before='0', value='2')]))
        fresh = json.loads(tool('read', id=self.sheet_id, chart='T1.chart')['content'])['embed']
        changes = [dict(field='S1.chart', before=fields['S1.chart'], value=fresh)]
        self.store.change(doc_id, 'apply', dict(version=1, changes=[dict(field='S1', before='a', value='b')]))
        self.assertFalse(tool('apply', id=doc_id, version=1, changes=changes)['ok'])
        self.assertTrue(tool('apply', id=doc_id, version=2, changes=changes)['ok'])
        card = self.store.load(doc_id)['pending'][0]
        self.assertIn('spec', json.loads(card['changes'][0]['before']))
        self.store.change(doc_id, 'accept', dict(id=card['id']))
        chart = json.loads(tool('read', id=doc_id, chart='S1.chart')['content'])
        self.assertTrue(chart['source_current'])
        self.assertEqual(chart['points'][0]['y'], 12)
