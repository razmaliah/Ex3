"""tests/shared/motion_cases.json: the same travel times the C++ allocator must compute (testing strategy §4.6)."""
import json

import pytest

from simulator.config import REPO_ROOT
from simulator.motion import travel_time

CASES = json.loads((REPO_ROOT / "tests" / "shared" / "motion_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("c", CASES, ids=lambda c: f"d{c['distance']}_v{c['v_max']}_a{c['accel']}")
def test_shared_motion_case(c):
    assert travel_time(c["distance"], c["v_max"], c["accel"]) == pytest.approx(c["expected"], abs=1e-9)
