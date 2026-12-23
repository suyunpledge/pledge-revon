"""A bounded, self-contained image projection in the model's X/Z plane."""
import base64
from binascii import Error as EncodingError
from dataclasses import dataclass
from io import BytesIO
import math


@dataclass(frozen=True)
class FrontSurface:
    jpeg: bytes
    bounds: tuple[float, float, float, float]

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or set(data) != {'jpeg', 'bounds'}:
            raise ValueError('front_surface needs an embedded JPEG and its X/Z bounds.')
        encoded, bounds = data['jpeg'], data['bounds']
        if not isinstance(encoded, str) or not 0 < len(encoded) <= 2_800_000:
            raise ValueError('front_surface JPEG exceeds 2 MiB.')
        if (not isinstance(bounds, list) or len(bounds) != 4
                or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e6 for v in bounds)
                or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]):
            raise ValueError('front_surface bounds must have positive width and height.')
        try:
            from PIL import Image
        except ImportError as exc:
            raise ValueError('front_surface needs Pillow.') from exc
        try:
            jpeg = base64.b64decode(encoded, validate=True)
            if len(jpeg) > 2 * 1024 * 1024:
                raise ValueError('front_surface JPEG exceeds 2 MiB.')
            with Image.open(BytesIO(jpeg), formats=('JPEG',)) as image:
                if max(image.size) > 2048:
                    raise ValueError('front_surface JPEG may have at most 2048 pixels on either side.')
                image.load()
        except (OSError, Image.DecompressionBombError, EncodingError) as exc:
            raise ValueError('front_surface needs a valid bounded JPEG.') from exc
        return cls(jpeg, tuple(bounds))

    def uv(self, x, z):
        left, bottom, right, top = self.bounds
        return (x-left)/(right-left), (top-z)/(top-bottom)

    def image(self):
        from PIL import Image
        with Image.open(BytesIO(self.jpeg)) as image:
            return image.convert('RGB')
