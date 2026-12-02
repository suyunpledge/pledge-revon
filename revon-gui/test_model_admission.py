"""Regression coverage for sharing desktop model slots through response completion."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import io
import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

import model_admission
from http_transport import RequestCancelled
from phase_client import PhaseClient
from revon.secrets import SecretScope
from revon_client import GatewayError, RevonGatewayClient, http_error_detail, open_model_response


URL = 'http://127.0.0.1:8801/v1/chat/completions'


class ModelAdmissionTests(unittest.TestCase):
    def test_cancelled_waiter_does_not_block_fifo_or_other_endpoints(self):
        entered = []
        stop = threading.Event()
        deadline = time.monotonic() + 5

        def worker(index, queued):
            def notify(kind, _message):
                if kind == 'queue':
                    queued.set()
            with model_admission.local_model_slot(URL, deadline, stop if index == 1 else None, notify):
                entered.append(index)

        with patch.object(model_admission, 'ACTIVE_MODELS', 1), ThreadPoolExecutor(4) as jobs:
            with model_admission.local_model_slot(URL.replace('127.0.0.1', 'localhost'), deadline):
                futures = []
                for index in range(3):
                    queued = threading.Event()
                    futures.append(jobs.submit(worker, index, queued))
                    self.assertTrue(queued.wait(2))
                with model_admission.local_model_slot(URL.replace('8801', '8802'), deadline):
                    self.assertEqual(entered, [])
                with patch.object(model_admission, 'MAX_WAITING', 3):
                    with self.assertRaisesRegex(model_admission.ModelAdmissionError, '排队已满'):
                        with model_admission.local_model_slot(URL, deadline):
                            self.fail('should not acquire capacity')
                stop.set()
                with self.assertRaises(RequestCancelled):
                    futures[1].result(2)
            futures[0].result(2)
            futures[2].result(2)
            self.assertEqual(entered, [0, 2])

    def test_stream_holds_slot_while_an_independent_phase_waits(self):
        release = threading.Event()
        received = threading.Event()
        phase_sent = threading.Event()

        @contextmanager
        def stream_open(_req, **_kw):
            yield io.BytesIO(b'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')

        @contextmanager
        def phase_open(_req, **_kw):
            phase_sent.set()
            yield io.BytesIO(b'{}')

        def during_body(_text):
            received.set()
            self.assertTrue(release.wait(3))

        rows = [{'id': 'p', 'config': {'model': 'test', 'baseURL': URL.rsplit('/', 2)[0]}}]
        scope = SecretScope()
        self.addCleanup(scope.close)
        phase = PhaseClient(rows, ['p', 'test'], {}, scope)
        client = RevonGatewayClient(URL.split('/v1/')[0])
        self.addCleanup(client.secret_scope.close)
        def phase_request():
            with phase.router.transport._response_opener(Request(URL), timeout=2) as resp:
                return resp.read()
        with (patch.object(model_admission, 'ACTIVE_MODELS', 1),
              patch('phase_client.open_response', phase_open), patch('revon_client.open_response', stream_open),
              ThreadPoolExecutor(2) as jobs):
            streamed = jobs.submit(client.stream_chat, [], on_chunk=during_body)
            try:
                self.assertTrue(received.wait(2))
                waiting = jobs.submit(phase_request)
                self.assertFalse(phase_sent.wait(.15))
            finally:
                release.set()
            self.assertEqual(streamed.result(2).text, 'OK')
            self.assertEqual(waiting.result(2), b'{}')

    def test_only_verified_predispatch_refusals_are_retried(self):
        def refusal(url=URL, state='not_started', marked=True):
            headers = {'Retry-After': '0', 'X-Keystone-Retryable': str(int(marked))}
            body = json.dumps({'error': {'type': 'gateway_busy'}, 'execution_state': state}).encode()
            return HTTPError(url, 503, 'busy', headers, io.BytesIO(body))
        for error in (refusal(state='unknown'), refusal(marked=False), refusal(url=URL+'?redirect')):
            with patch('revon_client.open_response', side_effect=error) as send:
                with self.assertRaises(HTTPError) as caught:
                    with open_model_response(Request(URL), 2, None):
                        self.fail('no response')
                self.assertEqual(send.call_count, 1)
                self.assertIn('gateway_busy', http_error_detail(caught.exception))
                self.assertTrue(error.fp.closed)
        accepted = refusal()
        with patch('revon_client.open_response', side_effect=[accepted, io.BytesIO(b'ok')]) as send:
            with open_model_response(Request(URL), 2, None) as resp:
                self.assertEqual(resp.read(), b'ok')
            self.assertEqual(send.call_count, 2)
            self.assertTrue(accepted.fp.closed)
        with patch('revon_client.open_response', return_value=io.BytesIO()) as send:
            with self.assertRaises(HTTPError):
                with open_model_response(Request(URL), 2, None):
                    raise refusal()
            self.assertEqual(send.call_count, 1)
        stop = threading.Event()
        pending = refusal()
        with patch('revon_client.open_response', side_effect=pending) as send:
            with self.assertRaises(RequestCancelled):
                with open_model_response(Request(URL), 2, stop, lambda *_: stop.set()):
                    self.fail('stopped while backing off')
            self.assertTrue(pending.fp.closed)
            send.assert_called_once()

    def test_phase_refusal_retries_only_for_the_explicit_desktop_gateway(self):
        base = URL.split('/v1/')[0]
        scope = SecretScope()
        self.addCleanup(scope.close)
        for trusted, attempts in ((None, 1), (base, 2)):
            rows = [{'id': 'p', 'config': {'model': 'test', 'baseURL': base+'/v1'}}]
            phase = PhaseClient(rows, ['p', 'test'], {}, scope, gateway_url=trusted)
            error = HTTPError(URL, 503, 'busy', {'Retry-After': '0', 'X-Keystone-Retryable': '1'},
                              io.BytesIO(b'{"error":{"type":"gateway_busy"},"execution_state":"not_started"}'))
            with patch('phase_client.open_response', side_effect=[error, io.BytesIO(b'ok')]) as send:
                if trusted:
                    with phase.router.transport._response_opener(Request(URL), timeout=2) as resp:
                        self.assertEqual(resp.read(), b'ok')
                else:
                    with self.assertRaises(HTTPError) as caught:
                        with phase.router.transport._response_opener(Request(URL), timeout=2):
                            self.fail('ordinary providers cannot request an admission replay')
                    self.assertIn('gateway_busy', http_error_detail(caught.exception))
                self.assertTrue(error.fp.closed)
                self.assertEqual(send.call_count, attempts)

    def test_queue_deadline_does_not_submit_or_leave_a_ticket(self):
        with patch.object(model_admission, 'ACTIVE_MODELS', 1), patch('revon_client.open_response') as send:
            with model_admission.local_model_slot(URL, time.monotonic() + 2):
                with self.assertRaisesRegex(GatewayError, '排队等待超时'):
                    with open_model_response(Request(URL), .025, None):
                        self.fail('no response')
                send.assert_not_called()
            with open_model_response(Request(URL), 1, None):
                pass
            send.assert_called_once()
