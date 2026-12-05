"""tests/shared/cost_cases.json replayed on the simulator Car (boarding std = 0).

The C++ CarModel must produce the same numbers from its dry run (docs/05 §5.3). This test proves the hand-computed
numbers are what the simulator really does, so an allocator that passes the same file predicts the simulator exactly.
"""
import json
import random

import pytest

from simulator.car import Car, Passenger
from simulator.config import REPO_ROOT, BoardingTime, ElevatorSpec, expand_floors
from simulator.events import EventKind

DATA = json.loads((REPO_ROOT / "tests" / "shared" / "cost_cases.json").read_text(encoding="utf-8"))
CASES = {c["name"]: c for c in DATA["cases"]}
TOL = 0.01


def _spec() -> ElevatorSpec:
    c = DATA["car"]
    return ElevatorSpec(
        id="E1", floors=expand_floors(c["floors"]), initial_floor=c["floors"]["min"],
        max_weight_kg=c["max_weight_kg"], max_persons=c["max_persons"],
        door_open_s=c["door_open_s"], door_close_s=c["door_close_s"],
        max_speed=c["max_speed_floors_per_s"], acceleration=c["acceleration_floors_per_s2"],
        boarding=BoardingTime(mean=c["boarding_time_mean_s"], std=0.0, min=0.0),
    )


def replay(case: dict) -> dict:
    """Put the case's state into a real Car, run it until it is idle, measure what happened."""
    car = Car(_spec(), random.Random(0))
    car.floor, car.direction = case["floor"], case["direction"]
    request_time = {}
    for p in case["riding"]:
        car.riders.append(Passenger(p["id"], p["id"], p["src"], p["dst"], p["request_time"], p["request_time"],
                                    pickup_time=case["now"]))
        request_time[p["id"]] = p["request_time"]
    for p in case["waiting"]:
        car.assign(Passenger(p["id"], p["id"], p["src"], p["dst"], p["request_time"], p["request_time"]))
        request_time[p["id"]] = p["request_time"]

    events, t, dt = [], case["now"], 0.5
    for _ in range(10_000):
        if not car.riders and not car.waiting and car.phase.value == "idle":
            break
        events += car.step(t, dt)
        t += dt
    else:
        pytest.fail("car never finished")

    pickup, dropoff, persons_at_pickup = {}, {}, {}
    persons = len(case["riding"])
    for e in events:                          # the car reports exits first, then entries in boarding order
        if e.kind is EventKind.DROPOFF:
            persons -= 1
            dropoff[e.request_id] = e.time_s
        else:
            persons += 1
            pickup[e.request_id] = e.time_s
            persons_at_pickup[e.request_id] = persons
    cost = sum(dropoff[pid] - request_time[pid] for pid in request_time)
    return {"pickup_eta": pickup, "dropoff_eta": dropoff, "persons_at_pickup": persons_at_pickup, "cost": cost}


def _approx_dict(d: dict) -> dict:
    return {k: pytest.approx(v, abs=TOL) for k, v in d.items()}


@pytest.mark.parametrize("name", list(CASES))
def test_case_matches_the_simulator(name):
    case, got = CASES[name], replay(CASES[name])
    exp = case["expected"]
    assert got["pickup_eta"] == _approx_dict(exp["pickup_eta"])
    assert got["dropoff_eta"] == _approx_dict(exp["dropoff_eta"])
    assert got["persons_at_pickup"] == exp["persons_at_pickup"]
    assert got["cost"] == pytest.approx(exp["cost"], abs=TOL * max(1, len(got["dropoff_eta"])))


@pytest.mark.parametrize("m", DATA["marginal"], ids=lambda m: m["name"])
def test_marginal_cost(m):
    delta = replay(CASES[m["with"]])["cost"] - replay(CASES[m["without"]])["cost"]
    assert delta == pytest.approx(m["delta"], abs=0.05)


def test_doc_example_marginal_cost_prefers_car_b():
    by_name = {m["name"]: m["delta"] for m in DATA["marginal"]}
    assert by_name["doc_5_7_car_B"] < by_name["doc_5_7_car_A"]


def test_file_is_well_formed():
    for case in DATA["cases"]:
        ids = [p["id"] for p in case["riding"] + case["waiting"]]
        assert len(ids) == len(set(ids)), case["name"]
        assert set(case["expected"]["dropoff_eta"]) == set(ids), case["name"]
        assert set(case["expected"]["pickup_eta"]) == {p["id"] for p in case["waiting"]}, case["name"]
        assert case["direction"] in (-1, 0, 1)
    for m in DATA["marginal"]:
        assert m["with"] in CASES and m["without"] in CASES
