"""Verify media protocols over loopback and keep generation credentials out of profiles."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import urlsplit

from .media_generation import ARK_PLAN_BASE, QWEN_PLAN_BASE, MediaGeneration, PRESETS, ToolFailure, api_base
from .media_models import MediaModels, _credential
import secret_store


PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO/a9XkAAAAASUVORK5CYII='
)
MP4 = b'\0\0\0\x18ftypmp42\0\0\0\0mp42isom'
KEY = 'revon-fixture-media-key'


class MediaTests(unittest.TestCase):
    def test_clarification_ends_turn_before_media_dispatch_and_respects_tool_filter(self):
        from unittest.mock import Mock
        from revon_client import CompletionResult
        from .conversation import MEDIA_CONTEXT
        from .media_generation import tool_set
        from .test_turn_budget import Client, drive

        question = '需要方图还是 1920×1080 的横图？'
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                client, dispatch = Client(), Mock()
                client.stream_chat = Mock(return_value=CompletionResult(question))
                result, _, _ = drive(client, mcp=(tool_set(), dispatch), tool_filter=lambda _: enabled)
                prompt = client.stream_chat.call_args.args[0]
                self.assertEqual(any(m.role == 'system' and MEDIA_CONTEXT in m.content for m in prompt), enabled)
                self.assertEqual(result.text, question)
                dispatch.assert_not_called()

    def test_exact_seedream_size_uses_decoded_file_and_stops_on_mismatch(self):
        from unittest.mock import Mock, patch
        from revon_client import CompletionResult
        from .media_generation import tool_set
        from .test_turn_budget import Client, drive
        with tempfile.TemporaryDirectory() as directory:
            runtime = MediaGeneration({'protocol': 'seedream-plan', 'url': ARK_PLAN_BASE,
                                       'model': PRESETS['seedream-plan'][3]}, KEY, threading.Event(), lambda _: None)
            args = {'prompt': 'a square', 'width': 2048, 'height': 2048}
            # Even the provider's size field can disagree with the bytes it sends.
            asset = {'size': '2048x2048', 'b64_json': base64.b64encode(PNG).decode()}
            with patch.object(runtime, '_json', return_value={'data': [asset]}) as post:
                response = runtime.run(directory, args['prompt'], 'image', width=2048, height=2048, image_size='2K')
            self.assertEqual(post.call_args.args[1]['size'], '2048x2048')
            post.assert_called_once()
            self.assertFalse(response['dimensions_match'])
            self.assertEqual(response['images'], [{'file': 'image-1.png', 'width': 1, 'height': 1}])
            self.assertEqual(Path(response['files'][0]).read_bytes(), PNG)
            client, dispatch = Client(), Mock(return_value=response)
            client.stream_chat = Mock(return_value=CompletionResult('', tool_calls=[
                {'id': key, 'type': 'function', 'function': {'name': 'keystone_generate_image',
                 'arguments': json.dumps(args)}} for key in ['first', 'duplicate']]))
            final, _, _ = drive(client, mcp=(tool_set(), dispatch))
            self.assertEqual(final.text, response['content'])
            self.assertIn('1 × 1', final.text)
            dispatch.assert_called_once()
            client.stream_chat.assert_called_once()

    def test_invalid_pixel_requests_do_not_submit(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            runtime = MediaGeneration({'protocol': 'seedream-plan', 'url': ARK_PLAN_BASE,
                                       'model': PRESETS['seedream-plan'][3]}, KEY, threading.Event(), lambda _: None)
            for options in ({'width': 2048}, {'height': True, 'width': 2048}, {'width': 0, 'height': 1024},
                            {'width': 32768, 'height': 64}, {'width': 512, 'height': 512},
                            {'width': 4096, 'height': 4096}, {'width': 2048, 'height': 2048, 'image_size': '1K'}):
                with self.subTest(options=options), patch.object(runtime, '_json') as post, self.assertRaises(ToolFailure):
                    runtime.run(directory, 'boat', 'output', **options)
                post.assert_not_called()

    def test_optional_visfunc_failure_preserves_verified_image(self):
        from unittest.mock import patch
        from .generated_image import inspect_image
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.png'
            path.write_bytes(PNG)
            with patch('qt_frontend.generated_image._text_reader', side_effect=ImportError) as reader:
                self.assertEqual(inspect_image(path)['height'], 1)
                reader.assert_not_called()
                self.assertEqual(inspect_image(path, inspect_text=True)['ocr']['status'], 'unavailable')

    def test_text_constraints_guide_generation_and_check_observed_boxes(self):
        from .generated_image import check_regions, layout_prompt, normalize_regions
        expected = [{'text': 'REVON', 'box': [0, 0, 1000, 500]}]
        whole_canvas = normalize_regions([{'text': 'REVON'}])
        self.assertEqual(whole_canvas, [{'text': 'REVON', 'box': [0, 0, 1000, 1000]}])
        self.assertEqual(normalize_regions([{'text': 'REVON', 'area': 'top_half',
                                             'box': [150, 60, 850, 480]}]), expected)
        self.assertIn(json.dumps(expected, ensure_ascii=False), layout_prompt('a poster', expected))
        with self.assertRaises(ToolFailure):
            normalize_regions([{'text': 'REVON', 'box': [0, 600, 1000, 500]}])
        line = {'text': 'REVON', 'bbox_px': [100, 25, 600, 90], 'score': .98, 'low_confidence': False}
        read = {'size_px': [800, 400], 'lines': [line]}
        self.assertEqual(check_regions(read, expected)[0]['status'], 'verified')
        line['bbox_px'] = [100, 175, 600, 260]
        self.assertEqual(check_regions(read, expected)[0]['status'], 'outside')
        self.assertEqual(check_regions(read, whole_canvas)[0]['status'], 'verified')
        line['low_confidence'] = True
        self.assertEqual(check_regions(read, expected)[0]['status'], 'unconfirmed')

    def test_plan_presets_keep_their_own_native_endpoint(self):
        for preset, base, route in (
                ('seedream-plan', ARK_PLAN_BASE, '/images/generations'),
                ('seedance-plan', ARK_PLAN_BASE, '/contents/generations/tasks'),
                ('qwen-plan-image', QWEN_PLAN_BASE, '/services/aigc/multimodal-generation/generation'),
                ('qwen-plan-video', QWEN_PLAN_BASE, '/services/aigc/video-generation/video-synthesis')):
            with self.subTest(preset=preset):
                model = PRESETS[preset][3]
                self.assertEqual(api_base(base + route, preset, model), base)
                with self.assertRaises(ValueError):
                    api_base('https://dashscope.aliyuncs.com/api/v1', preset, model)

    def test_seedream_fetches_one_image_and_reports_provider_rejection(self):
        from unittest.mock import patch
        import io
        from urllib.error import HTTPError
        with tempfile.TemporaryDirectory() as directory:
            runtime = MediaGeneration({'url': ARK_PLAN_BASE, 'protocol': 'seedream-plan',
                                       'model': PRESETS['seedream-plan'][3]}, KEY, threading.Event(), lambda _: None)
            with patch.object(runtime, '_json', return_value={'data': [{'b64_json': base64.b64encode(PNG).decode()}]}) as post:
                result = runtime.run(Path(directory), 'boat', 'image', image_size='1K')
                self.assertEqual(Path(result['files'][0]).read_bytes(), PNG)
                self.assertEqual(post.call_args.args[1]['size'], '1K')
                self.assertEqual(post.call_args.args[1]['response_format'], 'url')
                post.assert_called_once()
                runtime.run(Path(directory), 'boat', 'default')
                self.assertEqual(post.call_args.args[1]['size'], '1K')
            rejection = HTTPError(ARK_PLAN_BASE, 403, 'Forbidden', {}, io.BytesIO())
            rejection._keystone_detail = json.dumps({'error': {'code': 'AccessDenied.Unpurchased',
                                                                'message': 'Model unavailable'}})
            rejection.close()
            with patch('qt_frontend.media_generation.open_response', side_effect=rejection):
                with self.assertRaisesRegex(ToolFailure, '调用权益.*AccessDenied.Unpurchased') as failure:
                    runtime.run(Path(directory), 'boat', 'declined')
            self.assertEqual(failure.exception.state, 'not_started')
            self.assertFalse((Path(directory) / 'declined').exists())

    def test_submission_failure_does_not_retry_billable_post(self):
        from unittest.mock import patch
        from urllib.error import HTTPError
        with tempfile.TemporaryDirectory() as directory:
            runtime = MediaGeneration({'url': QWEN_PLAN_BASE, 'protocol': 'qwen-plan-video',
                                       'model': 'wan3.0-video'}, KEY, threading.Event(), lambda _: None)
            with (patch.object(runtime, '_json', side_effect=HTTPError(QWEN_PLAN_BASE, 502, '', {}, None)) as post,
                  self.assertRaises(ToolFailure) as failure):
                runtime.run(Path(directory), 'boat', 'video')
            self.assertEqual(failure.exception.state, 'unknown')
            post.assert_called_once()
            self.assertFalse((Path(directory) / 'video').exists())

    def test_qwen_plan_image_uses_native_request_and_extracts_the_asset(self):
        from unittest.mock import patch
        runtime = MediaGeneration({'protocol': 'qwen-plan-image', 'url': QWEN_PLAN_BASE,
                                   'model': 'qwen-image-3.0-pro'}, KEY, threading.Event(), lambda _: None)
        asset = 'https://example.org/generated.png'
        reply = {'output': {'choices': [{'message': {'content': [{'image': asset}]}}]}}
        with patch.object(runtime, '_json', return_value=reply) as post:
            self.assertEqual(runtime._assets(runtime._submit('boat', {}, '1K')), [{'url': asset}])
        url, body = post.call_args.args
        self.assertEqual(url, QWEN_PLAN_BASE + '/services/aigc/multimodal-generation/generation')
        self.assertEqual(body['parameters'], {'size': '1024*1024'})
        self.assertEqual(body['input']['messages'][0]['content'], [{'text': 'boat'}])

    def test_video_poll_retry_keeps_one_submission_and_model_specific_parameters(self):
        from unittest.mock import patch
        from urllib.error import HTTPError
        for preset, model, seconds in (('seedance-plan', 'doubao-seedance-2.0-fast', 4),
                                       ('qwen-plan-video', 'happyhorse-1.1-t2v', 3),
                                       ('qwen-plan-video', 'wan3.0-video', 2)):
            base = PRESETS[preset][2]
            ark = preset == 'seedance-plan'
            received = {'id': 'clip'} if ark else {'output': {'task_id': 'clip'}}
            done = ({'status': 'succeeded', 'content': {'video_url': 'https://example.org/clip'}}
                    if ark else {'output': {'task_status': 'SUCCEEDED', 'video_url': 'https://example.org/clip'}})
            with self.subTest(model=model), tempfile.TemporaryDirectory() as directory:
                runtime = MediaGeneration({'protocol': preset, 'url': base, 'model': model}, KEY,
                                          threading.Event(), lambda _: None)
                with (patch.object(runtime, '_json', side_effect=[received, HTTPError(base, 503, '', {}, None), done]) as api,
                      patch.object(runtime.cancel, 'wait', return_value=False),
                      patch.object(runtime, '_save', return_value='clip.mp4')):
                    runtime.run(Path(directory), 'boat', 'output', duration=seconds, resolution='480p')
                post, first, retry = api.call_args_list
                body = post.args[1]
                params = body if ark else body['parameters']
                self.assertEqual(params['duration'], seconds)
                self.assertEqual(params['resolution'], '480p' if ark else '480P')
                self.assertEqual(first, retry)
                self.assertEqual(first.args, (base + ('/contents/generations/tasks/clip' if ark else '/tasks/clip'),))
                with patch.object(runtime, '_json') as api, self.assertRaises(ToolFailure):
                    runtime.run(Path(directory), 'boat', 'invalid', duration=False)
                api.assert_not_called()

    def test_independent_defaults_custom_endpoint_and_secret_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            service = MediaModels(directory)
            image = service._save('', 'openai-images', 'https://images.example/v1/images/generations',
                                  'gpt-image-1.5', KEY, False)
            video = service._save('', 'seedance', 'https://video.example/api/v3',
                                  'doubao-seedance-fixture', KEY, False)
            extra = service._save('', 'seedream', 'https://images.example/api/v3',
                                  'seedream-fixture', KEY, False)
            self.assertEqual(service._profile('image'), (image, KEY))
            self.assertEqual(service._profile('video'), (video, KEY))
            self.assertEqual(image['url'], 'https://images.example/v1')
            self.assertNotIn(KEY, service.path.read_text(encoding='utf-8'))
            self.assertNotIn(_credential(image['id']), secret_store.env_for(
                secret_store.load(path=service.credentials)))
            with self.assertRaisesRegex(ValueError, 'API 密钥'):
                service._save(image['id'], 'openai-images', 'https://other.example/v1',
                              'gpt-image-1.5', '', False)
            service._save(extra['id'], 'seedream', extra['url'], extra['model'], '', True)
            self.assertEqual(service._profile('image'), (extra, KEY))

    def test_media_provider_contracts_keep_credentials_on_the_configured_api(self):
        calls = []
        protocol_routes = {
            'openai-images': ('/images/generations', None, 'image-1.png'),
            'seedream': ('/images/generations', None, 'image-1.png'),
            'wan-image': ('/services/aigc/multimodal-generation/generation', None, 'image-1.png'),
            'flux': ('/flux-fixture', '/get_result', 'image-1.png'),
            'seedance': ('/contents/generations/tasks', '/contents/generations/tasks/job', 'video-1.mp4'),
            'wan-video': ('/services/aigc/video-generation/video-synthesis', '/tasks/job', 'video-1.mp4'),
            'openrouter-image': ('/images', None, 'image-1.png'),
            'openrouter-video': ('/videos', '/videos/job', 'video-1.mp4'),
            'qiniu-image': ('/images/generations', '/images/tasks/job', 'image-1.png'),
            'qiniu-video': ('/videos', '/videos/job', 'video-1.mp4'),
        }
        active = None

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, payload):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(payload if isinstance(payload, bytes) else json.dumps(payload).encode())

            def capture(self, body=None):
                route = urlsplit(self.path).path.removeprefix('/custom')
                calls.append((route, self.headers.get('Authorization'), self.headers.get('x-key'),
                              self.headers.get('X-DashScope-Async'), body))
                return route

            def do_POST(self):
                self.capture(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                if active in {'openai-images', 'openrouter-image'}:
                    self.send({'data': [{'b64_json': base64.b64encode(PNG).decode()}]})
                elif active == 'seedream':
                    self.send({'data': [{'url': origin + '/file.png'}]})
                elif active == 'wan-image':
                    self.send({'output': {'choices': [
                        {'message': {'content': [{'image': origin + '/file.png'}]}},
                    ]}})
                elif active == 'wan-video':
                    self.send({'output': {'task_id': 'job'}})
                elif active == 'flux':
                    self.send({'id': 'job', 'polling_url': origin + '/custom/get_result?id=job'})
                elif active == 'qiniu-image':
                    self.send({'task_id': 'job'})
                else:
                    self.send({'id': 'job'})

            def do_GET(self):
                route = self.capture()
                if route == '/file.png':
                    self.send(PNG)
                elif route == '/file.mp4':
                    self.send(MP4)
                elif active == 'flux':
                    self.send({'status': 'Ready', 'result': {'sample': origin + '/file.png'}})
                elif active == 'wan-video':
                    self.send({'output': {'task_status': 'SUCCEEDED', 'video_url': origin + '/file.mp4'}})
                elif active == 'openrouter-video':
                    if route == '/videos/job/content':
                        self.send(MP4)
                    else:
                        # The provider response can't choose where revon sends the key.
                        self.send({'status': 'completed', 'unsigned_urls': [origin + '/file.mp4']})
                elif active == 'qiniu-image':
                    self.send({'status': 'succeed', 'data': [{'url': origin + '/file.png'}]})
                elif active == 'qiniu-video':
                    self.send({'status': 'completed', 'task_result': {'videos': [{'url': origin + '/file.mp4'}]}})
                else:
                    self.send({'status': 'succeeded', 'content': {'video_url': origin + '/file.mp4'}})

        with (tempfile.TemporaryDirectory() as directory,
              ThreadingHTTPServer(('127.0.0.1', 0), Endpoint) as server):
            origin = f'http://127.0.0.1:{server.server_port}'
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for protocol, (post, polling, filename) in protocol_routes.items():
                    with self.subTest(protocol=protocol):
                        active = protocol
                        calls.clear()
                        model = 'flux-fixture' if protocol == 'flux' else PRESETS[protocol][3]
                        runtime = MediaGeneration({'url': origin + '/custom', 'protocol': protocol, 'model': model},
                                                  KEY, threading.Event(), lambda _: None)
                        result = runtime.run(Path(directory), 'A paper boat on a lake', protocol)
                        self.assertTrue(result['ok'])
                        timing = result['meta']['media_timing']
                        self.assertEqual(timing['submission_attempts'], 1)
                        self.assertLessEqual(timing['response_headers_ms'], timing['submit_ms'])
                        if protocol == 'seedream':
                            self.assertLessEqual(timing['download_ms'], timing['save_ms'])
                        route, bearer, flux_key, async_header, body = calls[0]
                        self.assertEqual(route, post)
                        self.assertEqual(bearer, None if protocol == 'flux' else 'Bearer ' + KEY)
                        self.assertEqual(flux_key, KEY if protocol == 'flux' else None)
                        self.assertEqual(async_header, 'enable' if protocol == 'wan-video' else None)
                        if polling:
                            self.assertEqual(calls[1][:3], (polling, bearer, flux_key))
                        if protocol == 'openrouter-video':
                            self.assertEqual(calls[-1][:3], ('/videos/job/content', bearer, None))
                        elif protocol not in {'openai-images', 'openrouter-image'}:
                            self.assertEqual(calls[-1][1:3], (None, None))
                        if protocol.startswith(('qiniu-', 'openrouter-')):
                            self.assertEqual(body['model'], model)
                            self.assertEqual(body['prompt'], 'A paper boat on a lake')
                        if protocol == 'qiniu-video':
                            self.assertEqual(body['mode'], 'pro')
                        if protocol == 'wan-video':
                            self.assertIn('prompt', body['input'])
                        if protocol == 'seedance':
                            self.assertEqual(body['content'][0]['type'], 'text')
                        path = Path(result['files'][0])
                        self.assertEqual(path.name, filename)
                        self.assertEqual(path.read_bytes(), PNG if filename.endswith('png') else MP4)
            finally:
                server.shutdown()
                thread.join()

    def test_result_failure_preserves_unknown_submission_and_job_id(self):
        import unittest.mock
        with tempfile.TemporaryDirectory() as directory:
            value = MediaGeneration({'url': 'http://127.0.0.1:1/v3', 'protocol': 'seedance', 'model': 'seedance-fixture'},
                                    KEY, threading.Event(), lambda _: None)
            with unittest.mock.patch.object(value, '_json', side_effect=[
                {'id': 'queued-job'}, {'status': 'succeeded', 'content': {'video_url': 'file:///bad.mp4'}},
            ]) as req:
                with self.assertRaises(ToolFailure) as caught:
                    value.run(Path(directory), 'test prompt', 'output')
            self.assertEqual(req.call_count, 2)
            self.assertEqual(caught.exception.state, 'unknown')
            self.assertEqual(caught.exception.details, {'job_id': 'queued-job'})
            self.assertFalse((Path(directory) / 'output').exists())

    def test_interrupted_media_download_keeps_job_id_for_manual_recovery(self):
        from http.client import IncompleteRead
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            runtime = MediaGeneration({'url': 'http://127.0.0.1:1/v3', 'protocol': 'seedance', 'model': 'fixture'},
                                      KEY, threading.Event(), lambda _: None)
            with (patch.object(runtime, '_json', side_effect=[
                    {'id': 'saved-job'}, {'status': 'succeeded', 'content': {'video_url': 'https://example.com/video.mp4'}},
                  ]) as request, patch.object(runtime, '_save', side_effect=IncompleteRead(b'partial', 100))):
                with self.assertRaises(ToolFailure) as caught:
                    runtime.run(Path(directory), 'test prompt', 'output')
            self.assertEqual(caught.exception.state, 'unknown')
            self.assertEqual(caught.exception.details, {'job_id': 'saved-job'})
            self.assertEqual(request.call_count, 2)
            self.assertFalse((Path(directory) / 'output').exists())

    def test_truncated_download_is_not_published(self):
        from io import BytesIO
        from unittest.mock import patch
        stream = BytesIO(MP4)
        stream.headers = {'Content-Length': str(len(MP4) + 100)}
        runtime = MediaGeneration({'url': 'http://127.0.0.1:1/v3', 'protocol': 'seedance', 'model': 'fixture'},
                                  KEY, threading.Event(), lambda _: None)
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(runtime, '_json', side_effect=[
                  {'id': 'saved-job'}, {'status': 'succeeded', 'content': {'video_url': 'http://127.0.0.1:1/video.mp4'}},
              ]), patch('qt_frontend.media_generation.open_response', return_value=stream)):
            with self.assertRaises(ToolFailure) as caught:
                runtime.run(Path(directory), 'test prompt', 'output')
            self.assertEqual(caught.exception.details, {'job_id': 'saved-job'})
            self.assertFalse((Path(directory) / 'output').exists())


if __name__ == '__main__':
    unittest.main()
