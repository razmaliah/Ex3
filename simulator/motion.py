"""Pure motion math for the trapezoidal speed profile.

Problem definition §1.2: accelerate at `accel` up to `v_max`, cruise, decelerate at `accel`,
starting and ending at rest. Distances are in floors, times in seconds.
The C++ allocator mirrors these formulas in motion.h, so keep both in sync.
"""
from __future__ import annotations

import math


def travel_time(distance: float, v_max: float, accel: float) -> float:
    """Time to travel `distance` floors, starting and ending at rest."""
    d = abs(distance)
    if d == 0:
        return 0.0
    if d >= v_max * v_max / accel:          # reaches max speed
        return d / v_max + v_max / accel
    return 2.0 * math.sqrt(d / accel)       # triangular profile


def position_at(t: float, start: float, end: float, v_max: float, accel: float) -> float:
    """Position (in floors) `t` seconds after leaving `start` towards `end`. Used by the GUI."""
    d = abs(end - start)
    if d == 0 or t <= 0:
        return float(start)
    total = travel_time(d, v_max, accel)
    if t >= total:
        return float(end)

    if d >= v_max * v_max / accel:
        t_acc = v_max / accel
        if t < t_acc:
            s = 0.5 * accel * t * t
        elif t < total - t_acc:
            s = v_max * v_max / (2 * accel) + v_max * (t - t_acc)
        else:
            s = d - 0.5 * accel * (total - t) ** 2
    else:
        half = total / 2
        s = 0.5 * accel * t * t if t < half else d - 0.5 * accel * (total - t) ** 2

    direction = 1 if end > start else -1
    return start + direction * s
