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


# ---------- plan 004 step F: the new rule (uncertainty, forecast rain, 5 mm minimum) ----------
#
# The agreed pass rule "less water than the current rule with no more stress days" was NOT met:
# the current rule uses less water only because it under-waters (the crop is stressed ~80 of 120
# days). Approved instead (see plans/004): far fewer stress days, (almost) no water wasted to
# drainage, and never more water than the same rule would give knowing the true soil water.

NEW = {"rule": "new", "z": 1.0}


@pytest.fixture(scope="module")
def new_rule_seasons():
    return {
        crop: {
            "z1": [run_all(SimSettings(crop=crop, seed=s, **NEW)) for s in SEEDS],
            "z0": [run_all(SimSettings(crop=crop, seed=s, rule="new", z=0.0)) for s in SEEDS],
        }
        for crop in CROPS
    }


@pytest.mark.parametrize("crop", CROPS)
def test_new_rule_halves_stress_days(crop, many_seasons, new_rule_seasons):
    old = _avg(many_seasons[crop], "model + EKF", "stress_days")
    new = _avg(new_rule_seasons[crop]["z1"], "model + EKF", "stress_days")
    assert new < 0.5 * old


@pytest.mark.parametrize("crop", CROPS)
def test_new_rule_wastes_almost_no_water(crop, new_rule_seasons):
    runs = new_rule_seasons[crop]["z1"]
    assert _avg(runs, "model + EKF", "drainage_mm") < 0.01 * _avg(runs, "model + EKF", "water_mm")


@pytest.mark.parametrize("crop", CROPS)
def test_new_rule_gives_no_more_water_than_with_perfect_knowledge(crop, new_rule_seasons):
    runs = new_rule_seasons[crop]["z1"]
    assert _avg(runs, "model + EKF", "water_mm") <= _avg(runs, "true value", "water_mm")


@pytest.mark.parametrize("crop", CROPS)
def test_uncertainty_reduces_stress_days(crop, new_rule_seasons):
    z1 = _avg(new_rule_seasons[crop]["z1"], "model + EKF", "stress_days")
    z0 = _avg(new_rule_seasons[crop]["z0"], "model + EKF", "stress_days")
    assert z1 < z0


def test_new_rule_average_dose_is_at_least_5_mm(capsys):
    """Each single dose is checked in test_uncertainty_irrigation; here the season average."""
    from app.services.estimation.irrigation_rule import MIN_DOSE_MM
    r = run_all(SimSettings(**NEW))
    for p in r.values():
        if p.irrigations:
            assert p.water_mm / p.irrigations >= MIN_DOSE_MM
    with capsys.disabled():
        print(f"\ntomato, new rule z=1 (seed 2026):\n{table(r)}")
