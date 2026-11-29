"""User-selected Work PNG snapshots and session-scoped, read-only references."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile

from PIL import Image
from revon.secrets import read_public_bytes
from .local_tool_runtime import ToolFailure, workspace_path

LIMIT = 24 * 1024 * 1024
REFERENCE = re.compile(r'attached/([a-f0-9]{64})\.png')


def select(path):
    path = Path(path).resolve(strict=True)
    raw = read_public_bytes(path, limit=LIMIT)
    try:
        with Image.open(BytesIO(raw), formats=('PNG',)) as image:
            if image.width * image.height > 16 * 1024 * 1024 or image.is_animated:
                raise ValueError('请选择不超过 16 兆像素的静态 PNG。')
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('PNG 文件损坏或无法解码。') from exc
    return {'path': str(path), 'work_png': 'attached/' + sha256(raw).hexdigest() + '.png', 'bytes': raw}


def snapshot_path(folder, ref):
    match = REFERENCE.fullmatch(ref)
    if not match:
        raise ValueError('图片附件引用无效。')
    return workspace_path(folder, 'work-png/' + match[1] + '.png')


def publish(folder, items):
    """Persist the selected bytes before exposing references to the model."""
    inputs, refs = [], {}
    for item in items:
        ref = item.get('work_png')
        if not ref:
            inputs.append(item)
            continue
        Path(folder).mkdir(parents=True, exist_ok=True)
        path = snapshot_path(folder, ref)
        path.parent.mkdir(exist_ok=True)
        if not path.exists() or read_public_bytes(path, limit=LIMIT, root=folder) != item['bytes']:
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                    tmp = Path(out.name)
                    out.write(item['bytes'])
                os.replace(tmp, path)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
        refs[ref] = item['path']
        inputs.append({'path': ref, 'content': '用户上传的 PNG 原图：' + Path(item['path']).name +
                       '。可用本地 VisFunc 读取物体、数量和位置，工具的 path 使用上面的附件引用。'})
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
        if sha256(read_public_bytes(source, limit=LIMIT, root=workspace)).hexdigest() == digest:
            return source
    except (ToolFailure, ValueError, OSError):
        pass
    path = snapshot_path(folder, ref)
    if sha256(read_public_bytes(path, limit=LIMIT, root=folder)).hexdigest() != digest:
        raise ValueError('上传的 PNG 快照已改变，请重新添加。')
    return path

