"""Restore one audited pixel to its original RGBA value in a new lossless copy."""
from pathlib import Path

from .local_tool_runtime import ToolFailure, _new_output, workspace_path
from .object_layout import image_snapshot
from .selection_pixels import comparison_paths, read_selection, save_selection, sidecar


def bound_arguments(state, supplied):
    step = state.get('pixel_request') or []
    point = [supplied.get('x'), supplied.get('y')] if supplied else step
    failure = state.get('last_pixel_failure') or {}
    if ((supplied and set(supplied) != {'x', 'y'}) or len(point) != 2
            or not all(type(n) is int for n in point) or point != step
            or not any(list(pair) == point for pair in failure.get('coordinates', []))):
        raise ValueError('坐标必须同时对应用户指令和上次失败回执。')
    edit = state['edit']
    digest = failure.get('changed_target_sha256', edit['after'])
    x, y = point
    folder = Path(edit['target']).parent / f'pixel-{x}-{y}-{digest[:12]}'
    return {'x': x, 'y': y, **{key: edit[key] for key in ('source', 'target', 'mask')},
            'source_sha256': edit['before'], 'target_sha256': digest, 'mask_sha256': edit['mask_hash'],
            'destination': str(folder)}


def restore(workspace, args, cancel):
    source, target, mask_path = comparison_paths(workspace, args)
    dest = workspace_path(workspace, args['destination'])
    original, source_hash = image_snapshot(source, workspace, exact_rgba=True)
    expected, input_hash = image_snapshot(target, workspace, exact_rgba=True)
    mask, mask_hash = read_selection(mask_path, workspace, original.size, source_hash)
    if (source_hash, input_hash, mask_hash) != (args['source_sha256'], args['target_sha256'], args['mask_sha256']):
        raise ToolFailure('原图、待修复图或掩膜已经变化，请重新核验。')
    x, y = args['x'], args['y']
    point = (x, y)
    if (original.size != expected.size or any(type(v) is not int for v in point)
            or not 0 <= x < original.width or not 0 <= y < original.height or mask.getpixel(point)):
        raise ToolFailure('指定点必须位于两张同尺寸图片的实际选区外。')
    before, after = expected.getpixel(point), original.getpixel(point)
    if before == after:
        raise ToolFailure('此点与原图相同，无需修改。')
    expected.putpixel(point, after)
    name = target.stem + '.png'

    def verify_saved(folder):
        image, digest = image_snapshot(workspace_path(workspace, str(folder / name)), workspace, exact_rgba=True)
        _, actual_mask = read_selection(workspace_path(workspace, str(sidecar(folder / name))), workspace,
                                        original.size, source_hash)
        if image.size != expected.size or actual_mask != mask_hash:
            raise ToolFailure('输出与指定的单像素修复不符。')
        for top in range(0, image.height, 128):
            if cancel.is_set():
                raise ToolFailure('已停止像素修复。')
            box = (0, top, image.width, min(top + 128, image.height))
            if image.crop(box).tobytes() != expected.crop(box).tobytes():
                raise ToolFailure('输出与指定的单像素修复不符。')
        return digest

    # A stop after publication but before the receipt can reuse this exact copy.
    reused = dest.exists()
    if reused:
        digest = verify_saved(dest)
    else:
        with _new_output(workspace, str(dest)) as (stage, _):
            expected.save(stage / name, format='PNG')
            save_selection(sidecar(stage / name), mask, (0, 0, *mask.size), mask.size, source_hash)
            digest = verify_saved(stage)
    return {'ok': True, 'content': f'已核对整张修复副本，只有 ({x}, {y}) 一个像素发生变化。',
            'files': [str(dest / name)],
            'pixel_change': {'point': [x, y], 'before': list(before), 'after': list(after),
                             'input_sha256': input_hash, 'output_sha256': digest,
                             'mask': str(sidecar(dest / name)), 'reused': reused}}

