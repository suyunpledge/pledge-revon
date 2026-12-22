"""Measure lines, contacts and boundary ownership from one oriented RGB image."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import cv2
import numpy as np

from . import junctions, layers, perspective, support
from .contracts import LayerVotes, Scene
from .raster import RasterFunction
from .runtime import horizon


def compile_scene(raster: RasterFunction, *, refine: bool = True) -> Scene:
    from PIL import Image

    # The raster has already been EXIF-oriented. Do not inspect any metadata.
    with raster.to_image() as im:
        im.thumbnail((1280, 1280), Image.Resampling.BOX)
        canvas = Image.new("RGB", im.size, (128, 128, 128))
        canvas.paste(im, mask=im.getchannel("A"))
        rgb = np.array(canvas)
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    texture = support.texture_map(lab)
    lines = perspective.detect(gray)
    frame = perspective.estimate(lines, (h, w))
    if refine:
        from .geometry.convergence import recover

        frame = recover(gray, frame)
    land = horizon(frame, w)
    points = []
    edges = []

    def add(xy):
        foot = support.contact(lab, lines, xy, land)
        points.append(support.landmark(rgb, texture, xy, foot))

    for xy in support.locations(lab, texture):
        add(xy)
    probes, junction_pool = junctions.find(lab, lines)
    original_pool = junction_pool
    if refine:
        from .geometry.continuation import review

        probes, junction_pool = review(lab, lines, probes, junction_pool)
    for i, edge in enumerate(probes):
        reverse = hashlib.sha256(f"{raster.pixel_sha256}-{i}".encode()).digest()[0] % 2
        if any(tuple(at) in {p.xy for p in points} for at in edge.endpoints):
            continue
        slots = (len(points), len(points) + 1)
        for xy in edge.endpoints[::-1] if reverse else edge.endpoints:
            add(xy)
        edges.append(junctions.boundary(lines, edge, slots, reverse))
    votes = layers.collect(lab, points, junction_pool)
    if refine and any(
        old is not new for old, new in zip(original_pool, junction_pool, strict=True)
    ):
        # A questionable T cannot establish an occlusion. Keep half of
        # its weaker ordinal evidence when propagating to nearby patches.
        initial = layers.collect(lab, points, original_pool)
        votes = [
            LayerVotes(closer=(a.closer + b.closer) / 2, farther=(a.farther + b.farther) / 2)
            for a, b in zip(initial, votes, strict=True)
        ]
    points = [replace(p, layer=r) for p, r in zip(points, votes, strict=True)]
    return Scene(
        pixel_sha256=raster.pixel_sha256,
        source_size=(raster.width, raster.height),
        size=(w, h),
        perspective=frame,
        points=tuple(points),
        boundaries=tuple(edges),
    )
