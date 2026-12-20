"""Local VisFunc-style patch matching for a single approved screenshot point.

As in MotionSpec element_evidence, compare original interior detail within a
bounded search area. Repeated and untextured targets are not identities.
"""
from .pointer_motion import MotionStopped


def verify_fixed(before, after):
    """Compare BGRX patches without requiring an image library for exact clicks."""
    if not before or len(before) != len(after):
        raise MotionStopped("Incomplete visual observation")
    changed = sum(max(abs(before[i+j] - after[i+j]) for j in range(3)) > 48
                  for i in range(0, len(before), 4))
    if changed > len(before) // 40:
        raise MotionStopped("Target changed during approach; capture again")


class VisualAnchor:
    def __init__(self, frame, pixel, radius):
        import cv2
        import numpy as np

        if type(radius) is not int or not 1 <= radius <= 40:
            raise MotionStopped("Invalid correction radius")
        image = cv2.imdecode(np.frombuffer(frame["png"], dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[:2] != (frame["height"], frame["width"]):
            raise MotionStopped("Could not decode approved screenshot")
        x, y = pixel
        ox, oy = frame["rect"][:2]
        left, top, right, bottom = frame["client_rect"]
        sx, sy = self.center = (ox + x, oy + y)
        margin = min(sx - left, right - sx - 1, sy - top, bottom - sy - 1)
        half = min(19, margin - radius)
        if half < 6:
            raise MotionStopped("Search area must fit inside the selected client")
        self.template = image[y-half:y+half+1, x-half:x+half+1].copy()
        if self.template.std(axis=(0, 1)).max() < 12:
            raise MotionStopped("Target lacks distinctive detail; observe a label or icon")
        self.radius = radius
        edge = half + radius
        self.region = (sx - edge, sy - edge, edge * 2 + 1)
        self.locate(image[y-edge:y+edge+1, x-edge:x+edge+1])

    def locate(self, image):
        import cv2
        side = self.region[2]
        if isinstance(image, bytes):
            import numpy as np
            image = np.frombuffer(image, np.uint8).reshape(side, side, 4)[:, :, :3]
        if image.shape != (side, side, 3):
            raise MotionStopped("Incomplete visual observation")
        scores = cv2.matchTemplate(image, self.template, cv2.TM_SQDIFF)
        best, _, (x, y), _ = cv2.minMaxLoc(scores)
        if best > self.template.size * 24 ** 2:
            raise MotionStopped("Visual target disappeared or changed")
        scores[max(0, y-3):y+4, max(0, x-3):x+4] = float("inf")
        if cv2.minMaxLoc(scores)[0] < best + self.template.size * 8 ** 2:
            raise MotionStopped("Multiple possible visual targets")
        dx, dy = x - self.radius, y - self.radius
        if dx*dx + dy*dy > self.radius*self.radius:
            raise MotionStopped("Target moved beyond approved radius")
        return self.center[0] + dx, self.center[1] + dy
