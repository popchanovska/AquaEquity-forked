"""
Plan 004, step F: irrigation decided with the filter's uncertainty.

Before: irrigation_control(theta) used only the estimate, decided before the day's
weather, ignored forecast rain and could recommend tiny doses.

Now: trigger on low = x_pred - z*sqrt(P_pred) (z = IRRIGATION_Z, default 1), dose from the
estimate (target - x_pred - expected rain tomorrow), 5 mm minimum, daily maximum.
"""
import json
import math
from datetime import timedelta

import numpy as np
import pytest

from app.services.estimation.estimator_service import estimator_service
from app.services.estimation.irrigation_rule import (
    DEFAULT_IRRIGATION_Z,
    MIN_DOSE_MM,
    decide_irrigation,
    expected_rain_mm,
    irrigation_z,
)
from app.services.estimation.parameters import get_crop_params
from app.services.estimation.state_model import irrigation_control
from tests.conftest import FARM_BODY, auth_header, register

TOMATO = get_crop_params("tomato", "loam")     # fc 145, wp 65, p 0.45
TAW = TOMATO.theta_fc - TOMATO.theta_wp        # 80 mm
TRIGGER = TOMATO.theta_fc - TOMATO.depletion_fraction_p * TAW          # 109 mm
TARGET = TOMATO.theta_wp + TOMATO.irrigation_target_fraction * TAW     # 137 mm
MAX_DAY = TOMATO.max_irrigation_mm_day                                 # 18 mm


@pytest.fixture(autouse=True)
def _default_settings(monkeypatch):
    monkeypatch.delenv("IRRIGATION_Z", raising=False)
    monkeypatch.delenv("SATELLITE_R_MIN_MM2", raising=False)


def dose(x, P, rain=0.0, z=None):
    return decide_irrigation(x, P, TOMATO, expected_rain_mm=rain, z=z).dose_mm


# ---------- the trigger uses uncertainty ----------

def test_numbers_used_in_these_tests():
    assert TRIGGER == pytest.approx(109.0)
    assert TARGET == pytest.approx(137.0)
    assert MAX_DAY == 18.0


def test_uncertain_estimate_triggers_where_a_certain_one_does_not():
    """Same estimate 115 mm (above the 109 mm trigger)."""
    assert dose(115, P=100) > 0          # low = 115 - 10 = 105 < 109
    assert dose(115, P=9) == 0           # low = 115 - 3 = 112
    # The old rule never looked at P:
    assert irrigation_control(115, TOMATO) == 0


def test_z_zero_triggers_on_the_estimate_only():
    assert dose(115, P=400, z=0) == 0
    assert dose(108, P=0, z=0) > 0


def test_low_value_is_reported():
    d = decide_irrigation(115, 100, TOMATO)
    assert d.low_mm == pytest.approx(105.0)
    assert d.trigger_mm == pytest.approx(TRIGGER)


def test_negative_or_missing_variance_counts_as_zero():
    assert dose(115, P=-5) == 0
    assert dose(115, P=float("nan")) == 0


# ---------- the dose comes from the estimate ----------

def test_dose_does_not_grow_with_uncertainty():
    """Sizing from low would add z*sqrt(P) mm every time."""
    assert dose(125, P=400) == pytest.approx(TARGET - 125)      # 12 mm
    assert dose(125, P=300) == pytest.approx(TARGET - 125)


def test_expected_rain_lowers_the_dose():
    assert dose(125, P=400, rain=5) == pytest.approx(TARGET - 125 - 5)


def test_dose_below_5_mm_is_skipped():
    assert dose(125, P=400, rain=10) == 0       # 2 mm: not worth running the pump


def test_dry_field_still_gets_the_minimum_dose():
    """Estimate itself below the trigger: rain tomorrow doesn't help the crop today."""
    assert dose(105, P=4, rain=40) == MIN_DOSE_MM


def test_dose_never_exceeds_the_daily_maximum():
    assert dose(90, P=4) == MAX_DAY


def test_minimum_dose_is_5_mm():
    assert MIN_DOSE_MM == 5.0


# ---------- settings and inputs ----------

def test_z_default_is_1():
    assert DEFAULT_IRRIGATION_Z == 1.0
    assert irrigation_z() == 1.0


def test_z_comes_from_the_setting(monkeypatch):
    monkeypatch.setenv("IRRIGATION_Z", "1.28")
    assert irrigation_z() == 1.28
    monkeypatch.setenv("IRRIGATION_Z", "0")
    assert irrigation_z() == 0.0


@pytest.mark.parametrize("bad", ["abc", "-1", "", "nan", "inf"])
def test_bad_z_setting_falls_back_to_default(monkeypatch, bad):
    monkeypatch.setenv("IRRIGATION_Z", bad)
    assert irrigation_z() == 1.0


@pytest.mark.parametrize("amount, chance, expected", [
    (10.0, 80.0, 8.0),
    (10.0, None, 5.0),       # unknown chance -> 50%
    (0.0, 90.0, 0.0),
    (10.0, 150.0, 10.0),     # chance capped at 100%
    (10.0, -20.0, 0.0),
    (None, 50.0, 0.0),
    (-3.0, 50.0, 0.0),
])
def test_expected_rain(amount, chance, expected):
    assert expected_rain_mm(amount, chance) == pytest.approx(expected)


def test_weather_range_asks_for_and_returns_chance_of_rain(monkeypatch):
    import app.services.weather.weather_client as wc
    seen = {}

    class FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"daily": {
                "time": ["2026-06-01", "2026-06-02"],
                "precipitation_sum": [0.0, 12.0],
                "et0_fao_evapotranspiration": [5.0, 3.0],
                "precipitation_probability_max": [10, None],
            }}).encode()

    def fake_urlopen(request, timeout=None):
        seen["url"] = request.full_url
        return FakeResponse()

    monkeypatch.setattr(wc, "urlopen", fake_urlopen)
    geometry = {"type": "Polygon", "coordinates": [[[21.4, 41.9], [21.41, 41.9], [21.41, 41.91], [21.4, 41.9]]]}
    days = wc.fetch_weather_range(geometry, "2026-06-01", "2026-06-02")
    assert "precipitation_probability_max" in seen["url"]
    assert days[0]["rain_probability_pct"] == 10
    assert days[1]["rain_probability_pct"] is None


# ---------- timing: decided on the day's predicted state ----------

def _inputs(et0=6.0, rain=0.0):
    return {
        "rain_mm": rain, "rain_std_mm": 0.2, "et0_mm": et0, "et0_std_mm": 0.5,
        "Q_weather": 0.29, "satellite_available": False, "ndvi_mean": TOMATO.default_ndvi,
        "ndvi_std": None, "moisture_mean_mm": None, "moisture_std_mm": None, "R_satellite": None,
    }


def test_decision_uses_the_predicted_state_after_todays_weather():
    """112 mm this morning is above the trigger, but a hot day takes it below."""
    ekf = estimator_service.create_filter(initial_soil_water_mm=112.0)
    result = estimator_service.run_daily_step(ekf=ekf, params=TOMATO, inputs=_inputs(et0=6.0), auto_irrigate=True)
    assert irrigation_control(112.0, TOMATO) == 0          # old rule: decided before the weather
    assert result["recommended_irrigation_mm"] > 0
    assert result["irrigation_mm"] == result["recommended_irrigation_mm"]
    assert result["x_upd"] == pytest.approx(result["x_pred"])   # no image: update = prediction


def test_irrigation_recorded_today_removes_the_recommendation():
    ekf = estimator_service.create_filter(initial_soil_water_mm=112.0)
    result = estimator_service.run_daily_step(
        ekf=ekf, params=TOMATO, inputs=_inputs(et0=6.0), auto_irrigate=False, explicit_irrigation_mm=20.0,
    )
    assert result["irrigation_mm"] == 20.0
    assert result["recommended_irrigation_mm"] == 0


def test_auto_irrigation_is_added_to_the_prediction():
    ekf = estimator_service.create_filter(initial_soil_water_mm=100.0)
    ekf.P = np.array([[4.0]])
    no_water = estimator_service.run_daily_step(
        ekf=estimator_service.create_filter(initial_soil_water_mm=100.0), params=TOMATO,
        inputs=_inputs(et0=4.0), auto_irrigate=False,
    )
    watered = estimator_service.run_daily_step(ekf=ekf, params=TOMATO, inputs=_inputs(et0=4.0), auto_irrigate=True)
    assert watered["x_pred"] == pytest.approx(no_water["x_pred"] + watered["irrigation_mm"])


def test_forecast_rain_tomorrow_lowers_todays_recommendation():
    ekf = estimator_service.create_filter(initial_soil_water_mm=125.0)
    ekf.P = np.array([[400.0]])
    dry = estimator_service.run_daily_step(
        ekf=ekf, params=TOMATO, inputs=_inputs(et0=0.0), auto_irrigate=False, expected_rain_next_mm=0.0,
    )
    ekf = estimator_service.create_filter(initial_soil_water_mm=125.0)
    ekf.P = np.array([[400.0]])
    wet = estimator_service.run_daily_step(
        ekf=ekf, params=TOMATO, inputs=_inputs(et0=0.0), auto_irrigate=False, expected_rain_next_mm=5.0,
    )
    assert wet["recommended_irrigation_mm"] == pytest.approx(dry["recommended_irrigation_mm"] - 5.0)


# ---------- production: refresh uses tomorrow's forecast ----------

@pytest.fixture
def forecast(monkeypatch, clock):
    """Fake Open-Meteo with almost no ET. Rain on chosen days, only for farms east of 22°E."""
    rain_on: dict = {}
    calls = []

    def fake_range(geometry, start, end):
        from datetime import date
        calls.append((start, end))
        east = geometry["coordinates"][0][0][0] > 22.0
        s, e = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
        out = []
        for i in range((e - s).days + 1):
            d = s + timedelta(days=i)
            amount, chance = rain_on.get(d, (0.0, None)) if east else (0.0, None)
            out.append({"date": d.isoformat(), "rain_mm": amount, "et0_mm": 0.3, "rain_std_mm": 0.2,
                        "et0_std_mm": 0.5, "Q_weather": 0.29, "weather_source": "test",
                        "rain_probability_pct": chance})
        return out

    import app.services.filter_service as fs
    monkeypatch.setattr(fs, "fetch_weather_range", fake_range)
    monkeypatch.setattr(fs, "fetch_satellite_range", lambda *a: {})
    return {"rain_on": rain_on, "calls": calls}


def _todays_recommendations(client, db, clock, farms):
    """Create farms (dicts of overrides), refresh once, return today's recommendation per farm."""
    from app.db_models import FilterState
    token = register(client).json()["access_token"]
    ids = [client.post("/farms/", json={**FARM_BODY, **f}, headers=auth_header(token)).json()["id"] for f in farms]
    client.post("/farms/refresh")
    db.expire_all()
    return [db.query(FilterState).filter_by(farm_id=i, date=clock["today"]).one() for i in ids]


WEST = {"name": "West", "longitude": 21.43}
EAST = {"name": "East", "longitude": 22.43}


def test_refresh_asks_for_tomorrows_forecast(client, db, clock, forecast):
    _todays_recommendations(client, db, clock, [WEST])
    assert forecast["calls"][-1][1][:10] == (clock["today"] + timedelta(days=1)).isoformat()


def _rule(state, rain):
    return decide_irrigation(state.x_pred, state.P_pred, TOMATO, expected_rain_mm=rain).dose_mm


def test_refresh_lowers_todays_dose_for_rain_expected_tomorrow(client, db, clock, forecast):
    forecast["rain_on"][clock["today"] + timedelta(days=1)] = (25.0, 100.0)
    west, east = _todays_recommendations(client, db, clock, [WEST, EAST])
    assert west.recommended_irrigation_mm == pytest.approx(_rule(west, 0.0))
    assert east.recommended_irrigation_mm == pytest.approx(_rule(east, 25.0))
    assert 0 < east.recommended_irrigation_mm < west.recommended_irrigation_mm


def test_rain_with_low_chance_counts_less(client, db, clock, forecast):
    forecast["rain_on"][clock["today"] + timedelta(days=1)] = (40.0, 50.0)   # counts as 20 mm
    west, east = _todays_recommendations(client, db, clock, [WEST, EAST])
    assert east.recommended_irrigation_mm == pytest.approx(_rule(east, 20.0))
    assert east.recommended_irrigation_mm < west.recommended_irrigation_mm


def test_refresh_without_a_forecast_for_tomorrow_still_works(client, db, clock, monkeypatch):
    """Forecast missing (e.g. Open-Meteo returned fewer days): treated as no rain."""
    import app.services.filter_service as fs

    def short_range(_geometry, start, end):
        from datetime import date
        s = date.fromisoformat(start[:10])
        n = (clock["today"] - s).days + 1      # stops at today
        return [{"date": (s + timedelta(days=i)).isoformat(), "rain_mm": 0.0, "et0_mm": 0.3,
                 "rain_std_mm": 0.2, "et0_std_mm": 0.5, "Q_weather": 0.29, "weather_source": "test"}
                for i in range(n)]

    monkeypatch.setattr(fs, "fetch_weather_range", short_range)
    monkeypatch.setattr(fs, "fetch_satellite_range", lambda *a: {})
    state = _todays_recommendations(client, db, clock, [WEST])[0]
    assert state.recommended_irrigation_mm == pytest.approx(_rule(state, 0.0)) and state.recommended_irrigation_mm > 0
