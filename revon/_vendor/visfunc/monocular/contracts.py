"""Internal geometry records. External inputs must pass packet.read_packet first.

Adapted from svsg.monocular.contracts to avoid a desktop Pydantic dependency.
The scene topology and perspective consistency checks also apply to local data.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MAX_RASTER_PIXELS = 16 * 1024 * 1024
Pixel = tuple[float, float]
Segment = tuple[Pixel, Pixel]


@dataclass(frozen=True, kw_only=True)
class VanishingPoint:
    # Finite points may be far outside the photograph.
    xy: Pixel
    lines: int
    residual_deg: float
    spread_px: float
    examples: tuple[Segment, ...]


@dataclass(frozen=True, kw_only=True)
class Perspective:
    method: Literal["two_vp", "vp_uprights", "unresolved"]
    directions: tuple[VanishingPoint, ...]
    roll_deg: float | None = None
    uprights: int
    sigma_px: float | None = None

    def __post_init__(self):
        needed = {"two_vp": 2, "vp_uprights": 1, "unresolved": 0}[self.method]
        if len(self.directions) != needed or (self.sigma_px is None) != (needed == 0):
            raise ValueError("inconsistent perspective evidence")
        if needed == 2 and abs(self.directions[0].xy[0] - self.directions[1].xy[0]) < 1:
            raise ValueError("indistinguishable vanishing directions")
        if needed == 1 and (self.roll_deg is None or self.uprights < 3 or abs(self.roll_deg) > 30):
            raise ValueError("no reliable vertical family")


@dataclass(frozen=True, kw_only=True)
class Contact:
    xy: Pixel
    kind: Literal["base", "surface", "tentative"]
    strength: float
    width_px: float
    # Contact is conditional on a surface continuing to this image location.
    seam: float
    upright: float


@dataclass(frozen=True, kw_only=True)
class LayerVotes:
    closer: float
    farther: float


@dataclass(frozen=True, kw_only=True)
class Landmark:
    xy: Pixel
    rgb: str
    texture: float
    contact: Contact | None = None
    layer: LayerVotes | None = None


@dataclass(frozen=True, kw_only=True)
class Boundary:
    points: tuple[int, int]
    center: Pixel
    cap: Segment
    stem: Segment | None = None
    # Scores are per side of the observed edge, in points order.
    ownership: tuple[float, float]
    contrast: float
    continuity: float
    ambiguity: float
    stem_votes: tuple[int, int]


@dataclass(frozen=True, kw_only=True)
class Scene:
    version: Literal["visfunc.monocular/1"] = "visfunc.monocular/1"
    pixel_sha256: str
    source_size: tuple[int, int]
    size: tuple[int, int]
    perspective: Perspective
    points: tuple[Landmark, ...]
    boundaries: tuple[Boundary, ...]

    def __post_init__(self):
        w, h = self.size
        sw, sh = self.source_size
        if min(w, h) <= 0 or w > sw or h > sh or max(w, h) > 1280 or sw * sh > MAX_RASTER_PIXELS:
            raise ValueError("invalid measurement grid")
        if abs(w * sh - h * sw) > max(sw, sh):
            raise ValueError("source aspect differs")
        if len(self.points) > 64 or len(self.boundaries) > 16:
            raise ValueError("scene exceeds sampling budget")
        samples = [p.xy for p in self.points]
        if len(set(samples)) != len(samples):
            raise ValueError("duplicated point")
        for p in self.points:
            if p.contact:
                samples.append(p.contact.xy)
                if p.contact.xy[1] < p.xy[1] - 1:
                    raise ValueError("contact above observation")
        seen = set()
        for edge in self.boundaries:
            pair = tuple(sorted(edge.points))
            if pair[0] < 0 or pair[0] == pair[1] or pair[1] >= len(self.points) or pair in seen:
                raise ValueError("invalid boundary references")
            seen.add(pair)
            if min(edge.stem_votes) < 0:
                raise ValueError("negative branch count")
            samples.extend((*edge.cap, edge.center))
            if edge.stem:
                samples.extend(edge.stem)
        for vp in self.perspective.directions:
            for a, b in vp.examples:
                samples.extend((a, b))
        if any(not (0 <= x <= w - 1 and 0 <= y <= h - 1) for x, y in samples):
            raise ValueError("point outside measurement grid")
