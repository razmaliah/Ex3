import json

import pytest

from simulator.__main__ import main
from simulator.allocator_client import AllocatorClient, ContractValidator, FirstFitAllocator, TcpAllocatorClient
from simulator.checker import check_run
from simulator.config import REPO_ROOT, ConfigLoader
from simulator.events import EventKind, read_links_csv, read_output_csv
from simulator.fake_allocator_host import FakeAllocatorHost
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.motion import travel_time
from simulator.output import OutputWriter
from simulator.requests_io import Request, write_requests_csv
from simulator.simulation import Simulation

EXAMPLE = REPO_ROOT / "config" / "example.config.json"


def _raw(std=None, e1_max_persons=None):
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    for e in raw["building"]["elevators"]:
        if std is not None:
            e["boarding_time_s"]["std"] = std
    if e1_max_persons is not None:
        raw["building"]["elevators"][0]["max_persons"] = e1_max_persons
    return raw


def _run(raw, requests, allocator=None, **kwargs):
    config = ConfigLoader().from_dict(raw)
    out = OutputWriter()
    result = Simulation(config, requests, allocator or FirstFitAllocator(), out, **kwargs).run()
    return config, result, out


def _times(events, rid):
    return {e.kind: e.time_s for e in events if e.request_id == rid}


# ---------- exact times (std = 0, so every duration is known) ----------

def test_single_passenger_exact_times():
    _, result, out = _run(_raw(std=0), [Request(0.0, "R1", 0, 7)])
    t = _times(out.events, "R1")
    # E1 waits at 0: doors open 2.0 → PICKUP; board 1.2 + close 2.5; travel 7 floors; doors open 2.0 → DROPOFF
    assert t[EventKind.ASSIGN] == 0.0
    assert t[EventKind.PICKUP] == pytest.approx(2.0)
    assert t[EventKind.DROPOFF] == pytest.approx(2.0 + 1.2 + 2.5 + travel_time(7, 0.8, 0.3) + 2.0)
    assert result.completed and result.passengers[0].dropoff_time == pytest.approx(t[EventKind.DROPOFF])


def test_request_between_ticks_is_dispatched_at_the_next_tick():
    _, _, out = _run(_raw(std=0), [Request(3.13, "R1", 0, 7)])
    t = _times(out.events, "R1")
    assert t[EventKind.ASSIGN] == 3.13                       # contract: ASSIGN carries the request time
    assert t[EventKind.PICKUP] == pytest.approx(3.2 + 2.0)   # the car hears about it at the tick t = 3.2


def test_dt_does_not_change_event_times_for_requests_on_ticks():
    reqs = [Request(0.0, "R1", 0, 7), Request(1.0, "R2", 3, 12), Request(2.0, "R3", 15, 0)]
    _, _, a = _run(_raw(std=0), reqs, dt=0.1)
    _, _, b = _run(_raw(std=0), reqs, dt=0.5)
    assert [e.to_row() for e in a.events] == [e.to_row() for e in b.events]


# ---------- whole runs pass the invariant checker ----------

@pytest.mark.parametrize("profile", ["uniform", "up_peak", "mixed"])
def test_generated_traffic_passes_checker(profile):
    raw = _raw()
    config = ConfigLoader().from_dict(raw)
    params = TrafficParams(duration_s=600, rate_per_min=6, profile=TrafficProfile(profile), group_prob=0.2)
    requests = RequestGenerator(config, params).generate()
    config, result, out = _run(raw, requests)
    report = check_run(config, requests, out.events, out.links)
    assert report.ok, report.summary()
    assert result.completed
    delivered = {p.original_id for p in result.passengers if p.dropoff_time is not None}
    assert delivered == {r.request_id for r in requests}


def test_full_car_leaves_passenger_who_re_requests():
    # E1 takes one person; FirstFit always picks E1, so R2 must wait for the next trip
    reqs = [Request(0.0, "R1", 0, 5), Request(0.0, "R2", 0, 5)]
    config, result, out = _run(_raw(std=0, e1_max_persons=1), reqs)
    assert result.rerequest_links == {"R2-2": "R2"} == out.links
    kinds = {(e.request_id, e.kind) for e in out.events}
    assert ("R2", EventKind.ASSIGN) in kinds and ("R2", EventKind.PICKUP) not in kinds
    assert {("R2-2", EventKind.ASSIGN), ("R2-2", EventKind.PICKUP), ("R2-2", EventKind.DROPOFF)} <= kinds
    final = next(p for p in result.passengers if p.request_id == "R2-2")
    assert final.original_id == "R2" and final.first_request_time == 0.0
    assert check_run(config, reqs, out.events, out.links).ok


def test_same_seed_same_output():
    raw = _raw()
    config = ConfigLoader().from_dict(raw)
    requests = RequestGenerator(config, TrafficParams(duration_s=300, rate_per_min=8)).generate()
    rows = [[e.to_row() for e in _run(raw, requests)[2].events] for _ in range(2)]
    assert rows[0] == rows[1]


def test_max_time_stops_early():
    _, result, _ = _run(_raw(std=0), [Request(0.0, "R1", 0, 20)], max_time_s=5.0)
    assert not result.completed and result.end_time == pytest.approx(5.0)


# ---------- what the allocator is told ----------

class RecordingAllocator(FirstFitAllocator):
    def __init__(self):
        super().__init__()
        self.log: list[tuple[str, object]] = []

    def report_state(self, state):
        super().report_state(state)
        self.log.append(("state", state))

    def request(self, request):
        self.log.append(("request", request.request_id))
        return super().request(request)


def test_states_before_every_request_and_at_every_stop():
    rec = RecordingAllocator()
    _, _, out = _run(_raw(std=0), [Request(0.0, "R1", 0, 7), Request(0.0, "R2", 3, 9)], allocator=rec)
    validator = ContractValidator()
    for kind, body in rec.log:
        if kind == "state":
            validator.validate("ElevatorState", body)
    # all cars reported right before each request
    for i, (kind, rid) in enumerate(rec.log):
        if kind == "request":
            assert [b["elevator_id"] for _, b in rec.log[i - 2:i]] == ["E1", "E2"]
    # one extra state per stop (doors fully open): E1 stops at 0, 3, 7, 9
    stop_states = len([k for k, _ in rec.log if k == "state"]) - 2 * 2
    stops = {(e.time_s, e.floor) for e in out.events if e.kind is not EventKind.ASSIGN}
    assert stop_states == len(stops) == 4


def test_tcp_allocator_gives_the_same_run():
    raw = _raw()
    config = ConfigLoader().from_dict(raw)
    requests = RequestGenerator(config, TrafficParams(duration_s=120, rate_per_min=10)).generate()
    in_process = [e.to_row() for e in _run(raw, requests)[2].events]
    with FakeAllocatorHost() as host, TcpAllocatorClient(port=host.port, validate=True) as client:
        over_tcp = [e.to_row() for e in _run(raw, requests, allocator=client)[2].events]
    assert over_tcp == in_process


# ---------- output writer ----------

def test_output_writer_sorts_stably(tmp_path):
    from simulator.events import Event
    out = OutputWriter(tmp_path / "o.csv", tmp_path / "l.csv")
    late = Event("R1", 5.0, 0, 3, "E1", EventKind.PICKUP, 0)
    early = Event("R2", 4.5, 0, 3, "E1", EventKind.ASSIGN, 0)
    same = Event("R3", 5.0, 0, 3, "E1", EventKind.ASSIGN, 0)
    for e in (late, early, same):
        out.write(e)
    out.write_link("R2-2", "R2")
    out.close()
    assert [e.request_id for e in read_output_csv(tmp_path / "o.csv")] == ["R2", "R1", "R3"]
    assert read_links_csv(tmp_path / "l.csv") == {"R2-2": "R2"}


# ---------- CLI ----------

def test_cli_run_writes_files_and_checks(tmp_path, capsys):
    config = ConfigLoader().load(EXAMPLE)
    reqs = RequestGenerator(config, TrafficParams(duration_s=120, rate_per_min=6)).generate()
    write_requests_csv(tmp_path / "requests.csv", reqs)
    code = main(["run", "--config", str(EXAMPLE), "--requests", str(tmp_path / "requests.csv"),
                 "--out", str(tmp_path / "output.csv"), "--allocator", "first-fit"])
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert "OK" in printed
    assert (tmp_path / "output.links.csv").exists()
    assert len(read_output_csv(tmp_path / "output.csv")) == 3 * len(reqs)


def test_cli_run_reports_unreachable_allocator(tmp_path, capsys):
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    write_requests_csv(tmp_path / "requests.csv", [Request(0.0, "R1", 0, 3)])
    code = main(["run", "--config", str(EXAMPLE), "--requests", str(tmp_path / "requests.csv"),
                 "--out", str(tmp_path / "output.csv"), "--allocator", f"127.0.0.1:{port}"])
    assert code == 1 and "cannot connect" in capsys.readouterr().err


def test_cli_check_finds_the_links_file_next_to_the_output(tmp_path, capsys):
    """`run` writes <out>.links.csv; `check` must use it without --links, or re-requests look unknown."""
    raw = _raw(std=0, e1_max_persons=1)
    reqs = [Request(0.0, "R1", 0, 5), Request(0.0, "R2", 0, 5)]
    config_path, req_path, out_path = tmp_path / "config.json", tmp_path / "requests.csv", tmp_path / "out.csv"
    config_path.write_text(json.dumps(raw), encoding="utf-8")
    write_requests_csv(req_path, reqs)
    config = ConfigLoader().from_dict(raw)
    with OutputWriter(out_path, out_path.with_suffix(".links.csv")) as out:
        Simulation(config, reqs, FirstFitAllocator(), out).run()
    assert out_path.with_suffix(".links.csv").read_text(encoding="utf-8").count("R2-2") == 1

    args = ["check", "--config", str(config_path), "--requests", str(req_path), "--output", str(out_path)]
    assert main(args) == 0
    assert "OK" in capsys.readouterr().out

    out_path.with_suffix(".links.csv").unlink()      # without the links the re-request is unknown
    assert main(args) == 1


def test_cli_creates_missing_output_folders(tmp_path, capsys):
    """generate / run write into folders that do not exist yet (e.g. results/ on a fresh checkout)."""
    req = tmp_path / "new" / "requests.csv"
    out = tmp_path / "deeper" / "still" / "out.csv"
    assert main(["generate", "--config", str(EXAMPLE), "--out", str(req), "--duration", "120"]) == 0
    assert main(["run", "--config", str(EXAMPLE), "--requests", str(req), "--out", str(out),
                 "--allocator", "first-fit"]) == 0
    assert out.exists() and out.with_suffix(".links.csv").exists()
