"""
Plan 008: the backend is the only place that decides what a farm needs today.

Before: the frontend showed "IRRIGATE TODAY" for any non-healthy field or soil < 35%,
even when the backend recommended 0 L.
"""
import pytest

from app.services.irrigation_decision import farm_action
from tests.conftest import FARM_BODY, auth_header, register


@pytest.mark.parametrize("liters, stress, expected", [
    (12_000.0, "stressed", "irrigate"),
    (0.5, "healthy", "irrigate"),        # any water recommended -> irrigate
    (0.0, "moderate", "watch"),          # drying, but no water today
    (0.0, "stressed", "watch"),
    (0.0, "healthy", "ok"),
    (None, "moderate", "watch"),
    (None, None, "ok"),
    (-5.0, "healthy", "ok"),             # bad value never means irrigate
    (0.0, "unknown-level", "ok"),
])
def test_farm_action(liters, stress, expected):
    assert farm_action(liters, stress) == expected


def _farm_with_reading(client, db, liters, stress):
    from app.db_models import FarmReading
    token = register(client).json()["access_token"]
    farm_id = client.post("/farms/", json=FARM_BODY, headers=auth_header(token)).json()["id"]
    db.add(FarmReading(farm_id=farm_id, ndvi=0.6, soil_moisture_pct=40.0,
                       recommended_water_liters=liters, recommended_window_start="04:00",
                       recommended_window_end="04:00", stress_level=stress))
    db.commit()
    return farm_id


def test_moderate_field_with_no_water_is_watch_not_irrigate(client, db):
    farm_id = _farm_with_reading(client, db, liters=0.0, stress="moderate")
    reading = client.get(f"/farms/{farm_id}/readings").json()[0]
    assert reading["action"] == "watch"


def test_all_readings_include_the_action(client, db):
    farm_id = _farm_with_reading(client, db, liters=30_000.0, stress="stressed")
    readings = [r for r in client.get("/farms/readings/all").json() if r["farm_id"] == farm_id]
    assert readings and readings[0]["action"] == "irrigate"


def test_refresh_readings_match_the_decision(client, db, weather, clock):
    """Readings made by the real refresh: irrigate exactly when liters > 0."""
    token = register(client).json()["access_token"]
    client.post("/farms/", json=FARM_BODY, headers=auth_header(token))
    client.post("/farms/refresh")
    for r in client.get("/farms/readings/all").json():
        assert (r["action"] == "irrigate") == (r["recommended_water_liters"] > 0)
