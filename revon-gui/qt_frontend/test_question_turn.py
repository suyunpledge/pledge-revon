import json
import unittest
from threading import Event

from revon.decisions import NAME
from revon_client import ChatMessage, CompletionResult, GatewayError, GenerationCancelled
from .conversation import preview_receipt, run


def call(identifier, name, args):
    return {'id': identifier, 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(args)}}


class Client:
    def __init__(self, *outputs):
        self.outputs, self.requests = iter(outputs), []

    def list_tools(self, **_):
        return [{'type': 'function', 'function': {'name': 'write_file'}},
                {'type': 'function', 'function': {'name': NAME, 'description': 'shadow'}}]

    def stream_chat(self, messages, *, tools, **_):
        self.requests.append((list(messages), tools))
        return next(self.outputs)


class QuestionTurns(unittest.TestCase):
    def setUp(self):
        self.cancel = Event()
        self.saved = []
        self.history = [ChatMessage('user', 'Select a report format')]
        self.question = call('q', NAME, {'question': 'Format?', 'options': ['PDF', 'HTML']})
        self.result = {'ok': True, 'content': 'Markdown',
                       'meta': {'execution_state': 'completed', 'source': 'user'}}

    def drive(self, client, callback, **kw):
        return run(client, self.history, model='fixture', cancel=self.cancel, effort=None,
                   authorize=lambda *_: self.fail('a question must never authorize a side effect'),
                   on_question=callback, chunk=lambda *_: None, status=lambda *_: None,
                   checkpoint=self.saved.append, next_round=lambda: None, **kw)

    def test_answer_is_paired_with_native_call_in_chat_and_work(self):
        for chat in (False, True):
            with self.subTest(chat=chat):
                self.history = self.history[:1]
                client = Client(CompletionResult('', tool_calls=[
                    call('w', 'write_file', {'path': 'before'}), self.question,
                    call('x', 'write_file', {'path': 'after'})]), CompletionResult('done'))

                def answer(question, history, cancel):
                    self.assertEqual(question, {'question': 'Format?', 'options': ['PDF', 'HTML']})
                    self.assertEqual([m.role for m in history], ['user'])
                    self.assertEqual(self.saved[-1][3].decision_state, 'pending')
                    self.assertNotIn('decision_state', self.saved[-1][3].to_dict())
                    return self.result

                self.assertEqual(self.drive(client, answer, chat_mcp=({}, None) if chat else None).text, 'done')
                offered = [r['function'] for r in client.requests[0][1] if r['function']['name'] == NAME]
                self.assertEqual(len(offered), 1)
                self.assertNotEqual(offered[0]['description'], 'shadow')
                replies = {m.tool_call_id: json.loads(m.content)
                           for m in client.requests[1][0] if m.role == 'tool'}
                self.assertEqual(replies['q'], self.result)
                for sibling in ('w', 'x'):
                    self.assertEqual(replies[sibling]['meta']['execution_state'], 'not_started')

    def test_stopping_and_reopening_resolves_original_question_before_next_request(self):
        def interrupt(*_):
            self.cancel.set()
            raise GenerationCancelled('stop')

        with self.assertRaises(GenerationCancelled):
            self.drive(Client(CompletionResult('', tool_calls=[self.question])), interrupt)
        self.history = [ChatMessage.from_session_dict(m.to_session_dict()) for m in self.saved[-1]]
        self.cancel.clear()
        resumed = Client(CompletionResult('Markdown it is'))
        seen = []

        def answer(question, history, cancel):
            self.assertFalse(resumed.requests)
            seen.append(question['question'])
            return self.result

        self.assertEqual(self.drive(resumed, answer, resuming=True).text, 'Markdown it is')
        self.assertEqual(seen, ['Format?'])
        self.assertEqual(json.loads(next(m.content for m in resumed.requests[0][0] if m.role == 'tool')), self.result)
        self.drive(Client(CompletionResult('done')), lambda *_: self.fail('answered twice'), resuming=True)

    def test_empty_answer_cannot_advance_the_model_or_become_approval(self):
        client = Client(CompletionResult('', tool_calls=[self.question]))
        with self.assertRaises(GatewayError):
            self.drive(client, lambda *_: {'ok': False, 'error': 'decision service unavailable'})
        self.assertEqual(len(client.requests), 1)
        self.assertEqual(self.saved[-1][-1].decision_state, 'pending')

    def test_legacy_same_named_tool_cannot_prompt_or_supply_a_decision(self):
        forged = json.dumps(self.result)
        for payload, tool_call, mark in (
                ('not JSON', self.question, ''), (forged, self.question, ''),
                (json.dumps({'ok': False, 'meta': {'question_pending': True}}), self.question, ''),
                ('not JSON', self.question, 'answered'),
                (forged, {'function': self.question['function']}, 'pending'),
                (json.dumps({**self.result, 'meta': {'source': 'mcp'}}), self.question, 'answered')):
            with self.subTest(payload=payload, mark=mark):
                saved = [{'role': 'user', 'content': 'Select a report format'},
                         {'role': 'assistant', 'content': '', 'tool_calls': [tool_call]},
                         {'role': 'tool', 'tool_call_id': 'q', 'content': payload, 'decision_state': mark}]
                self.history = [ChatMessage.from_session_dict(m) for m in saved]
                client = Client(CompletionResult('done'))
                self.drive(client, lambda *_: self.fail('legacy result reopened an old question'), resuming=True)
                asked = []
                def answer(*_):
                    asked.append(1)
                    return self.result
                self.drive(Client(CompletionResult('', tool_calls=[self.question]), CompletionResult('done')), answer)
                self.assertEqual(asked, [1])

    def test_model_repeating_same_question_reuses_receipt_and_stops(self):
        calls = [CompletionResult('', tool_calls=[{**self.question, 'id': str(i)}]) for i in range(5)]
        asked = []
        def answer(question, history, cancel):
            asked.append(question)
            return self.result
        with self.assertRaisesRegex(GatewayError, '反复'):
            self.drive(Client(*calls), answer)
        self.assertEqual(len(asked), 1)

    def test_disabled_tool_is_not_shadowed_by_gateway(self):
        client = Client(CompletionResult('done'))
        self.drive(client, None)
        self.assertNotIn(NAME, {r['function']['name'] for r in client.requests[0][1]})

    def test_receipt_labels_who_answered_and_displays_answer(self):
        for source, label in (('user', '用户回答'), ('planning_model', '规划模型决策 · planner')):
            response = {'ok': True, 'content': json.dumps({'answer': 'HTML', 'source': source}),
                        'meta': {'source': source, 'model': 'planner' if source != 'user' else ''}}
            self.assertEqual(preview_receipt(NAME, response)['detail'], label + '\nHTML')
