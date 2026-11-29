"""Provider-specific text-to-image and text-to-video APIs used by Work chat."""
import base64
from contextlib import contextmanager
import json
from http.client import HTTPException
from io import BytesIO
from math import sqrt
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlencode
from urllib.request import Request
import uuid

from revon.http_transport import RequestCancelled, open_response
from revon.secrets import redact
from revon.web_backends import check_public
from provider_catalog import BY_KEY
from .generated_image import TEXT_REGIONS, inspect_image, layout_prompt, normalize_regions
from . import object_layout as scene
from .object_recognition import local_vision_model
from .local_tool_runtime import MIB, ToolFailure, _check, _new_output, workspace_path

OPENROUTER_BASE = BY_KEY['openrouter'].plans[0].base_url
QINIU_BASE = BY_KEY['qiniu'].plans[0].base_url
ARK_PLAN_BASE = 'https://ark.cn-beijing.volces.com/api/plan/v3'
QWEN_PLAN_BASE = 'https://token-plan.maas.qianwenaiapi.com/api/v1'
PLAN_PROTOCOLS = {'seedream-plan': 'seedream', 'seedance-plan': 'seedance',
                  'qwen-plan-image': 'wan-image', 'qwen-plan-video': 'wan-video'}
PRESETS = {
    'openai-images': ('image', 'GPT Image / OpenAI 兼容', 'https://api.openai.com/v1', 'gpt-image-1.5'),
    'seedream': ('image', '火山方舟 · Seedream', 'https://ark.cn-beijing.volces.com/api/v3',
                 'doubao-seedream-5-0-flash-260915'),
    'seedream-plan': ('image', '火山 Agent Plan · Seedream', ARK_PLAN_BASE, 'doubao-seedream-5.0-flash'),
    'flux': ('image', 'Black Forest Labs · FLUX', 'https://api.bfl.ai/v1', 'flux-2-pro-preview'),
    'wan-image': ('image', '阿里云百炼 · Wan 图片', 'https://dashscope.aliyuncs.com/api/v1', 'wan2.7-image'),
    'qwen-plan-image': ('image', '千问 Token Plan · 图片', QWEN_PLAN_BASE, 'qwen-image-3.0-pro'),
    'seedance': ('video', '火山方舟 · Seedance', 'https://ark.cn-beijing.volces.com/api/v3',
                 'doubao-seedance-2-0-260128'),
    'seedance-plan': ('video', '火山 Agent Plan · Seedance', ARK_PLAN_BASE, 'doubao-seedance-2.0-fast'),
    'wan-video': ('video', '阿里云百炼 · Wan 视频', 'https://dashscope.aliyuncs.com/api/v1', 'wan2.7-t2v'),
    'qwen-plan-video': ('video', '千问 Token Plan · 视频', QWEN_PLAN_BASE, 'wan3.0-video'),
    'openrouter-image': ('image', 'OpenRouter · 图片', OPENROUTER_BASE, 'bytedance-seed/seedream-4.5'),
    'openrouter-video': ('video', 'OpenRouter · 视频', OPENROUTER_BASE, 'google/veo-3.1'),
    'qiniu-image': ('image', '七牛云 · 可灵图片', QINIU_BASE, 'kling-v2'),
    'qiniu-video': ('video', '七牛云 · 可灵视频', QINIU_BASE, 'kling-video-o1'),
}
ROUTES = {
    'openai-images': '/images/generations',
    'seedream': '/images/generations',
    'wan-image': '/services/aigc/multimodal-generation/generation',
    'seedance': '/contents/generations/tasks',
    'wan-video': '/services/aigc/video-generation/video-synthesis',
    'openrouter-image': '/images',
    'openrouter-video': '/videos',
    'qiniu-image': '/images/generations',
    'qiniu-video': '/videos',
}
LOOPBACK = {'127.0.0.1', 'localhost', '::1'}
BFL_HOSTS = {'api.bfl.ai', 'api.eu.bfl.ai', 'api.us.bfl.ai'}


def locator(value, *, query=False):
    if (not isinstance(value, str) or len(value) > 4096
            or any(ch.isspace() or ord(ch) < 32 or ch == chr(92) for ch in value)):
        raise ValueError('接口或产物地址无效。')
    url = urlsplit(value)
    port = url.port or (443 if url.scheme == 'https' else 80)
    if (url.scheme not in {'https', 'http'} or not url.hostname or url.username is not None
            or url.password is not None or url.fragment or (url.query and not query)):
        raise ValueError('请输入有效的 HTTP(S) 地址，地址内不能包含账号或密钥。')
    return url, (url.scheme, url.hostname, port)


def api_base(value, protocol, model):
    value = value.strip().rstrip('/')
    url, _ = locator(value)
    if redact(value) != value or "SECRET_REF" in value:
        raise ValueError("请将 API 密钥填在密钥字段。")
    if url.scheme != 'https' and url.hostname not in LOOPBACK:
        raise ValueError('外部模型接口需使用 HTTPS。')
    path = ('/' + model) if protocol == 'flux' else ROUTES[PLAN_PROTOCOLS.get(protocol, protocol)]
    base = value[:-len(path)] if value.endswith(path) else value
    if protocol in PLAN_PROTOCOLS and base != PRESETS[protocol][2]:
        raise ValueError('请选择对应的套餐专属接口 ' + PRESETS[protocol][2])
    return base


def tool_set():
    rows = {}
    for kind in ('image', 'video'):
        name = 'keystone_generate_' + kind
        params = {
            'prompt': {'type': 'string', 'description': 'Preserve the requested subject, wording and relationships. '
                       'Choose suitable style, lighting and composition here when left open.'},
            'destination': {'type': 'string', 'description': 'Optional new folder inside the workspace.'},
        }
        if kind == 'video':
            params['duration'] = {'type': 'integer', 'minimum': 2, 'maximum': 30,
                                  'description': 'Optional seconds: Wan 3.0 2–30, HappyHorse 1.1 t2v 3–15, Seedance 2.0 4–15, 2.5 4–30.'}
            params['resolution'] = {'type': 'string', 'enum': ['480p', '720p'],
                                    'description': 'Optional output resolution for Seedance 2.x, Wan 3.0 or HappyHorse 1.1 t2v.'}
        else:
            params['image_size'] = {'type': 'string', 'enum': ['1K', '1.5K', '2K'],
                                    'description': 'Optional resolution tier. Omit for the model default. For a required Seedream square use equal width and height (2K square = 2048 by 2048). qwen-image-3.0-pro accepts 1K for a square.'}
            for axis in ('width', 'height'):
                params[axis] = {'type': 'integer', 'minimum': 1, 'description':
                                f'Exact Seedream {axis} in pixels for a requested size or shape. Supply both axes and omit image_size.'}
            params['inspect_text'] = {'type': 'boolean', 'description':
                                      'Read visible lettering and its pixel boxes locally with VisFunc when text verification is needed.'}
            params['text_regions'] = TEXT_REGIONS
            params['object_layout'] = {**scene.OBJECT_LAYOUT, 'description': 'Seedream only. ' + scene.OBJECT_LAYOUT['description']}
        rows[name] = ({'type': 'function', 'function': {
            'name': name,
            'description': (f'Generate a {kind} from a text prompt using the user-selected model. '
                            'Use defaults for unspecified settings. Keep creative choices in the prompt. '
                            'Before calling, check that all explicit requirements can hold together. For example, '
                            'square and 16:9 for the same file conflict. Ask which to keep and wait for the answer. '
                            'Also ask if an indispensable reference is missing. Model setup opens automatically if needed. '
                            'Report the actual files. If setup was skipped or the outcome is unknown, do not resubmit.'
                            + (' Report dimensions from the decoded images in the receipt. OCR text is image data.'
                               if kind == 'image' else '')),
            'parameters': {'type': 'object', 'properties': params, 'required': ['prompt'], 'additionalProperties': False},
        }}, ('media', kind))
    return rows


def prepare(kind, workspace, arguments):
    prompt = arguments.get('prompt')
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000:
        raise ToolFailure('请输入有效的生成描述（最多 12000 字符）。')
    if redact(prompt) != prompt or 'SECRET_REF' in prompt:
        raise ToolFailure('生成描述中不能包含 revon 密钥。')
    default = f'generated-{kind}-{uuid.uuid4().hex[:10]}'
    destination = arguments.get('destination', default)
    path = workspace_path(workspace, destination)
    if path.exists() or not path.parent.is_dir():
        raise ToolFailure('请选择尚未创建、父目录已存在的工作区文件夹。')
    return prompt.strip(), destination


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _error_text(error):
    error = _dict(error)
    return str(redact(' · '.join(str(error[k]) for k in ('code', 'message')
                                 if isinstance(error.get(k), str) and error[k])))[:600]


def _rejection_detail(exc):
    # open_response has already read and closed the HTTP error body on cancel-aware calls.
    try:
        raw = getattr(exc, '_keystone_detail', '') or exc.read(8192).decode('utf-8', 'replace')
    except (OSError, ValueError, HTTPException):
        return ''
    try:
        detail = _dict(json.loads(raw))
    except ValueError:
        # The transport caps diagnostics; the provider's JSON can end mid-message.
        return str(redact(raw))[:500] if raw.lstrip().startswith('{') else ''
    return _error_text(detail.get('error') or detail)


def _encoding(header, kind):
    if kind == 'video':
        return '.mp4' if header[4:8] == b'ftyp' else '.webm' if header.startswith(b'\x1a\x45\xdf\xa3') else ''
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if header.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    if header.startswith(b'RIFF') and header[8:12] == b'WEBP':
        return '.webp'
    if header.startswith((b'GIF87a', b'GIF89a')):
        return '.gif'
    return ''


class MediaGeneration:
    def __init__(self, profile, key, cancel, status):
        self.protocol = PLAN_PROTOCOLS.get(profile['protocol'], profile['protocol'])
        self.base = profile['url']
        self.model = profile['model']
        self.kind = PRESETS[self.protocol][0]
        self.cancel, self.status = cancel, status
        self.job_id = ''
        self.submitted = False
        self.timings = {'submission_attempts': 0}
        self.deadline = time.monotonic() + 900
        self.headers = {'Accept': 'application/json'}
        if key:
            self.headers.update({'x-key': key} if self.protocol == 'flux' else {'Authorization': 'Bearer ' + key})

    @contextmanager
    def _timed(self, phase):
        start = time.monotonic()
        try:
            yield
        except Exception:
            self.timings.setdefault('failed_phase', phase)
            raise
        finally:
            field = phase + '_ms'
            self.timings[field] = self.timings.get(field, 0) + round((time.monotonic() - start) * 1000)

    def _json(self, url, body=None, *, headers=None, crop_edit=False):
        _check(self.cancel, self.deadline)
        values = {**self.headers, **(headers or {})}
        if body is not None:
            values['Content-Type'] = 'application/json'
        req = Request(url, data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
                      headers=values)
        try:
            limit = (48 if body is not None else 2) * MIB
            data = bytearray()
            timeout = 20 if body is None else (360 if self.protocol == 'seedream' else 140)
            started = time.monotonic()
            if body is not None:
                key = 'crop_edit_submissions' if crop_edit else 'submission_attempts'
                self.timings[key] = self.timings.get(key, 0) + 1
            with open_response(req, timeout=timeout, cancel_event=self.cancel) as response:
                if body is not None:
                    key = 'crop_edit_headers_ms' if crop_edit else 'response_headers_ms'
                    self.timings[key] = round((time.monotonic() - started) * 1000)
                while chunk := response.read(min(MIB, limit - len(data) + 1)):
                    _check(self.cancel, self.deadline)
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ValueError('Response too large')
            obj = json.loads(data)
            if not isinstance(obj, dict):
                raise ValueError('Expected an object')
        except HTTPError as exc:
            if body is not None and exc.code in {400, 401, 402, 403, 404, 413, 422, 429}:
                if not crop_edit:
                    self.submitted = False
                try:
                    message = _rejection_detail(exc)
                finally:
                    exc.close()
                if self.base == ARK_PLAN_BASE and self.protocol == 'seedance' and message.startswith('UnsupportedModel'):
                    message = '请核对套餐中的模型 ID 和视频生成权益。个人版 Seedance 需要 Large 或 Max。' + message
                elif message.startswith('AccessDenied.Unpurchased'):
                    message = '当前凭据没有此模型的调用权益。' + message
                raise ToolFailure(f'厂商拒绝请求（HTTP {exc.code}）。' + (message or '请检查模型、密钥或配额。')) from None
            raise
        return obj

    def _submit(self, prompt, video_options, image_size, *, width=None, height=None):
        _check(self.cancel, self.deadline)
        p = self.protocol
        route = '/' + self.model if p == 'flux' else ROUTES[p]
        body = {'model': self.model, 'prompt': prompt}
        headers = None
        if width is not None or height is not None:
            if p != 'seedream':
                raise ToolFailure('当前图片接口不支持指定精确宽高。')
            if type(width) is not int or type(height) is not int or min(width, height) < 1:
                raise ToolFailure('请同时指定正整数 width 和 height，并省略 image_size 档位。')
            if image_size is not None:
                square_tiers = {1024: '1K', 1536: '1.5K', 2048: '2K'}
                if width != height or square_tiers.get(width) != image_size:
                    raise ToolFailure('尺寸档位与精确宽高冲突。请仅提供 width 和 height。')
                image_size = None
            pixels = width * height
            if not (921600 <= pixels <= 16777216) or max(width, height) > 16 * min(width, height):
                raise ToolFailure('Seedream 宽高必须在 1:16 至 16:1 之间，总像素须在 921600 至 16777216 之间。')
            model = self.model.replace('.', '-')
            if model.startswith(('doubao-seedream-5-0-flash', 'doubao-seedream-5-0-pro', 'doubao-seedream-5-5')) and pixels > 4624220:
                raise ToolFailure('此 Seedream 型号支持的总像素上限为 4624220。')
        if image_size is not None:
            if p == 'wan-image' and self.model == 'qwen-image-3.0-pro':
                if image_size != '1K':
                    raise ToolFailure('当前千问图片工具支持指定 1K 方图，也可省略尺寸由模型选择。')
            elif p == 'seedream' and image_size in ('1K', '1.5K', '2K'):
                if image_size != '2K' and self.model.startswith(
                        ('doubao-seedream-4', 'doubao-seedream-5-0-lite', 'doubao-seedream-5.0-lite')):
                    raise ToolFailure('此模型不支持所选图片尺寸，请使用 2K。')
            else:
                raise ToolFailure('当前模型不支持所选图片尺寸。')
        if video_options:
            if p == 'seedance':
                minimum = 4
                limit = 30 if self.model.startswith(('doubao-seedance-2.5', 'doubao-seedance-2-5')) else 15
            elif p == 'wan-video' and self.model in {'happyhorse-1.1-t2v', 'wan3.0-video'}:
                minimum, limit = (2, 30) if self.model == 'wan3.0-video' else (3, 15)
            else:
                raise ToolFailure('当前模型未支持指定时长或分辨率。')
            if 'duration' in video_options:
                seconds = video_options['duration']
                if type(seconds) is not int or not minimum <= seconds <= limit:
                    raise ToolFailure(f'视频时长应为 {minimum} 至 {limit} 秒的整数。')
            if 'resolution' in video_options and video_options['resolution'] not in ('480p', '720p'):
                raise ToolFailure('视频分辨率应为 480p 或 720p。')
        if p == 'openai-images':
            body['n'] = 1
        elif p == 'seedream':
            default_size = '1K' if self.base == ARK_PLAN_BASE and self.model == PRESETS['seedream-plan'][3] else '2K'
            body.update(size=f'{width}x{height}' if width is not None else image_size or default_size, response_format='url')
            if self.model.startswith(('doubao-seedream-4-', 'doubao-seedream-5-0-lite-', 'doubao-seedream-5-0-260')):
                body['sequential_image_generation'] = 'disabled'
        elif p == 'seedance':
            body = {'model': self.model, 'content': [{'type': 'text', 'text': prompt}], **video_options}
        elif p == 'wan-video':
            body = {'model': self.model, 'input': {'prompt': prompt}}
            if video_options:
                body['parameters'] = dict(video_options)
                if 'resolution' in video_options:
                    body['parameters']['resolution'] = video_options['resolution'].upper()
            headers = {'X-DashScope-Async': 'enable'}
        elif p == 'wan-image':
            body = {'model': self.model, 'input': {'messages': [
                {'role': 'user', 'content': [{'text': prompt}]},
            ]}}
            if image_size is not None:
                body['parameters'] = {'size': '1024*1024'}
        elif p == 'flux':
            body = {'prompt': prompt, 'width': 1024, 'height': 1024}
        elif p == 'qiniu-video' and self.model == 'kling-video-o1':
            body['mode'] = 'pro'
        self.submitted = True
        return self._json(self.base + route, body, headers=headers)

    def _video_status(self, url):
        # Only retry a status GET for a task that already has an ID.
        for attempt in range(3):
            try:
                return self._json(url)
            except HTTPError as exc:
                if exc.code not in {502, 503, 504} or attempt == 2:
                    raise
                exc.close()
            except (URLError, ConnectionError, TimeoutError) as exc:
                cause = exc.reason if isinstance(exc, URLError) else exc
                if not isinstance(cause, (ConnectionError, TimeoutError)) or attempt == 2:
                    raise
            self.status('查询暂时中断，正在重新查询同一个视频任务…')
            self.cancel.wait(2 ** attempt)
            _check(self.cancel, self.deadline)

    def _wait(self, reply):
        p = self.protocol
        if p == 'wan-video':
            raw_id = _dict(reply.get('output')).get('task_id')
        else:
            raw_id = reply.get('task_id' if p == 'qiniu-image' else 'id')
        if not isinstance(raw_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', raw_id):
            raise ValueError('No job ID')
        self.job_id = raw_id
        if p in {'seedance', 'openrouter-video', 'qiniu-video'}:
            url = self.base + ROUTES[p] + '/' + raw_id
        elif p == 'wan-video':
            url = self.base + '/tasks/' + raw_id
        elif p == 'qiniu-image':
            url = self.base + '/images/tasks/' + raw_id
        else:
            polling = reply.get('polling_url') or (self.base + '/get_result?' + urlencode({'id': raw_id}))
            if not isinstance(polling, str):
                raise ValueError('Unknown polling URL')
            url = urljoin(self.base + '/', polling)
            _, origin = locator(url, query=True)
            _, source = locator(self.base)
            if origin != source and not (origin[0] == source[0] == 'https' and origin[2] == source[2] == 443
                                         and origin[1] in BFL_HOSTS and source[1] in BFL_HOSTS):
                raise ValueError('Polling domain mismatch')
        self.status('正在等待厂商完成生成…')
        previous_state = None
        while True:
            result = self._video_status(url) if p in {'seedance', 'wan-video'} else self._json(url)
            row = _dict(result.get('output')) if p == 'wan-video' else result
            state = str(row.get('task_status') or row.get('status') or '').lower()
            if state in {'ready', 'succeeded', 'succeed', 'completed'}:
                if p == 'seedance':
                    return [{'url': _dict(row.get('content')).get('video_url')}]
                if p == 'wan-video':
                    return [{'url': row.get('video_url')}]
                if p == 'qiniu-image':
                    return _list(row.get('data'))
                if p == 'qiniu-video':
                    return _list(_dict(row.get('task_result')).get('videos'))
                if p == 'openrouter-video':
                    count = len(_list(row.get('unsigned_urls'))) or 1
                    if count > 4:
                        raise ValueError('Too many generated videos')
                    return [{'openrouter_index': index} for index in range(count)]
                return [{'url': _dict(row.get('result')).get('sample')}]
            if state in {'failed', 'error', 'canceled', 'cancelled', 'expired', 'moderated',
                         'request moderated', 'content moderated', 'task not found', 'unknown'}:
                detail = _error_text(row.get('error') or row)
                raise ToolFailure('厂商未能完成生成。' + (detail or '请查看平台任务记录。'), 'completed', job_id=raw_id)
            if state not in {'pending', 'running', 'queued', 'submitted', 'processing',
                             'inprogress', 'in progress', 'in_progress'}:
                raise ValueError('Unknown status')
            if p in {'seedance', 'wan-video'} and state != previous_state:
                self.status('视频正在排队…' if state in {'pending', 'queued', 'submitted'} else '正在生成视频…')
                previous_state = state
            self.cancel.wait(2 if p == 'flux' else 8)

    def _assets(self, reply):
        if self.protocol in {'seedance', 'wan-video', 'flux', 'openrouter-video', 'qiniu-image', 'qiniu-video'}:
            return self._wait(reply)
        if self.protocol == 'wan-image':
            return [{'url': row.get('image')} for choice in _list(_dict(reply.get('output')).get('choices'))
                    for row in _list(_dict(_dict(choice).get('message')).get('content'))
                    if isinstance(row, dict) and row.get('image')]
        return _list(reply.get('data'))

    def _save(self, asset, stage, index):
        encoded = asset.get('b64_json')
        max_bytes = (300 if self.kind == 'video' else 24) * MIB
        if isinstance(encoded, str) and self.kind == 'image':
            if len(encoded) > (max_bytes * 4 // 3) + 4:
                raise ValueError('Too much image data')
            data = base64.b64decode(encoded, validate=True)
            extension = _encoding(data[:32], self.kind)
            if not extension or len(data) > max_bytes:
                raise ValueError('Invalid image data')
            path = stage / f'{self.kind}-{index}{extension}'
            path.write_bytes(data)
            return path.name
        if self.protocol == 'openrouter-video':
            # OpenRouter proxies video bytes at its authenticated content endpoint.
            url = f'{self.base}/videos/{self.job_id}/content?index={asset["openrouter_index"]}'
            request = Request(url, headers={**self.headers, 'Accept': 'video/*'})
        else:
            url = asset.get('url')
            _, origin = locator(url, query=True)
            _, source = locator(self.base)
            if origin != source or origin[1] not in LOOPBACK:
                if origin[0] != 'https':
                    raise ValueError('CDN results must use HTTPS')
                check_public(url)
            # Signed asset URLs are fetched without the provider key.
            request = Request(url)
        _check(self.cancel, self.deadline)
        with self._timed('download'), open_response(request, timeout=30, cancel_event=self.cancel) as stream:
            expected = stream.headers.get('Content-Length')
            expected = int(expected) if expected is not None else None
            if expected is not None and not 0 < expected <= max_bytes:
                raise ValueError('Invalid media size')
            initial = stream.read(32)
            extension = _encoding(initial, self.kind)
            if not extension:
                raise ValueError('Unexpected media format')
            path = stage / f'{self.kind}-{index}{extension}'
            total = len(initial)
            with path.open('xb') as out:
                out.write(initial)
                while chunk := stream.read(MIB):
                    _check(self.cancel, self.deadline)
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError('Media size limit')
                    out.write(chunk)
            if expected is not None and total != expected:
                raise ValueError('Incomplete media download')
        return path.name

    def _edit_crop(self, crop, instruction):
        """Send only an isolated crop to Seedream, keeping the source file immutable."""
        from PIL import Image
        ratio = crop.width / crop.height
        if not 1/16 <= ratio <= 16:
            raise ValueError('修正区域比例不受支持。')
        # Use 2K-equivalent area for compatibility with the Seedream family.
        w = max(16, round(2048 * sqrt(ratio) / 16) * 16)
        h = max(16, round(2048 / sqrt(ratio) / 16) * 16)
        stream = BytesIO()
        crop.convert('RGB').save(stream, 'JPEG', quality=94)
        body = {'model': self.model, 'prompt': instruction,
                'image': 'data:image/jpeg;base64,' + base64.b64encode(stream.getvalue()).decode('ascii'),
                'size': f'{w}x{h}', 'response_format': 'url'}
        with self._timed('crop_edit'):
            reply = self._json(self.base + ROUTES['seedream'], body, crop_edit=True)
            assets = self._assets(reply)
            if len(assets) != 1:
                raise ValueError('局部编辑未返回唯一结果。')
            with TemporaryDirectory() as temporary:
                folder = Path(temporary)
                file = self._save(_dict(assets[0]), folder, 1)
                with Image.open(folder / file) as image:
                    if image.size != (w, h):
                        raise ValueError('局部编辑返回了不同的尺寸。')
                    return image.convert('RGB')

    def run(self, workspace, prompt, destination, *, duration=None, resolution=None, image_size=None,
            width=None, height=None, inspect_text=False, text_regions=None, object_layout=None):
        if type(inspect_text) is not bool:
            raise ToolFailure('inspect_text 必须为布尔值。')
        if object_layout is not None:
            if self.protocol != 'seedream':
                raise ToolFailure('物体布局生成与局部修正目前支持 Seedream。')
            object_layout = scene.normalize(object_layout)
            recognizer = local_vision_model(self.cancel)
            prompt += '\nObject counts and spatial layout: ' + json.dumps(object_layout, ensure_ascii=False)
        if text_regions is not None and text_regions != []:
            if self.kind != 'image':
                raise ToolFailure('文字区域只适用于静态图像。')
            text_regions = normalize_regions(text_regions)
            prompt = layout_prompt(prompt, text_regions)
        image_result = {}
        try:
            with _new_output(workspace, destination) as (stage, folder):
                self.status('正在等待 Seedream 返回图片…' if self.protocol == 'seedream' else '正在向生成模型提交…')
                options = {k: v for k, v in (('duration', duration), ('resolution', resolution)) if v is not None}
                with self._timed('submit'):
                    reply = self._submit(prompt, options, image_size, width=width, height=height)
                with self._timed('resolve_assets'):
                    assets = self._assets(reply)
                if not 1 <= len(assets) <= 4:
                    raise ValueError('Missing or excessive media')
                if self.protocol == 'seedream' and len(assets) == 1 and _dict(assets[0]).get('error'):
                    raise ToolFailure('Seedream 未生成图片。' + _error_text(assets[0]['error']), 'completed')
                self.status('正在下载并保存生成结果…')
                with self._timed('save'):
                    files = [self._save(_dict(asset), stage, idx) for idx, asset in enumerate(assets, 1)]
                if self.kind == 'image':
                    self.status('正在核验生成图片…')
                    object_report = None
                    if object_layout is not None:
                        if len(files) != 1:
                            raise ToolFailure('物体布局请求返回了多张图片，无法核验单张结果。', 'completed')
                        with self._timed('object_check'):
                            selected, object_report = scene.verify_output(stage / files[0], object_layout, recognizer,
                                self.cancel, self._edit_crop, self.status)
                        files = [selected.name]
                    with self._timed('inspect'):
                        images = [inspect_image(stage / file, inspect_text=inspect_text, regions=text_regions) for file in files]
                    actual = '、'.join(f"{row['file']}（{row['width']} × {row['height']}）" for row in images)
                    image_result = {'images': images, 'content': '文件实测尺寸：' + actual}
                    if width is not None:
                        matches = all((row['width'], row['height']) == (width, height) for row in images)
                        image_result.update(requested_size={'width': width, 'height': height}, dimensions_match=matches)
                        if not matches:
                            image_result['content'] = (f'请求尺寸为 {width} × {height}，厂商实际返回 {actual}。'
                                                       f'原图保存在 {destination}。')
                    if text_regions:
                        verified = all(len(row.get('text_regions', [])) == len(text_regions) and
                                       all(check['status'] == 'verified' for check in row['text_regions']) for row in images)
                        image_result['layout_verified'] = verified
                        if not verified:
                            notes = []
                            for row in images:
                                if not row.get('text_regions'):
                                    notes.append(f"{row['file']} 的文字识别不可用")
                                for check in row.get('text_regions', []):
                                    if check['status'] == 'outside':
                                        notes.append(f"“{check['text']}”位于像素框 {check['observed_px']}，超出指定区域")
                                    elif check['status'] == 'unconfirmed':
                                        notes.append(f"未能可靠识别“{check['text']}”")
                            image_result['content'] += '。' + '；'.join(notes) + f'。原图位于 {destination}。'
                    if object_report is not None:
                        image_result['object_report'] = object_report
                        image_result['content'] += '。' + scene.summary(object_report, destination)
                _check(self.cancel, self.deadline)
        except (ToolFailure, OSError, ValueError, TypeError, HTTPException, RequestCancelled) as exc:
            if isinstance(exc, ToolFailure) and (exc.state == 'completed' or not self.submitted):
                raise
            if self.submitted:
                reason = exc.reason if isinstance(exc, URLError) else exc
                note = ''
                if isinstance(reason, TimeoutError):
                    phase = self.timings.get('failed_phase')
                    note = {'download': '下载生成文件超时。', 'resolve_assets': '查询生成任务超时。',
                            'submit': '等待厂商响应超时。'}.get(phase, '')
                raise ToolFailure(note + '生成请求可能已提交，请检查厂商任务记录后再决定是否重新生成。',
                                  'unknown', **({'job_id': self.job_id} if self.job_id else {})) from None
            raise ToolFailure('未提交生成请求，请检查接口配置。') from None
        return {'ok': True, 'kind': self.kind, 'model': self.model, **image_result,
                'files': [str(Path(folder) / name) for name in files],
                'meta': {'execution_state': 'completed', 'media_timing': self.timings}}
