import dataclasses
import random

import pytest

from simulator.car import Car, CarPhase, Passenger
from simulator.checker import check_run
from simulator.config import REPO_ROOT, BoardingTime, ConfigLoader
from simulator.events import Event, EventKind
from simulator.requests_io import Request

P, D = EventKind.PICKUP, EventKind.DROPOFF
B = 1.2                                  # boarding time with std = 0


@pytest.fixture(scope="module")
def config():
    return ConfigLoader().load(REPO_ROOT / "config" / "example.config.json")


@pytest.fixture
def spec(config):
    """E1 with exact boarding times: door_open 2.0, door_close 2.5, v 0.8, a 0.3, floors −2..20."""
    return dataclasses.replace(config.building.elevator("E1"), boarding=BoardingTime(B, 0.0, 0.3))


def pax(rid, src, dst, t=0.0):
    return Passenger(rid, rid, src, dst, t, t)


def run(car, start=0.0, until=200.0, dt=0.1):
    events, t = [], start
    while t < until:
        events += car.step(t, dt)
        t = round(t + dt, 10)
    return events


def stop_floors(events):
    return [f for _, f in sorted({(round(e.time_s, 6), e.floor) for e in events})]


# ---------- timing ----------

def test_single_passenger_exact_times(spec):
    car = Car(spec, random.Random(1))
    car.assign(pax("R1", 0, 5))
    ev = run(car)
    assert [(e.kind, e.floor) for e in ev] == [(P, 0), (D, 5)]
    assert ev[0].time_s == pytest.approx(spec.door_open_s)
    expected_drop = spec.door_open_s + B + spec.door_close_s + spec.travel_time(0, 5) + spec.door_open_s
    assert ev[1].time_s == pytest.approx(expected_drop)
    assert car.phase is CarPhase.IDLE and car.direction == 0 and car.queue() == []


def test_idle_car_without_calls_does_nothing(spec):
    car = Car(spec, random.Random(1))
    assert car.step(0.0, 0.1) == []
    assert car.phase is CarPhase.IDLE and car.queue() == []


def test_just_stopped_only_in_the_tick_doors_open(spec):
    car = Car(spec, random.Random(1))
    car.assign(pax("R1", 0, 5))
    flags = []
    for i in range(30):                  # 0.0 .. 2.9
        car.step(i / 10, 0.1)
        flags.append(car.just_stopped())
    assert flags.count(True) == 1 and flags.index(True) == 19     # doors open at 2.0 → tick [1.9, 2.0]


# ---------- state while moving ----------

def test_state_while_moving(spec):
    car = Car(spec, random.Random(1))
    car.assign(pax("R1", 0, 5))
    run(car, until=8.0)                  # left floor 0 at 5.7, travels until ~14.6
    assert car.phase is CarPhase.MOVING and car.target == 5
    state = car.to_state(8.0)
    assert list(state) == ["elevator_id", "time_s", "floor", "queue", "persons", "load_kg"]
    assert state["queue"] == [5] and state["persons"] == 1 and state["load_kg"] == 80
    assert 0 <= state["floor"] <= car.position(8.0) < 5


def test_moving_car_keeps_target_and_serves_new_call_later(spec):
    """R7: a call between the car and its target is served after the target."""
    car = Car(spec, random.Random(1))
    car.assign(pax("R1", 0, 9))
    run(car, until=8.0)                  # moving 0 → 9
    car.assign(pax("R2", 4, 7, t=8.0))   # up call at 4, car is around floor 1
    assert car.queue() == [9, 4, 7]
    assert stop_floors(run(car, start=8.0)) == [9, 4, 7]


# ---------- rules at a stop ----------

def test_capacity_left_behind(spec):
    car = Car(dataclasses.replace(spec, max_persons=1), random.Random(1))
    car.assign(pax("R1", 0, 5))
    car.assign(pax("R2", 0, 6))
    ev = run(car, until=6.0)             # doors close at 2.0 + 1.2 + 2.5 = 5.7
    assert [(e.request_id, e.kind) for e in ev] == [("R1", P)]
    assert [p.request_id for p in car.left_behind()] == ["R2"]
    assert car.left_behind() == []      # cleared on read
    assert all(p.request_id != "R2" for p in car.waiting)


def test_weight_limit(spec):
    car = Car(dataclasses.replace(spec, max_weight_kg=100), random.Random(1))   # room for one 80 kg passenger
    car.assign(pax("R1", 0, 5))
    car.assign(pax("R2", 0, 5))
    run(car, until=6.0)
    assert [p.request_id for p in car.left_behind()] == ["R2"]


def test_exits_before_entries(spec):
    car = Car(dataclasses.replace(spec, max_persons=1), random.Random(1))
    car.assign(pax("R1", 0, 5))
    car.assign(pax("R2", 5, 0))
    ev = run(car)
    at5 = [(e.request_id, e.kind) for e in ev if e.floor == 5]
    assert at5 == [("R1", D), ("R2", P)]          # same moment, R1 out first, so R2 fits


def test_reopens_for_same_direction_call_while_doors_close(spec):
    car = Car(spec, random.Random(1))
    car.assign(pax("R1", 0, 5))
    run(car, until=4.0)                  # doors closing 3.2 – 5.7
    assert car.phase is CarPhase.DOORS_CLOSING
    car.assign(pax("R2", 0, 7, t=4.0))
    ev = run(car, start=4.0)
    r2_pickup = next(e for e in ev if e.request_id == "R2" and e.kind is P)
    assert r2_pickup.floor == 0
    assert r2_pickup.time_s == pytest.approx(5.7 + spec.door_open_s)


def test_assign_rejects_unserved_floor(config):
    car = Car(config.building.elevator("E2"), random.Random(1))   # E2 skips 1–9
    with pytest.raises(ValueError):
        car.assign(pax("R1", 0, 5))


# ---------- the car follows its own plan ----------

def test_actual_stops_match_planned_queue(spec):
    car = Car(spec, random.Random(1))
    for p in [pax("R1", 0, 9), pax("R2", 3, 7), pax("R3", 5, 1)]:
        car.assign(p)
    planned = car.queue()
    assert planned == [0, 3, 7, 9, 5, 1]
    assert stop_floors(run(car)) == planned


def test_random_run_passes_invariant_checker(config):
    """Ten random passengers on E1 (with random boarding times) must make a valid run."""
    rng = random.Random(7)
    floors = list(range(-2, 21))
    requests, events = [], []
    car = Car(config.building.elevator("E1"), random.Random(3))
    for i in range(1, 11):
        src, dst = rng.sample(floors, 2)
        rid = f"R{i}"
        requests.append(Request(0.0, rid, src, dst))
        events.append(Event(rid, 0.0, src, dst, "E1", EventKind.ASSIGN, src))
        car.assign(pax(rid, src, dst))
    events += run(car, until=2000.0)
    requests.sort()
    events.sort(key=lambda e: e.time_s)
    report = check_run(config, requests, events)
    assert report.ok, report.summary()
