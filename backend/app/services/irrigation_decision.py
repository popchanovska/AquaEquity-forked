"""
The one place that decides what a farm needs today (plan 008).

The frontend only shows this; it never decides or counts with its own rule.
"""
from __future__ import annotations

from typing import Literal, Optional

FarmAction = Literal["irrigate", "watch", "ok"]

DRYING_STRESS_LEVELS = ("moderate", "stressed")


def farm_action(recommended_liters: Optional[float], stress_level: Optional[str]) -> FarmAction:
    """
    irrigate: the model recommends water today (liters > 0)
    watch:    no water today, but the soil is drying (stress moderate or stressed)
    ok:       nothing to do
    """
    if recommended_liters is not None and recommended_liters > 0:
        return "irrigate"
    if stress_level in DRYING_STRESS_LEVELS:
        return "watch"
    return "ok"
