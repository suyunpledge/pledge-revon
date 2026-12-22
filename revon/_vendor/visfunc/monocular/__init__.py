"""Local VisFunc single-photo estimates. Load OpenCV only for measurement."""
from .contracts import Scene
from .raster import RasterFunction
from .runtime import evidence, horizon, query, reproject


def compile_scene(raster: RasterFunction, *, refine=True) -> Scene:
    from .compile import compile_scene as measure

    return measure(raster, refine=refine)
