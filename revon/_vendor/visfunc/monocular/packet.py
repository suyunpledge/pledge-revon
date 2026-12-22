"""Bounded read adapter for upstream VisFunc packets, without loading any code or paths."""
import json
from math import isfinite
import re

from .contracts import Boundary, Contact, Landmark, LayerVotes, Perspective, Scene, VanishingPoint

MAX_BYTES = 256 * 1024


def _require(valid):
    if not valid:
        raise ValueError('invalid VisFunc record')


def _unique(items):
    result = dict(items)
    _require(len(result) == len(items))
    return result


def _number(n, lo=0, hi=1):
    _require(type(n) in (float, int) and lo <= n <= hi and isfinite(n))
    return n


def _int(i, lo=0, hi=10**8):
    _require(type(i) is int and lo <= i <= hi)
    return i


def _pair(row, check):
    _require(isinstance(row, list) and len(row) == 2)
    return check(row[0]), check(row[1])


def _xy(row):
    return _pair(row, lambda n: _number(n, -1e8, 1e8))


def _direction(xy, lines, residual_deg, spread_px, examples):
    _require(isinstance(examples, list) and 3 <= len(examples) <= 6)
    return VanishingPoint(xy=_xy(xy), lines=_int(lines, 3), residual_deg=_number(residual_deg, 0, 90),
                          spread_px=_number(spread_px, 0, 1e8),
                          examples=tuple(_pair(e, _xy) for e in examples))


def _perspective(method, directions, uprights, roll_deg=None, sigma_px=None):
    _require(method in ('two_vp', 'vp_uprights', 'unresolved'))
    _require(isinstance(directions, list) and len(directions) <= 2)
    return Perspective(method=method, directions=tuple(_direction(**vp) for vp in directions),
                       uprights=_int(uprights), roll_deg=None if roll_deg is None else _number(roll_deg, -1e8, 1e8),
                       sigma_px=None if sigma_px is None else _number(sigma_px, 1e-12, 1e8))


def _contact(xy, kind, strength, width_px, seam, upright):
    _require(kind in ('base', 'surface', 'tentative'))
    return Contact(xy=_xy(xy), kind=kind, strength=_number(strength),
                   width_px=_number(width_px, 0, 1e8), seam=_number(seam), upright=_number(upright))


def _point(xy, rgb, texture, contact=None, layer=None):
    _require(re.fullmatch(r'#[0-9A-F]{6}', rgb))
    votes = None if layer is None else LayerVotes(**layer)
    if votes is not None:
        _number(votes.closer, 0, 720)
        _number(votes.farther, 0, 720)
    return Landmark(xy=_xy(xy), rgb=rgb, texture=_number(texture, 0, 1e8),
                    contact=None if contact is None else _contact(**contact), layer=votes)


def _boundary(points, center, cap, ownership, contrast, continuity, ambiguity, stem_votes, stem=None):
    return Boundary(points=_pair(points, _int), center=_xy(center), cap=_pair(cap, _xy),
                    stem=None if stem is None else _pair(stem, _xy),
                    ownership=_pair(ownership, _number), contrast=_number(contrast),
                    continuity=_number(continuity), ambiguity=_number(ambiguity),
                    stem_votes=_pair(stem_votes, _int))


def _scene(version, pixel_sha256, size, source_size, perspective, points, boundaries):
    _require(version == 'visfunc.monocular/1' and re.fullmatch('[0-9a-f]{64}', pixel_sha256))
    _require(isinstance(points, list) and len(points) <= 64)
    _require(isinstance(boundaries, list) and len(boundaries) <= 16)
    return Scene(pixel_sha256=pixel_sha256, size=_pair(size, _int), source_size=_pair(source_size, _int),
                 perspective=_perspective(**perspective), points=tuple(_point(**p) for p in points),
                 boundaries=tuple(_boundary(**b) for b in boundaries))


def read_packet(data: bytes) -> tuple[Scene, str]:
    """Only the base scene is used from a planes atlas. Never trust its claimed answers."""
    try:
        _require(len(data) <= MAX_BYTES)
        packet = json.loads(data.decode('utf-8-sig'), object_pairs_hook=_unique)
        version = packet['version']
        if version == 'visfunc.planes/1':
            packet = packet['scene']
        return _scene(**packet), version
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise ValueError('无法读取 VisFunc 参数包。仅支持 monocular/1 或 planes/1 中的单图场景。') from None
