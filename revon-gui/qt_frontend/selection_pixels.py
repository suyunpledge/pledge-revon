"""Persist a lossless image-space selection and audit two decoded rasters without writing files."""
from hashlib import sha256
from io import BytesIO

from PIL import Image, PngImagePlugin

from revon.secrets import read_public_bytes
from .local_tool_runtime import ToolFailure, workspace_path
from .object_layout import image_snapshot


def sidecar(path):
    return path.with_suffix('.selection.png')


def comparison_paths(workspace, args):
    source = workspace_path(workspace, args.get('source'))
    target = workspace_path(workspace, args.get('target'))
    default_mask = str(sidecar(target))
    mask = workspace_path(workspace, args.get('mask', default_mask))
    if len({source, target, mask}) != 3:
        raise ToolFailure('请分别指定原图、待核验图片和实际选区掩膜。')
    return source, target, mask


def save_selection(path, selection, roi, size, source_hash):
    if selection.mode != 'L' or selection.size != (roi[2]-roi[0], roi[3]-roi[1]):
        raise ToolFailure('实际选区与编辑区域尺寸不符。')
    aligned = Image.new('L', size)
    aligned.paste(selection, roi)
    digest = sha256(aligned.tobytes()).hexdigest()
    info = PngImagePlugin.PngInfo()
    info.add_text('revon.selection.version', '1')
    info.add_text('revon.selection.source_sha256', source_hash)
    info.add_text('revon.selection.pixels_sha256', digest)
    aligned.save(path, format='PNG', pnginfo=info)
    return digest


def read_selection(path, workspace, size, source_hash):
    if not path.is_file():
        raise ToolFailure('找不到已保存的实际选区掩膜。核验副本时，请指定修正版随附的 .selection.png。')
    raw = read_public_bytes(path, limit=24 * 1024 * 1024, root=workspace)
    with Image.open(BytesIO(raw), formats=('PNG',)) as mask:
        if (mask.size != size or mask.mode != 'L' or getattr(mask, 'is_animated', False)
                or mask.info.get('revon.selection.version') != '1'):
            raise ToolFailure('选区掩膜的格式或尺寸与原图不符。')
        if mask.info.get('revon.selection.source_sha256') != source_hash:
            raise ToolFailure('选区掩膜记录的原图 SHA-256 与当前原图不符。')
        mask.load()
        digest = sha256(mask.tobytes()).hexdigest()
        if digest != mask.info.get('revon.selection.pixels_sha256'):
            raise ToolFailure('选区掩膜像素摘要不符。')
        histogram = mask.histogram()
        if not histogram[0] or not histogram[255] or any(histogram[1:255]):
            raise ToolFailure('选区掩膜必须同时包含选区和非选区，像素值只能为 0 或 255。')
        return mask.copy(), digest


def compare_pixels(source, target, mask, cancel):
    import numpy as np
    if source.size != target.size or source.size != mask.size:
        raise ToolFailure('图片与掩膜尺寸必须完全一致。')
    count = outside = 0
    examples = []
    for top in range(0, source.height, 128):
        if cancel.is_set():
            raise ToolFailure('操作已取消。')
        strip = (0, top, source.width, min(top+128, source.height))
        before = np.asarray(source.crop(strip).convert('RGBA'))
        after = np.asarray(target.crop(strip).convert('RGBA'))
        background = np.asarray(mask.crop(strip)) == 0
        changed = background & np.any(before != after, axis=2)
        outside += int(np.count_nonzero(background))
        count += int(np.count_nonzero(changed))
        if len(examples) < 16 and changed.any():
            for index in np.flatnonzero(changed)[:16-len(examples)].tolist():
                y, x = divmod(index, source.width)
                examples.append({'x': x, 'y': top+y, 'before_rgba': before[y, x].tolist(),
                                 'after_rgba': after[y, x].tolist()})
    return {'matches': count == 0, 'outside_pixels': outside, 'different_pixels': count, 'differences': examples}


def verify(workspace, args, cancel):
    source, target, path = comparison_paths(workspace, args)
    before, source_hash = image_snapshot(source, workspace, exact_rgba=True)
    after, target_hash = image_snapshot(target, workspace, exact_rgba=True)
    mask, mask_hash = read_selection(path, workspace, before.size, source_hash)
    audit = compare_pixels(before, after, mask, cancel)
    audit.update(source_sha256=source_hash, target_sha256=target_hash, mask_sha256=mask_hash,
                 source=str(source), target=str(target), mask=str(path))
    coords = '、'.join(f"({p['x']}, {p['y']})" for p in audit['differences'])
    detail = f"。差异坐标（从左上角 (0, 0) 起，最多列出 16 个）为 {coords}" if coords else ''
    content = (f"已用保存的实际掩膜逐像素核验 {target}。选区外共 {audit['outside_pixels']} 个像素，"
               f"有 {audit['different_pixels']} 个不同{detail}。")
    return {'ok': True, 'content': content, 'pixel_audit': audit, 'files': [str(target)],
            'width': after.width, 'height': after.height}
