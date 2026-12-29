"""Offline Work prefix, evidence and isolation checks for Step 3.7 Flash."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import threading
import unittest
from unittest.mock import patch

from revon import decisions, stepfun
from revon_client import ChatMessage, CompletionResult, ModelStreamInterrupted
from work_tools import completed_tool_checkpoint
from . import conversation, step_work


READ = 'keystone_read_file'
MODEL = 'step-3.7-flash'


def declaration(name=READ, read=True):
    return {'type': 'function', 'function': {'name': name, 'description': 'Read local data',
            'parameters': {'type': 'object', 'required': ['path', 'mode'], 'properties': {
                'path': {'type': 'string'}, 'mode': {'enum': ['text', 'binary']}}}},
            'x-keystone-meta': {'read_only': read, 'tags': ['local']}}


def call(name=READ, identifier='c1'):
    return {'type': 'function', 'id': identifier, 'function': {
        'name': name, 'arguments': '{"path":"ticket.txt","mode":"text"}'}}


def receipt(text):
    return {'ok': True, 'content': text, 'error': '', 'meta': {
        'authorization': 'allow', 'execution_state': 'completed', 'request_digest': 'digest',
        'action_id': 'local-action', 'event_id': 'local-event', 'run_id': 'local-run', 'task_id': 'local-task',
        'error_code': '', 'truncated': True, 'artifact': {'id': 'keep-artifact'}, 'trust': 'untrusted'}}


class Client:
    def __init__(self, marker, retry=False):
        self.marker, self.retry = marker, retry
        self.wire, self.calls = [], []

    def list_tools(self, **kw):
        return [declaration(), declaration('keystone_write_file', False)]

    def stream_chat(self, messages, *, tools, **kw):
        self.wire.append(deepcopy(([m.to_dict() for m in messages], tools)))
        if len(self.wire) == 1:
            return CompletionResult('', tool_calls=[call()], reasoning_content='keep replay')
        if len(self.wire) == 2 and self.retry:
            raise ModelStreamInterrupted('dropped after the read')
        return CompletionResult(self.marker)

    def call_tool(self, name, args):
        self.calls.append((name, args))
        return receipt(self.marker)


def work(marker, retry=False, step_plan=True, todos=True, **options):
    client = Client(marker, retry)
    messages = [ChatMessage('user', 'read ticket.txt once')]
    checkpoints = []
    conversation.run(client, messages, model=MODEL, effort='low', step_plan=step_plan,
                     authorize=lambda *_: None, tool_filter=lambda name: name == READ,
                     checkpoint=checkpoints.append, status=lambda _: None, chunk=lambda _: None,
                     next_round=lambda: None, cancel=threading.Event(), max_turns=3,
                     system_context='fixed identity', on_todos=(lambda _: None) if todos else None,
                     on_question=lambda *_: None,
                     **options)
    return client, checkpoints


class StepWorkTests(unittest.TestCase):
    def test_gate_uses_the_actual_model_and_subscription_endpoint(self):
        provider = {'baseURL': stepfun.PLAN_URL, 'model': MODEL}
        self.assertTrue(step_work.enabled(provider))
        for change in ({'model': 'step-5'}, {'model': 'step-3.5-flash-2603'},
                       {'baseURL': 'https://api.stepfun.com/v1'}, {'baseURL': stepfun.PLAN_URL + '/other'},
                       {'wire': 'anthropic'}, {'adapt': False}):
            self.assertFalse(step_work.enabled({**provider, **change}))

    def test_catalog_is_stable_across_order_and_tag_changes_without_losing_constraints(self):
        original = declaration()
        snapshot = deepcopy(original)
        alternate = deepcopy(original)
        alternate['x-keystone-meta']['tags'] = ['private search tags']
        fn = alternate['function']
        fn['parameters']['required'].reverse()
        fn['parameters']['properties'] = dict(reversed(fn['parameters']['properties'].items()))
        alternate['function'] = dict(reversed(fn.items()))
        extension = declaration('keystone_custom')
        local = {'keystone_custom': (extension, ('mcp', 'custom'))}
        left, readers = step_work.catalog(conversation.tool_schemas([original], local), local)
        right, _ = step_work.catalog(conversation.tool_schemas([alternate], local), local)
        self.assertEqual(json.dumps(left), json.dumps(right))
        self.assertEqual(original, snapshot)
        self.assertEqual(readers, {READ})
        self.assertEqual(left[0]['function']['name'], READ)
        self.assertNotIn('x-keystone-meta', left[0])
        self.assertEqual(step_work.catalog([original], {})[0], left[:1])
        self.assertEqual(step_work.catalog([original], {READ: object()})[1], set())
        self.assertEqual(step_work.catalog([declaration(read=False)], {})[1], set())
        self.assertEqual(step_work.catalog([declaration('keystone_write_file')], {})[1], set())
        self.assertEqual(step_work.catalog([], {}), (None, set()))
        fn['parameters']['properties']['mode']['enum'].reverse()
        self.assertNotEqual(left[0], step_work.catalog([alternate], {})[0][0])

    def test_projection_is_only_for_a_matching_successful_read(self):
        def project(value, name=READ, identifier='c1'):
            pair = [ChatMessage('assistant', '', tool_calls=[call(name)]),
                    ChatMessage('tool', json.dumps(value), tool_call_id=identifier)]
            return step_work.model_messages(pair, {READ})[-1]
        original = receipt('literal {"request_digest":"keep"}\n')
        projected = project(original)
        result = json.loads(projected.content)
        self.assertEqual(projected.tool_call_id, 'c1')
        self.assertEqual(result['content'], original['content'])
        self.assertEqual(result['meta'], {k: original['meta'][k] for k in
                         ('authorization', 'execution_state', 'truncated', 'artifact', 'trust')})
        self.assertEqual(json.loads(project(original, 'keystone_write_file').content), original)
        self.assertEqual(json.loads(project(original, identifier='unrelated').content), original)
        for flag in ({'execution_state': 'unknown'}, {'execution_state': 'not_started'},
                     {'authorization': 'deny'}, {'error_code': 'partial'}, {'action_id': ''}):
            other = {**original, 'meta': {**original['meta'], **flag}}
            self.assertEqual(json.loads(project(other).content), other)
        for change in ({'ok': False}, {'error': 'warning'}):
            other = {**original, **change}
            self.assertEqual(json.loads(project(other).content), other)

    def test_retries_retain_the_full_local_checkpoint_and_one_dispatch(self):
        with patch.object(conversation, 'MODEL_RETRY_DELAYS', (0,)):
            client, saved = work('ticket-private', retry=True)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(saved), 1)
        self.assertEqual(len(client.wire), 3)
        self.assertEqual(client.wire[1], client.wire[2])
        start, tools = client.wire[0]
        follow, follow_tools = client.wire[1]
        self.assertEqual(start, follow[:len(start)])
        self.assertEqual(tools, follow_tools)
        self.assertNotIn('keystone_write_file', [t['function']['name'] for t in tools])
        self.assertEqual(follow[-2]['reasoning_content'], 'keep replay')
        self.assertNotIn('request_digest', follow[-1]['content'])
        self.assertIn('ticket-private', follow[-1]['content'])
        self.assertEqual(completed_tool_checkpoint(saved[0])[0][2]['meta']['request_digest'], 'digest')
        descriptions = [t['function']['description'] for t in tools]
        self.assertIn(decisions.GUIDANCE, start[0]['content'])
        self.assertNotIn(decisions.GUIDANCE, descriptions)
        self.assertNotIn(conversation.TODO_GUIDANCE, start[0]['content'])
        self.assertEqual(descriptions.count(conversation.TODO_GUIDANCE), 1)

    def test_role_and_workspace_changes_cannot_reuse_another_sessions_data(self):
        def one(mark):
            c, _ = work(mark, role_context='role-' + mark, work_environment='workspace-' + mark,
                        turn_context='context-' + mark)
            return c.wire
        markers = ['sample-%02d' % i for i in range(8)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            samples = list(executor.map(one, markers))
        prefix = samples[0][0][0][0]['content'].split('role-')[0]
        # This fixture grants only READ. Other tools' instructions would
        # both leak across roles and fragment the cached shared prefix.
        self.assertIn("只调用本轮提供的工具。", prefix)
        self.assertIn("工作区内读文件优先用相对路径。", prefix)
        self.assertIn("复用成功结果和附件，勿重复执行。", prefix)
        self.assertIn("用户明确要求先询问时也先等答复。", prefix)
        self.assertNotIn("keystone_delete_file", prefix)
        self.assertNotIn("连接器中的删除", prefix)
        for mark, sample in zip(markers, samples):
            (start, tools), (follow, _) = sample
            self.assertEqual(start[0]['content'], prefix + 'role-' + mark)
            self.assertEqual(tools, samples[0][0][1])
            self.assertEqual(follow[:len(start)], start)
            self.assertNotIn('workspace-', start[0]['content'])
            self.assertIn('workspace-' + mark, start[1]['content'])
            self.assertIn('context-' + mark, start[-1]['content'])
            self.assertFalse(any(other in json.dumps(sample) for other in markers if other != mark))

    def test_only_a_matching_recovered_read_is_coalesced(self):
        for retry, changed, expected in ((True, False, 1), (False, False, 2), (True, True, 2)):
            with self.subTest(retry=retry, changed=changed):
                repeated = call(identifier='new-call')
                repeated['function']['arguments'] = json.dumps({
                    'mode': 'text', 'path': 'other.txt' if changed else 'ticket.txt'})
                replies = [CompletionResult('', tool_calls=[call()])]
                if retry:
                    replies.append(ModelStreamInterrupted('interrupted at final answer'))
                replies.extend((CompletionResult('', tool_calls=[repeated]), CompletionResult('ok')))
                with (patch.object(conversation, 'MODEL_RETRY_DELAYS', (0,)),
                      patch.object(Client, 'stream_chat', side_effect=replies)):
                    client, saved = work('run-local-only')
                self.assertEqual(len(client.calls), expected)
                last = saved[-1][-1]
                self.assertEqual(last.tool_call_id, 'new-call')
                reply = json.loads(last.content)
                self.assertEqual(reply['meta'].get('reused_read', False), expected == 1)
                self.assertEqual(reply['meta']['action_id'], 'local-action')

    def test_replayed_reads_require_an_entire_matching_batch(self):
        args = json.loads(call()['function']['arguments'])
        completed = (READ, args, receipt('evidence'))
        self.assertFalse(step_work.repeated_reads([call()], [completed, completed], {READ}))
        self.assertFalse(step_work.repeated_reads([call()], [completed], set()))
        self.assertFalse(step_work.repeated_reads([call()], [(READ, args, {'error': 'denied'})], {READ}))
        other = call()
        other['function']['arguments'] = '{"lines":false}'
        self.assertFalse(step_work.repeated_reads([other], [(READ, {'lines': 0}, receipt('ok'))], {READ}))

    def test_other_routes_keep_original_order_and_receipts(self):
        client, _ = work('fixture', step_plan=False, role_context='role-first')
        (start, tools), (follow, _) = client.wire
        self.assertTrue(start[0]['content'].startswith('fixed identity\nrole-first\n'))
        self.assertIn("用户明确要求先询问时也先等答复。", start[0]["content"])
        self.assertNotIn("keystone_delete_file", start[0]["content"])
        self.assertIn('x-keystone-meta', tools[0])
        self.assertIn('request_digest', follow[-1]['content'])
        self.assertIn(conversation.TODO_GUIDANCE, [t['function']['description'] for t in tools])

    def test_delete_guidance_is_scoped_to_the_tools_actually_granted(self):
        for step_plan in (True, False):
            for delete, connector in ((True, False), (False, True), (True, True), (False, False)):
                names = {READ}
                if delete:
                    names.add("keystone_delete_file")
                if connector:
                    names.add("mcp_sample")
                prompt = conversation._work_tool_context(names, stable_work=step_plan)
                self.assertEqual("keystone_delete_file" in prompt, delete)
                self.assertEqual("先确认已保存可恢复的副本" in prompt, connector)
                self.assertIn("等用户回答", prompt)

    def test_checklist_toggle_only_changes_its_own_declaration(self):
        enabled, _ = work('first')
        disabled, _ = work('second', todos=False)
        start, tools = enabled.wire[0]
        other, restricted = disabled.wire[0]
        self.assertEqual(start, other)
        self.assertEqual(restricted, [row for row in tools
                                     if row['function']['name'] != conversation.UPDATE_TODOS])
        self.assertEqual(len(tools), len(restricted) + 1)

    def test_chat_to_work_handoff_rebuilds_only_the_current_catalog(self):
        class Handoff(Client):
            def stream_chat(self, messages, *, tools, **kw):
                self.wire.append(deepcopy(([m.to_dict() for m in messages], tools)))
                if len(self.wire) == 1:
                    switch = call(conversation.ENTER_WORK, 'switch')
                    switch['function']['arguments'] = '{"reason":"Read the workspace file"}'
                    return CompletionResult('', tool_calls=[switch])
                if len(self.wire) == 2:
                    return CompletionResult('', tool_calls=[call()])
                return CompletionResult(self.marker)

        client = Handoff('result')
        conversation.run(client, [ChatMessage('user', 'read ticket.txt once')],
                         model=MODEL, effort='low', step_plan=True, max_turns=4,
                         authorize=lambda *_: None, cancel=threading.Event(),
                         checkpoint=lambda _: None, status=lambda _: None,
                         next_round=lambda: None, chunk=lambda _: None,
                         system_context='shared', role_context='role-text',
                         chat_mcp=({}, None), mcp=({}, None), on_todos=lambda _: None,
                         enter_work=lambda *_: 'turn details', work_environment='workspace-token')
        (chat, before), (start, after), (end, last) = client.wire
        self.assertNotIn('workspace-token', json.dumps(chat))
        self.assertIn(conversation.TODO_GUIDANCE, chat[0]['content'])
        self.assertNotIn(READ, [t['function']['name'] for t in before])
        self.assertIn(conversation.ENTER_WORK, [t['function']['name'] for t in before])
        self.assertIn(READ, [t['function']['name'] for t in after])
        self.assertNotIn(conversation.ENTER_WORK, [t['function']['name'] for t in after])
        self.assertIn('workspace-token', start[1]['content'])
        self.assertTrue(start[0]['content'].endswith('role-text'))
        self.assertEqual(after, last)
        self.assertEqual(start, end[:len(start)])
        self.assertNotIn('request_digest', end[-1]['content'])
        self.assertEqual(len(client.calls), 1)
