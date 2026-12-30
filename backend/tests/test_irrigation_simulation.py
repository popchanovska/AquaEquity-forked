"""
Plan 004, step E: season simulation of the current irrigation rule.

Checks that the simulation is deterministic and its numbers are sane, and records
how the three policies compare. Step F must beat "model + EKF" here.
Run with -s to see the tables.
"""
import math
from statistics import mean

import pytest

from app.services.estimation.parameters import get_crop_params
from tests.irrigation_simulation import POLICIES, SimSettings, make_season, run_all, table

CROPS = ("tomato", "maize", "wheat")
SEEDS = range(1, 11)


@pytest.fixture(autouse=True)
def _default_satellite_error(monkeypatch):
    monkeypatch.delenv("SATELLITE_R_MIN_MM2", raising=False)


@pytest.fixture(scope="module")
def many_seasons():
    return {crop: [run_all(SimSettings(crop=crop, seed=s)) for s in SEEDS] for crop in CROPS}


def _avg(runs, policy, field):
    return mean(getattr(r[policy], field) for r in runs)


# ---------- the simulation itself ----------

def test_same_seed_gives_same_results():
    assert run_all(SimSettings(seed=7)) == run_all(SimSettings(seed=7))


def test_different_seeds_give_different_seasons():
    assert make_season(SimSettings(seed=1)) != make_season(SimSettings(seed=2))


def test_season_has_satellite_images_5_to_20_days_apart():
    days = [i for i, d in enumerate(make_season(SimSettings())) if d.satellite_noise is not None]
    gaps = [b - a for a, b in zip(days, days[1:])]
    assert len(days) >= 5
    assert all(5 <= g <= 20 for g in gaps)


@pytest.mark.parametrize("crop", CROPS)
def test_numbers_are_sane(crop, capsys):
    s = SimSettings(crop=crop)
    params = get_crop_params(crop)
    results = run_all(s)
    with capsys.disabled():
        print(f"\n{crop} (seed {s.seed}):\n{table(results)}")

    assert set(results) == set(POLICIES)
    for r in results.values():
        assert 0 < r.water_mm <= s.days * params.max_irrigation_mm_day
        assert 0 <= r.stress_days <= s.days
        assert r.drainage_mm >= 0
        assert math.isfinite(r.estimate_rmse_mm)
        assert params.theta_wp < r.min_true_mm      # the crop never reaches wilting point
    assert results["true value"].estimate_rmse_mm == 0.0


# ---------- how the policies compare (averaged over 10 seasons) ----------

@pytest.mark.parametrize("crop", CROPS)
def test_rule_on_true_value_has_fewest_stress_days(crop, many_seasons):
    runs = many_seasons[crop]
    best = _avg(runs, "true value", "stress_days")
    assert best < _avg(runs, "model + EKF", "stress_days")
    assert best < _avg(runs, "model only", "stress_days")


@pytest.mark.parametrize("crop", CROPS)
def test_wrong_crop_coefficient_makes_the_model_under_irrigate(crop, many_seasons):
    """The true crop uses 15% more water than the model thinks."""
    runs = many_seasons[crop]
    assert _avg(runs, "model only", "water_mm") < _avg(runs, "true value", "water_mm")


@pytest.mark.parametrize("crop", CROPS)
def test_filter_tracks_the_field_better_than_model_only(crop, many_seasons):
    runs = many_seasons[crop]
    assert _avg(runs, "model + EKF", "estimate_rmse_mm") < _avg(runs, "model only", "estimate_rmse_mm")
    assert _avg(runs, "model + EKF", "stress_days") <= _avg(runs, "model only", "stress_days")


# ---------- edge cases ----------

def test_without_images_the_filter_is_the_model():
    s = SimSettings(satellite_gap=(500, 500))     # first image after the season
    r = run_all(s)
    assert r["model + EKF"].estimate_rmse_mm == r["model only"].estimate_rmse_mm
    assert r["model + EKF"].water_mm == r["model only"].water_mm


def test_perfect_model_and_forecast_track_the_field_closely():
    s = SimSettings(kc_error=1.0, et0_error=0.0, rain_error=0.0, rain_missed=0.0, rain_false=0.0)
    r = run_all(s)
    assert r["model only"].estimate_rmse_mm < 0.5
    assert r["model only"].stress_days == r["true value"].stress_days


def test_very_noisy_images_do_not_wreck_the_estimate():
    """Images 3x noisier than the filter assumes: still no worse than 1.5x model-only error."""
    s = SimSettings(satellite_noise_mm=60.0)
    r = run_all(s)
    assert r["model + EKF"].estimate_rmse_mm < 1.5 * r["model only"].estimate_rmse_mm
