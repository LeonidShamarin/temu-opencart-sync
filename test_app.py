"""The public demo: bounded inputs, and its numbers are those of the simulation."""

from fastapi.testclient import TestClient

import app as demo
from simulate import run

client = TestClient(demo.app)


def test_numbers_match_the_simulation():
    r = client.get("/api/run?seed=2").json()
    direct = run(seed=2, days=demo.DAYS)
    assert r["sync"]["sold"] == direct["temu_units_sold"] and r["sync"]["oversold"] == direct["oversold_units"]
    assert len(r["naive"]["oversold_by_day"]) == demo.DAYS
    assert r["naive"]["oversold"] > r["sync"]["oversold"]


def test_inputs_are_bounded():
    assert [client.get(f"/api/run?{q}").status_code for q in ("seed=0", "seed=21", "safety=3", "seed=x")] == [422] * 4
