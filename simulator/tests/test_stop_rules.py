"""Shared stop-order cases (tests/shared/stop_order_cases.json) + direct rule checks."""
import json

import pytest

from simulator.config import REPO_ROOT
from simulator.stop_rules import departure_dir, next_stop, planned_stops

CASES = json.loads((REPO_ROOT / "tests" / "shared" / "stop_order_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_stop_order_case(case):
    waiting = [tuple(p) for p in case["waiting"]]
    got = planned_stops(case["floor"], case["direction"], case["riders"], waiting,
                        target=case.get("target"),
                        arrival_dir=case["direction"] if "target" in case else None)
    assert got == case["expected"]


def test_case_names_are_unique():
    names = [c["name"] for c in CASES]
    assert len(names) == len(set(names))


def test_next_stop_none_without_calls():
    assert next_stop(3, 1, [], []) is None


def test_moving_car_does_not_count_pos_as_ahead():
    # not at rest (moving past floor 4): a pickup at 4 is behind/at the car, so go on to 9
    assert next_stop(4, 1, [9], [(4, 8)], at_rest=False) == (9, 1)


def test_departure_keeps_direction_with_call_ahead():
    assert departure_dir(5, 1, [8], []) == 1


def test_departure_turns_at_turning_point():
    assert departure_dir(8, 1, [], [(8, 2)]) == -1


def test_departure_idle_without_anything():
    assert departure_dir(5, 1, [], [(2, 7)]) == 0
