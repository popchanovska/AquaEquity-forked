"""
Offline season simulation (plan 004, step E).

A known "true" field is simulated day by day. The model only sees what a real
farm would give it: forecast weather with errors, a crop coefficient that is
wrong, noisy satellite images every 5-20 days, and the irrigation the farmer
actually applied (some recommended irrigations are skipped).

Three policies use the current irrigation rule (state_model.irrigation_control):
  - "true value"   : the rule on the true soil water (best case, not possible in practice)
  - "model only"   : the rule on the model run without satellite updates
  - "model + EKF"  : the rule on the filter (the real run_daily_step code)

Everything is seeded, so results are the same on every run.
Print the table:  .venv/bin/python -m tests.irrigation_simulation   (from backend/)
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace

from app.services.estimation.data_inputs import _weather_inputs
from app.services.estimation.estimator_service import estimator_service
from app.services.estimation.evapotranspiration import clamp
from app.services.estimation.parameters import SoilCropParams, get_crop_params
from app.services.estimation.state_model import (
    drainage,
    f_state,
    irrigation_control,
    water_stress_coefficient,
)

POLICIES = ("true value", "model only", "model + EKF")


@dataclass(frozen=True)
class SimSettings:
    crop: str = "tomato"
    soil: str = "loam"
    days: int = 120                  # mid-May to mid-September
    seed: int = 2026
    kc_error: float = 1.15           # the true crop uses 15% more water than the model thinks
    et0_error: float = 0.12          # relative error of the ET0 forecast (1 std)
    rain_error: float = 0.4          # log-std of the rain amount error
    rain_missed: float = 0.15        # forecast misses a real rain
    rain_false: float = 0.05         # forecast rain that doesn't come
    satellite_gap: tuple[int, int] = (5, 20)
    satellite_noise_mm: float = 20.0
    skip_irrigation: float = 0.15    # farmer skips a recommended irrigation
    start_mm: float | None = None    # default: field capacity


@dataclass
class DayInput:
    et0_true: float
    rain_true: float
    et0_forecast: float
    rain_forecast: float
    satellite_noise: float | None    # None = no image today
    skip: bool


@dataclass
class PolicyResult:
    policy: str
    water_mm: float = 0.0
    irrigations: int = 0
    stress_days: int = 0             # days with true Ks < 1
    drainage_mm: float = 0.0
    estimate_rmse_mm: float = 0.0    # model estimate vs true soil water (0 for "true value")
    min_true_mm: float = math.inf


def true_params(model: SoilCropParams, kc_error: float) -> SoilCropParams:
    """The real field: same soil, crop uses kc_error times more water."""
    return replace(
        model,
        ndvi_to_kc_a=model.ndvi_to_kc_a * kc_error,
        ndvi_to_kc_b=model.ndvi_to_kc_b * kc_error,
        kc_min=model.kc_min * kc_error,
        kc_max=model.kc_max * kc_error,
    )


def make_season(s: SimSettings) -> list[DayInput]:
    """Weather, forecasts, satellite days and skipped irrigations. Same for every policy."""
    rng = random.Random(s.seed)
    days = []
    next_image = rng.randint(*s.satellite_gap)
    for d in range(s.days):
        season = math.sin(math.pi * d / s.days)                  # peaks in mid-July
        et0 = max(1.0, 3.5 + 2.5 * season + rng.gauss(0, 0.6))
        rain_chance = 0.18 - 0.10 * season                       # drier in summer
        rain = rng.gammavariate(0.8, 10.0) if rng.random() < rain_chance else 0.0

        et0_fc = max(0.5, et0 * (1 + rng.gauss(0, s.et0_error)))
        if rain > 0:
            rain_fc = 0.0 if rng.random() < s.rain_missed else rain * math.exp(rng.gauss(0, s.rain_error))
        else:
            rain_fc = rng.expovariate(1 / 4.0) if rng.random() < s.rain_false else 0.0

        image = None
        if d == next_image:
            image = rng.gauss(0, s.satellite_noise_mm)
            next_image = d + rng.randint(*s.satellite_gap)

        days.append(DayInput(et0, rain, et0_fc, rain_fc, image, rng.random() < s.skip_irrigation))
    return days


def _model_inputs(day: DayInput, params: SoilCropParams, true_mm: float, use_satellite: bool) -> dict:
    """The same input dict production code builds, from forecast weather and the image."""
    inputs = _weather_inputs({"rain_mm": day.rain_forecast, "et0_mm": day.et0_forecast})
    has_image = use_satellite and day.satellite_noise is not None
    inputs.update({
        "satellite_available": has_image,
        "ndvi_mean": params.default_ndvi,
        "ndvi_std": None,
        "moisture_mean_mm": clamp(true_mm + day.satellite_noise, 0.0, params.theta_max) if has_image else None,
        "moisture_std_mm": None,
        "R_satellite": None,          # production minimum (SATELLITE_R_MIN_MM2) applies
    })
    return inputs


def run_policy(policy: str, season: list[DayInput], s: SimSettings) -> PolicyResult:
    model = get_crop_params(s.crop, s.soil)
    truth = true_params(model, s.kc_error)
    start = model.theta_fc if s.start_mm is None else s.start_mm

    x_true = start
    ekf = estimator_service.create_filter(initial_soil_water_mm=start)
    result = PolicyResult(policy)
    sq_err = 0.0

    for day in season:
        decide_on = x_true if policy == "true value" else float(ekf.x[0])
        recommended = irrigation_control(decide_on, model)
        applied = 0.0 if (recommended > 0 and day.skip) else recommended

        # The true field: real weather, real crop.
        if water_stress_coefficient(x_true, truth) < 1.0:
            result.stress_days += 1
        result.drainage_mm += drainage(x_true, truth)
        u_true = {"rain_mm": day.rain_true, "irrigation_mm": applied,
                  "et0_mm": day.et0_true, "ndvi": truth.default_ndvi}
        x_true = float(f_state([x_true], u_true, truth)[0])

        # The model: forecast weather, wrong crop, recorded (applied) irrigation.
        inputs = _model_inputs(day, model, x_true, use_satellite=(policy == "model + EKF"))
        estimator_service.run_daily_step(
            ekf=ekf, params=model, inputs=inputs, explicit_irrigation_mm=applied,
        )

        result.water_mm += applied
        result.irrigations += applied > 0
        result.min_true_mm = min(result.min_true_mm, x_true)
        if policy != "true value":
            sq_err += (float(ekf.x[0]) - x_true) ** 2

    result.estimate_rmse_mm = math.sqrt(sq_err / len(season)) if policy != "true value" else 0.0
    return result


def run_all(s: SimSettings = SimSettings()) -> dict[str, PolicyResult]:
    season = make_season(s)
    return {p: run_policy(p, season, s) for p in POLICIES}


def table(results: dict[str, PolicyResult]) -> str:
    rows = [f"{'policy':<12} {'water mm':>9} {'times':>6} {'stress days':>12} {'drainage mm':>12} {'est. error mm':>14}"]
    for r in results.values():
        err = "-" if r.policy == "true value" else f"{r.estimate_rmse_mm:.1f}"
        rows.append(f"{r.policy:<12} {r.water_mm:>9.0f} {r.irrigations:>6} {r.stress_days:>12} "
                    f"{r.drainage_mm:>12.0f} {err:>14}")
    return "\n".join(rows)


if __name__ == "__main__":
    for crop in ("tomato", "maize", "wheat"):
        print(f"\n{crop}:")
        print(table(run_all(SimSettings(crop=crop))))
