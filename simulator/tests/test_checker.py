"""Invariant checker: one valid hand-built run, then break one rule at a time."""
import json

import pytest

from simulator.__main__ import main
from simulator.checker import check_run
from simulator.config import REPO_ROOT, ConfigLoader
from simulator.events import Event, EventKind, read_output_csv, write_links_csv, write_output_csv
from simulator.requests_io import Request, write_requests_csv

EXAMPLE = REPO_ROOT / "config" / "example.config.json"
A, P, D = EventKind.ASSIGN, EventKind.PICKUP, EventKind.DROPOFF
BOARD = 1.2          # one boarding/exit time used in the hand-built run


@pytest.fixture(scope="module")
def config():
    return ConfigLoader().load(EXAMPLE)


@pytest.fixture(scope="module")
def e1(config):
    return config.building.elevator("E1")


def ev(rid, t, src, dst, kind, floor, car="E1"):
    return Event(rid, t, src, dst, car, kind, floor)


@pytest.fixture
def valid_run(e1):
    """E1 starts idle at 0. R1: 0→5, R2: 5→0 (boards at R1's drop-off stop)."""
    t_pick1 = e1.door_open_s                                                   # doors open at 0
    t_stop5 = t_pick1 + BOARD + e1.door_close_s + e1.travel_time(0, 5) + e1.door_open_s
    t_stop0 = t_stop5 + 2 * BOARD + e1.door_close_s + e1.travel_time(5, 0) + e1.door_open_s
    requests = [Request(0.0, "R1", 0, 5), Request(1.0, "R2", 5, 0)]
    events = [
        ev("R1", 0.0, 0, 5, A, 0),
        ev("R2", 1.0, 5, 0, A, 5),
        ev("R1", t_pick1, 0, 5, P, 0),
        ev("R1", t_stop5, 0, 5, D, 5),
        ev("R2", t_stop5, 5, 0, P, 5),
        ev("R2", t_stop0, 5, 0, D, 0),
    ]
    return requests, events


def replace(events, i, **changes):
    e = events[i]
    fields = {**e.__dict__, **changes}
    out = list(events)
    out[i] = Event(**fields)
    return out


# ---------- valid runs ----------

def test_valid_run_passes(config, valid_run):
    report = check_run(config, *valid_run)
    assert report.ok, report.summary()
    assert "OK: 2 passengers" in report.summary()


def test_re_request_with_link_passes(config, e1):
    # R1 did not fit at t=2.0 (no PICKUP); re-requested as R1-2 and served later
    t_pick = 30.0
    t_drop = t_pick + BOARD + e1.door_close_s + e1.travel_time(0, 5) + e1.door_open_s
    requests = [Request(0.0, "R1", 0, 5)]
    events = [
        ev("R1", 0.0, 0, 5, A, 0),
        ev("R1-2", 10.0, 0, 5, A, 0),
        ev("R1-2", t_pick, 0, 5, P, 0),
        ev("R1-2", t_drop, 0, 5, D, 5),
    ]
    assert check_run(config, requests, events, {"R1-2": "R1"}).ok


# ---------- each rule broken ----------

def test_rule1_missing_assign(config, valid_run):
    requests, events = valid_run
    report = check_run(config, requests, [e for e in events if not (e.request_id == "R2" and e.kind is A)])
    assert 1 in report.rules_broken()


def test_rule1_assign_time_differs(config, valid_run):
    requests, events = valid_run
    assert 1 in check_run(config, requests, replace(events, 1, time_s=1.5)).rules_broken()


def test_rule2_pickup_wrong_floor(config, valid_run):
    requests, events = valid_run
    assert 2 in check_run(config, requests, replace(events, 2, floor=1)).rules_broken()


def test_rule2_dropoff_by_other_car(config, valid_run):
    requests, events = valid_run
    assert 2 in check_run(config, requests, replace(events, 3, elevator_id="E2")).rules_broken()


def test_rule3_car_does_not_serve_floor(config, valid_run):
    requests, events = valid_run
    # E2 does not stop at 5
    events = [replace(events, i, elevator_id="E2")[i] for i in range(len(events))]
    report = check_run(config, requests, events)
    assert 3 in report.rules_broken()


def test_rule3_unknown_car(config, valid_run):
    requests, events = valid_run
    assert 3 in check_run(config, requests, replace(events, 0, elevator_id="E9")).rules_broken()


def test_rule4_passenger_not_delivered(config, valid_run):
    requests, events = valid_run
    assert 4 in check_run(config, requests, events[:-1]).rules_broken()


def test_rule4_re_request_without_link(config):
    requests = [Request(0.0, "R1", 0, 5)]
    events = [ev("R1", 0.0, 0, 5, A, 0), ev("R1-2", 10, 0, 5, A, 0),
              ev("R1-2", 30, 0, 5, P, 0), ev("R1-2", 60, 0, 5, D, 5)]
    assert {1, 4} <= check_run(config, requests, events).rules_broken()


def test_rule5_over_capacity(config, e1):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["building"]["elevators"][0]["max_persons"] = 1
    small = ConfigLoader().from_dict(data)
    t_drop = e1.door_open_s + 2 * BOARD + e1.door_close_s + e1.travel_time(0, 5) + e1.door_open_s
    requests = [Request(0.0, "R1", 0, 5), Request(0.5, "R2", 0, 5)]
    events = [ev("R1", 0.0, 0, 5, A, 0), ev("R2", 0.5, 0, 5, A, 0),
              ev("R1", 2.0, 0, 5, P, 0), ev("R2", 2.0, 0, 5, P, 0),
              ev("R1", t_drop, 0, 5, D, 5), ev("R2", t_drop, 0, 5, D, 5)]
    report = check_run(small, requests, events)
    assert report.rules_broken() == {5}


def test_rule5_exits_count_before_entries(config, valid_run):
    # same as valid_run but E1 holds 1 person: R1 exits and R2 enters at the same moment → still OK
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["building"]["elevators"][0]["max_persons"] = 1
    assert check_run(ConfigLoader().from_dict(data), *valid_run).ok


def test_rule6_too_fast(config, valid_run):
    requests, events = valid_run
    # R1 arrives at floor 5 only 5 s after leaving floor 0: impossible
    events = replace(events, 3, time_s=7.0)
    events = replace(events, 4, time_s=7.0)
    assert 6 in check_run(config, requests, events).rules_broken()


def test_rule6_tolerance_allows_dt_rounding(config, valid_run):
    requests, events = valid_run
    t = events[3].time_s - 0.05          # 0.05 s early, within the 0.1 s default tolerance
    events = replace(replace(events, 3, time_s=t), 4, time_s=t)
    assert check_run(config, requests, events).ok


def test_rule6_two_floors_at_once(config, valid_run):
    requests, events = valid_run
    assert 6 in check_run(config, requests, replace(events, 4, floor=4)).rules_broken()


def test_rule7_unsorted_rows(config, valid_run):
    requests, events = valid_run
    events = [events[0], events[2], events[1], *events[3:]]
    assert 7 in check_run(config, requests, events).rules_broken()


# ---------- files and CLI ----------

def test_output_file_round_trip(tmp_path, valid_run):
    _, events = valid_run
    path = tmp_path / "output.csv"
    write_output_csv(path, events)
    back = read_output_csv(path)
    assert [(e.request_id, e.kind, e.floor) for e in back] == [(e.request_id, e.kind, e.floor) for e in events]
    assert path.read_text(encoding="utf-8").startswith("request_id,time_s,src,dst,elevator_id,event,floor\n")


def _write_run(tmp_path, requests, events, links=None):
    paths = {"requests": tmp_path / "requests.csv", "output": tmp_path / "output.csv"}
    write_requests_csv(paths["requests"], requests)
    write_output_csv(paths["output"], events)
    args = ["check", "--config", str(EXAMPLE), "--requests", str(paths["requests"]),
            "--output", str(paths["output"])]
    if links:
        write_links_csv(tmp_path / "links.csv", links)
        args += ["--links", str(tmp_path / "links.csv")]
    return args


def test_cli_ok(tmp_path, valid_run, capsys):
    assert main(_write_run(tmp_path, *valid_run)) == 0
    assert "OK" in capsys.readouterr().out


def test_cli_reports_violations(tmp_path, valid_run, capsys):
    requests, events = valid_run
    assert main(_write_run(tmp_path, requests, events[:-1])) == 1
    out = capsys.readouterr().out
    assert "FAILED" in out and "rule 4" in out
