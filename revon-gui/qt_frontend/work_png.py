"""Local image snapshots and conversation-scoped references."""
from hashlib import sha256
from base64 import b64encode
from io import BytesIO
from contextlib import contextmanager
from .input_source import source, PendingFile, check_cancel, MiB
import os
from pathlib import Path
import re
import tempfile

from PIL import Image, ImageOps
from revon.secrets import read_public_bytes
from .local_tool_runtime import ToolFailure, workspace_path

LIMIT = 64 * MiB  # In-memory compatibility budget for downstream pixel tools only.
STREAM_THRESHOLD = 4 * MiB
MAX_PIXELS = 48_000_000
MAX_IMAGES = 8
SUFFIXES = {'.png':'PNG', '.jpg':'JPEG', '.jpeg':'JPEG', '.webp':'WEBP'}
REFERENCE = re.compile(r'attached/([a-f0-9]{64})\.(png|jpg|webp)')
_DEPTH = re.compile(r'遮挡|挡住|前后关系|纵深|离镜头|靠近镜头|远近|'
                    r'\b(?:depth|occlu\w+|in front of|behind|closer to (?:the )?camera)\b', re.I)
_LAYOUT = re.compile(r'计数|数量|多少|几[只个艘辆人件块]|各[一二三四五六七八九\d]|左[边侧方右]|右[边侧方]|'
                     r'上下关系|物体识别|标框|边界框|布局|inspect_image_layout|'
                     r'\b(?:count|how many|left|right|above|below|bounding box\w*|layout)\b', re.I)


def depth_only(message):
    """Use only the user's request, never the filename or generated attachment hints."""
    text = message.user_text or ''
    return bool(message.work_pngs and _DEPTH.search(text) and not _LAYOUT.search(text))


def select(path, *, folder=None, cancel=None):
    path = Path(path).resolve(strict=True)
    if folder is None or path.stat().st_size <= STREAM_THRESHOLD:
        return select_bytes(read_public_bytes(path, limit=LIMIT if folder is None else STREAM_THRESHOLD), str(path))
    # A large original stays on disk. Hash it while copying, never in a GUI-thread read().
    draft = PendingFile(folder, 'work-png')
    digest = sha256()
    try:
        with source(path) as f:
            while part := f.read(MiB):
                check_cancel(cancel)
                digest.update(part)
                draft.temp.write(part)
        draft.temp.close()
        with source(draft.path, root=folder) as f:
            ref = _identify(f, str(path), digest.hexdigest())
        thumbnail(folder, ref, draft=draft.path)
        return {'path': str(path), 'work_png': ref, 'pending': draft}
    except Exception:
        draft.discard()
        raise


def _identify(stream, name, digest):
    fmt = SUFFIXES.get(Path(name).suffix.lower())
    if not fmt:
        raise ValueError('支持 PNG、JPEG 和 WebP。')
    try:
        with Image.open(stream, formats=(fmt,)) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, 'is_animated', False):
                raise ValueError('请选择不超过 4800 万像素的静态图片。')
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('图片损坏，或文件内容与扩展名不符。') from exc
    suffix = 'jpg' if fmt == 'JPEG' else fmt.lower()
    return f'attached/{digest}.{suffix}'


def select_bytes(raw, name):
    ref = _identify(BytesIO(raw), name, sha256(raw).hexdigest())
    return {'path': name, 'work_png': ref, 'bytes': raw}


@contextmanager
def _image_stream(path, root, expected=None):
    with source(path, root=root) as stream:
        if expected:
            digest = sha256()
            while chunk := stream.read(MiB):
                digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError('图片附件快照已改变，请重新添加。')
            stream.seek(0)
        yield stream


def snapshot_path(folder, ref):
    match = REFERENCE.fullmatch(ref)
    if not match:
        raise ValueError('图片附件引用无效。')
    return workspace_path(folder, 'work-png/' + ref.removeprefix('attached/'))


def atomic_snapshot(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            out.write(data)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def thumbnail(folder, ref, raw=None, *, draft=None):
    path = snapshot_path(folder, ref)
    thumb = workspace_path(folder, 'attachment-thumbs/' + path.name + '.jpg')
    if (raw is not None or path.is_file()) and thumb.is_file():
        return thumb
    device = BytesIO(raw) if raw is not None else _image_stream(draft or path, folder, None if draft else REFERENCE.fullmatch(ref)[1])
    with device as stream, Image.open(stream, formats=('PNG','JPEG','WEBP')) as source:
        if source.width * source.height > MAX_PIXELS:
            raise ValueError('缩略图超过像素容量。')
        source.draft('RGB', (320, 320))
        with ImageOps.exif_transpose(source) as image:
            image.thumbnail((320, 320), Image.Resampling.LANCZOS)
            output = BytesIO()
            image.convert('RGB').save(output, 'JPEG', quality=83)
    atomic_snapshot(thumb, output.getvalue())
    return thumb


def model_view(path, root, expected=None):
    """Decode an authorized snapshot. Only the bounded, metadata-free copy travels."""
    try:
        with _image_stream(path, root, expected) as stream, Image.open(stream, formats=('PNG', 'JPEG', 'WEBP')) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, 'is_animated', False):
                raise ValueError('看图需要不超过 4800 万像素的静态图像。')
            source.draft('RGB', (2048, 2048))
            with ImageOps.exif_transpose(source) as image:
                image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                rgba = image.convert('RGBA')
                rgb = Image.new('RGB', rgba.size, 'white')
                rgb.paste(rgba, mask=rgba.getchannel('A'))
                for quality in (92, 84, 72, 55):
                    out = BytesIO()
                    rgb.save(out, 'JPEG', quality=quality, subsampling='4:4:4')
                    if out.tell() <= 2 * 1024 * 1024:
                        return 'image/jpeg', b64encode(out.getvalue()).decode('ascii')
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('图片不可解码。') from exc
    raise ValueError('图片无法缩至模型输入上限。请先裁剪。')


def publish(folder, items):
    """Persist the selected bytes before exposing references to the model."""
    inputs, refs = [], {}
    for item in items:
        ref = item.get('work_png')
        if not ref:
            from .attachment_text import for_prompt
            inputs.append(for_prompt(folder, item))
            continue
        Path(folder).mkdir(parents=True, exist_ok=True)
        path = snapshot_path(folder, ref)
        path.parent.mkdir(exist_ok=True)
        if 'pending' in item:
            item['pending'].publish(folder, path)
        elif not path.exists() or read_public_bytes(path, limit=max(LIMIT, len(item['bytes'])), root=folder) != item['bytes']:
            atomic_snapshot(path, item['bytes'])
        refs[ref] = item['path']
        inputs.append({'path': ref, 'content': '用户附加的原图：' + Path(item['path']).name +
                       '。工具的 path 使用上面的附件引用，不要使用文件名。'
                       '前后和遮挡优先用本地 inspect_image_space，首次只传 path，再用返回的 scene_id 和边界点对核对。'
                       '物体计数与上下左右另用布局核验。'})
    return inputs, refs


def session_refs(history):
    refs = {}
    for message in history:
        if message.role == 'user':
            refs.update(message.work_pngs or {})
    return refs


def preview(folder, workspace, ref, original):
    """Prefer the selected workspace file while it still matches the uploaded bytes."""
    match = REFERENCE.fullmatch(ref)
    if not match:
        raise ValueError('图片附件引用无效。')
    digest = match[1]
    try:
        source = workspace_path(workspace, original)
        with _image_stream(source, workspace, digest):
            return source
    except (ToolFailure, ValueError, OSError):
        pass
    path = snapshot_path(folder, ref)
    with _image_stream(path, folder, digest):
        return path
