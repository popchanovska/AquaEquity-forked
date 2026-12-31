"""
Irrigation decision that uses the filter's uncertainty (plan 004, step F).

- Decide on the day's predicted soil water m (after today's weather and any recorded
  irrigation) and its variance P.
- Trigger: irrigate only if low = m - z*sqrt(P) is below the FAO-56 trigger
  (field capacity - p * TAW). z = IRRIGATION_Z, default 1.
- Dose from the estimate, not from low: target - m - expected rain tomorrow.
  (Sizing from low would add z*sqrt(P) mm on every irrigation.)
- Doses under MIN_DOSE_MM are skipped, unless m itself is below the trigger (then
  MIN_DOSE_MM). Never more than the crop's daily maximum.
"""
from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass

from app.services.estimation.parameters import SoilCropParams

logger = logging.getLogger(__name__)

DEFAULT_IRRIGATION_Z = 1.0
MIN_DOSE_MM = 5.0
# Open-Meteo sometimes has no chance of rain (e.g. for past days): count half of the amount.
UNKNOWN_RAIN_CHANCE_PCT = 50.0


@dataclass(frozen=True)
class IrrigationDecision:
    dose_mm: float
    estimate_mm: float
    low_mm: float
    trigger_mm: float
    target_mm: float
    expected_rain_mm: float
    z: float
    reason: str


def irrigation_z() -> float:
    """z from the IRRIGATION_Z setting; bad or negative values give the default."""
    raw = os.getenv("IRRIGATION_Z", "").strip()
    if not raw:
        return DEFAULT_IRRIGATION_Z
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not math.isfinite(value) or value < 0:
        logger.warning("Ignoring invalid IRRIGATION_Z=%r; using %s", raw, DEFAULT_IRRIGATION_Z)
        return DEFAULT_IRRIGATION_Z
    return value


def expected_rain_mm(amount_mm: float | None, chance_pct: float | None) -> float:
    """Forecast amount weighted by the chance of rain (0-100 %)."""
    if amount_mm is None or not math.isfinite(float(amount_mm)) or amount_mm <= 0:
        return 0.0
    chance = UNKNOWN_RAIN_CHANCE_PCT if chance_pct is None else float(chance_pct)
    if not math.isfinite(chance):
        chance = UNKNOWN_RAIN_CHANCE_PCT
    chance = min(max(chance, 0.0), 100.0)
    return float(amount_mm) * chance / 100.0


def trigger_mm(params: SoilCropParams) -> float:
    taw = params.theta_fc - params.theta_wp
    return params.theta_wp + params.irrigation_trigger_fraction * taw


def target_mm(params: SoilCropParams) -> float:
    taw = params.theta_fc - params.theta_wp
    return params.theta_wp + params.irrigation_target_fraction * taw


def decide_irrigation(
    estimate_mm: float,
    variance_mm2: float,
    params: SoilCropParams,
    expected_rain_mm: float = 0.0,
    z: float | None = None,
) -> IrrigationDecision:
    z = irrigation_z() if z is None else max(0.0, float(z))
    p = float(variance_mm2)
    sd = math.sqrt(p) if math.isfinite(p) and p > 0 else 0.0
    m = float(estimate_mm)
    rain = max(0.0, float(expected_rain_mm or 0.0))
    low = m - z * sd
    trig, target = trigger_mm(params), target_mm(params)

    def result(dose: float, reason: str) -> IrrigationDecision:
        return IrrigationDecision(dose, m, low, trig, target, rain, z, reason)

    if low >= trig:
        return result(0.0, "enough water")
    dose = target - m - rain
    if dose < MIN_DOSE_MM:
        if m < trig:
            return result(MIN_DOSE_MM, "dry now; minimum dose")
        return result(0.0, "rain expected or dose too small")
    return result(min(dose, params.max_irrigation_mm_day), "irrigate")
