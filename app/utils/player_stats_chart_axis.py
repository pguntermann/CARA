"""Vertical axis scale for the Player Stats time-pressure accuracy chart."""

from __future__ import annotations

import math
from typing import Any, List, Sequence, Tuple


def time_pressure_y_axis(
    bands: Sequence[Any],
    *,
    y_max: float,
    buffer: float,
    tick_count: int,
) -> Tuple[float, float, List[float]]:
    """Return ``(y_min, y_max, ticks)`` from the lowest plotted accuracy.

    The axis top stays at ``y_max``. The axis bottom sits at least ``buffer``
    percentage points below the worst player or opponent accuracy, then snaps
    down to a readable tick. With no accuracy values the axis starts at 0.
    """
    top = float(y_max)
    count = max(2, int(tick_count))
    accuracies = _band_accuracies(bands)
    if accuracies:
        raw_min = max(0.0, min(accuracies) - float(buffer))
        if raw_min >= top:
            raw_min = max(0.0, top - float(buffer))
    else:
        raw_min = 0.0
    return _axis_with_ticks(raw_min, top, count)


def accuracy_axis_fraction(accuracy: float, y_min: float, y_max: float) -> float:
    """Map an accuracy value onto the current axis, clamped to 0..1."""
    span = float(y_max) - float(y_min)
    if span <= 0.0:
        return 0.0
    return max(0.0, min(1.0, (float(accuracy) - float(y_min)) / span))


def _band_accuracies(bands: Sequence[Any]) -> List[float]:
    values: List[float] = []
    for band in bands:
        for value in (band.accuracy, band.opponent_accuracy):
            if value is not None:
                values.append(float(value))
    return values


def _axis_with_ticks(raw_min: float, y_max: float, tick_count: int) -> Tuple[float, float, List[float]]:
    span = max(1e-6, float(y_max) - float(raw_min))
    step = _nice_step(span / float(tick_count - 1))
    y_min = max(0.0, math.floor((float(raw_min) + 1e-9) / step) * step)
    ticks = _ticks_for_step(y_min, y_max, step)
    guard = 0
    while len(ticks) > tick_count + 1 and guard < 6:
        guard += 1
        step = _nice_step(step * 1.01)
        y_min = max(0.0, math.floor((float(raw_min) + 1e-9) / step) * step)
        ticks = _ticks_for_step(y_min, y_max, step)
    if y_min >= y_max:
        y_min = max(0.0, y_max - step)
        ticks = _ticks_for_step(y_min, y_max, step)
    return y_min, float(y_max), ticks


def _ticks_for_step(y_min: float, y_max: float, step: float) -> List[float]:
    ticks: List[float] = []
    value = float(y_min)
    while value < float(y_max) - 1e-9:
        ticks.append(round(value, 10))
        value += step
    ticks.append(round(float(y_max), 10))
    return ticks


def _nice_step(raw_step: float) -> float:
    raw_step = max(float(raw_step), 1e-6)
    exponent = math.floor(math.log10(raw_step))
    base = 10.0 ** exponent
    for multiplier in (1.0, 2.0, 2.5, 5.0, 10.0):
        step = multiplier * base
        if step + 1e-9 >= raw_step:
            return step
    return 10.0 * base
