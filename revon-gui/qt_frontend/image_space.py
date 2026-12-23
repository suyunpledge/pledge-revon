"""Local, read-only VisFunc spatial measurements. Never issues computer actions."""
from hashlib import sha256
import json
from threading import Lock

from revon.runtime_lock import LockCancelled, cancellable_lock
from revon.secrets import read_public_bytes
from revon._vendor.visfunc import monocular
from revon._vendor.visfunc.monocular.packet import MAX_BYTES, read_packet
from .local_tool_runtime import workspace_path
from .work_png import LIMIT, REFERENCE, snapshot_path


def image_source(workspace, folder, uploads, ref):
    if not isinstance(ref, str):
        raise ValueError('需要工作区文件路径或当前对话的图片附件引用。')
    match = REFERENCE.fullmatch(ref)
    if match:
        if ref not in (uploads or {}):
            raise ValueError('只能测量当前对话中已发送的图片附件。')
        return snapshot_path(folder, ref), folder, match[1]
    return workspace_path(workspace, ref), workspace, None


def _compile(data, cancel):
    try:
        from PIL import Image
        import cv2
    except ImportError as exc:
        raise ValueError('当前安装缺少本地图片测量组件，请使用完整桌面版。') from exc
    try:
        raster = monocular.RasterFunction.from_image(data)
        if cancel.is_set():
            raise ValueError('操作已取消。')
        return monocular.compile_scene(raster)
    except (Image.DecompressionBombError, OSError, SyntaxError, cv2.error, ArithmeticError) as exc:
        raise ValueError('无法从该照片取得可靠的空间测量，请检查文件或换一张图片。') from exc


def _overview(scene):
    # VisFunc's coordinates are pixel centres in its own downsampled grid.
    # Map them back to the EXIF-oriented original, never desktop coordinates.
    w, h = scene.size
    sw, sh = scene.source_size
    return {
        'point_columns': ['id', 'source_x', 'source_y', 'rgb'],
        'points': [[i, round((p.xy[0] + .5) * sw / w - .5, 2),
                    round((p.xy[1] + .5) * sh / h - .5, 2), p.rgb] for i, p in enumerate(scene.points)],
        'boundary_pairs': [edge.points for edge in scene.boundaries],
    }


class SceneReader:
    """One cached geometry record per Work dispatcher. Recheck file access on every call."""
    def __init__(self):
        self._lock = Lock()
        self._last = None

    def inspect(self, workspace, folder, uploads, args, cancel):
        queries = args.get('queries', [])
        if (set(args) - {'path', 'queries', 'scene_id'} or not isinstance(queries, list) or len(queries) > 6
                or any(not isinstance(q, str) or len(q) > 72 for q in queries)):
            raise ValueError('一次最多提供 6 个 point、front、near 或 cover 查询。')
        if queries and not args.get('scene_id'):
            raise ValueError('请先只提供 path，使用返回的 scene_id 和采样点编号复核。')
        try:
            with cancellable_lock(self._lock, cancel):
                return self._measure(workspace, folder, uploads, args, queries, cancel)
        except LockCancelled as exc:
            raise ValueError('操作已取消。') from exc

    def _measure(self, workspace, folder, uploads, args, queries, cancel):
        ref = args.get('path')
        path, root, expected = image_source(workspace, folder, uploads, ref)
        packet = path.suffix.lower() == '.json'
        if not packet and path.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp'):
            raise ValueError('仅支持工作区 PNG、JPEG、WebP 和 VisFunc 场景 JSON。')
        data = read_public_bytes(path, root=root, limit=MAX_BYTES if packet else LIMIT)
        digest = sha256(data).hexdigest()
        if expected and digest != expected:
            raise ValueError('图片快照已改变，请重新添加附件。')
        key = (packet, digest)
        if not self._last or self._last[0] != key:
            if packet:
                scene, source = read_packet(data)
            else:
                scene, source = _compile(data, cancel), 'image'
            if cancel.is_set():
                raise ValueError('操作已取消。')
            identity = sha256((digest + repr(scene)).encode()).hexdigest()[:24]
            self._last = key, identity, scene, source
        _, identity, scene, source = self._last
        if 'scene_id' in args and args['scene_id'] != identity:
            raise ValueError('场景或文件已改变。请只传 path 重新获取采样点，不要沿用旧编号。')
        report = dict(scene_id=identity, source=source, source_size=scene.source_size,
                      grid=scene.size, perspective=scene.perspective.method,
                      note='编号表示采样点，不代表物体。深度是相对估计，不能换算为米。空值表示证据不足。')
        if packet:
            report['note'] += '仅复算单图参数，未验证原图或多平面关系。'
        if queries:
            report['answers'] = {q: monocular.query(scene, q) for q in queries}
        else:
            report.update(_overview(scene))
        if cancel.is_set():
            raise ValueError('操作已取消。')
        return {'ok': True, 'content': json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(',', ':')),
                'files': [] if packet else [ref if expected else str(path)]}
