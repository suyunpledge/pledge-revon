"""Inspect pixels returned by image providers before publishing a tool receipt."""
from functools import lru_cache
import json

from PIL import Image
from revon.secrets import redact
from .local_tool_runtime import ToolFailure


AREAS = {'top_half': (0, 0, 1000, 500), 'bottom_half': (0, 500, 1000, 1000),
         'left_half': (0, 0, 500, 1000), 'right_half': (500, 0, 1000, 1000),
         'canvas': (0, 0, 1000, 1000)}

TEXT_REGIONS = {'type': 'array', 'maxItems': 8, 'description':
                'For required literal text omit the area if its position is unspecified (the whole canvas is checked). '
                'Otherwise use the requested area. '
                'Keep model-chosen copy, placement and margins in the creative prompt. '
                'The provider receives these constraints and local VisFunc OCR checks the rendered file.',
                'items': {'type': 'object', 'required': ['text'], 'additionalProperties': False,
                          'properties': {'text': {'type': 'string', 'minLength': 1, 'maxLength': 120},
                                         'area': {'type': 'string', 'enum': [*AREAS, 'custom'],
                                                  'description': 'Use custom only when the user explicitly specifies a bounding box.'},
                                         'box': {'type': 'array', 'minItems': 4, 'maxItems': 4,
                                                 'description': 'Only for custom areas. User-specified left/top/right/bottom, normalized to 0–1000.',
                                                 'items': {'type': 'integer', 'minimum': 0, 'maximum': 1000}}}}}


def normalize_regions(regions):
    if not isinstance(regions, list) or len(regions) > 8:
        raise ToolFailure('请提供不超过 8 个文字区域。')
    normalized = []
    for row in regions:
        if not isinstance(row, dict) or set(row) - {'text', 'area', 'box'}:
            raise ToolFailure('每个文字区域需要文字和位置。')
        # Older saved tool calls supplied explicit boxes with no area name.
        text = row.get('text')
        area = row.get('area', 'custom' if 'box' in row else 'canvas')
        if not isinstance(area, str) or (area not in AREAS and area != 'custom'):
            raise ToolFailure('请选择有效的文字区域。')
        box = list(AREAS[area]) if area in AREAS else row.get('box')
        if (not isinstance(text, str) or not text.strip() or len(text) > 120
                or redact(text) != text or 'SECRET_REF' in text):
            raise ToolFailure('文字区域需要不含凭据的简短文字。')
        if (not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box)
                or not (0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000)):
            raise ToolFailure('文字区域应为 0–1000 范围内的 [左, 上, 右, 下]。')
        normalized.append({'text': text, 'box': box})
    return normalized


def layout_prompt(prompt, regions):
    return (prompt + '\nPlace each text completely inside its box. Canvas coordinates are 0 to 1000, '
            'origin top left, boxes [left, top, right, bottom]: ' + json.dumps(regions, ensure_ascii=False))


def check_regions(read, regions):
    from revon._vendor.visfunc.screen_text import find_text
    width, height = read['size_px']
    checks = []
    for row in regions:
        x0, y0, x1, y1 = [n * span / 1000 for n, span in zip(row['box'], (width, height, width, height))]
        hits = [hit for hit in find_text(read, row['text'], exact=True) if not hit['low_confidence']
                and ''.join(hit['text'].split()) == ''.join(row['text'].split())]
        inside = [hit for hit in hits if x0 <= hit['bbox_px'][0] and y0 <= hit['bbox_px'][1]
                  and hit['bbox_px'][2] <= x1 and hit['bbox_px'][3] <= y1]
        check = {**row, 'status': 'verified' if inside else ('outside' if hits else 'unconfirmed')}
        if hits:
            check['observed_px'] = (inside or hits)[0]['bbox_px']
        checks.append(check)
    return checks


@lru_cache(maxsize=1)
def _text_reader():
    from revon._vendor.visfunc.screen_text import ScreenTextReader
    return ScreenTextReader()


def inspect_image(path, *, inspect_text=False, regions=()):
    with Image.open(path) as image:
        width, height = image.size
        if width * height > 64 * 1024 * 1024:
            raise ValueError('生成图片超过本地解码像素上限。')
        image.load()
        animated = getattr(image, 'is_animated', False)
    result = {'file': path.name, 'width': width, 'height': height}
    if inspect_text or regions:
        # OCR is optional. An unavailable recognizer must not invalidate a paid image.
        if animated or width * height > 16 * 1024 * 1024:
            result['ocr'] = {'status': 'unsupported'}
        else:
            try:
                read = _text_reader().read(path)
                if regions:
                    result['text_regions'] = check_regions(read, regions)
                lines = read['lines']
                result['ocr'] = {'status': 'completed', 'engine': 'VisFunc', 'size_px': read['size_px'],
                                 'truncated': len(lines) > 24, 'lines': [
                                     {'text': row['text'][:160], 'bbox_px': row['bbox_px'], 'score': row['score']}
                                     for row in lines[:24]]}
            except Exception:
                result['ocr'] = {'status': 'unavailable', 'engine': 'VisFunc'}
    return result
