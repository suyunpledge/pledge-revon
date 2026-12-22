"""VisFunc RGBA8 input adapted to bounded public bytes from Revon's file policy."""
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256
from io import BytesIO

from .contracts import MAX_RASTER_PIXELS


@dataclass(frozen=True)
class RasterFunction:
    width: int
    height: int
    samples: bytes

    @classmethod
    def from_image(cls, data: bytes):
        from PIL import Image, ImageOps

        with Image.open(BytesIO(data), formats=('PNG', 'JPEG', 'WEBP')) as image:
            if image.width * image.height > MAX_RASTER_PIXELS or getattr(image, 'n_frames', 1) != 1:
                raise ValueError('只支持不超过 16 兆像素的单帧照片。')
            if min(image.size) * min(1., 1280 / max(image.size)) < 32:
                raise ValueError('测量网格短边不足 32 像素，无法可靠采样。')
            with ImageOps.exif_transpose(image) as oriented, oriented.convert('RGBA') as rgba:
                return cls(*rgba.size, rgba.tobytes())

    @cached_property
    def pixel_sha256(self):
        return sha256(self.samples).hexdigest()

    def to_image(self):
        from PIL import Image

        return Image.frombytes('RGBA', (self.width, self.height), self.samples)
