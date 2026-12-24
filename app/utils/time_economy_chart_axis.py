"""Vertical axis scale for the Game Summary remaining-time chart."""

from __future__ import annotations

import math
from typing import Iterable, List, Sequence, Tuple


def remaining_time_y_axis(
    values: Iterable[float],
    *,
    buffer_fraction: float,
    min_buffer_seconds: float,
    tick_count: int,
    step_seconds: Sequence[float],
) -> Tuple[float, float, List[float]]:
    """Return ``(y_min, y_max, ticks)`` around the plotted remaining times.

    The axis top is the highest remaining clock. The floor sits a buffer below
    the lowest remaining clock, then snaps down to a readable tick, and never
    goes below zero.
    """
    samples = [float(value) for value in values]
    count = max(2, int(tick_count))
    steps = [float(step) for step in step_seconds if float(step) > 0]

    low = min(samples)
    high = max(samples)
    span = max(0.0, high - low)
    buffer = max(float(min_buffer_seconds), span * float(buffer_fraction))
    raw_min = max(0.0, low - buffer)
    if high <= raw_min:
        raw_min = max(0.0, high - buffer)

    raw_step = (high - raw_min) / float(count - 1)
    step = _clock_step(raw_step, steps)
    y_min, y_max, ticks = _snap_axis(raw_min, high, step)
    guard = 0
    while len(ticks) > count + 1 and guard < len(steps) + 4:
        guard += 1
        step = _clock_step(step * 1.01, steps)
        y_min, y_max, ticks = _snap_axis(raw_min, high, step)
    return y_min, y_max, ticks


def remaining_time_axis_fraction(seconds: float, y_min: float, y_max: float) -> float:
    """Map a remaining-time value onto the current axis, clamped to 0..1."""
    span = float(y_max) - float(y_min)
    if span <= 0.0:
        return 0.0
    return max(0.0, min(1.0, (float(seconds) - float(y_min)) / span))


def _clock_step(raw_step: float, steps: Sequence[float]) -> float:
    target = max(float(raw_step), steps[0])
    for step in steps:
        if step + 1e-9 >= target:
            return float(step)
    step = float(steps[-1])
    while step + 1e-9 < target:
        step *= 2.0
    return step


def _snap_axis(raw_min: float, top: float, step: float) -> Tuple[float, float, List[float]]:
    y_max = float(top)
    y_min = max(0.0, math.floor((float(raw_min) + 1e-9) / step) * step)
    if y_min >= y_max:
        y_min = max(0.0, y_max - step)
    ticks: List[float] = []
    value = y_min
    while value < y_max - 1e-9:
        ticks.append(round(value, 10))
        value += step
    if ticks and y_max - ticks[-1] < step / 2.0 and len(ticks) > 1:
        ticks.pop()
    if not ticks or abs(ticks[-1] - y_max) > 1e-9:
        ticks.append(round(y_max, 10))
    return y_min, y_max, ticks
