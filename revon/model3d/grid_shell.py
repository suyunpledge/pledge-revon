"""Grid topology shared by the local mesh builder and Blender's embedded Python."""


def resolve_point_contacts(active, coverage):
    """Join diagonals through the best-covered cell so each rim vertex has two neighbours."""
    import numpy as np

    for _ in range(16):
        a, b = active[:-1, :-1], active[:-1, 1:]
        c, d = active[1:, :-1], active[1:, 1:]
        pinch = (a == d) & (b == c) & (a != b)
        if not pinch.any():
            return active
        for y, x in zip(*np.nonzero(pinch)):
            block = active[y:y + 2, x:x + 2]
            if block.sum() == 2:  # another pinch may already have resolved this one
                weight = np.where(block, -1., coverage[y:y + 2, x:x + 2])
                block.flat[int(weight.argmax())] = True
    raise ValueError("轮廓存在密集的点接触，请提高采样分辨率或分层建模。")
