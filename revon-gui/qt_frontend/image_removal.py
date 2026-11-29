"""Locally remove one corroborated extra object and verify the saved raster."""
from hashlib import sha256

from PIL import Image, ImageChops
from revon._vendor.visfunc.geometry import iou
from revon.secrets import read_public_bytes
from . import object_layout as scene
from .selection_pixels import compare_pixels, read_selection, save_selection, sidecar
from .local_tool_runtime import ToolFailure, _new_output, workspace_path


REGIONS = ('top_left', 'top_right', 'bottom_left', 'bottom_right')


def _removal_group(layout, key):
    for group in layout['objects']:
        if group['id'] == key:
            return group
    by_color = [g for g in layout['objects'] if g['color'] == key and key != 'any']
    if len(by_color) == 1:
        return by_color[0]
    raise ToolFailure('group 必须匹配 final_layout 中的物体分组 ID，或唯一对应一个分组的颜色。')


def _isolated_target(before, group, region, size):
    if (region not in REGIONS or 'count' not in group or before['status'] != 'mismatch'
            or before['counts'][group['id']] != group['count'] + 1):
        raise ToolFailure('需要已复核的物体分组、明确的区域和恰好多一个的计数。')
    w, h = size
    left, right = (0, w//2) if region.endswith('left') else (w//2, w)
    top, bottom = (0, h//2) if region.startswith('top') else (h//2, h)
    rows = before['observations']
    candidates = [r for r in rows if scene._matches(group, r) and
                  left <= r['bbox_px'][0] < r['bbox_px'][2] <= right and
                  top <= r['bbox_px'][1] < r['bbox_px'][3] <= bottom]
    if len(candidates) != 1:
        raise ToolFailure('指定区域未能唯一定位要移除的物体。')
    target = candidates[0]
    x0, y0, x1, y1 = target['bbox_px']
    dx, dy = max(8, (x1-x0)//3), max(8, (y1-y0)//3)
    roi = (max(left, x0-dx), max(top, y0-dy), min(right, x1+dx), min(bottom, y1+dy))
    keep = [r for r in rows if r is not target]
    if any(scene._overlap(roi, r['bbox_px']) for r in keep):
        raise ToolFailure('编辑范围与需要保留的物体重叠。')
    return target, roi, keep


def _erase_component(image, roi, target_box, protected):
    import cv2
    import numpy as np
    pixels = np.asarray(image.crop(roi))
    background = pixels[0, 0]
    mask = np.any(pixels != background, axis=2).astype('uint8')
    if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        from .texture_removal import restore_texture
        return restore_texture(image, roi, target_box, protected)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    matches = []
    for component, (x, y, w, h, _) in enumerate(stats[1:].tolist(), 1):
        box = (roi[0]+x, roi[1]+y, roi[0]+x+w, roi[1]+y+h)
        if iou(box, target_box) >= .65:
            matches.append(component)
    if len(matches) != 1:
        raise ToolFailure('像素轮廓与识别框不一致，无法单独移除目标。')
    corrected = image.copy()
    selection = Image.fromarray((labels == matches[0]).astype('uint8') * 255)
    corrected.paste(tuple(background.tolist()), roi, selection)
    return corrected, {'fill_method': 'solid'}, selection


def _kept_in_place(kept, after):
    remaining = list(after['observations'])
    for row in kept:
        matches = [r for r in remaining if (r['label'], r['color']) == (row['label'], row['color'])
                   and iou(r['bbox_px'], row['bbox_px']) >= .65]
        if len(matches) != 1:
            return False
        remaining.remove(matches[0])
    return not remaining


def remove_extra(workspace, args, cancel):
    path = workspace_path(workspace, args.get('path'))
    layout = scene.normalize(args.get('final_layout'))
    group = _removal_group(layout, args.get('group'))
    image, digest = scene.image_snapshot(path, workspace, for_edit=True)
    with _new_output(workspace, args.get('destination')) as (stage, destination):
        model = scene.local_vision_model(cancel)
        before = scene.assessment(image, layout, model, cancel)
        target, roi, kept = _isolated_target(before, group, args.get('region'), image.size)
        corrected, fill, selection = _erase_component(image, roi, target['bbox_px'], [r['bbox_px'] for r in kept])
        name = path.stem + '-corrected.png'
        output = stage / name
        corrected.save(output, icc_profile=image.info.get('icc_profile'))
        mask_path = sidecar(output)
        expected_mask_hash = save_selection(mask_path, selection, roi, image.size, digest)
        stored_mask, mask_hash = read_selection(mask_path, stage, image.size, digest)
        if mask_hash != expected_mask_hash:
            raise ToolFailure('落盘后的掩膜与实际选区不符。')
        with Image.open(output) as saved:
            difference = ImageChops.difference(image, saved)
            changed = difference.getbbox()
            audit = compare_pixels(image, saved, stored_mask, cancel)
            if (not changed or not (roi[0] <= changed[0] < changed[2] <= roi[2]
                                    and roi[1] <= changed[1] < changed[3] <= roi[3])
                    or not audit['matches'] or any(scene._overlap(changed, row['bbox_px']) for row in kept)):
                raise ToolFailure('像素变动未能与保留物体分离。')
            after = scene.assessment(saved, layout, model, cancel)
        if after['status'] != 'verified' or not _kept_in_place(kept, after):
            raise ToolFailure('修正版未通过数量、空间关系及保留位置复核，未发布文件。')
        selected_digest = sha256(output.read_bytes()).hexdigest()
        if sha256(read_public_bytes(path, limit=24 * 1024 * 1024, root=workspace)).hexdigest() != digest or cancel.is_set():
            raise ToolFailure('操作已取消或原图已发生变化。')
    report = {'original_file': path.name, 'original_path': str(path), 'kept_in_place': True,
              'original_sha256': digest, 'selected_file': name,
              'selected_sha256': selected_digest, 'requested': layout, 'checks': [before, after],
              'verified': True, 'repair': 'local_removal', 'removed_bbox_px': target['bbox_px'],
              'changed_bbox_px': changed, 'edit_region_px': roi, 'outside_region_unchanged': True,
              'outside_selection_unchanged': True, 'selection_pixels': selection.histogram()[255],
              'mask_path': str(destination / mask_path.name), 'aligned_mask_sha256': mask_hash,
              'selection_mask_sha256': sha256(selection.tobytes()).hexdigest(), **fill}
    return {'ok': True, 'content': f'已保留原图 {path}。' + scene.summary(report, destination)
            + f' 实际选区已保存到 {destination / mask_path.name}，可用 verify_selection_pixels 直接复核。',
            'files': [str(destination / name)], 'object_report': report, 'width': image.width, 'height': image.height}
