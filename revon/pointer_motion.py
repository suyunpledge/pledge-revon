"""Local, deterministic pointer controller. No desktop access or model calls here."""
from math import dist, log2
import time


class MotionStopped(RuntimeError):
    """No further movement or commit is safe. The driver tracks partial delivery."""


def duration(distance, width=16):
    """Conservative Fitts-style timing in seconds, bounded even across monitors."""
    return min(.58, .086 + .057 * log2(1 + distance / max(1, width)))


def _ease(t):
    t = min(1., max(0., t))
    return t ** 3 * (10 + t * (-15 + 6 * t))


def interpolate(a, b, t):
    """Quintic minimum-jerk segment, with zero endpoint velocity and acceleration."""
    f = _ease(t)
    return tuple(round(x + (y - x) * f) for x, y in zip(a, b))


def approach(start, goal, *, move, guard, observe=None, width=16, dragging=False,
             clock=time.perf_counter, sleep=time.sleep):
    """Observe the original target during motion and at rest. Never chase indefinitely.

    All points use the same coordinate space. observe() must either return an
    absolute bound-checked target or raise; a lost match cannot become a click.
    """
    began = clock()
    point = start
    initial = goal
    samples = steps = 0
    corrections = []
    span = duration(dist(start, goal), width) * (1.25 if dragging else 1)
    # Use one response time for all offsets. Older offsets are always at
    # least as complete as newer ones, so the blended aim stays inside the
    # convex hull of observed targets. No extrapolation into unknown controls.
    response = .14 if dragging else .112
    next_check = began + .05
    stable = 0
    while True:
        guard()
        now = clock()
        if now - began > 1.8:
            raise MotionStopped("Pointer movement timed out")
        complete = point == goal
        if observe is not None and (now >= next_check or complete):
            target = observe()
            guard()
            samples += 1
            now = clock()
            if now - began > 1.8:
                raise MotionStopped("Pointer observation timed out")
            next_check = now + .05
            if target != goal:
                if len(corrections) >= 4:
                    raise MotionStopped("Target did not settle")
                corrections.append((now, target[0]-goal[0], target[1]-goal[1]))
                goal = target
                stable = 0
                complete = point == goal
            elif complete:
                stable += 1
        if complete and (observe is None or stable >= 2):
            return dict(point=point, steps=steps, corrections=len(corrections), samples=samples,
                        elapsed_ms=round((clock() - began) * 1000, 1))
        if not complete:
            # Preserve the base motion's velocity instead of braking to a
            # standstill and starting a new reach for every visual correction.
            x, y = initial
            for since, dx, dy in corrections:
                progress = _ease((now - since) / response)
                x += progress * dx
                y += progress * dy
            candidate = interpolate(start, (x, y), (now - began) / span)
            if candidate != point:
                guard()
                move(candidate)
                point = candidate
                steps += 1
        sleep(.008)
